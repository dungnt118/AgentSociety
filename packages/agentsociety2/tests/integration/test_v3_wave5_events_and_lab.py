"""Integration tests (L1) for AgentSociety v3 Wave 5 — WorldEventEnv, Fixed Phase Order, Reproducibility & Research Lab."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from agentsociety2.backend.app import app
from agentsociety2.backend.services.system_backup import execute_restore, export_backup_zip
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.crypto import decrypt_vault_blob
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimCheckpoint,
    UrbanSimConnector,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.lifecycle import UrbanSimLifecycleManager
from agentsociety2.backend.services.urban_sim.reproducibility import (
    LLMReplayTapeMissError,
    compute_canonical_events_hash,
)
from agentsociety2.backend.services.urban_sim.world_events import enqueue_event_command
from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings
from agentsociety2.contrib.env._urban_events_sink import append_urban_event
from agentsociety2.contrib.env.household_economy_env import HouseholdEconomyEnv
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.contrib.env.world_event_env import WorldEventEnv
from agentsociety2.env.router_base import RouterBase
from agentsociety2.society.society import AgentSociety


class _SimpleRouter(RouterBase):
    async def ask(self, ctx, message, readonly=None, max_turns=None):
        return ctx, "ok"

    def _build_env_info(self, include_details=True):
        return ""


@pytest.mark.asyncio
async def test_ac_v3_11_world_event_idempotent_inject_paused_cap_phase_order_and_padm_cues(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:8001")

    proj_resp = client.post(
        "/api/v1/urban-sim/projects",
        json={
            "slug": "w5-world-ev",
            "name": "Wave 5 Events Test",
            "seed_mulberrylane_template": False,
        },
    )
    assert proj_resp.status_code == 200
    proj_id = proj_resp.json()["project"]["id"]

    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        sess.add_all(
            [
                UrbanSimZone(
                    project_id=proj_id,
                    zone_key="LOBBY_MAIN",
                    name="Sảnh chính",
                    zone_type="LOBBY",
                    center_x_pct=20.0,
                    center_y_pct=50.0,
                    polygon_points_json=json.dumps([[10, 40], [30, 40], [30, 60], [10, 60]]),
                ),
                UrbanSimZone(
                    project_id=proj_id,
                    zone_key="SEC_CONTROL",
                    name="Hầm B1 & Barie",
                    zone_type="PARKING",
                    center_x_pct=55.0,
                    center_y_pct=50.0,
                    polygon_points_json=json.dumps([[45, 40], [65, 40], [65, 60], [45, 60]]),
                ),
                UrbanSimZone(
                    project_id=proj_id,
                    zone_key="TOWER_B",
                    name="Tháp B",
                    zone_type="TOWER",
                    center_x_pct=85.0,
                    center_y_pct=50.0,
                    polygon_points_json=json.dumps([[75, 40], [95, 40], [95, 60], [75, 60]]),
                ),
                UrbanSimCheckpoint(
                    project_id=proj_id,
                    checkpoint_key="CP_LOBBY",
                    name="Quầy Lễ tân",
                    zone_key="LOBBY_MAIN",
                    x_pct=20.0,
                    y_pct=50.0,
                ),
                UrbanSimCheckpoint(
                    project_id=proj_id,
                    checkpoint_key="CP_BARIE_B1",
                    name="Barie Hầm B1",
                    zone_key="SEC_CONTROL",
                    x_pct=55.0,
                    y_pct=50.0,
                ),
                UrbanSimCheckpoint(
                    project_id=proj_id,
                    checkpoint_key="CP_TOWER_B",
                    name="Sảnh Tháp B",
                    zone_key="TOWER_B",
                    x_pct=85.0,
                    y_pct=50.0,
                ),
                UrbanSimPersona(
                    project_id=proj_id,
                    agent_id=1,
                    full_name="NV An ninh 1",
                    role_code="SEC_LEAD",
                    role_title="Trưởng An ninh",
                    department="An ninh",
                    group_type="BQL",
                    home_zone="LOBBY_MAIN",
                    software_access_enabled=False,
                    is_pilot_member=True,
                ),
                UrbanSimPersona(
                    project_id=proj_id,
                    agent_id=2,
                    full_name="Cư dân Tháp B",
                    role_code="RESIDENT",
                    role_title="Cư dân",
                    department="Cư dân",
                    group_type="RESIDENT",
                    home_zone="TOWER_B",
                    software_access_enabled=False,
                    is_pilot_member=True,
                ),
                UrbanSimPersona(
                    project_id=proj_id,
                    agent_id=3,
                    full_name="Cư dân Hầm B1",
                    role_code="RESIDENT",
                    role_title="Cư dân",
                    department="Cư dân",
                    group_type="RESIDENT",
                    home_zone="SEC_CONTROL",
                    software_access_enabled=False,
                    is_pilot_member=True,
                ),
            ]
        )
        run_dir = (tmp_path / "urban_sim_runs" / "w5-world-ev" / "urbrun_001_w5test").resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        run_row = UrbanSimRun(
            id="urbrun_001_w5test",
            project_id=proj_id,
            run_number=1,
            run_dir=str(run_dir),
            status="PAUSED",
            step_count=1,
            total_steps=10,
            active_agent_count=3,
        )
        sess.add(run_row)
        sess.commit()

    # 1. Schedule + Dry-Run API with overlapping hazard cap check
    sch1 = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/event-schedules",
        json={
            "template_key": "apartment_fire",
            "name": "Cháy Tháp B",
            "trigger_mode": "SCHEDULED",
            "start_offset_minutes": 10,
            "target_zones": ["TOWER_B"],
        },
    )
    sch2 = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/event-schedules",
        json={
            "template_key": "gas_explosion",
            "name": "Nổ tủ kỹ thuật Tháp B",
            "trigger_mode": "SCHEDULED",
            "start_offset_minutes": 15,
            "target_zones": ["TOWER_B"],
        },
    )
    assert sch1.status_code == 200 and sch2.status_code == 200
    dry_res = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/events/dry-run",
        json={"run_seed": 77, "sim_days": 1},
    )
    assert dry_res.status_code == 200
    dry_data = dry_res.json()
    assert len(dry_data["planned_events"]) == 2
    assert any(w["zone_key"] == "TOWER_B" and w["capped_health_loss_per_hour"] <= 0.35 for w in dry_data["overlap_warnings"])

    # 2. Idempotent inject during PAUSED status
    inj1 = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_001_w5test/events/inject",
        json={
            "command_id": "cmd-flood-b1-fixed",
            "template_key": "flood_basement_b1",
            "target_zones": ["SEC_CONTROL"],
            "target_checkpoints": ["CP_BARIE_B1"],
            "severity": 0.9,
            "note": "Mưa ngập B1 lúc tạm dừng",
        },
    )
    inj2 = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_001_w5test/events/inject",
        json={
            "command_id": "cmd-flood-b1-fixed",
            "template_key": "flood_basement_b1",
            "target_zones": ["SEC_CONTROL"],
        },
    )
    assert inj1.status_code == 200 and inj1.json()["duplicate"] is False
    assert inj2.status_code == 200 and inj2.json()["duplicate"] is True

    # 3. Compose 4 phase-ordered Envs under RouterBase (10 -> 20 -> 30 -> 40)
    personas_list = [
        {"agent_id": 1, "full_name": "NV An ninh 1", "role_code": "SEC_LEAD", "role_title": "Trưởng An ninh", "group_type": "BQL", "home_zone": "LOBBY_MAIN"},
        {"agent_id": 2, "full_name": "Cư dân Tháp B", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_B"},
        {"agent_id": 3, "full_name": "Cư dân Hầm B1", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "SEC_CONTROL"},
    ]
    zones_list = [
        {"zone_key": "LOBBY_MAIN", "name": "Sảnh chính", "zone_type": "LOBBY", "center_x_pct": 20.0, "center_y_pct": 50.0},
        {"zone_key": "SEC_CONTROL", "name": "Hầm B1 & Barie", "zone_type": "PARKING", "center_x_pct": 55.0, "center_y_pct": 50.0},
        {"zone_key": "TOWER_B", "name": "Tháp B", "zone_type": "TOWER", "center_x_pct": 85.0, "center_y_pct": 50.0},
    ]
    cps_list = [
        {"checkpoint_key": "CP_LOBBY", "name": "Quầy Lễ tân", "zone_key": "LOBBY_MAIN", "x_pct": 20.0, "y_pct": 50.0},
        {"checkpoint_key": "CP_BARIE_B1", "name": "Barie Hầm B1", "zone_key": "SEC_CONTROL", "x_pct": 55.0, "y_pct": 50.0},
        {"checkpoint_key": "CP_TOWER_B", "name": "Sảnh Tháp B", "zone_key": "TOWER_B", "x_pct": 85.0, "y_pct": 50.0},
    ]
    ev_log = run_dir / "urban_events.jsonl"
    phase_order_seen: list[str] = []

    def _wrap_step(name, mod):
        orig = mod.step

        async def _wrapped(tick, t):
            phase_order_seen.append(name)
            return await orig(tick, t)

        mod.step = _wrapped  # type: ignore[method-assign]

    w_env = WorldEventEnv(
        zones=zones_list,
        checkpoints=cps_list,
        personas=personas_list,
        bql_agent_ids=[1],
        run_seed=42,
        events_log_path=str(ev_log),
        run_dir=str(run_dir),
        start_sim_time="2026-06-15T09:00:00+07:00",
    )
    c_env = UrbanCommAndIncidentEnv(
        personas=personas_list,
        zones=zones_list,
        checkpoints=cps_list,
        bql_agent_ids=[1],
        resident_agent_ids=[2, 3],
        events_log_path=str(ev_log),
        run_seed=42,
    )
    h_env = HumanStateEnv(personas=personas_list, events_log_path=str(ev_log), run_dir=str(run_dir), run_seed=42)
    s_env = SocialFabricEnv(personas=personas_list, zones=zones_list, events_log_path=str(ev_log), run_dir=str(run_dir), run_seed=42)
    # Deliberately instantiate router in scrambled order to prove STEP_PHASE_ORDER sorts 10 -> 20 -> 30 -> 40!
    router = _SimpleRouter(env_modules=[s_env, h_env, c_env, w_env])
    for name, mod in [("Social", s_env), ("Human", h_env), ("Comm", c_env), ("World", w_env)]:
        _wrap_step(name, mod)
    router.bind_env_workspaces(
        run_dir / "env",
        ["SocialFabricEnv", "HumanStateEnv", "UrbanCommAndIncidentEnv", "WorldEventEnv"],
    )
    for m in router.env_modules:
        m._run_dir = run_dir  # type: ignore[attr-defined]
    t0 = datetime.fromisoformat("2026-06-15T09:00:00+07:00")
    await w_env.init(t0)

    # Also enqueue a 2nd overlapping extreme event on TOWER_B
    enqueue_event_command(
        run_dir,
        {"command_id": "cmd-fire-tb", "template_key": "apartment_fire", "target_zones": ["TOWER_B"], "severity": 1.0},
    )
    enqueue_event_command(
        run_dir,
        {"command_id": "cmd-gas-tb", "template_key": "gas_explosion", "target_zones": ["TOWER_B"], "severity": 1.0},
    )

    # Tick 1 (post-resume): executes phases strictly 10 -> 20 -> 30 -> 40
    await router.step(300, t0 + timedelta(minutes=5))
    assert phase_order_seen[:2] == ["World", "Comm"]
    assert phase_order_seen[2] == "Human"
    assert phase_order_seen[3] == "Social"

    # Command was applied once and marked APPLIED in state/event_commands.json
    cmds_after = client.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_001_w5test/events/commands").json()["commands"]
    flood_cmds = [c for c in cmds_after if c["command_id"] == "cmd-flood-b1-fixed"]
    assert len(flood_cmds) == 1 and flood_cmds[0]["status"] == "APPLIED"
    assert (run_dir / "ACTIVE_EVENT_TICK").is_file()

    # Check adaptive tick reacts to ACTIVE_EVENT_TICK with 120s
    dummy_soc = SimpleNamespace(_run_dir=run_dir, _t=t0 + timedelta(minutes=5))
    nxt_tick, nxt_mode = AgentSociety.resolve_next_tick(dummy_soc, 300, adaptive_tick=True)
    assert nxt_tick == 120 and nxt_mode == "event_crisis"

    # Check overlapping hazard caps on TOWER_B and closed CP_BARIE_B1
    haz_data = json.loads((run_dir / "state" / "world_hazards.json").read_text(encoding="utf-8"))
    assert "CP_BARIE_B1" in haz_data["closed_checkpoints"]
    assert haz_data["zone_hazards"]["TOWER_B"]["overlap_capped"] is True
    assert haz_data["zone_hazards"]["TOWER_B"]["health_loss_per_hour"] <= 0.35
    assert haz_data["zone_hazards"]["TOWER_B"]["stress_gain_per_hour"] <= 0.50

    # Agent #1 attempting move to closed CP_BARIE_B1 gets rerouted/rejected in <=1 tick (does not land on CP_BARIE_B1)
    mv_res = await c_env.move_to_checkpoint(1, "CP_BARIE_B1", "Kiểm tra barie")
    assert mv_res.get("trapped") or mv_res.get("rerouted") or mv_res.get("checkpoint_key") != "CP_BARIE_B1"

    # Check /state returns active world_events and closed CP_BARIE_B1 while event is active
    st_active = client.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_001_w5test/state")
    assert st_active.status_code == 200
    assert "world_events" in st_active.json()
    assert len(st_active.json()["world_events"]["active_events"]) >= 1
    assert "CP_BARIE_B1" in st_active.json()["world_events"]["closed_checkpoints"]

    # Tick 2 & persistence restore check: injected command never re-applied twice
    await router.to_workspaces()
    assert await w_env.restore(run_dir / "env" / "WorldEventEnv")
    assert await s_env.restore(run_dir / "env" / "SocialFabricEnv")
    # Simulate 280 minutes so extreme hazard hits HOSPITALIZED cap AND events expire cleanly
    for i_tick in range(1, 15):
        await router.step(1200, t0 + timedelta(minutes=15 * i_tick))
    # Life state must NEVER reach DECEASED (DEC-V3-08=OPT-08-B)
    for st in h_env._states.values():
        assert st["life_state"] != "DECEASED"
        assert st["life_state"] in {"ACTIVE", "SICK", "INJURED", "HOSPITALIZED", "INCAPACITATED"}

    # Check PADM cues delivered to hazard-zone residents (100% >= 80%) and only 1 flood inject event logged
    lines = [json.loads(l) for l in ev_log.read_text(encoding="utf-8").splitlines() if l.strip()]
    flood_inj_events = [
        e for e in lines if e.get("action") == "world_event_injected" and (e.get("details") or {}).get("command_id") == "cmd-flood-b1-fixed"
    ]
    assert len(flood_inj_events) == 1
    assert any(e.get("action") == "world_event_ended" for e in lines)
    padm_aids = {e.get("agent_id") for e in lines if e.get("action") == "padm_cue_received"}
    assert {2, 3}.issubset(padm_aids)

    # Check /state returns clean empty closed_checkpoints after events expire
    st_res = client.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_001_w5test/state")
    assert st_res.status_code == 200
    assert "world_events" in st_res.json()
    assert st_res.json()["world_events"]["closed_checkpoints"] == []


@pytest.mark.asyncio
async def test_ac_v3_13_reproducibility_llm_replay_strict_tape_miss_and_canonical_hash(
    tmp_path: Path, monkeypatch
):
    tape_file = tmp_path / "llm_tape.jsonl"
    run_dir = tmp_path / "run_repro"
    run_dir.mkdir(parents=True, exist_ok=True)

    fake_resp = SimpleNamespace(
        model="gpt-mock",
        usage=SimpleNamespace(prompt_tokens=12, completion_tokens=5),
        choices=[SimpleNamespace(message=SimpleNamespace(content="Đã nhận cảnh báo."))],
        model_dump=lambda: {
            "id": "chatcmpl-1",
            "model": "gpt-mock",
            "object": "chat.completion",
            "created": 1700000000,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Đã nhận cảnh báo."}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
        },
    )
    mock_router = SimpleNamespace(acompletion=AsyncMock(return_value=fake_resp))

    client = LLMClient(
        model_name="gpt-mock",
        base_url="https://api.example.com/v1",
        api_key="sk-secret-do-not-leak",
        thinking=ThinkingSettings(),
    )
    client._ensure_runtime = lambda: None  # type: ignore[method-assign]
    client._router = mock_router
    client._sem = SimpleNamespace(
        acquire=AsyncMock(return_value=None),
        release=AsyncMock(return_value=None),
        record_latency=lambda *a, **k: None,
    )

    monkeypatch.setenv("AGENTSOCIETY_LLM_REPLAY_MODE", "record")
    monkeypatch.setenv("AGENTSOCIETY_LLM_TAPE_PATH", str(tape_file))
    monkeypatch.setenv("AGENTSOCIETY_RUN_DIR", str(run_dir))

    msgs = [{"role": "user", "content": "Tóm tắt tình huống hầm B1"}]
    r1 = await client.call(messages=msgs)
    assert r1.choices[0].message.content == "Đã nhận cảnh báo."
    assert "sk-secret-do-not-leak" not in tape_file.read_text(encoding="utf-8")

    # Replay strict mode with zero router network access allowed
    monkeypatch.setenv("AGENTSOCIETY_LLM_REPLAY_MODE", "replay_strict")
    client._router = SimpleNamespace(
        acompletion=AsyncMock(side_effect=AssertionError("Replay must not hit network"))
    )
    r2 = await client.call(messages=msgs)
    assert r2.choices[0].message.content == "Đã nhận cảnh báo."

    # Unknown prompt -> fail-closed LLMReplayTapeMissError & mark NON_REPRODUCIBLE
    with pytest.raises(LLMReplayTapeMissError):
        await client.call(messages=[{"role": "user", "content": "Prompt chưa ghi tape"}])

    status_json = json.loads((run_dir / "REPRODUCIBILITY_STATUS.json").read_text(encoding="utf-8"))
    assert status_json["label"] == "NON_REPRODUCIBLE"
    assert "TAPE_MISS" in status_json["reasons"]

    # Canonical event projection ignores seq/wall_time and async order variance across phases
    ev_a = tmp_path / "events_a.jsonl"
    ev_b = tmp_path / "events_b.jsonl"
    for p, rows in [
        (
            ev_a,
            [
                {"seq": 1, "stream": "WORLD", "agent_id": None, "action": "world_event_started", "summary": "S", "sim_time": "2026-06-15T09:00:00", "wall_time": "2026-11-27T01:00:00Z", "details": {"phase_order": 10}},
                {"seq": 2, "stream": "HUMAN", "agent_id": 2, "action": "hazard_exposure_applied", "summary": "H", "sim_time": "2026-06-15T09:00:00", "wall_time": "2026-11-27T01:00:00Z", "details": {"phase_order": 30}},
            ],
        ),
        (
            ev_b,
            [
                {"seq": 99, "stream": "HUMAN", "agent_id": 2, "action": "hazard_exposure_applied", "summary": "H", "sim_time": "2026-06-15T09:00:00", "wall_time": "2026-11-27T09:59:59Z", "details": {"phase_order": 30}},
                {"seq": 100, "stream": "WORLD", "agent_id": None, "action": "world_event_started", "summary": "S", "sim_time": "2026-06-15T09:00:00", "wall_time": "2026-11-27T09:59:59Z", "details": {"phase_order": 10}},
            ],
        ),
    ]:
        p.write_text("\n".join(json.dumps(x) for x in rows) + "\n", encoding="utf-8")

    ha, ca = compute_canonical_events_hash(ev_a)
    hb, cb = compute_canonical_events_hash(ev_b)
    assert ca == cb == 2 and ha == hb

    # Seeded contention tiebreak determinism regardless of arrival permutation
    w1 = UrbanCommAndIncidentEnv.resolve_contention_tiebreak([7, 2, 5], run_seed=123, step_idx=4, resource_key="INC-001")
    w2 = UrbanCommAndIncidentEnv.resolve_contention_tiebreak([5, 7, 2], run_seed=123, step_idx=4, resource_key="INC-001")
    assert w1 == w2 and w1 in {2, 5, 7}


def test_ac_v3_13_and_ac_v3_17_batch_admission_control_5_seed_ci95_and_ab_emergency_skill(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:8001")

    proj_resp = client.post(
        "/api/v1/urban-sim/projects",
        json={
            "slug": "w5-batch-lab",
            "name": "Wave 5 Lab Project",
            "seed_mulberrylane_template": False,
        },
    )
    proj_id = proj_resp.json()["project"]["id"]
    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        sess.add(UrbanSimZone(project_id=proj_id, zone_key="LOBBY_MAIN", name="Sảnh", zone_type="LOBBY"))
        sess.add(
            UrbanSimPersona(
                project_id=proj_id,
                agent_id=1,
                full_name="Lễ tân 1",
                role_code="BQL_RECEPTIONIST",
                role_title="Lễ tân",
                department="Lễ tân",
                group_type="BQL",
                home_zone="LOBBY_MAIN",
                software_access_enabled=True,
                login_username="default_bql_1",
            )
        )
        sess.add(
            UrbanSimConnector(
                project_id=proj_id,
                connector_key="ext-live",
                name="External Live API",
                connector_type="REST",
                base_url="https://api.example.com",
                cache_mode="live",
                enabled=True,
            )
        )
        sess.commit()

    # 1. Admission denied parallelism when connector is live and portal not isolated
    b_deny = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/experiment-batches",
        json={
            "name": "Live Deny Parallel",
            "max_parallel_k": 2,
            "seeds": [42, 43],
            "variants": [{"variant_key": "v1", "label": "V1", "enable_emergency_skills": False}],
            "disable_portal_env": False,
        },
    )
    assert b_deny.status_code == 200
    assert b_deny.json()["batch"]["effective_parallel_k"] == 1
    assert "SERIALIZED_FALLBACK" in b_deny.json()["batch"]["admission_reason"]

    # 2. Admission granted parallelism when replay + disjoint portal account pools
    b_allow = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/experiment-batches",
        json={
            "name": "Disjoint Pools Parallel",
            "max_parallel_k": 2,
            "seeds": [42, 43, 44, 45, 46],
            "variants": [
                {"variant_key": "baseline", "label": "Đối chứng", "enable_emergency_skills": False, "connector_cache_mode_override": "replay"},
                {"variant_key": "treatment", "label": "Có Skill Khẩn cấp", "enable_emergency_skills": True, "connector_cache_mode_override": "replay"},
            ],
            "disable_portal_env": False,
            "portal_account_pools": [
                {"1": {"username": "pool_slot0_user1", "password": "p0"}},
                {"1": {"username": "pool_slot1_user1", "password": "p1"}},
            ],
        },
    )
    assert b_allow.status_code == 200
    batch_id = b_allow.json()["batch"]["id"]
    assert b_allow.json()["batch"]["effective_parallel_k"] == 2
    assert "PARALLEL_ADMITTED" in b_allow.json()["batch"]["admission_reason"]

    # Overlapping pool accounts rejected back to K=1
    b_overlap = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/experiment-batches",
        json={
            "name": "Overlapping Pool Rejected",
            "max_parallel_k": 2,
            "seeds": [42],
            "variants": [{"variant_key": "baseline", "label": "Base", "enable_emergency_skills": False, "connector_cache_mode_override": "frozen"}],
            "portal_account_pools": [
                {"1": {"username": "shared_user"}},
                {"1": {"username": "shared_user"}},
            ],
        },
    )
    assert b_overlap.status_code == 200 and b_overlap.json()["batch"]["effective_parallel_k"] == 1

    # 3. Verify 5-seed A/B CI 95% statistical report & calibration disclaimer
    with Session(engine) as sess:
        for vkey, evac_ticks, stress_v in [("baseline", 5, 0.72), ("treatment", 2, 0.45)]:
            for idx, sd in enumerate([42, 43, 44, 45, 46]):
                rid = f"urbrun_{vkey}_{sd}"
                rdir = tmp_path / "urban_sim_runs" / "w5-batch-lab" / rid
                rdir.mkdir(parents=True, exist_ok=True)
                hs_dir = rdir / "env" / "HumanStateEnv" / "state"
                hs_dir.mkdir(parents=True, exist_ok=True)
                (hs_dir / "ENV_STATE.json").write_text(
                    json.dumps({"states": {"1": {"stress": stress_v + idx * 0.02, "life_state": "ACTIVE"}}}),
                    encoding="utf-8",
                )
                evf = rdir / "urban_events.jsonl"
                append_urban_event(evf, stream="WORLD", agent_id=None, action="world_event_started", summary="Flood", sim_time="2026-06-15T09:00:00")
                append_urban_event(evf, stream="HUMAN", agent_id=1, action="hazard_exposure_applied", summary="Exp", sim_time="2026-06-15T09:00:00")
                append_urban_event(evf, stream="SOCIAL", agent_id=1, action="padm_cue_received", summary="Cue", sim_time="2026-06-15T09:00:00")
                append_urban_event(
                    evf,
                    stream="COMM",
                    agent_id=1,
                    action="move_to_zone",
                    summary="Evac",
                    sim_time=f"2026-06-15T09:{(evac_ticks + (idx % 2)) * 5:02d}:00",
                    details={"purpose": "evacuate"},
                )
                sess.add(
                    UrbanSimRun(
                        id=rid,
                        project_id=proj_id,
                        run_number=10 + idx,
                        run_dir=str(rdir),
                        status="COMPLETED",
                        experiment_batch_id=batch_id,
                        variant_key=vkey,
                        run_seed=sd,
                    )
                )
        sess.commit()

    rep_resp = client.get(f"/api/v1/urban-sim/projects/{proj_id}/experiment-batches/{batch_id}/report")
    assert rep_resp.status_code == 200
    rep = rep_resp.json()["report"]
    assert rep["calibration_disclaimer"] == "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"
    assert len(rep["variants"]) == 2
    for vs in rep["variants"]:
        ev_stat = vs["metrics"]["evacuation_time_ticks"]
        assert ev_stat["n"] == 5
        assert ev_stat["ci95_low"] <= ev_stat["mean"] <= ev_stat["ci95_high"]
    assert len(rep["comparisons"]) == 1
    assert rep["comparisons"][0]["metrics"]["mean_peak_stress"]["delta_mean"] < 0


def test_v3_wave5_event_crud_api_backup_compat_and_7_env_tool_uniqueness(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:8001")

    proj_resp = client.post(
        "/api/v1/urban-sim/projects",
        json={
            "slug": "w5-crud-7env",
            "name": "Wave 5 7-Env Compile",
            "seed_mulberrylane_template": False,
        },
    )
    proj_id = proj_resp.json()["project"]["id"]

    # 11 builtin declarative event templates
    tpls = client.get(f"/api/v1/urban-sim/projects/{proj_id}/event-templates").json()["templates"]
    assert len(tpls) >= 11

    # CRUD custom template
    c_tpl = client.post(
        f"/api/v1/urban-sim/projects/{proj_id}/event-templates",
        json={
            "template_key": "custom_chemical_spill",
            "name": "Tràn hóa chất nhẹ",
            "category": "industrial",
            "phases": [{"phase_name": "peak", "duration_minutes": 30, "hazard_level": 0.6, "block_zone": False, "close_checkpoints": True}],
        },
    )
    assert c_tpl.status_code == 200
    tpl_id = c_tpl.json()["template"]["id"]
    assert client.delete(f"/api/v1/urban-sim/projects/{proj_id}/event-templates/{tpl_id}").status_code == 200

    # Compile with all 7 env modules -> 0 tool collisions; emergency skill toggled strictly by flag
    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        proj = sess.get(UrbanSimProject, proj_id)
        assert proj is not None
        z = UrbanSimZone(project_id=proj_id, zone_key="LOBBY_MAIN", name="Sảnh", zone_type="LOBBY")
        p = UrbanSimPersona(
            project_id=proj_id,
            agent_id=1,
            full_name="Lễ tân",
            role_code="BQL_RECEPTIONIST",
            role_title="Lễ tân",
            department="Lễ tân",
            group_type="BQL",
            home_zone="LOBBY_MAIN",
            software_access_enabled=True,
            login_username="lt1",
        )
        conn = UrbanSimConnector(
            project_id=proj_id,
            connector_key="atlas-main",
            name="Atlas",
            connector_type="ATLAS_PRESET",
            base_url="https://atlas.demego.vn",
            cache_mode="replay",
            enabled=True,
        )
        sess.add_all([z, p, conn])
        sess.commit()

        personas = [p]
        zones = [z]
        conns = [conn]
        rdir_off = tmp_path / "run_off"
        bundle_off = compile_run_from_db(
            project=proj,
            personas=personas,
            atlas=None,
            zones=zones,
            checkpoints=[],
            connectors=conns,
            run_seed=42,
            enable_emergency_skills=False,
            run_dir=rdir_off,
            workspace_root=tmp_path,
        )
        cfg_off = json.loads(bundle_off.config_path.read_text(encoding="utf-8"))
        assert len(cfg_off["env_modules"]) == 7
        assert not (rdir_off / "custom" / "skills" / "emergency-response-protocol" / "SKILL.md").exists()
        assert "custom@emergency-response-protocol" not in cfg_off["agents"][0]["kwargs"]["default_activated_skill_ids"]

        rdir_on = tmp_path / "run_on"
        bundle_on = compile_run_from_db(
            project=proj,
            personas=personas,
            atlas=None,
            zones=zones,
            checkpoints=[],
            connectors=conns,
            run_seed=42,
            enable_emergency_skills=True,
            portal_credential_overrides={"1": {"username": "slot1_lt1", "password": "pw1"}},
            run_dir=rdir_on,
            workspace_root=tmp_path,
        )
        cfg_on = json.loads(bundle_on.config_path.read_text(encoding="utf-8"))
        assert (rdir_on / "custom" / "skills" / "emergency-response-protocol" / "SKILL.md").is_file()
        assert "custom@emergency-response-protocol" in cfg_on["agents"][0]["kwargs"]["default_activated_skill_ids"]
        vault_on = decrypt_vault_blob((rdir_on / ".run_secrets.enc").read_text(encoding="utf-8"), tmp_path)
        assert vault_on["portal_credentials"]["1"]["username"] == "slot1_lt1"

    # Backup + restore with urban_sim_world_events scope
    zip_bytes, manifest = export_backup_zip(
        tmp_path,
        scopes=["urban_sim_projects", "urban_sim_zones", "urban_sim_world_events"],
        include_secrets=False,
    )
    assert manifest["counts"].get("urban_sim_world_events", 0) >= 1
    rest = execute_restore(
        tmp_path,
        zip_bytes=zip_bytes,
        mode="MERGE_UPSERT",
        selected_scopes=["urban_sim_projects", "urban_sim_zones", "urban_sim_world_events"],
        restore_secrets=False,
    )
    assert rest["success"] is True


def test_ac_v3_14_state_delta_perf_with_world_events_1000_personas(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:8001")

    proj_resp = client.post(
        "/api/v1/urban-sim/projects",
        json={"slug": "w5-perf-1000", "name": "Perf 1000", "seed_mulberrylane_template": False},
    )
    proj_id = proj_resp.json()["project"]["id"]
    run_dir = tmp_path / "urban_sim_runs" / "w5-perf-1000" / "urbrun_perf"
    (run_dir / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "state" / "world_hazards.json").write_text(
        json.dumps(
            {
                "active_events": [{"event_id": "e1", "template_key": "flood_basement_b1", "name": "Ngập B1", "target_zones": ["Z1"]}],
                "zone_hazards": {"Z1": {"zone_key": "Z1", "hazard_level": 0.85, "overlap_capped": False, "block_zone": True, "close_checkpoints": True, "active_event_ids": ["e1"], "active_event_names": ["Ngập B1"]}},
                "blocked_zones": ["Z1"],
                "closed_checkpoints": ["CP1"],
            }
        ),
        encoding="utf-8",
    )

    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        sess.add(UrbanSimZone(project_id=proj_id, zone_key="Z1", name="Z1", zone_type="LOBBY"))
        for aid in range(1, 1001):
            sess.add(
                UrbanSimPersona(
                    project_id=proj_id,
                    agent_id=aid,
                    full_name=f"Persona {aid}",
                    role_code="RESIDENT",
                    role_title="Cư dân",
                    department="Cư dân",
                    group_type="RESIDENT",
                    home_zone="Z1",
                    software_access_enabled=False,
                    is_pilot_member=True,
                )
            )
        sess.add(
            UrbanSimRun(
                id="urbrun_perf",
                project_id=proj_id,
                run_number=1,
                run_dir=str(run_dir),
                status="RUNNING",
                active_agent_count=1000,
            )
        )
        sess.commit()

    ev_path = run_dir / "urban_events.jsonl"
    append_urban_event(ev_path, stream="COMM", agent_id=1, action="move_to_zone", summary="m", sim_time="2026-06-15T09:00:00")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client_ctx:
        full_res = client_ctx.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_perf/state")
        assert full_res.status_code == 200
        seq = full_res.json()["latest_seq"]

        latencies: list[float] = []
        max_bytes = 0
        for idx in range(2, 22):
            append_urban_event(ev_path, stream="COMM", agent_id=idx, action="move_to_zone", summary="step", sim_time="2026-06-15T09:05:00")
            t_start = time.perf_counter()
            d_res = client_ctx.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/urbrun_perf/state?since_seq={seq}")
            elapsed_ms = (time.perf_counter() - t_start) * 1000.0
            assert d_res.status_code == 200
            latencies.append(elapsed_ms)
            max_bytes = max(max_bytes, len(d_res.content))
            seq = d_res.json()["latest_seq"]

    latencies.sort()
    p95 = latencies[max(0, int(len(latencies) * 0.95) - 1)]
    assert p95 <= 150.0, f"Delta state P95={p95:.2f}ms exceeded 150ms"
    assert max_bytes <= 200 * 1024, f"Delta payload={max_bytes}B exceeded 200KB"
