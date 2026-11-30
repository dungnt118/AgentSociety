"""Kiểm thử học khép kín sau CSKH/Web (post_tool_lesson), Social Cooldown & Pre-Chat Recall (Gate G2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentsociety2.agent.epistemic_map import PersonalEpistemicMap
from agentsociety2.agent.memory import AgentMemoryStore
from agentsociety2.agent.person import PersonAgent
from agentsociety2.agent.reflection import HierarchicalReflectionEngine, ReflectionStore
from agentsociety2.agent.service_proxy import LLMClients, ServiceProxy
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv
from agentsociety2.evaluation.baseline_metrics import read_trace_spans
from agentsociety2.trace import TraceProxy


@pytest.mark.asyncio
async def test_post_tool_lesson_updates_epistemic_map_and_social_cooldown(tmp_path: Path):
    """1. post_tool_lesson học route từ CSKH và nâng trạng thái unknown -> learned.
    2. SocialFabricEnv chặn spam nhắn lặp trong cửa sổ cooldown và trả pre_chat_recall.
    """
    ws = tmp_path / "agent_bql"
    emap = PersonalEpistemicMap.from_seed(
        {
            "web_routes": {"/ext/ticket": {"label": "Phiếu phản ánh", "status": "unknown"}},
            "procedures": {"lap_phieu": {"label": "Lập phiếu phản ánh", "status": "unknown"}},
        },
        home_zone="LOBBY_MAIN",
    )
    emap.save(ws)

    mstore = AgentMemoryStore(ws, agent_id=1)
    sim_t = datetime(2026, 6, 15, 9, 0, 0, tzinfo=UTC)
    eps = mstore.append_episodes(
        [{"type": "observation", "importance": 0.85, "text": "Hỏi CSKH về cách lập phiếu phản ánh cư dân."}],
        tick=3600,
        t=sim_t,
        step_count=1,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=1, importance_threshold=5.0)
    nodes = await engine.after_step_reflect(
        all_episodes=eps,
        new_episodes=eps,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "external_channel",
                "args": {"instruction": "Hỏi CSKH cách tạo phiếu phản ánh", "ctx": {"channel_key": "evidence_atlas"}},
                "observation": json.dumps(
                    {
                        "call_channel": {
                            "ok": True,
                            "ticket_id": "ATL-101",
                            "answer": "Vui lòng mở đường dẫn /ext/ticket trên QLTN rồi bấm Tạo phiếu mới để lập phiếu phản ánh.",
                        }
                    },
                    ensure_ascii=False,
                ),
                "ok": True,
            }
        ],
        sim_time=sim_t.isoformat(),
        step_index=1,
    )
    assert len(nodes) == 1
    assert nodes[0].kind == "post_tool_lesson"
    assert "/ext/ticket" in nodes[0].target_entity

    emap_after = PersonalEpistemicMap.load(ws)
    assert emap_after is not None
    assert emap_after.web_routes["/ext/ticket"].status == "learned"
    assert emap_after.web_routes["/ext/ticket"].source == "support_cskh"
    assert emap_after.procedures["lap_phieu"].status == "learned"

    # SocialFabricEnv cooldown + pre_chat_recall
    env = SocialFabricEnv(
        personas=[
            {"agent_id": 1, "full_name": "Lễ tân Lan", "role_title": "Lễ tân", "group_type": "BQL", "home_zone": "LOBBY_MAIN"},
            {"agent_id": 2, "full_name": "Kỹ thuật Minh", "role_title": "Kỹ thuật", "group_type": "BQL", "home_zone": "LOBBY_MAIN"},
        ],
        zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh chính"}],
        social_cooldown_minutes=30,
    )
    env.t = sim_t
    res1 = await env.message_contact(agent_id=1, recipient_agent_id=2, content="Nhờ anh kiểm tra thang máy sảnh A")
    assert res1["ok"] is True
    assert isinstance(res1.get("pre_chat_recall"), list)
    assert res1["pre_chat_recall"][0]["peer_agent_id"] == 2

    # Gửi lặp ngay sau 5 phút -> bị chặn cooldown
    env.t = sim_t + timedelta(minutes=5)
    res_spam = await env.message_contact(agent_id=1, recipient_agent_id=2, content="Nhắc lại lần nữa")
    assert res_spam["ok"] is False
    assert res_spam["code"] == "SOCIAL_COOLDOWN_ACTIVE"

    # Khi đối phương nhắn lại -> mở khóa hội thoại 2 chiều
    res_reply = await env.message_contact(agent_id=2, recipient_agent_id=1, content="Tôi đang lên kiểm tra ngay.")
    assert res_reply["ok"] is True
    assert len(res_reply["pre_chat_recall"][0]["recent_exchanges"]) >= 1

    env.t = sim_t + timedelta(minutes=10)
    res_after_reply = await env.message_contact(agent_id=1, recipient_agent_id=2, content="Cảm ơn anh Minh.")
    assert res_after_reply["ok"] is True


class _FakeEnvNoop:
    async def ask(self, question: str, readonly: bool = True):
        return True, {"observe_urban_inbox": {"current_zone": "LOBBY_MAIN", "unread_messages": []}}

    def set_current_time(self, t):
        pass

    async def step(self, tick, t):
        pass

    async def get_world_description(self):
        return "MulberryLane World"


class _FakeG2LLM:
    model_name = "fake-g2-model"

    def __init__(self):
        self.messages_seen: list[list[dict]] = []
        self._turn = 0

    async def call(self, model, messages, stream=False, thinking="inherit", **kwargs):
        self._turn += 1
        self.messages_seen.append(messages)
        if self._turn == 1:
            tc = SimpleNamespace(
                id="call_mem_g2",
                function=SimpleNamespace(name="memory_search", arguments=json.dumps({"query": "khiếu nại nước"})),
            )
            msg = SimpleNamespace(content="", tool_calls=[tc])
        else:
            tc = SimpleNamespace(
                id="call_fin_g2",
                function=SimpleNamespace(
                    name="finish",
                    arguments=json.dumps(
                        {
                            "memories": [
                                {
                                    "type": "observation",
                                    "importance": 0.75,
                                    "text": "Đã kiểm tra phản ánh về áp lực nước và ghi nhận hướng xử lý.",
                                }
                            ]
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            msg = SimpleNamespace(content="", tool_calls=[tc])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=msg)],
            usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30),
        )


@pytest.mark.asyncio
async def test_person_agent_g2_emits_3d_telemetry_and_keeps_system_prompt_pure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """PersonAgent G2 đặt recalled_memories trong <memory_context>, giữ nguyên system prompt (`INV-H02`)."""
    monkeypatch.delenv("AGENTSOCIETY_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("AGENTSOCIETY_LLM_API_KEY", raising=False)
    ws = tmp_path / "agent_1"
    trace_dir = tmp_path / "trace"
    PersonAgent.create(
        ws,
        profile={"id": 1, "name": "Hương"},
        config={
            "enable_memory": True,
            "enable_g2_memory": True,
            "enable_todo_list": False,
            "recent_memory_limit": 2,
            "max_react_turns": 4,
            "disabled_skill_ids": ["built-in@daily-guidance"],
        },
    )
    mstore = AgentMemoryStore(ws, agent_id=1)
    base_t = datetime(2026, 6, 15, 8, 0, 0, tzinfo=UTC)
    for i in range(6):
        mstore.append_episodes(
            [{"type": "observation", "importance": 0.7 if i > 0 else 0.9, "text": "Cư dân báo áp lực nước yếu" if i == 0 else f"Việc thường ngày số {i}"}],
            tick=3600,
            t=base_t + timedelta(hours=i),
            step_count=i + 1,
        )

    fake_llm = _FakeG2LLM()
    proxy = ServiceProxy(
        env=_FakeEnvNoop(),
        llm=LLMClients(coder=fake_llm, default=fake_llm, embedding=None),
        trace=TraceProxy(trace_dir=str(trace_dir)),
        replay=None,
        run_dir=tmp_path,
    )
    agent = await PersonAgent.from_workspace(ws, proxy)
    await agent.step(tick=3600, t=base_t + timedelta(hours=8))
    agent._trace.flush()

    spans = read_trace_spans(trace_dir)
    mem_spans = [sp for sp in spans if sp.get("name") == "memory.retrieve"]
    assert mem_spans
    assert mem_spans[0]["attributes"]["memory.retrieval_mode"] == "lexical_bm25_fallback"
    assert any(sp.get("name") == "cognitive.reflection" for sp in spans)
    assert any(sp.get("name") == "cognitive.attention" for sp in spans)
    assert fake_llm.messages_seen
    sys_msg = fake_llm.messages_seen[0][0]["content"]
    assert "Hương" not in sys_msg
    assert "recalled_memories" not in sys_msg


@pytest.mark.asyncio
async def test_g2_config_persisted_in_split_and_queued_reply_filtered(tmp_path: Path) -> None:
    """enable_g2_memory=False phải đi vào config.json và phản hồi chờ CSKH không tạo bài học rác."""
    from agentsociety2.agent.base.agent import _CONFIG_SCHEMA
    from agentsociety2.skills.experiment.models import AGENT_CONFIG_KEYS, split_agent_kwargs

    assert "enable_g2_memory" in AGENT_CONFIG_KEYS
    assert "reflection_importance_threshold" in AGENT_CONFIG_KEYS
    assert "enable_g2_memory" in _CONFIG_SCHEMA
    assert "reflection_importance_threshold" in _CONFIG_SCHEMA

    profile, cfg = split_agent_kwargs(
        1,
        {
            "id": 1,
            "profile": {"id": 1, "name": "Test Agent"},
            "enable_g2_memory": False,
            "reflection_importance_threshold": 3.0,
        },
    )
    assert "enable_g2_memory" not in profile
    assert cfg.get("enable_g2_memory") is False
    assert cfg.get("reflection_importance_threshold") == 3.0

    ws = tmp_path / "agent_filter"
    store = AgentMemoryStore(ws, agent_id=1)
    sim_t1 = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    eps1 = store.append_episodes(
        [{"type": "observation", "importance": 0.6, "keywords": ["cskh"], "text": "Gửi câu hỏi CSKH."}],
        tick=3600,
        t=sim_t1,
        step_count=1,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=1)
    created = await engine.after_step_reflect(
        all_episodes=eps1,
        new_episodes=eps1,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "external_channel",
                "args": {"module_name": "AtlasSupportEnv", "instruction": "Hỏi CSKH"},
                "observation": "Đã gửi câu hỏi [ATL-0003] tới Đội ngũ hỗ trợ / CSKH Thần Nông và đang chờ phản hồi chuyên sâu.",
                "ok": True,
            }
        ],
        step_index=1,
        sim_time="2026-11-26T08:00:00+07:00",
    )
    assert created == []

    # Hai bài học khác chủ đề cùng trên channel:evidence_atlas (chưa có route) không được supersede nhau
    sim_t2 = datetime(2026, 11, 26, 20, 0, tzinfo=UTC)
    eps2 = store.append_episodes(
        [{"type": "observation", "importance": 0.7, "keywords": ["cskh"], "text": "Nhận 2 câu trả lời CSKH."}],
        tick=3600,
        t=sim_t2,
        step_count=2,
    )
    created2 = await engine.after_step_reflect(
        all_episodes=eps1 + eps2,
        new_episodes=eps2,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "external_channel",
                "args": {},
                "observation": json.dumps(
                    {
                        "ask_atlas_support": {
                            "ticket_id": "ATL-0001",
                            "answer": "Chọn mục Sự vụ trong Chăm sóc cư dân để rà soát phản ánh tồn đọng.",
                        }
                    },
                    ensure_ascii=False,
                ),
                "ok": True,
            },
            {
                "action": "ask_env",
                "action_family": "external_channel",
                "args": {},
                "observation": json.dumps(
                    {
                        "ask_atlas_support": {
                            "ticket_id": "ATL-0002",
                            "answer": "Mở mục Kế toán tài chính chọn Công nợ để đối chiếu kỳ thu phí tháng.",
                        }
                    },
                    ensure_ascii=False,
                ),
                "ok": True,
            },
        ],
        step_index=2,
        sim_time="2026-11-26T20:00:00+07:00",
    )
    assert len(created2) == 2
    active = ReflectionStore(ws).active_nodes()
    assert len(active) == 2


@pytest.mark.asyncio
async def test_g2_web_route_extraction_error_lessons_and_recall_guidance(tmp_path: Path) -> None:
    """Router text summary / new_episodes trích xuất đúng route đích, lỗi TEXT_NOT_FOUND & recall_usage_guidance."""
    from agentsociety2.agent.memory_runtime import MemoryRuntimeConfig, PersonMemoryRuntime
    from agentsociety2.agent.reflection import ReflectionNode

    ws = tmp_path / "agent_web_learn"
    store = AgentMemoryStore(ws, agent_id=9)
    sim_t = datetime(2026, 11, 26, 20, 0, tzinfo=UTC)
    eps = store.append_episodes(
        [
            {
                "type": "observation",
                "importance": 0.75,
                "keywords": ["cong no"],
                "text": "Đã mở từ /home tới https://mulberrylane.sandbox.demego.vn/accounting/receivables để xem công nợ.",
            },
            {
                "type": "observation",
                "importance": 0.72,
                "keywords": ["bao tri"],
                "text": "Truy cập màn hình /maintenance kiểm tra phiếu bảo trì.",
            },
        ],
        tick=3600,
        t=sim_t,
        step_count=2,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=9)
    created = await engine.after_step_reflect(
        all_episodes=eps,
        new_episodes=eps,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "web_action",
                "args": {"module_name": "WebAppBrowserEnv", "instruction": "Mở Công nợ"},
                "observation": "Từ /home đã mở thành công https://mulberrylane.sandbox.demego.vn/accounting/receivables",
                "ok": True,
            },
            {
                "action": "ask_env",
                "action_family": "web_action",
                "args": {"module_name": "WebAppBrowserEnv", "instruction": "Bấm chữ Phiếu yêu cầu"},
                "observation": json.dumps({"ok": False, "error": "TEXT_NOT_FOUND", "url": "https://mulberrylane.sandbox.demego.vn/home"}),
                "ok": False,
            },
        ],
        step_index=2,
        sim_time="2026-11-26T20:00:00+07:00",
    )
    targets = {n.target_entity: n.text for n in created}
    assert "route:/accounting/receivables" in targets
    assert "route:/maintenance" in targets
    assert "navigate_web_path('/accounting/receivables')" in targets["route:/accounting/receivables"]
    assert "TEXT_NOT_FOUND" in targets.get("route:/home", "")

    import logging

    rt = PersonMemoryRuntime(
        agent_id=9,
        config=MemoryRuntimeConfig(enabled=True, enable_g2_memory=True),
        get_model_name=lambda: "test-model",
        dispatch_llm=lambda **kw: None,
        logger=logging.getLogger(__name__),
    )
    rt.ensure_store(ws)
    ctx = rt.build_context(
        active_reflections=[
            {
                "id": created[0].id,
                "kind": "post_tool_lesson",
                "depth": 1,
                "target_entity": created[0].target_entity,
                "evidence_steps": [2],
                "text": created[0].text,
            }
        ]
    )
    assert "recall_usage_guidance" in ctx
    assert "navigate_web_path" in ctx["recall_usage_guidance"]


@pytest.mark.asyncio
async def test_classify_cognitive_action_no_short_circuit_and_mixed_web_outcome(tmp_path: Path) -> None:
    """classify_cognitive_action không bị đoản mạch 'or' và 1 lượt vừa vấp TEXT_NOT_FOUND vừa mở /ext/ticket vẫn lưu đủ cả 2 bài học."""
    from agentsociety2.agent.person import classify_cognitive_action

    assert (
        classify_cognitive_action(
            "ask_env",
            {
                "instruction": "Mở mục Phiếu yêu cầu trên phần mềm",
                "observation": "Đã mở https://mulberrylane.sandbox.demego.vn/ext/ticket",
            },
        )
        == "web_action"
    )

    ws = tmp_path / "mixed_web"
    store = AgentMemoryStore(ws, agent_id=3)
    sim_t = datetime(2026, 11, 26, 11, 0, tzinfo=UTC)
    eps = store.append_episodes(
        [{"type": "observation", "importance": 0.78, "keywords": ["ticket"], "text": "Thử bấm menu và mở trang phiếu yêu cầu."}],
        tick=10800,
        t=sim_t,
        step_count=2,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=3)
    created = await engine.after_step_reflect(
        all_episodes=eps,
        new_episodes=eps,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "web_action",
                "args": {"instruction": "Mở Phiếu yêu cầu"},
                "observation": "Bấm theo chữ gặp TEXT_NOT_FOUND rồi mở menu đi tới https://mulberrylane.sandbox.demego.vn/ext/ticket",
                "ok": True,
            }
        ],
        step_index=2,
        sim_time="2026-11-26T11:00:00+07:00",
    )
    targets = {n.target_entity for n in created}
    assert "route:/ext/ticket" in targets
    assert "ui_pitfall:/ext/ticket" in targets


def test_classify_cognitive_action_web_mentions_cskh_stays_web_action() -> None:
    """Lệnh Web có nhắc tới từ khóa CSKH trong lời dẫn tiếng Việt vẫn phải phân loại là web_action."""
    from agentsociety2.agent.person import classify_cognitive_action

    assert (
        classify_cognitive_action(
            "ask_env",
            {
                "instruction": "Theo hướng dẫn CSKH, mở mục Chăm sóc cư dân",
                "observation": '{"click_web_text": {"url": "https://mulberrylane.sandbox.demego.vn/ext/incidents"}}',
            },
        )
        == "web_action"
    )


@pytest.mark.asyncio
async def test_extract_web_routes_skips_dom_snapshot_and_uses_pre_extracted_routes(tmp_path: Path) -> None:
    """_extract_web_routes không rò rỉ link DOM snapshot và reflection giữ nguyên URL từ extracted_routes khi observation bị cắt."""
    from agentsociety2.agent.epistemic_map import _extract_web_routes

    sample_json = {
        "click_web_element": {
            "ok": True,
            "url": "https://mulberrylane.sandbox.demego.vn/home",
            "screen_digest": "URL=/home | Title=MULBERRYLANE",
            "snapshot": "menu links: /ext/car-parkings /hrm/shifts /settings href=/apps/authz/inbox",
            "links": ["/ext/lost-found", "/hrm/kpi"],
        }
    }
    routes = _extract_web_routes(json.dumps(sample_json), sample_json)
    assert routes == ["/home"]

    ws = tmp_path / "pre_routes"
    store = AgentMemoryStore(ws, agent_id=3)
    sim_t = datetime(2026, 11, 26, 11, 0, tzinfo=UTC)
    eps = store.append_episodes(
        [{"type": "observation", "importance": 0.78, "keywords": ["ticket"], "text": "Mở mục phiếu yêu cầu."}],
        tick=10800,
        t=sim_t,
        step_count=2,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=3)
    created = await engine.after_step_reflect(
        all_episodes=eps,
        new_episodes=eps,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "web_action",
                "args": {"instruction": "Mở Phiếu yêu cầu"},
                "observation": "Một đoạn kết quả rất dài đã bị cắt mất phần đuôi...",
                "extracted_routes": ["/home", "/ext/ticket"],
                "ok": True,
            }
        ],
        step_index=2,
        sim_time="2026-11-26T11:00:00+07:00",
    )
    targets = {n.target_entity for n in created}
    assert "route:/ext/ticket" in targets
