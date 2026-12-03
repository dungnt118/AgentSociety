"""L1 Verification Suite for Plan Rev-3: Zone-Stratified Occupancy, Event-Bound Standby ($0 Token), Single-Writer Phase Barrier, Replay Parity INV-H03 & Epicenter Occupancy Gate."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import yaml

import pytest
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimEventTemplate,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimVehicleFleet,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.playback import build_run_playback
from agentsociety2.backend.services.urban_sim.routine_compiler import (
    compile_persona_daily_routine,
    resolve_active_routine_slot,
)
from agentsociety2.backend.services.urban_sim.scenario_blueprint import (
    apply_blueprint_draft_atomic,
    build_scenario_blueprint_v2,
)
from agentsociety2.backend.services.urban_sim.seed_mulberrylane import ensure_mulberrylane_seed
from agentsociety2.backend.services.urban_sim.world_events import (
    ensure_default_event_templates,
    sync_event_template_standby_to_project,
)
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.physical_asset_env import PhysicalAssetEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.contrib.env.urban_spatial_engine import SpatialMovementEngine
from agentsociety2.contrib.env.world_event_env import WorldEventEnv
from agentsociety2.evaluation.shock_verification import evaluate_gate_epicenter_occupancy

TZ_VN = timezone(timedelta(hours=7))


def test_zone_stratified_routine_guarantees_morning_occupancy_across_20_seeds():
    """FND-R3-07 / AC-R3-03: >= 50% of residents per tower remain in home_zone at 08:12 across 20 seeds; EMERGENCY_STANDBY returns []."""
    zones = [
        {"zone_key": "TOWER_A", "zone_type": "TOWER"},
        {"zone_key": "LOBBY_MAIN", "zone_type": "LOBBY"},
        {"zone_key": "SEC_CONTROL", "zone_type": "SECURITY"},
    ]
    checkpoints = [
        {"checkpoint_key": "CP_POOL", "zone_key": "TOWER_A", "category": "amenity"},
        {"checkpoint_key": "CP_RECEP", "zone_key": "LOBBY_MAIN", "category": "service"},
    ]
    # Standby persona must NEVER receive a walking routine (FND-R3-01)
    assert compile_persona_daily_routine(
        {"agent_id": 101, "group_type": "EMERGENCY_STANDBY", "activation_mode": "standby_reserve", "home_zone": "SEC_CONTROL"},
        zones,
        checkpoints,
        seed=42,
    ) == []

    dt_0812 = datetime(2026, 6, 15, 8, 12, tzinfo=TZ_VN)
    for seed in range(1, 21):
        in_home = 0
        n_res = 6
        for rank in range(n_res):
            routine = compile_persona_daily_routine(
                {"agent_id": 12 + rank, "group_type": "RESIDENT", "role_code": "RESIDENT", "home_zone": "TOWER_A"},
                zones,
                checkpoints,
                seed=seed,
                zone_peer_rank=rank,
                zone_peer_count=n_res,
            )
            slot = resolve_active_routine_slot(routine, dt_0812)
            assert slot is not None
            if slot["target_zone"] == "TOWER_A":
                in_home += 1
        assert in_home >= 3, f"Seed {seed}: expected >= 3/6 residents in TOWER_A at 08:12, got {in_home}"


def test_mulberrylane_seed_idempotent_standby_sync_and_blueprint_roundtrip(tmp_path: Path):
    """AC-R3-03 & AC-R3-05 & FND-R3-08: Expanded residents (TOWER_A >= 6), idempotent sync-standby & .aspack.zip v2 round-trip."""
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    init_urban_sim_db(ws)
    proj = ensure_mulberrylane_seed(ws)
    engine = get_engine(ws)

    with Session(engine) as session:
        personas = list(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id)).all())
        residents_tower_a = [p for p in personas if p.group_type == "RESIDENT" and p.home_zone == "TOWER_A"]
        assert len(residents_tower_a) >= 6, f"Expected >= 6 residents in TOWER_A, got {len(residents_tower_a)}"
        # No tower should have 0 residents
        for tk in ("TOWER_A", "TOWER_B", "TOWER_C", "TOWER_D", "TOWER_E"):
            cnt = sum(1 for p in personas if p.group_type == "RESIDENT" and p.home_zone == tk)
            assert cnt >= 2, f"Tower {tk} should have >= 2 residents, got {cnt}"

        tpls = ensure_default_event_templates(session, proj.id)
        gas_tpl = next(t for t in tpls if t.template_key == "gas_explosion")
        # Idempotent sync twice -> must NOT duplicate personas or vehicles!
        res1 = sync_event_template_standby_to_project(session, proj.id, gas_tpl)
        session.commit()
        count_after_1 = len(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id, UrbanSimPersona.activation_mode == "standby_reserve")).all())
        veh_after_1 = len(session.exec(select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == proj.id, UrbanSimVehicleFleet.standby_only == True)).all())  # noqa: E712

        res2 = sync_event_template_standby_to_project(session, proj.id, gas_tpl)
        session.commit()
        count_after_2 = len(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id, UrbanSimPersona.activation_mode == "standby_reserve")).all())
        veh_after_2 = len(session.exec(select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == proj.id, UrbanSimVehicleFleet.standby_only == True)).all())  # noqa: E712

        assert count_after_1 >= 4
        assert veh_after_1 >= 2
        assert count_after_2 == count_after_1, f"Duplicate standby personas on 2nd sync: {res1} vs {res2}"
        assert veh_after_2 == veh_after_1, "Duplicate standby vehicles on 2nd sync"

        # Blueprint v2 export/import round-trip preserves standby fields & vehicle_subtype
        bp = build_scenario_blueprint_v2(session, proj.id)
        assert bp["schema_version"] == "scenario_blueprint_v2"
        sb_personas = [p for p in bp["personas"] if p.get("activation_mode") == "standby_reserve"]
        assert len(sb_personas) == count_after_1
        sb_vehs = [v for v in bp["vehicles"] if v.get("standby_only")]
        assert any(v.get("vehicle_subtype") == "fire_truck" for v in sb_vehs)
        gas_bp = next(et for et in bp["event_templates"] if et["template_key"] == "gas_explosion")
        assert len(gas_bp.get("standby_roster") or []) >= 2

        apply_blueprint_draft_atomic(session, proj.id, bp, merge_mode="replace", expected_version=proj.blueprint_version)
        session.commit()
        count_after_rt = len(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id, UrbanSimPersona.activation_mode == "standby_reserve")).all())
        assert count_after_rt == count_after_1


def test_compiler_preserves_standby_in_pilot_mode_and_starts_dormant(tmp_path: Path):
    """FND-R3-01 / DEC-R3-01=1A: pilot_mode=True keeps standby_reserve, starts them DORMANT_STANDBY, excludes from pre-shift survey."""
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    init_urban_sim_db(ws)
    proj = ensure_mulberrylane_seed(ws)
    engine = get_engine(ws)
    run_dir = tmp_path / "run_pilot"

    with Session(engine) as session:
        proj_db = session.get(UrbanSimProject, proj.id)
        assert proj_db is not None
        proj_db.pilot_mode = True
        session.add(proj_db)
        session.commit()
        personas = list(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id)).all())
        zones = list(session.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == proj.id)).all())
        bundle = compile_run_from_db(
            project=proj_db,
            personas=personas,
            atlas=None,
            zones=zones,
            run_seed=42,
            run_dir=run_dir,
            workspace_root=ws,
            session=session,
        )
        act_snap = json.loads((run_dir / "state" / "standby_activations.json").read_text(encoding="utf-8"))
        assert len(act_snap["agents"]) >= 4
        assert all(v["status"] == "DORMANT_STANDBY" for v in act_snap["agents"].values())
        # regular_active count excludes standby
        assert bundle.active_agent_count < len(personas)
        # Pre-shift questionnaire excludes dormant standby agents
        steps_doc = yaml.safe_load(bundle.steps_path.read_text(encoding="utf-8"))
        steps_cfg = steps_doc.get("steps", []) if isinstance(steps_doc, dict) else steps_doc
        standby_ids = {int(k) for k in act_snap["agents"]}
        for st in steps_cfg:
            if st.get("type") == "questionnaire":
                assert not standby_ids.intersection(set(st.get("target_agent_ids") or []))


def test_standby_fsm_single_writer_mitigation_medical_ipc_blocked_zone_and_replay_parity(tmp_path: Path):
    """FND-R3-02/03/04/10: Hybrid dispatch, allow_blocked_destination, ACL A4, mitigation_ledger, medical IPC, FSM stand-down & Replay Parity."""
    run_dir = tmp_path / "run_fsm"
    (run_dir / "state").mkdir(parents=True, exist_ok=True)
    ev_log = run_dir / "urban_events.jsonl"

    zones = [
        {"zone_key": "SEC_CONTROL", "name": "Cổng An ninh", "zone_type": "SECURITY", "center_x_pct": 17.0, "center_y_pct": 81.5},
        {"zone_key": "TOWER_A", "name": "Zen Tower ZA", "zone_type": "TOWER", "center_x_pct": 44.0, "center_y_pct": 51.5},
    ]
    personas = [
        {"agent_id": 1, "full_name": "Giám đốc", "role_code": "BQL_DIRECTOR", "role_title": "GĐ", "group_type": "BQL", "home_zone": "SEC_CONTROL"},
        {"agent_id": 12, "full_name": "Bà Thúy", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"},
        {"agent_id": 101, "full_name": "Đội trưởng PCCC", "role_code": "RESPONDER_FIREFIGHTER", "role_title": "PCCC", "group_type": "EMERGENCY_STANDBY", "activation_mode": "standby_reserve", "home_zone": "SEC_CONTROL"},
        {"agent_id": 102, "full_name": "Bác sĩ 115", "role_code": "RESPONDER_DOCTOR", "role_title": "Bác sĩ", "group_type": "EMERGENCY_STANDBY", "activation_mode": "standby_reserve", "home_zone": "SEC_CONTROL"},
    ]
    standby_roster = [
        {"agent_id": 101, "unit_key": "pccc_fire_squad_1", "category": "fire_rescue", "bound_event_templates": ["gas_explosion"], "entry_zone": "SEC_CONTROL", "vehicle_code": "VEH-FIRE-114", "dispatch_trigger": "hybrid", "min_severity": 0.70, "dispatch_delay_ticks": 1, "hazard_mitigation_rate": 0.50, "cooldown_ticks": 1},
        {"agent_id": 102, "unit_key": "med_ems_squad_1", "category": "medical", "bound_event_templates": ["gas_explosion"], "entry_zone": "SEC_CONTROL", "vehicle_code": "VEH-EMS-115", "dispatch_trigger": "hybrid", "min_severity": 0.70, "dispatch_delay_ticks": 1, "hazard_mitigation_rate": 0.05, "cooldown_ticks": 1},
    ]
    vehicles = [
        {"vehicle_code": "VEH-FIRE-114", "asset_key": "fire_engine_truck", "name": "Xe cứu hỏa", "vehicle_type": "emergency", "vehicle_subtype": "fire_truck", "standby_only": True, "icon_emoji": "🚒", "zone_key": "SEC_CONTROL", "x_pct": 17.0, "y_pct": 81.5, "speed_mps": 14.0, "status": "STANDBY_OFFMAP"},
        {"vehicle_code": "VEH-EMS-115", "asset_key": "emergency_ambulance_van", "name": "Xe cứu thương", "vehicle_type": "emergency", "vehicle_subtype": "ambulance", "standby_only": True, "icon_emoji": "🚑", "zone_key": "SEC_CONTROL", "x_pct": 17.0, "y_pct": 81.5, "speed_mps": 13.0, "status": "STANDBY_OFFMAP"},
    ]

    w_env = WorldEventEnv(zones=zones, personas=personas, bql_agent_ids=[1], standby_roster=standby_roster, events_log_path=str(ev_log), run_dir=str(run_dir), start_sim_time="2026-06-15T08:00:00+07:00")
    p_env = PhysicalAssetEnv(vehicles=vehicles, personas=personas, events_log_path=str(ev_log), run_dir=str(run_dir))
    h_env = HumanStateEnv(personas=personas, events_log_path=str(ev_log), run_dir=str(run_dir))
    s_env = SocialFabricEnv(personas=personas, zones=zones, events_log_path=str(ev_log), run_dir=str(run_dir))

    # Standby must be excluded from resident neighbor graph (FND-R3-01)
    assert 101 not in s_env._relationships
    assert 102 not in s_env._relationships

    # SpatialMovementEngine allows blocked destination ONLY when allow_blocked_destination=True (FND-R3-03)
    spatial = SpatialMovementEngine(
        zones={z["zone_key"]: z for z in zones},
        checkpoints={},
        personas={int(p["agent_id"]): p for p in personas},
    )
    spatial.set_blocked_locations(blocked_zones={"TOWER_A"})
    trapped_res = spatial.start_move(agent_id=12, current_pos={"zone_key": "SEC_CONTROL", "x_pct": 17.0, "y_pct": 81.5}, target_zone="TOWER_A", target_xy=(44.0, 51.5), allow_blocked_destination=False)
    assert trapped_res.get("code") == "TRAPPED"
    allowed_res = spatial.start_move(agent_id=101, current_pos={"zone_key": "SEC_CONTROL", "x_pct": 17.0, "y_pct": 81.5}, target_zone="TOWER_A", target_xy=(44.0, 51.5), allow_blocked_destination=True, travel_mode="emergency")
    assert allowed_res.get("ok") is True

    async def _run_sim():
        t0 = datetime(2026, 6, 15, 8, 0, tzinfo=TZ_VN)
        # Step 1: Normal ops -> standby stays DORMANT_STANDBY & vehicles STANDBY_OFFMAP
        await w_env.step(300, t0)
        await p_env.step(300, t0)
        await h_env.step(300, t0)
        assert w_env._standby_activations["101"]["status"] == "DORMANT_STANDBY"
        assert p_env._vehicles["VEH-FIRE-114"]["lifecycle_status"] == "STANDBY_OFFMAP"

        # Resident ACL check: non-responder cannot call deploy_emergency_response (A4 / FND-R3-10)
        denied = await w_env.deploy_emergency_response(agent_id=12, action_type="suppress_fire", target_zone="TOWER_A")
        assert denied["ok"] is False and denied["code"] == "ACL_DENIED"

        # Step 2: Inject gas_explosion + BQL calls 114/115 -> immediate DISPATCHED + vehicles EN_ROUTE -> ON_SCENE
        w_env._activate_event_instance(
            event_id="ev_fire_1",
            template_key="gas_explosion",
            name="Cháy nổ ZA",
            target_zones=["TOWER_A"],
            target_checkpoints=[],
            severity=0.90,
            phases=[{"phase_name": "peak", "duration_minutes": 30, "hazard_level": 0.90, "health_loss_per_hour": 0.20, "stress_gain_per_hour": 0.40, "fatigue_gain_per_hour": 0.15, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Tiếng nổ lớn"}],
            source="manual_inject",
        )
        call_res = await w_env.call_emergency_services(agent_id=1, service_type="fire", zone_key="TOWER_A", reason="Cháy nổ tại TOWER_A")
        assert call_res["ok"] is True
        await w_env.step(300, t0 + timedelta(minutes=5))
        await p_env.step(300, t0 + timedelta(minutes=5))
        await h_env.step(300, t0 + timedelta(minutes=5))
        assert w_env._standby_activations["101"]["status"] == "DISPATCHED"
        assert w_env._standby_activations["102"]["status"] == "DISPATCHED"
        assert p_env._vehicles["VEH-FIRE-114"]["lifecycle_status"] == "ON_SCENE"
        assert p_env._vehicles["VEH-FIRE-114"]["zone_key"] == "TOWER_A"

        # Step 3: Responders transition to ON_SCENE, deploy fire suppression & medical triage
        await w_env.step(300, t0 + timedelta(minutes=10))
        assert w_env._standby_activations["101"]["status"] == "ON_SCENE"
        assert w_env._standby_activations["102"]["status"] == "ON_SCENE"

        # Reduce resident health/stress first to verify medical triage restores it
        h_env._states[12]["health"] = 0.70
        h_env._states[12]["stress"] = 0.80
        fire_res = await w_env.deploy_emergency_response(agent_id=101, action_type="suppress_fire", target_zone="TOWER_A", event_id="ev_fire_1")
        med_res = await w_env.deploy_emergency_response(agent_id=102, action_type="medical_triage", target_zone="TOWER_A", event_id="ev_fire_1")
        assert fire_res["ok"] is True and med_res["ok"] is True

        # Step 4: Mitigation applied persistently (0.90 -> 0.50) & medical aid restores resident health/stress
        await w_env.step(300, t0 + timedelta(minutes=15))
        await p_env.step(300, t0 + timedelta(minutes=15))
        await h_env.step(300, t0 + timedelta(minutes=15))
        assert w_env._zone_hazards["TOWER_A"]["hazard_level"] <= 0.55
        assert h_env._states[12]["health"] > 0.70
        assert h_env._states[12]["stress"] < 0.80

        # Step 5: Second fire suppression contains fire (<= 0.05) -> STANDING_DOWN -> Step 6: DORMANT_STANDBY + vehicle STANDBY_OFFMAP
        await w_env.deploy_emergency_response(agent_id=101, action_type="suppress_fire", target_zone="TOWER_A", event_id="ev_fire_1")
        await w_env.step(300, t0 + timedelta(minutes=20))
        assert "ev_fire_1" in w_env._contained_event_ids
        await w_env.step(300, t0 + timedelta(minutes=25))
        assert w_env._standby_activations["101"]["status"] == "STANDING_DOWN"
        await w_env.step(300, t0 + timedelta(minutes=30))
        await p_env.step(300, t0 + timedelta(minutes=30))
        assert w_env._standby_activations["101"]["status"] == "DORMANT_STANDBY"
        assert p_env._vehicles["VEH-FIRE-114"]["lifecycle_status"] == "STANDBY_OFFMAP"

        # Verify per-tick history files exist for Replay Parity (INV-H03 / FND-R3-02)
        sb_lines = (run_dir / "state" / "standby_history.jsonl").read_text(encoding="utf-8").strip().splitlines()
        pa_lines = (run_dir / "state" / "physical_assets_history.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(sb_lines) >= 5 and len(pa_lines) >= 4
        # Tick 1 history must show DORMANT_STANDBY & STANDBY_OFFMAP!
        assert json.loads(sb_lines[0])["agents"]["101"]["status"] == "DORMANT_STANDBY"
        assert json.loads(pa_lines[0])["vehicles"]["VEH-FIRE-114"]["lifecycle_status"] == "STANDBY_OFFMAP"

    asyncio.run(_run_sim())


def test_epicenter_occupancy_gate_readonly_at_inject_step(tmp_path: Path):
    """FND-R3-09 / AC-R3-04: Reconstructs positions AT inject_step (0-byte read-only); doesn't false-fail after evacuation."""
    rdir = tmp_path / "run_occ"
    (rdir / "init").mkdir(parents=True, exist_ok=True)
    (rdir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "env_modules": [
                    {
                        "module_type": "WorldEventEnv",
                        "kwargs": {
                            "personas": [
                                {"agent_id": 12, "group_type": "RESIDENT", "home_zone": "TOWER_A"},
                                {"agent_id": 101, "group_type": "EMERGENCY_STANDBY", "activation_mode": "standby_reserve", "home_zone": "TOWER_A"},
                            ]
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (rdir / "init" / "digital_map_snapshot.json").write_text(
        json.dumps({"zones": [{"zone_key": "TOWER_A", "zone_type": "TOWER"}, {"zone_key": "TECH_ROOM", "zone_type": "TECHNICAL"}]}),
        encoding="utf-8",
    )
    # Resident 12 is in TOWER_A when shock hits at seq=2, then evacuates to LOBBY_MAIN at seq=3!
    (rdir / "urban_events.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"seq": 2, "stream": "WORLD", "action": "world_event_injected", "details": {"target_zones": ["TOWER_A"]}}),
                json.dumps({"seq": 3, "stream": "MOVE", "agent_id": 12, "action": "move_to_zone", "details": {"zone_key": "LOBBY_MAIN"}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    files_before = sorted(p.name for p in rdir.rglob("*"))
    res = evaluate_gate_epicenter_occupancy(rdir)
    files_after = sorted(p.name for p in rdir.rglob("*"))
    assert files_before == files_after  # 0-byte read-only INV-H06
    assert res["status"] == "PASS" and res["in_zone_residents"] == 1
