"""Wave 1 Physical World tests (WI-B1, WI-B2, WI-B3, WI-B8) for AgentSociety v3."""

from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.agent.memory import AgentMemoryStore, MemoryConsolidationConfig
from agentsociety2.agent.memory_runtime import MemoryRuntimeConfig, PersonMemoryRuntime
from agentsociety2.agent.person import PersonAgent
from agentsociety2.backend.app import app
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimCheckpoint,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.routine_compiler import (
    compile_persona_daily_routine,
    resolve_active_routine_slot,
)
from agentsociety2.contrib.env._urban_events_sink import reset_seq_cache
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.contrib.env.urban_spatial_engine import (
    SpatialMovementEngine,
    compute_mobility_factor,
    map_purpose_to_movement_status,
)
from agentsociety2.society.models import RunStep
from agentsociety2.society.society import SOCIETY_STEP_JSON, AgentSociety


def _sample_zones_and_cps():
    zones = [
        {"zone_key": "TOWER_A", "name": "Tháp A", "zone_type": "TOWER", "center_x_pct": 15.0, "center_y_pct": 20.0, "polygon_points": [[5, 10], [25, 10], [25, 30], [5, 30]]},
        {"zone_key": "LOBBY", "name": "Sảnh", "zone_type": "LOBBY", "center_x_pct": 50.0, "center_y_pct": 20.0, "polygon_points": [[25, 10], [75, 10], [75, 30], [25, 30]]},
        {"zone_key": "PARK", "name": "Công viên", "zone_type": "UTILITY", "center_x_pct": 50.0, "center_y_pct": 65.0, "polygon_points": [[30, 30], [70, 30], [70, 85], [30, 85]]},
        {"zone_key": "GATE", "name": "Cổng", "zone_type": "SECURITY", "center_x_pct": 85.0, "center_y_pct": 20.0, "polygon_points": [[75, 10], [95, 10], [95, 35], [75, 35]]},
    ]
    cps = [
        {"checkpoint_key": "CP_HOME_A", "name": "Sảnh Tháp A", "x_pct": 15.0, "y_pct": 20.0, "zone_key": "TOWER_A", "category": "general"},
        {"checkpoint_key": "CP_RECEPT", "name": "Quầy Lễ tân", "x_pct": 50.0, "y_pct": 20.0, "zone_key": "LOBBY", "category": "service"},
        {"checkpoint_key": "CP_POOL", "name": "Bể bơi", "x_pct": 50.0, "y_pct": 70.0, "zone_key": "PARK", "category": "amenity"},
        {"checkpoint_key": "CP_GATE", "name": "Cổng Bảo vệ", "x_pct": 88.0, "y_pct": 20.0, "zone_key": "GATE", "category": "security"},
    ]
    return zones, cps


