"""Wave 2 Human Layer integration tests (WI-C1, WI-B4, WI-B5, WI-B6, WI-B7) for AgentSociety v3."""

from __future__ import annotations

import json
import logging
import math
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from agentsociety2.agent.memory import AgentMemoryStore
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
from agentsociety2.backend.services.urban_sim.persona_psych import (
    CALIBRATION_LABEL_UNVERIFIED,
    derive_channel_weights,
    sample_persona_psych,
)
from agentsociety2.backend.services.urban_sim.skill_matcher import match_persona_system_skills
from agentsociety2.contrib.env._urban_events_sink import reset_seq_cache
from agentsociety2.contrib.env.demego_web_portal import DemegoWebPortalEnv
from agentsociety2.contrib.env.evidence_atlas_support import EvidenceAtlasSupportEnv
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.env.router_base import RouterBase


def _average_ranks(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks


def _spearman_corr_and_p(x: list[float], y: list[float]) -> tuple[float, float]:
    n = len(x)
    rx = _average_ranks(x)
    ry = _average_ranks(y)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    denx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    deny = math.sqrt(sum((b - my) ** 2 for b in ry))
    rho = num / max(1e-12, denx * deny)
    # Normal/Student-t large-n approximation for two-sided p-value (exact enough for n>=50)
    z = abs(rho) * math.sqrt(max(1, n - 1))
    p_val = math.erfc(z / math.sqrt(2.0))
    return rho, p_val


def _sample_zones_and_cps():
    zones = [
        {"zone_key": "TOWER_A", "name": "Tháp A", "zone_type": "TOWER", "center_x_pct": 15.0, "center_y_pct": 25.0, "polygon_points": [[5, 10], [25, 10], [25, 40], [5, 40]]},
        {"zone_key": "LOBBY", "name": "Sảnh", "zone_type": "LOBBY", "center_x_pct": 50.0, "center_y_pct": 25.0, "polygon_points": [[25, 10], [75, 10], [75, 40], [25, 40]]},
        {"zone_key": "PARK", "name": "Công viên", "zone_type": "UTILITY", "center_x_pct": 50.0, "center_y_pct": 70.0, "polygon_points": [[25, 40], [75, 40], [75, 90], [25, 90]]},
    ]
    cps = [
        {"checkpoint_key": "CP_HOME_A", "name": "Sảnh Tháp A", "x_pct": 15.0, "y_pct": 25.0, "zone_key": "TOWER_A", "category": "general"},
        {"checkpoint_key": "CP_RECEPT", "name": "Quầy Lễ tân", "x_pct": 50.0, "y_pct": 25.0, "zone_key": "LOBBY", "category": "service"},
        {"checkpoint_key": "CP_PARK", "name": "Vườn dạo", "x_pct": 50.0, "y_pct": 70.0, "zone_key": "PARK", "category": "amenity"},
        {"checkpoint_key": "CP_GYM", "name": "Phòng Gym", "x_pct": 70.0, "y_pct": 30.0, "zone_key": "LOBBY", "category": "amenity"},
    ]
    return zones, cps


def test_wi_c1_psych_sampler_determinism_manual_lock_api_and_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws_psych"
    ws.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setenv("ADMIN_BACKUP_KEY", "test-backup-key")
    init_urban_sim_db(ws)

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        proj_resp = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "psych-city",
                "name": "Psych Test City",
                "description": "Test",
                "default_portal_url": "https://portal.example.com",
                "seed_mulberrylane_template": False,
            },
        )
        assert proj_resp.status_code == 200
        proj_id = proj_resp.json()["project"]["id"]

        client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/zones",
            json={"zone_key": "LOBBY_MAIN", "name": "Sảnh Chính", "zone_type": "LOBBY"},
        )

        created_ids: list[str] = []
        for idx in range(1, 61):
            r = client.post(
                f"/api/v1/urban-sim/projects/{proj_id}/personas",
                json={
                    "agent_id": idx,
                    "full_name": f"Cư dân #{idx}",
                    "role_code": "RESIDENT" if idx > 5 else "BQL_RECEPTIONIST",
                    "role_title": "Cư dân" if idx > 5 else "Lễ tân",
                    "department": "Cư dân" if idx > 5 else "BQL",
                    "group_type": "RESIDENT" if idx > 5 else "BQL",
                    "software_access_enabled": idx <= 5,
                    "home_zone": "LOBBY_MAIN",
                    "profile_traits": {"age": 22 + (idx % 55), "occupation": "Kỹ sư"},
                },
            )
            assert r.status_code == 200
            created_ids.append(r.json()["persona"]["id"])

        # Same seed -> identical population_hash; different seed -> different hash
        s1 = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas/sample-psych",
            json={"seed": 2026, "overwrite_manual": False},
        )
        assert s1.status_code == 200
        b1 = s1.json()
        assert b1["sampled_count"] == 60
        assert b1["personas"][0]["persona_psych"]["calibration_label"] == CALIBRATION_LABEL_UNVERIFIED

        s1_again = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas/sample-psych",
            json={"seed": 2026, "overwrite_manual": False},
        )
        assert s1_again.json()["population_hash"] == b1["population_hash"]

        s2 = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas/sample-psych",
            json={"seed": 777, "overwrite_manual": False},
        )
        assert s2.json()["population_hash"] != b1["population_hash"]

        # Manual edit lock: PATCH sets MANUAL provenance -> re-sample preserves manual field unless overwrite_manual=True
        target_pid = created_ids[0]
        cur_psych = dict(s2.json()["personas"][0]["persona_psych"])
        cur_psych["big_five"] = {**cur_psych["big_five"], "neuroticism": 0.915}
        cur_psych["provenance"] = {**(cur_psych.get("provenance") or {}), "big_five.neuroticism": "MANUAL"}
        patch_r = client.patch(
            f"/api/v1/urban-sim/projects/{proj_id}/personas/{target_pid}",
            json={"persona_psych": cur_psych},
        )
        assert patch_r.status_code == 200
        assert patch_r.json()["persona"]["persona_psych"]["big_five"]["neuroticism"] == 0.915

        locked_res = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas/sample-psych",
            json={"seed": 12345, "overwrite_manual": False},
        )
        assert locked_res.status_code == 200
        p0_after = locked_res.json()["personas"][0]["persona_psych"]
        assert p0_after["big_five"]["neuroticism"] == 0.915
        assert p0_after["provenance"]["big_five.neuroticism"] == "MANUAL"

        # Backup export & restore preserves persona_psych_json
        exp = client.post(
            "/api/v1/system-backup/export",
            headers={"X-Admin-Backup-Key": "test-backup-key"},
            json={
                "scopes": ["urban_sim_projects", "urban_sim_zones", "urban_sim_personas"],
                "include_secrets": False,
                "passphrase": "Wave2BackupPass!",
            },
        )
        assert exp.status_code == 200
        zip_bytes = exp.content

    # Overwrite manual and then restore in a fresh workspace to prove roundtrip
    ws2 = tmp_path / "ws_psych_restored"
    ws2.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws2))
    init_urban_sim_db(ws2)
    with TestClient(app, base_url="http://127.0.0.1:8001") as client2:
        rest = client2.post(
            "/api/v1/system-backup/restore",
            headers={"X-Admin-Backup-Key": "test-backup-key"},
            files={"file": ("backup.zip", zip_bytes, "application/zip")},
            data={"mode": "MERGE_UPSERT", "restore_secrets": "false", "passphrase": "Wave2BackupPass!", "create_snapshot": "false"},
        )
        assert rest.status_code == 200
        per_list = client2.get(f"/api/v1/urban-sim/projects/{proj_id}/personas").json()["items"]
        assert per_list[0]["persona_psych"]["big_five"]["neuroticism"] == 0.915
        assert per_list[0]["persona_psych"]["provenance"]["big_five.neuroticism"] == "MANUAL"
        w = derive_channel_weights(per_list[0]["persona_psych"])
        assert w["calibration_label"] == CALIBRATION_LABEL_UNVERIFIED


