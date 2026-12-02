"""Tests cho Know-Do Epistemic Bridge & Actionable Lesson Recall (Wave H1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentsociety2.agent.epistemic_map import PersonalEpistemicMap
from agentsociety2.agent.memory import AgentMemoryStore, MemoryConsolidationConfig
from agentsociety2.agent.memory_runtime import MemoryRuntimeConfig, PersonMemoryRuntime
from agentsociety2.agent.reflection import HierarchicalReflectionEngine


@pytest.mark.asyncio
async def test_novice_with_learned_lesson_exits_novice_ask_loop_and_attaches_lesson_id(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "agent_novice"
    emap = PersonalEpistemicMap.from_seed(
        {
            "web_routes": {
                "/ext/ticket": {"label": "Chăm sóc cư dân & Phiếu phản ánh", "status": "unknown"},
                "/accounting/receivables": {"label": "Kế toán công nợ & Phí dịch vụ", "status": "unknown"},
            },
            "procedures": {
                "create_ticket": {"label": "Tạo và điều phối phiếu phản ánh", "status": "unknown"},
            },
        },
        home_zone="LOBBY_MAIN",
    )
    emap.save(ws)

    # Ban đầu chưa học gì -> rule phải nhận diện NGƯỜI MỚI
    init_sum = emap.render_epistemic_summary()
    assert "NGƯỜI MỚI" in init_sum["epistemic_rule"]

    # Nhận câu trả lời CSKH nêu tên màn hình tiếng Việt (không ghi URL '/')
    mstore = AgentMemoryStore(ws, agent_id=3)
    sim_t = datetime(2026, 6, 15, 9, 30, 0, tzinfo=UTC)
    eps = mstore.append_episodes(
        [{"type": "observation", "importance": 0.85, "text": "Hỏi CSKH về tạo phiếu phản ánh cư dân"}],
        tick=300,
        t=sim_t,
        step_count=1,
    )
    engine = HierarchicalReflectionEngine(ws, agent_id=3, importance_threshold=5.0)
    nodes = await engine.after_step_reflect(
        all_episodes=eps,
        new_episodes=eps,
        tool_outcomes=[
            {
                "action": "ask_env",
                "action_family": "external_channel",
                "args": {"instruction": "Hỏi cách tạo phiếu phản ánh", "ctx": {"channel_key": "evidence_atlas"}},
                "observation": json.dumps(
                    {
                        "call_channel": {
                            "ok": True,
                            "ticket_id": "ATL-202",
                            "answer": "Bạn mở mục Chăm sóc cư dân & Phiếu phản ánh rồi chọn Tạo phiếu phản ánh để xử lý nhé.",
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
    lesson_id = nodes[0].id

    emap_after = PersonalEpistemicMap.load(ws)
    assert emap_after is not None
    # Soft label matching chuyển sang learned và gắn verified_lesson_ids
    assert emap_after.web_routes["/ext/ticket"].status == "learned"
    assert lesson_id in emap_after.web_routes["/ext/ticket"].verified_lesson_ids
    assert emap_after.procedures["create_ticket"].status == "learned"
    assert lesson_id in emap_after.procedures["create_ticket"].verified_lesson_ids

    # Đã có mục learned -> không còn bị kẹt ở nhánh NGƯỜI MỚI xúi hỏi lại CSKH
    after_sum = emap_after.render_epistemic_summary()
    assert "NGƯỜI MỚI" not in after_sum["epistemic_rule"]
    assert "recalled_actionable_lessons" in after_sum["epistemic_rule"]

    # Kiểm tra MemoryRuntime trích xuất recalled_actionable_lessons rõ ràng
    rt = PersonMemoryRuntime(
        agent_id=3,
        config=MemoryRuntimeConfig(
            enabled=True,
            context_max_chars=3000,
            recent_limit=4,
            consolidation=MemoryConsolidationConfig(),
            enable_g2_memory=True,
            enable_3d_retrieval=True,
            enable_reflection=True,
        ),
        get_model_name=lambda: None,
        dispatch_llm=None,
        logger=None,
    )
    rt.ensure_store(ws)
    ctx = rt.build_context(
        recalled_memories=eps,
        active_reflections=[nodes[0].model_dump(mode="json")],
    )
    assert "recalled_actionable_lessons" in ctx
    assert ctx["recalled_actionable_lessons"][0]["lesson_id"] == lesson_id