@pytest.mark.asyncio
async def test_wi_b1_spatial_engine_eta_self_loop_reroute_trapped_and_statuses(tmp_path: Path):
    zones, cps = _sample_zones_and_cps()
    personas = [
        {"agent_id": 1, "full_name": "Anh An", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A", "age": 30},
        {"agent_id": 2, "full_name": "Ông Minh", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A", "age": 70},
        {"agent_id": 3, "full_name": "NV An ninh", "role_code": "SEC_STAFF", "role_title": "An ninh", "group_type": "BQL", "home_zone": "GATE", "age": 32},
    ]
    events_path = tmp_path / "urban_events.jsonl"
    reset_seq_cache(events_path)

    # Tick budget = 60s on a 400m map -> long walks become multi-tick in_transit!
    env = UrbanCommAndIncidentEnv(
        project_name="Wave1 Test",
        personas=personas,
        zones=zones,
        checkpoints=cps,
        bql_agent_ids=[3],
        resident_agent_ids=[1, 2],
        events_log_path=str(events_path),
        map_width_m=400.0,
        map_aspect_ratio=1.6,
        tick_seconds=60,
    )
    env.t = datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)

    # 1. Mobility scaling: older persona walks slower than younger persona
    assert compute_mobility_factor(30) > compute_mobility_factor(70)
    assert compute_mobility_factor(30, health=0.4, fatigue=0.6) < compute_mobility_factor(30)

    # 2. Move young vs elderly along exact same route -> verify ETA <= 1% arithmetic error & polyline
    mv1 = await env.move_to_checkpoint(agent_id=1, checkpoint_key="CP_GATE", purpose="errand")
    mv2 = await env.move_to_checkpoint(agent_id=2, checkpoint_key="CP_GATE", purpose="visit")
    assert mv1["ok"] is True and mv2["ok"] is True
    assert mv1["movement_status"] == "errand"
    assert mv2["movement_status"] == "visiting"
    assert mv2["eta_seconds"] > mv1["eta_seconds"]
    assert len(mv1["polyline"]) >= 2

    # Check ETA formula match (error <= 1%)
    seg1 = env._spatial_engine.active_segments[1]
    expected_eta = max(5.0, seg1["distance_m"] / seg1["speed_mps"])
    assert abs(seg1["eta_seconds"] - expected_eta) / expected_eta <= 0.01

    # 3. Multi-tick progression: agent 2 is still in_transit on 60s tick (distance ~292m, speed ~0.92m/s -> ~317s)
    assert mv2["in_transit"] is True
    x_step0 = env._agent_positions[2]["x_pct"]
    await env.step(60, datetime(2026, 11, 27, 8, 1, tzinfo=timezone.utc))
    x_step1 = env._agent_positions[2]["x_pct"]
    assert x_step1 > x_step0  # progressed smoothly east toward CP_GATE!
    assert env._agent_positions[2]["movement_status"] == "visiting"

    # 4. Mid-route zone block -> reroute <= 1 tick via PARK instead of LOBBY (or isolated -> TRAPPED)
    env._spatial_engine.set_blocked_locations(blocked_zones={"LOBBY"})
    await env.step(60, datetime(2026, 11, 27, 8, 2, tzinfo=timezone.utc))
    seg2_after = env._spatial_engine.active_segments[2]
    assert "zone:LOBBY" not in seg2_after.get("path_nodes", [])
    assert seg2_after.get("trapped") is False

    # 5. Blocking all neighbor zones + target isolates agent -> TRAPPED
    env._spatial_engine.set_blocked_locations(blocked_zones={"LOBBY", "PARK", "GATE"})
    trapped_res = await env.move_to_checkpoint(agent_id=1, checkpoint_key="CP_POOL")
    assert trapped_res["ok"] is False
    assert trapped_res["code"] == "TRAPPED"

    # 6. Zero self-loop guard & nearby_checkpoints omits current checkpoint
    env._spatial_engine.set_blocked_locations(blocked_zones=set(), blocked_checkpoints=set())
    mv3 = await env.move_to_checkpoint(agent_id=3, checkpoint_key="CP_RECEPT", purpose="patrol")
    assert mv3["ok"] is True and mv3["movement_status"] == "patrolling"
    # Wait until settled at CP_RECEPT
    await env.step(300, datetime(2026, 11, 27, 8, 10, tzinfo=timezone.utc))
    assert env._agent_positions[3]["checkpoint_key"] == "CP_RECEPT"
    assert env._agent_positions[3]["movement_status"] == "dwelling"

    inbox3 = await env.observe_urban_inbox(agent_id=3)
    nearby_keys = [c["checkpoint_key"] for c in inbox3["map_context"]["nearby_checkpoints"]]
    assert "CP_RECEPT" not in nearby_keys

    lines_before = len(events_path.read_text(encoding="utf-8").splitlines())
    self_loop_res = await env.move_to_checkpoint(agent_id=3, checkpoint_key="CP_RECEPT")
    assert self_loop_res["ok"] is True and self_loop_res["already_here"] is True
    assert self_loop_res["code"] == "ALREADY_HERE"
    lines_after = len(events_path.read_text(encoding="utf-8").splitlines())
    assert lines_after == lines_before  # ZERO self-loop events emitted!

    # 7. Purpose mapping check
    assert map_purpose_to_movement_status("leisure") == "leisure"
    assert map_purpose_to_movement_status("evacuate") == "evacuating"


@pytest.mark.asyncio
async def test_wi_b2_run_state_exposes_active_segment_map_width_and_dynamic_clock(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(ws)

    zones, cps = _sample_zones_and_cps()
    run_dir = ws / "urban_sim_runs" / "proj_w1" / "run_w1"
    run_dir.mkdir(parents=True)

    engine = get_engine(ws)
    with Session(engine) as session:
        session.add(
            UrbanSimProject(
                id="proj_w1",
                slug="proj_w1",
                name="Wave 1 Map",
                num_steps=12,
                tick_seconds=300,
                start_time_iso="2026-11-27T08:00:00+07:00",
                map_width_m=450.0,
                adaptive_tick_enabled=True,
                sim_days=2,
            )
        )
        session.flush()
        for idx, z in enumerate(zones):
            session.add(
                UrbanSimZone(
                    project_id="proj_w1",
                    zone_key=z["zone_key"],
                    name=z["name"],
                    zone_type=z["zone_type"],
                    center_x_pct=z["center_x_pct"],
                    center_y_pct=z["center_y_pct"],
                    polygon_points_json=json.dumps(z["polygon_points"]),
                    sort_order=idx,
                )
            )
        for idx, cp in enumerate(cps):
            session.add(
                UrbanSimCheckpoint(
                    project_id="proj_w1",
                    checkpoint_key=cp["checkpoint_key"],
                    name=cp["name"],
                    x_pct=cp["x_pct"],
                    y_pct=cp["y_pct"],
                    zone_key=cp["zone_key"],
                    category=cp["category"],
                    sort_order=idx,
                )
            )
        session.add(
            UrbanSimPersona(
                project_id="proj_w1",
                agent_id=1,
                full_name="Anh An",
                role_title="Cư dân",
                role_code="RESIDENT",
                department="Cư dân",
                group_type="RESIDENT",
                home_zone="TOWER_A",
            )
        )
        session.add(
            UrbanSimRun(
                id="run_w1",
                project_id="proj_w1",
                run_number=1,
                status="RUNNING",
                run_dir=str(run_dir),
                total_steps=12,
                active_agent_count=1,
            )
        )
        session.commit()

    # Simulate SOCIETY_STEP.json on Day 2 night with dynamic tick_seconds=1800
    (run_dir / SOCIETY_STEP_JSON).write_text(
        json.dumps(
            {
                "current_time": "2026-11-28T23:00:00+07:00",
                "step_count": 50,
                "completed_step_count": 0,
                "terminated": False,
                "current_tick_seconds": 1800,
                "tick_mode": "night_sleep",
            }
        ),
        encoding="utf-8",
    )

    events_path = run_dir / "urban_events.jsonl"
    reset_seq_cache(events_path)
    env = UrbanCommAndIncidentEnv(
        project_name="Wave 1 Map",
        personas=[{"agent_id": 1, "full_name": "Anh An", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"}],
        zones=zones,
        checkpoints=cps,
        resident_agent_ids=[1],
        events_log_path=str(events_path),
        map_width_m=450.0,
        tick_seconds=60,
    )
    env.t = datetime.fromisoformat("2026-11-28T23:00:00+07:00")
    await env.to_workspace(run_dir / "env" / "UrbanCommAndIncidentEnv")
    await env.move_to_checkpoint(agent_id=1, checkpoint_key="CP_GATE", purpose="leisure")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        resp = client.get("/api/v1/urban-sim/projects/proj_w1/runs/run_w1/state")
        assert resp.status_code == 200
        body = resp.json()
        assert body["digital_map"]["map_width_m"] == 450.0
        assert body["digital_map"]["map_width_m_is_default"] is False
        assert body["sim_clock"]["tick_seconds"] == 1800
        assert body["sim_clock"]["tick_mode"] == "night_sleep"
        assert body["sim_clock"]["day_index"] == 2
        assert body["sim_clock"]["total_sim_days"] >= 2
        ag1 = body["agent_statuses"][0]
        assert ag1["active_segment"] is not None
        assert len(ag1["active_segment"]["polyline"]) >= 2
        assert ag1["active_segment"]["depart_sim"] is not None
        assert ag1["active_segment"]["arrive_sim"] is not None


@pytest.mark.asyncio
async def test_wi_b3_and_wi_b8_routine_autopilot_adaptive_tick_multiday_and_memory(tmp_path: Path, monkeypatch):
    zones, cps = _sample_zones_and_cps()

    # 1. Compile routines for 10 personas -> closed [0..1440) schedule + >=80% autopilot movement
    personas = [
        {
            "agent_id": i,
            "full_name": f"Cư dân #{i}",
            "role_code": "RESIDENT" if i > 2 else "SEC_STAFF",
            "role_title": "Cư dân" if i > 2 else "An ninh",
            "group_type": "RESIDENT" if i > 2 else "BQL",
            "home_zone": "TOWER_A",
        }
        for i in range(1, 11)
    ]
    compiled = {
        aid_item["agent_id"]: compile_persona_daily_routine(aid_item, zones, cps, seed=42)
        for aid_item in personas
    }
    for aid, r_slots in compiled.items():
        assert r_slots[0]["start_min"] == 0
        assert r_slots[-1]["end_min"] == 1440
        assert any(s.get("idle_skip") for s in r_slots)

    events_path = tmp_path / "autopilot_events.jsonl"
    reset_seq_cache(events_path)
    env = UrbanCommAndIncidentEnv(
        project_name="Autopilot",
        personas=personas,
        zones=zones,
        checkpoints=cps,
        bql_agent_ids=[1, 2],
        resident_agent_ids=list(range(3, 11)),
        events_log_path=str(events_path),
        compiled_routines=compiled,
    )
    # Daytime slot (09:00): run env.step WITHOUT any LLM calls -> >= 80% move by routine_autopilot!
    await env.step(300, datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc))
    ev_rows = [json.loads(ln) for ln in events_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    moved_aids = {ev["agent_id"] for ev in ev_rows if ev.get("details", {}).get("source") == "routine_autopilot"}
    assert len(moved_aids) >= 8, f"Expected >=8/10 autopilot moves, got {len(moved_aids)}"

    # 2. Engine-compiled idle_skip on PersonAgent at sleep hour (01:00 -> 0 LLM call)
    agent_ws = tmp_path / "agents" / "agent_0003"
    (agent_ws / "state").mkdir(parents=True, exist_ok=True)
    (agent_ws / "state" / "routine.json").write_text(json.dumps(compiled[3]), encoding="utf-8")

    p_agent = PersonAgent()
    p_agent._id = 3
    p_agent._step_count = 0
    p_agent._idle_skip_enabled = True
    p_agent._trace_sink = None
    p_agent._workspace_root = agent_ws
    p_agent._profile = {"id": 3, "compiled_routine": compiled[3]}
    p_agent._env = None
    p_agent._initialized = True
    react_calls = 0

    async def _noop_async(*args, **kwargs):
        return []

    async def _fail_if_called_react(**kwargs):
        nonlocal react_calls
        react_calls += 1
        return "llm"

    p_agent._ensure_initialized = lambda: _noop_async()  # type: ignore[method-assign]
    p_agent.trace_span = lambda *a, **kw: nullcontext(SimpleNamespace(attributes={}))  # type: ignore[method-assign]
    p_agent._refresh_visible_skills = lambda: None  # type: ignore[method-assign]
    p_agent.skill_runtime = SimpleNamespace(visible_skill_count=lambda: 0)  # type: ignore[assignment]
    p_agent.run_lifecycle_hooks = _noop_async  # type: ignore[method-assign]
    p_agent.run_react_loop = _fail_if_called_react  # type: ignore[method-assign]
    p_agent._last_finish_memories = []
    p_agent._memory_runtime = SimpleNamespace(after_step=_noop_async)  # type: ignore[assignment]

    sleep_res = await p_agent.step(1800, datetime(2026, 11, 27, 1, 0, tzinfo=timezone.utc))
    assert "[idle-skip]" in sleep_res
    assert react_calls == 0

    # 3. Adaptive tick + 2-day run + ACTIVE_EVENT_TICK 120s + sim-time resume + default fixed compat
    rs_ok = RunStep(type="run", end_sim_time=datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc), adaptive_tick=True)
    assert rs_ok.end_sim_time is not None
    with pytest.raises(ValueError):
        RunStep(type="run")  # neither num_steps nor end_sim_time

    class _MinRouter:
        def __init__(self) -> None:
            self.t = datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)
            self.ticks: list[int] = []

        def set_current_time(self, t: datetime) -> None:
            self.t = t

        async def init(self, start_t: datetime) -> None:
            self.t = start_t

        async def step(self, tick: int, t: datetime) -> None:
            self.ticks.append(tick)
            self.t = t

        async def to_workspaces(self) -> None:
            return None

        async def close(self) -> None:
            return None

    run_ad_dir = tmp_path / "run_adaptive"
    run_ad_dir.mkdir(parents=True)
    r_ad = _MinRouter()
    start_dt = datetime(2026, 11, 27, 21, 55, tzinfo=timezone.utc)
    end_dt = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)
    soc = AgentSociety(
        [],
        "PersonAgent",
        r_ad,
        start_dt,
        run_dir=run_ad_dir,
        enable_replay=False,
    )
    soc._agents_created = True
    soc._agent_profiles_persisted = True
    soc._society_json_written = True
    soc._simulation_timeline_ready = True

    # Day 21:55 -> clamps to 300s (reaches 22:00)
    t1, m1 = soc.resolve_next_tick(300, adaptive_tick=True, end_sim_time=end_dt)
    assert t1 == 300 and m1 == "day"
    # Active event flag -> 120s
    (run_ad_dir / "ACTIVE_EVENT_TICK").write_text("1", encoding="utf-8")
    t_ev, m_ev = soc.resolve_next_tick(300, adaptive_tick=True, end_sim_time=end_dt)
    assert t_ev == 120 and m_ev == "event_crisis"
    (run_ad_dir / "ACTIVE_EVENT_TICK").unlink()

    # Non-adaptive default preserves fixed tick
    t_fix, m_fix = soc.resolve_next_tick(900, adaptive_tick=False)
    assert t_fix == 900 and m_fix == "fixed"

    # Full 2-day adaptive run finishes right at end_dt
    await soc.run(adaptive_tick=True, day_tick_seconds=3600, night_tick_seconds=1800, end_sim_time=end_dt, max_steps=400)
    assert soc.current_time == end_dt
    assert 1800 in r_ad.ticks  # night sleep steps used 1800s

    # 4. Multi-day nightly memory consolidation (WI-B8)
    mem_run_dir = tmp_path / "run_mem"
    mem_run_dir.mkdir(parents=True)
    mem_events = mem_run_dir / "urban_events.jsonl"
    mem_events.write_text("", encoding="utf-8")
    reset_seq_cache(mem_events)
    ag_ws = mem_run_dir / "agents" / "agent_0005"
    store = AgentMemoryStore(ag_ws, agent_id=5)
    store.ensure()
    cfg = MemoryConsolidationConfig(pending_threshold=99, interval_steps=99, high_importance_threshold=0.95)
    store.append_episodes(
        [{"type": "commitment", "importance": 0.7, "text": "Họp ban quản trị vào sáng mai lúc 8h."}],
        tick=300,
        t=datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc),
        step_count=1,
    )
    should_n, reason_n = store.should_consolidate(
        [],
        step_count=2,
        config=cfg,
        current_time=datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc),
    )
    assert should_n is True and reason_n.startswith("day_rollover_consolidation")

    async def _dummy_llm(*args, **kwargs):
        return None

    runtime = PersonMemoryRuntime(
        agent_id=5,
        config=MemoryRuntimeConfig(enabled=True, consolidation=cfg),
        get_model_name=lambda: "mock-model",
        dispatch_llm=_dummy_llm,
        logger=logging.getLogger("test_wave1"),
    )
    runtime._store = store

    async def _fake_merge(**kwargs):
        return True

    runtime._consolidate_memory_md = _fake_merge  # type: ignore[method-assign]
    await runtime.after_step(
        tick=1800,
        t=datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc),
        step_count=2,
        finish_memories=[{"type": "observation", "importance": 0.3, "text": "Chuẩn bị đi ngủ."}],
    )
    state_after = store.read_state()
    assert state_after["last_consolidated_date"] == "2026-11-27"
    mem_ev_rows = [json.loads(ln) for ln in mem_events.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert any(e.get("stream") == "HUMAN" and e.get("action") == "nightly_memory_consolidation" for e in mem_ev_rows)