@pytest.mark.asyncio
async def test_wi_c1_and_wi_b4_spearman_neuroticism_to_stress_across_seeds(tmp_path: Path) -> None:
    """AC-V3-07: >=50 personas x >=3 seeds yields significant positive Spearman N -> stress (p < 0.05)."""
    personas = [
        {"agent_id": i, "full_name": f"Cư dân {i}", "role_code": "RESIDENT", "group_type": "RESIDENT", "age": 25 + (i % 45)}
        for i in range(1, 61)
    ]
    for seed in (101, 202, 303):
        psych_map = {
            p["agent_id"]: sample_persona_psych(p, seed=seed)
            for p in personas
        }
        hs_env = HumanStateEnv(
            personas=personas,
            psych_map=psych_map,
            run_dir=str(tmp_path / f"run_{seed}"),
            run_seed=seed,
        )
        t0 = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
        for step_i in range(6):
            await hs_env.step(600, t0 + timedelta(minutes=10 * step_i))

        neuro_vals = [float(psych_map[p["agent_id"]]["big_five"]["neuroticism"]) for p in personas]
        stress_vals = [float(hs_env._states[p["agent_id"]]["stress"]) for p in personas]
        rho, p_val = _spearman_corr_and_p(neuro_vals, stress_vals)
        assert rho > 0.4, f"seed={seed} expected rho > 0.4, got {rho}"
        assert p_val < 0.05, f"seed={seed} expected p < 0.05, got {p_val}"


