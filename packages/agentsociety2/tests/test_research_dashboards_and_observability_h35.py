"""Automated tests for Wave H3.5: Multi-Dashboard Research Instruments & Truthful Observability."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel

from agentsociety2.agent.dual_model_router import parse_subjective_decision_frame
from agentsociety2.agent.memory import (
    AgentMemoryStore,
    MemoryConsolidationConfig,
    build_deterministic_memory_md,
    render_seeded_memory_md,
)
from agentsociety2.agent.memory_runtime import MemoryRuntimeConfig, PersonMemoryRuntime
from agentsociety2.agent.person import PersonAgent
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimResearchDashboard,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.research_dashboards import (
    ResearchTargetSelector,
    compute_live_activity_sentiments,
    execute_research_dashboard_for_run,
    get_research_dashboard_templates,
    render_research_dashboard_csv,
    resolve_target_personas,
)
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.society.interview import compute_agent_dir_sha256

VN_TZ = timezone(timedelta(hours=7))


def _sample_personas() -> list[dict]:
    return [
        {
            "agent_id": 1,
            "full_name": "Giám đốc Dự án",
            "role_code": "BQL_DIRECTOR",
            "role_title": "Giám đốc Dự án",
            "department": "Ban Điều hành",
            "group_type": "BQL",
            "software_access_enabled": True,
            "is_active": True,
        },
        {
            "agent_id": 2,
            "full_name": "Trợ lý Dự án",
            "role_code": "BQL_ASSISTANT",
            "role_title": "Trợ lý Dự án",
            "department": "Ban Điều hành",
            "group_type": "BQL",
            "software_access_enabled": True,
            "is_active": True,
        },
        {
            "agent_id": 3,
            "full_name": "Lễ tân Sảnh",
            "role_code": "BQL_RECEPTIONIST",
            "role_title": "Lễ tân Sảnh chính",
            "department": "Tiền sảnh",
            "group_type": "BQL",
            "software_access_enabled": True,
            "is_active": True,
        },
        {
            "agent_id": 12,
            "full_name": "Bà Trần Thị Thúy",
            "role_code": "RESIDENT",
            "role_title": "Chủ hộ ZA12A01",
            "department": "Cư dân Zen Tower",
            "group_type": "RESIDENT",
            "software_access_enabled": False,
            "is_active": True,
        },
        {
            "agent_id": 15,
            "full_name": "Ông Nguyễn Trọng Quân",
            "role_code": "RESIDENT",
            "role_title": "Chủ hộ ZB1606",
            "department": "Cư dân Zen Tower",
            "group_type": "RESIDENT",
            "software_access_enabled": False,
            "is_active": False,
        },
    ]


def test_resolve_target_personas_never_forces_all_and_supports_every_mode() -> None:
    personas = _sample_personas()

    # Empty custom_agents MUST return empty list (never silently default to everyone)
    empty_sel = ResearchTargetSelector(mode="custom_agents", agent_ids=[])
    assert resolve_target_personas(personas, empty_sel) == []

    # Exact custom_agents [1, 2]
    exec_sel = ResearchTargetSelector(mode="custom_agents", agent_ids=[2, 1])
    assert [p["agent_id"] for p in resolve_target_personas(personas, exec_sel)] == [1, 2]

    # Role codes + exclude
    role_sel = ResearchTargetSelector(
        mode="role_codes",
        role_codes=["BQL_DIRECTOR", "BQL_ASSISTANT", "BQL_RECEPTIONIST"],
        exclude_agent_ids=[3],
    )
    assert [p["agent_id"] for p in resolve_target_personas(personas, role_sel)] == [1, 2]

    # Group type + inactive filtered out
    res_sel = ResearchTargetSelector(mode="group_type", group_types=["RESIDENT"])
    assert [p["agent_id"] for p in resolve_target_personas(personas, res_sel)] == [12]

    # Software access filter
    sw_sel = ResearchTargetSelector(mode="software_access", software_access_only=True)
    assert [p["agent_id"] for p in resolve_target_personas(personas, sw_sel)] == [1, 2, 3]


def test_subjective_frame_parses_activity_and_candid_sentiment() -> None:
    raw = json.dumps(
        {
            "emotion_tag": "annoyed",
            "patience_remaining": 0.22,
            "chosen_impulse": "defer_later",
            "activity_category": "software_usage",
            "sentiment_valence": "negative",
            "satisfaction_pct": 8,
            "frustration_pct": 88,
            "contradiction_triggered": "Muốn xử lý nhanh nhưng kẹt đăng nhập",
            "inner_voice": "Phần mềm này kẹt mãi ở màn hình đăng nhập, rất bực mình và mất thời gian.",
        },
        ensure_ascii=False,
    )
    frame = parse_subjective_decision_frame(raw, behavioral_lane="dedicated_gpu", temperature_used=0.75)
    assert frame.activity_category == "software_usage"
    assert frame.sentiment_valence == "negative"
    assert frame.satisfaction_pct == 8
    assert frame.frustration_pct == 88

    # Inference fallback when LLM omits new fields
    legacy_raw = json.dumps(
        {
            "emotion_tag": "annoyed",
            "patience_remaining": 0.3,
            "chosen_impulse": "ask_support",
            "inner_voice": "Hơi bực vì lỗi.",
        }
    )
    frame2 = parse_subjective_decision_frame(legacy_raw, behavioral_lane="calibrated_fallback")
    assert frame2.activity_category == "general"
    assert frame2.sentiment_valence == "negative"
    assert frame2.frustration_pct >= 65
    assert frame2.satisfaction_pct <= 25


def test_memory_seeding_consolidation_and_todo_blocker_and_mood_fix(tmp_path: Path) -> None:
    ws_agent = tmp_path / "run1" / "agents" / "agent_0001"
    (ws_agent / "state").mkdir(parents=True, exist_ok=True)
    (ws_agent / "TODO.json").write_text(
        json.dumps(
            {
                "todos": [
                    {"id": "t1", "title": "Đăng nhập phần mềm QLTN kiểm tra bảng điều khiển", "status": "pending"},
                    {"id": "t2", "title": "Hỏi CSKH Thần Nông về quy trình duyệt", "status": "pending"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    seeded = render_seeded_memory_md(
        profile={"full_name": "Giám đốc Dự án", "role_title": "Giám đốc", "department": "BQL", "home_zone": "LOBBY"},
        initial_todos=[{"title": "Đăng nhập phần mềm QLTN"}],
    )
    assert "None recorded yet." not in seeded
    assert "Giám đốc Dự án" in seeded

    store = AgentMemoryStore(ws_agent, agent_id=1)
    store.ensure()
    store.memory_md_path.write_text(seeded, encoding="utf-8")
    store.append_episodes(
        [{"type": "conflict", "importance": 0.9, "keywords": ["login"], "text": "Đăng nhập QLTN bị kẹt ở /login"}],
        tick=600,
        t=datetime(2026, 11, 26, 8, 10, tzinfo=VN_TZ),
        step_count=1,
    )

    runtime = PersonMemoryRuntime(
        agent_id=1,
        config=MemoryRuntimeConfig(enabled=True, consolidation=MemoryConsolidationConfig()),
        get_model_name=lambda: None,
        dispatch_llm=lambda **_: None,
        logger=SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None, debug=lambda *a, **k: None),
    )
    runtime._store = store
    flushed = asyncio.run(
        runtime.force_consolidate_end_of_run(
            step_count=8,
            t=datetime(2026, 11, 26, 8, 24, tzinfo=VN_TZ),
            profile={"full_name": "Giám đốc Dự án", "role_title": "Giám đốc"},
        )
    )
    assert flushed is True
    final_md = store.read_memory_md()
    assert "None recorded yet." not in final_md
    assert "kẹt ở /login" in final_md

    # Verify build_deterministic_memory_md produces structured markdown directly
    det = build_deterministic_memory_md("", profile={"full_name": "Test"}, episodes=[{"type": "observation", "importance": 0.8, "text": "Sự kiện mới"}])
    assert "None recorded yet." not in det

    # Verify blocker & queued CSKH does NOT increment task_resolved_count artificially
    fake_agent = PersonAgent.__new__(PersonAgent)
    fake_agent._id = 1
    fake_agent._step_count = 1
    fake_agent._workspace_root = ws_agent
    fake_agent._enable_todo_list = True
    fake_agent._step_decision_frame = SimpleNamespace(chosen_impulse="hesitate_and_verify", emotion_tag="hesitant")
    fake_agent._step_tool_outcomes = [
        {"action_family": "web_action", "ok": False, "observation": '{"login_web_app": {"screen_digest": "URL=/login ERR=LOGIN_FAILED_OR_STILL_ON_LOGIN"}}'},
        {"action_family": "external_channel", "ok": True, "observation": '{"ask_atlas_support_queued": {"ticket_id": "ATL-0001"}}'},
    ]
    fb = fake_agent._write_step_friction_feedback(t=datetime(2026, 11, 26, 8, 10, tzinfo=VN_TZ))
    assert fb is not None
    assert fb["web_error_count"] == 1
    assert fb["task_resolved_count"] == 0
    assert fb["unresolved_web_blocker"] is True

    # Step 2: only ask_atlas_support arrives while still blocked on /login -> persistent_blocker_count=1, resolved=0
    fake_agent._step_count = 2
    fake_agent._step_tool_outcomes = [
        {"action_family": "external_channel", "ok": True, "observation": '{"ask_atlas_support": {"answer": "Dùng Quên mã PIN"}}'},
    ]
    fb2 = fake_agent._write_step_friction_feedback(t=datetime(2026, 11, 26, 8, 12, tzinfo=VN_TZ))
    assert fb2 is not None
    assert fb2["task_resolved_count"] == 0
    assert fb2["persistent_blocker_count"] == 1

    # Verify HumanStateEnv reduces mood & increases stress instead of "hoàn thành suôn sẻ"
    env = HumanStateEnv(personas=[{"agent_id": 1, "full_name": "Giám đốc"}], run_seed=42)
    env._agent_workspaces = {1: ws_agent}
    env._resolve_run_dir = lambda: ws_agent.parent.parent
    mood_before = env._states[1]["mood"]
    stress_before = env._states[1]["stress"]
    asyncio.run(env.step(120, datetime(2026, 11, 26, 8, 12, tzinfo=VN_TZ)))
    assert "suôn sẻ" not in str(env._states[1].get("last_friction_reason") or "")
    assert env._states[1]["stress"] >= stress_before
    assert env._states[1]["mood"] <= mood_before + 0.02

    # Sync TODO turns login item to blocked
    fake_agent._sync_todo_progress_from_step(t=datetime(2026, 11, 26, 8, 12, tzinfo=VN_TZ))
    todos_after = json.loads((ws_agent / "TODO.json").read_text(encoding="utf-8"))["todos"]
    assert todos_after[0]["status"] == "blocked"
    assert todos_after[1]["status"] == "done"


def test_execute_multiple_research_dashboards_0byte_and_csv_export(tmp_path: Path) -> None:
    ws_root = tmp_path / "ws"
    init_urban_sim_db(ws_root)
    engine = get_engine(ws_root)
    with Session(engine) as session:
        session.add(UrbanSimProject(id="proj_test", slug="proj_test", name="Proj Test"))
        session.flush()
        d1 = UrbanSimResearchDashboard(
            project_id="proj_test",
            name="Dashboard Lãnh đạo",
            target_selector_json=json.dumps({"mode": "custom_agents", "agent_ids": [1, 2]}),
            questions_json=json.dumps(get_research_dashboard_templates()[1]["questions"], ensure_ascii=False),
        )
        session.add(d1)
        session.commit()
        assert d1.id.startswith("rdash_")

    run_dir = ws_root / "urban_sim_runs" / "demo" / "run_001"
    for aid in (1, 2, 12):
        adir = run_dir / "agents" / f"agent_{aid:04d}"
        (adir / "state").mkdir(parents=True, exist_ok=True)
        (adir / "memory").mkdir(parents=True, exist_ok=True)
        (adir / "AGENT.json").write_text(json.dumps({"profile": {"agent_id": aid}}), encoding="utf-8")
        (adir / "MEMORY.md").write_text("# Memory\n\n## Identity And Profile\n- Test\n", encoding="utf-8")
        (adir / "state" / "human_state.json").write_text(json.dumps({"stress": 0.6 if aid == 1 else 0.2, "mood": 0.35 if aid == 1 else 0.75}), encoding="utf-8")
        (adir / "state" / "mind_pulses.jsonl").write_text(
            json.dumps(
                {
                    "step": 1,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    "emotion_tag": "annoyed" if aid == 1 else "calm",
                    "activity_category": "software_usage" if aid in (1, 2) else "community_living",
                    "sentiment_valence": "negative" if aid == 1 else "positive",
                    "satisfaction_pct": 12 if aid == 1 else 78,
                    "frustration_pct": 85 if aid == 1 else 10,
                    "behavioral_stance": "Quá ức chế vì kẹt màn hình" if aid == 1 else "Mọi thứ ổn",
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    (run_dir / "urban_events.jsonl").write_text(
        json.dumps({"seq": 1, "agent_id": 1, "stream": "WEB", "action": "login_web_app", "ok": False, "sim_time": "2026-11-26T08:00:00+07:00", "summary": "Login failed"})
        + "\n",
        encoding="utf-8",
    )

    personas = _sample_personas()
    tpl_exec = get_research_dashboard_templates()[1]
    target_exec = resolve_target_personas(personas, {"mode": "custom_agents", "agent_ids": [1, 2]})
    assert [p["agent_id"] for p in target_exec] == [1, 2]

    sha_res_before = compute_agent_dir_sha256(run_dir / "agents" / "agent_0012")
    res = asyncio.run(
        execute_research_dashboard_for_run(
            run_dir,
            {"id": "rd_exec", "name": tpl_exec["name"], "questions": tpl_exec["questions"], "target_selector": {"mode": "custom_agents", "agent_ids": [1, 2]}},
            target_exec,
            llm_client=None,
        )
    )
    sha_res_after = compute_agent_dir_sha256(run_dir / "agents" / "agent_0012")
    assert sha_res_before == sha_res_after
    assert res["cohort_meta"]["matched_n"] == 2
    assert res["cohort_meta"]["responded_n"] == 2
    assert res["cohort_meta"]["zero_mutation_verified_all"] is True

    live_act = compute_live_activity_sentiments(run_dir, [12])
    assert live_act["total_pulses"] == 1
    assert live_act["categories"][0]["category_key"] == "community_living"

    csv_txt = render_research_dashboard_csv(res)
    assert "Giám đốc Dự án" in csv_txt
    assert "Bà Trần Thị Thúy" not in csv_txt


def test_dashboard_skips_disabled_pulses_fails_over_llm_and_respects_stress_fallback(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_h35_failover"
    agent_dir = run_dir / "agents" / "agent_0001"
    (agent_dir / "state").mkdir(parents=True, exist_ok=True)
    (agent_dir / "memory").mkdir(parents=True, exist_ok=True)
    (agent_dir / "AGENT.json").write_text(json.dumps({"profile": {"agent_id": 1}}), encoding="utf-8")
    (agent_dir / "MEMORY.md").write_text("# Memory\n\n## Identity And Profile\n- Giám đốc\n", encoding="utf-8")
    (agent_dir / "state" / "human_state.json").write_text(
        json.dumps({"stress": 0.76, "mood": 0.64, "last_friction_reason": "vẫn bị chặn thao tác phần mềm"}),
        encoding="utf-8",
    )
    pulses = [
        {
            "step": 1,
            "sim_time": "2026-11-26T08:00:00+07:00",
            "behavioral_stance": "",
            "behavioral_lane": "disabled",
            "emotion_tag": None,
            "activity_category": "general",
            "sentiment_valence": "neutral",
            "satisfaction_pct": 50,
            "frustration_pct": 15,
        },
        {
            "step": 2,
            "sim_time": "2026-11-26T08:10:00+07:00",
            "behavioral_stance": "Bị kẹt màn hình đăng nhập mãi rất bực.",
            "behavioral_lane": "dedicated_gpu",
            "emotion_tag": "annoyed",
            "activity_category": "software_usage",
            "sentiment_valence": "negative",
            "satisfaction_pct": 10,
            "frustration_pct": 85,
        },
    ]
    (agent_dir / "state" / "mind_pulses.jsonl").write_text(
        "\n".join(json.dumps(p, ensure_ascii=False) for p in pulses) + "\n",
        encoding="utf-8",
    )
    (run_dir / "urban_events.jsonl").write_text(
        json.dumps({"seq": 1, "agent_id": 1, "stream": "WEB", "action": "login_web_app", "ok": False, "sim_time": "2026-11-26T08:00:00+07:00", "summary": "Login failed"})
        + "\n",
        encoding="utf-8",
    )

    # (a) Disabled placeholder pulses MUST be skipped
    live_act = compute_live_activity_sentiments(run_dir, [1])
    assert live_act["total_pulses"] == 1
    assert len(live_act["categories"]) == 1
    assert live_act["categories"][0]["category_key"] == "software_usage"
    assert live_act["categories"][0]["frustration_pct_mean"] == 85.0

    personas = [_sample_personas()[0]]
    tpl_exec = get_research_dashboard_templates()[1]
    dash = {"id": "rd_failover", "name": tpl_exec["name"], "questions": tpl_exec["questions"][:1], "target_selector": {"mode": "custom_agents", "agent_ids": [1]}}

    # (b) Primary LLM fails -> cleanly fails over to fallback_llm_client (used_fallback=False)
    class FailingClient:
        model_name = "gpt-6.1-terra"
        async def call(self, **kwargs):
            raise RuntimeError("503 server_is_overloaded")

    class HealthyFallbackClient:
        model_name = "gpt-6-luna"
        async def call(self, **kwargs):
            payload = {
                "overall_happy_pct": 18,
                "overall_frustration_pct": 82,
                "overall_sentiment": "negative",
                "headline_quote": "Đăng nhập kẹt mãi, phần mềm chưa giúp được gì.",
                "answers": [
                    {
                        "question_id": dash["questions"][0]["id"],
                        "score": 1.8,
                        "happy_pct": 18,
                        "frustration_pct": 82,
                        "sentiment_label": "negative",
                        "emotion_tags": ["frustrated"],
                        "candid_thought": "Không vào được phần mềm để xem sự vụ.",
                        "cited_evidence": ["ev#1:login_web_app"],
                    }
                ],
            }
            return SimpleNamespace(model="gpt-6-luna", choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)))])

    res_failover = asyncio.run(
        execute_research_dashboard_for_run(
            run_dir,
            dash,
            personas,
            llm_client=FailingClient(),
            model_name="gpt-6.1-terra",
            llm_role="behavior",
            fallback_llm_client=HealthyFallbackClient(),
            fallback_model_name="gpt-6-luna",
        )
    )
    row_ok = res_failover["persona_matrix"][0]
    assert row_ok["used_fallback"] is False
    assert row_ok["model_used"] == "gpt-6-luna"
    assert res_failover["cohort_meta"]["model_used"] == "gpt-6-luna"

    # (c) Dual LLM failure heuristic fallback respects stress=0.76 + failed_web=1
    res_dual_fail = asyncio.run(
        execute_research_dashboard_for_run(
            run_dir,
            dash,
            personas,
            llm_client=FailingClient(),
            model_name="gpt-6.1-terra",
            llm_role="behavior",
            fallback_llm_client=FailingClient(),
            fallback_model_name="gpt-6-luna",
        )
    )
    row_fb = res_dual_fail["persona_matrix"][0]
    assert row_fb["used_fallback"] is True
    assert row_fb["overall_frustration_pct"] >= 68
    assert row_fb["overall_happy_pct"] <= 32
