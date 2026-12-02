"""Tests cho Reactive HumanStateEnv từ ma sát UX/CSKH/xã hội thực (Wave H1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentsociety2.agent.person import PersonAgent
from agentsociety2.agent.service_proxy import LLMClients, ServiceProxy
from agentsociety2.contrib.env.human_state_env import HumanStateEnv


@pytest.mark.asyncio
async def test_reactive_human_state_increases_stress_on_ux_errors_and_is_idempotent(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "run_h1"
    (run_dir / "agents" / "agent_0001" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "agents" / "agent_0002" / "state").mkdir(parents=True, exist_ok=True)

    personas = [
        {"agent_id": 1, "full_name": "Lan (Nhạy cảm)", "home_zone": "LOBBY"},
        {"agent_id": 2, "full_name": "Hùng (Vững tâm)", "home_zone": "BQL_OFFICE"},
    ]
    psych_map = {
        1: {"big_five": {"neuroticism": 0.85, "conscientiousness": 0.5}},
        2: {"big_five": {"neuroticism": 0.15, "conscientiousness": 0.8}},
    }
    events_path = run_dir / "urban_events.jsonl"
    env = HumanStateEnv(
        personas=personas,
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=42,
    )

    sim_t1 = datetime(2026, 6, 15, 9, 0, 0, tzinfo=UTC)
    await env.step(300, sim_t1)
    s1_before = env._states[1]["stress"]
    s2_before = env._states[2]["stress"]

    # Agent 1 gặp 2 lỗi Web + 1 lỗi 403 + 1 CSKH chưa giải quyết; Agent 2 xử lý suôn sẻ 2 đầu việc
    dummy_llm = SimpleNamespace(model_name="dummy")
    proxy = ServiceProxy(
        env=None,
        llm=LLMClients(coder=dummy_llm, default=dummy_llm),
        trace=None,
        replay=None,
        run_dir=run_dir,
    )
    ws1 = run_dir / "agents" / "agent_0001"
    PersonAgent.create(ws1, profile={"id": 1, "name": "Lan"}, config={"enable_todo_list": False, "enable_memory": False})
    ag1 = await PersonAgent.from_workspace(ws1, proxy)
    ag1._step_count = 1
    ag1._step_tool_outcomes = [
        {"action": "ask_env", "action_family": "web_action", "ok": False, "observation": "TEXT_NOT_FOUND không tìm thấy mục"},
        {"action": "ask_env", "action_family": "web_action", "ok": True, "observation": "Lỗi 403 chưa được cấp quyền màn này"},
        {"action": "ask_env", "action_family": "external_channel", "ok": True, "observation": "Hiện chưa có hướng dẫn cụ thể cho màn này"},
    ]
    fb1 = ag1._write_step_friction_feedback(t=sim_t1)
    assert fb1 is not None
    assert fb1["web_error_count"] == 2
    assert fb1["permission_denied_count"] == 1
    assert fb1["unhelpful_support_count"] == 1

    ws2 = run_dir / "agents" / "agent_0002"
    PersonAgent.create(ws2, profile={"id": 2, "name": "Hùng"}, config={"enable_todo_list": False, "enable_memory": False})
    ag2 = await PersonAgent.from_workspace(ws2, proxy)
    ag2._step_count = 1
    ag2._step_tool_outcomes = [
        {"action": "ask_env", "action_family": "web_action", "ok": True, "observation": "Đã mở màn hình /ext/ticket thành công"},
        {"action": "ask_env", "action_family": "external_channel", "ok": True, "observation": "Hướng dẫn: mở mục Tạo phiếu tại /ext/ticket"},
    ]
    fb2 = ag2._write_step_friction_feedback(t=sim_t1)
    assert fb2 is not None
    assert fb2["task_resolved_count"] == 2
    assert fb2["web_error_count"] == 0

    sim_t2 = datetime(2026, 6, 15, 9, 5, 0, tzinfo=UTC)
    await env.step(300, sim_t2)
    s1_after = env._states[1]["stress"]
    s2_after = env._states[2]["stress"]

    assert s1_after - s1_before >= 0.20
    assert s2_after < s1_after
    assert env._states[1].get("last_friction_reason")
    assert len(env._stress_history[1]) == 2

    hs_file = json.loads((run_dir / "agents" / "agent_0001" / "state" / "human_state.json").read_text(encoding="utf-8"))
    assert len(hs_file["stress_history"]) == 2
    assert hs_file["last_friction_reason"] == env._states[1]["last_friction_reason"]

    ev_lines = [json.loads(ln) for ln in events_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert any(ev.get("action") == "work_friction_impact" and ev.get("agent_id") == 1 for ev in ev_lines)

    # Idempotency on save/restore: step_count=1 feedback MUST NOT be double-counted after restore
    env_dir = run_dir / "env" / "HumanStateEnv"
    await env.to_workspace(env_dir)

    env_restored = HumanStateEnv(
        personas=personas,
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=42,
    )
    assert await env_restored.restore(env_dir) is True
    assert env_restored._last_friction_step[1] == 1
    sim_t3 = datetime(2026, 6, 15, 9, 10, 0, tzinfo=UTC)
    await env_restored.step(300, sim_t3)
    # Without a new feedback step, stress should not jump by another +0.25
    assert env_restored._states[1]["stress"] - s1_after < 0.08