@pytest.mark.asyncio
async def test_wi_b4_and_wi_b7_human_state_decay_hospitalized_cap_and_life_gate_zero_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-V3-08 & DEC-V3-08 OPT-08-B: decay math, DECEASED->HOSPITALIZED cap, 0 LLM calls, env guards & API state."""
    ws = tmp_path / "ws_life"
    ws.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(ws)

    zones, cps = _sample_zones_and_cps()
    run_dir = ws / "urban_sim_runs" / "proj_life" / "run_life"
    ag1_ws = run_dir / "agents" / "agent_0001"
    ag2_ws = run_dir / "agents" / "agent_0002"
    (ag1_ws / "state").mkdir(parents=True, exist_ok=True)
    (ag2_ws / "state").mkdir(parents=True, exist_ok=True)
    events_path = run_dir / "urban_events.jsonl"
    events_path.write_text("", encoding="utf-8")
    reset_seq_cache(events_path)

    engine = get_engine(ws)
    with Session(engine) as session:
        session.add(UrbanSimProject(id="proj_life", slug="proj_life", name="Life Test", num_steps=5, tick_seconds=300))
        session.flush()
        for z in zones:
            session.add(UrbanSimZone(project_id="proj_life", zone_key=z["zone_key"], name=z["name"], zone_type=z["zone_type"], center_x_pct=z["center_x_pct"], center_y_pct=z["center_y_pct"]))
        session.add(UrbanSimPersona(project_id="proj_life", agent_id=1, full_name="Lê tân A", role_code="BQL_RECEPTIONIST", role_title="Lễ tân", department="BQL", group_type="BQL", home_zone="LOBBY"))
        session.add(UrbanSimPersona(project_id="proj_life", agent_id=2, full_name="Cư dân B", role_code="RESIDENT", role_title="Cư dân", department="Cư dân", group_type="RESIDENT", software_access_enabled=False, home_zone="TOWER_A"))
        session.add(UrbanSimRun(id="run_life", project_id="proj_life", run_number=1, status="RUNNING", run_dir=str(run_dir), total_steps=5, active_agent_count=2))
        session.commit()

    personas = [
        {"agent_id": 1, "full_name": "Lễ tân A", "role_code": "BQL_RECEPTIONIST", "role_title": "Lễ tân", "group_type": "BQL", "home_zone": "LOBBY", "age": 29},
        {"agent_id": 2, "full_name": "Cư dân B", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A", "age": 35},
    ]
    hs_env = HumanStateEnv(
        personas=personas,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=42,
    )
    comm_env = UrbanCommAndIncidentEnv(
        project_name="Life Test",
        personas=personas,
        zones=zones,
        checkpoints=cps,
        bql_agent_ids=[1],
        resident_agent_ids=[2],
        events_log_path=str(events_path),
    )

    # 1. Daytime hunger increases / energy decays; self-care actions update SSOT deterministically
    e0 = hs_env._states[2]["energy"]
    h0 = hs_env._states[2]["hunger"]
    await hs_env.step(1800, datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc))
    assert hs_env._states[2]["energy"] < e0
    assert hs_env._states[2]["hunger"] > h0

    eat_res = await hs_env.perform_human_activity(agent_id=2, activity="eat", duration_minutes=30)
    assert eat_res["ok"] is True
    assert hs_env._states[2]["hunger"] < h0

    # Night sleep recovers energy
    e_before_sleep = hs_env._states[2]["energy"]
    await hs_env.step(1800, datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc))
    assert hs_env._states[2]["energy"] > e_before_sleep

    # 2. DEC-V3-08 OPT-08-B: force_life_state="DECEASED" or severe health loss caps at HOSPITALIZED
    hs_env.apply_external_impact(1, force_life_state="DECEASED", reason="Sự cố giả định")
    assert hs_env._states[1]["life_state"] == "HOSPITALIZED"
    hs_env.apply_external_impact(1, health_delta=-0.85, energy_delta=-0.60, reason="Chấn thương nặng")
    assert hs_env._states[1]["life_state"] == "HOSPITALIZED"

    life_file = json.loads((ag1_ws / "state" / "life.json").read_text(encoding="utf-8"))
    assert life_file["life_state"] == "HOSPITALIZED"
    assert life_file["allow_llm"] is False

    # 3. Env guards reject hospitalized agent tools & remove from active bql_contacts
    assert (await hs_env.perform_human_activity(agent_id=1, activity="rest"))["code"] == "LIFE_STATE_BLOCKED"
    assert (await comm_env.move_to_checkpoint(agent_id=1, checkpoint_key="CP_PARK"))["code"] == "LIFE_STATE_BLOCKED"
    assert (await comm_env.send_urban_message(agent_id=1, recipient_agent_id=2, content="test"))["code"] == "LIFE_STATE_BLOCKED"
    inbox2 = await comm_env.observe_urban_inbox(agent_id=2)
    assert all(c["agent_id"] != 1 for c in inbox2["bql_contacts"])

    # 4. PersonAgent.step() & PersonAgent.ask() execute 0 LLM calls when HOSPITALIZED
    store = AgentMemoryStore(ag1_ws, agent_id=1)
    store.ensure()

    async def _noop_async(*args, **kwargs):
        return []

    async def _dummy_llm(*args, **kwargs):
        return None

    mem_rt = PersonMemoryRuntime(
        agent_id=1,
        config=MemoryRuntimeConfig(enabled=True),
        get_model_name=lambda: "mock",
        dispatch_llm=_dummy_llm,
        logger=logging.getLogger("wave2_test"),
    )
    mem_rt._store = store

    p_agent = PersonAgent()
    p_agent._id = 1
    p_agent._step_count = 0
    p_agent._idle_skip_enabled = True
    p_agent._trace_sink = None
    p_agent._workspace_root = ag1_ws
    p_agent._profile = {"id": 1, "name": "Lê tân A"}
    p_agent._env = object()  # non-None dummy for ask()
    p_agent._initialized = True
    p_agent._memory_runtime = mem_rt
    react_calls = 0

    async def _fail_react(**kwargs):
        nonlocal react_calls
        react_calls += 1
        return "SHOULD_NOT_CALL_LLM"

    p_agent._ensure_initialized = lambda: _noop_async()  # type: ignore[method-assign]
    p_agent.trace_span = lambda *a, **kw: nullcontext(SimpleNamespace(attributes={}))  # type: ignore[method-assign]
    p_agent._refresh_visible_skills = lambda: None  # type: ignore[method-assign]
    p_agent.persist_agent_json = lambda **kwargs: None  # type: ignore[method-assign]
    p_agent.run_react_loop = _fail_react  # type: ignore[method-assign]

    step_out = await p_agent.step(300, datetime(2026, 11, 27, 11, 0, tzinfo=timezone.utc))
    ask_out = await p_agent.ask("Tình hình sảnh thế nào?")
    assert "[life-gate]" in step_out and "HOSPITALIZED" in step_out
    assert "Không thể phản hồi" in ask_out and "HOSPITALIZED" in ask_out
    assert react_calls == 0

    # 5. Persist workspace & verify /state exposes life_state + human_state
    await hs_env.to_workspace(run_dir / "env" / "HumanStateEnv")
    await comm_env.to_workspace(run_dir / "env" / "UrbanCommAndIncidentEnv")
    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        st_resp = client.get("/api/v1/urban-sim/projects/proj_life/runs/run_life/state")
        assert st_resp.status_code == 200
        by_aid = {row["agent_id"]: row for row in st_resp.json()["agent_statuses"]}
        assert by_aid[1]["life_state"] == "HOSPITALIZED"
        assert by_aid[1]["human_state"] is not None
        assert by_aid[2]["life_state"] == "ACTIVE"

    # 6. Recovery & automatic hospital discharge
    for step_k in range(10):
        await hs_env.step(3600, datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc) + timedelta(hours=step_k))
        if hs_env._states[1]["life_state"] == "ACTIVE":
            break
    assert hs_env._states[1]["life_state"] == "ACTIVE"
    ev_rows = [json.loads(ln) for ln in events_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert any(e.get("action") == "discharged_from_hospital" for e in ev_rows)


@pytest.mark.asyncio
async def test_wi_b5_and_wi_b6_curiosity_anti_teleport_and_occupation_skill_matcher(
    tmp_path: Path,
) -> None:
    """WI-B5 & WI-B6: curiosity walks via SpatialMovementEngine (no teleport) & data-driven skill matcher."""
    zones, cps = _sample_zones_and_cps()
    run_dir = tmp_path / "run_curio"
    ag1_state = run_dir / "agents" / "agent_0001" / "state"
    ag1_state.mkdir(parents=True, exist_ok=True)
    events_path = run_dir / "urban_events.jsonl"
    events_path.write_text("", encoding="utf-8")
    reset_seq_cache(events_path)

    env = UrbanCommAndIncidentEnv(
        project_name="Curio City",
        personas=[{"agent_id": 1, "full_name": "Chị Lan", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A", "age": 28}],
        zones=zones,
        checkpoints=cps,
        resident_agent_ids=[1],
        events_log_path=str(events_path),
        map_width_m=400.0,
        tick_seconds=60,
        run_seed=42,
    )
    env.t = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)

    # Normal curiosity exploration selects an unvisited checkpoint via SpatialMovementEngine (in_transit=True, polyline)
    res_cur = await env.explore_curious_location(agent_id=1, reason="Đi dạo xem khu đô thị")
    assert res_cur["ok"] is True
    assert res_cur["curiosity_target"] in {"CP_RECEPT", "CP_PARK", "CP_GYM", "CP_HOME_A"}
    assert len(res_cur["polyline"]) >= 2
    assert res_cur["eta_seconds"] > 0
    assert res_cur["in_transit"] is True

    # High stress blocks curiosity
    (ag1_state / "human_state.json").write_text(json.dumps({"life_state": "ACTIVE", "health": 0.9, "fatigue": 0.2, "stress": 0.92}), encoding="utf-8")
    res_stressed = await env.explore_curious_location(agent_id=1)
    assert res_stressed["ok"] is False and res_stressed["code"] == "TOO_STRESSED_TO_EXPLORE"

    # Data-driven Occupation / Demographic / Openness Skill Matcher + security invariant
    sec_skills = match_persona_system_skills(
        {"group_type": "BQL", "role_code": "SEC_STAFF", "role_title": "An ninh", "department": "An ninh", "software_access_enabled": False},
        traits={"age": 35, "occupation": "Nhân viên bảo vệ"},
        psych={"big_five": {"openness": 0.70}},
    )
    assert "env:UrbanCommAndIncidentEnv@security-patrol-ops-vn" in sec_skills
    assert "env:UrbanCommAndIncidentEnv@curiosity-explorer-vn" in sec_skills
    assert "env:UrbanCommAndIncidentEnv@elderly-wellness-care-vn" not in sec_skills

    elder_skills = match_persona_system_skills(
        {"group_type": "RESIDENT", "role_code": "RESIDENT", "role_title": "Cư dân", "software_access_enabled": True},
        traits={"age": 68, "occupation": "Hưu trí"},
        psych={"big_five": {"openness": 0.40}},
    )
    assert "env:UrbanCommAndIncidentEnv@elderly-wellness-care-vn" in elder_skills
    assert "env:UrbanCommAndIncidentEnv@security-patrol-ops-vn" not in elder_skills

    # Compile bundle includes HumanStateEnv & passes compile-time tool uniqueness check
    proj = UrbanSimProject(id="p_w2", slug="p_w2", name="Wave 2 Compile")
    per_sec = UrbanSimPersona(
        project_id="p_w2",
        agent_id=10,
        full_name="Anh Hùng",
        role_code="SEC_STAFF",
        role_title="Nhân viên An ninh",
        department="An ninh",
        group_type="BQL",
        software_access_enabled=False,
        home_zone="LOBBY",
        profile_traits_json=json.dumps({"age": 62, "occupation": "Bảo vệ"}),
        persona_psych_json=json.dumps(sample_persona_psych({"agent_id": 10, "group_type": "BQL", "role_code": "SEC_STAFF"}, seed=5)),
    )
    bundle = compile_run_from_db(
        project=proj,
        personas=[per_sec],
        atlas=None,
        zones=[UrbanSimZone(project_id="p_w2", zone_key="LOBBY", name="Sảnh", zone_type="LOBBY")],
        checkpoints=[UrbanSimCheckpoint(project_id="p_w2", checkpoint_key="CP_RECEPT", name="Lễ tân", x_pct=50.0, y_pct=50.0, zone_key="LOBBY")],
        run_dir=tmp_path / "compiled_w2",
        workspace_root=tmp_path,
    )
    cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
    mod_types = [m["module_type"] for m in cfg["env_modules"]]
    assert "UrbanCommAndIncidentEnv" in mod_types and "HumanStateEnv" in mod_types
    act_skills = cfg["agents"][0]["kwargs"]["default_activated_skill_ids"]
    assert "env:UrbanCommAndIncidentEnv@security-patrol-ops-vn" in act_skills
    assert "env:UrbanCommAndIncidentEnv@elderly-wellness-care-vn" in act_skills
    assert "env:DemegoWebPortalEnv@bql-qltn-ops-vn" not in act_skills

    RouterBase.validate_unique_tool_names(
        [UrbanCommAndIncidentEnv, HumanStateEnv, DemegoWebPortalEnv, EvidenceAtlasSupportEnv]
    )
