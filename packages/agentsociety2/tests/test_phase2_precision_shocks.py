"""Phase 2 Verification Tests: 4-Tier Precision Shocks, FND-01 Zero-Telepathy, 5-Gate Verification, Progressive Lab Memory & CLI (TC-04..TC-06, TC-08)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlmodel import Session

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.progressive_lab_memory import (
    FORCED_LAB_CALIBRATION_LABEL,
    generate_synthetic_lab_records,
    ingest_lab_memory_note,
    list_lab_memory,
    purge_project_lab_memory,
)
from agentsociety2.backend.services.urban_sim.world_events import enqueue_event_command
from agentsociety2.contrib.env.physical_asset_env import PhysicalAssetEnv
from agentsociety2.contrib.env.world_event_env import WorldEventEnv
from agentsociety2.evaluation.cli import run_verify_shock_cli
from agentsociety2.evaluation.shock_verification import verify_shock_run
from agentsociety2.society.whisper import list_whisper_events


# ==================== TC-04: 4-Tier Precision Injection & FND-01 Zero-Telepathy ====================


@pytest.mark.asyncio
async def test_tc04_four_tier_injection_zero_telepathy_and_domino(tmp_path: Path):
    """Verify FND-01 Zero-Telepathy sensory filter, FND-02 asset damage IPC, Tier 3 targeted whisper & Tier 4 Domino."""
    run_dir = tmp_path / "run_p2"
    (run_dir / "state").mkdir(parents=True, exist_ok=True)

    zones = [
        {"zone_key": "SEC_CONTROL", "name": "Hầm B1", "zone_type": "SECURITY", "center_x_pct": 15.0, "center_y_pct": 80.0},
        {"zone_key": "TOWER_E", "name": "Tháp E", "zone_type": "TOWER", "center_x_pct": 85.0, "center_y_pct": 15.0},
    ]
    personas = [
        {"agent_id": 1, "full_name": "Bảo vệ Nam", "role_code": "SEC_LEAD", "role_title": "Trưởng an ninh", "group_type": "BQL", "home_zone": "SEC_CONTROL"},
        {"agent_id": 2, "full_name": "Cư dân Lan", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_E"},
        {"agent_id": 3, "full_name": "Kỹ sư Minh", "role_code": "ENG_LEAD", "role_title": "Trưởng kỹ thuật", "group_type": "BQL", "home_zone": "TOWER_E"},
    ]
    # Write agent_positions.json with exact (x_pct, y_pct, floor, zone_key)
    (run_dir / "state" / "agent_positions.json").write_text(
        json.dumps(
            {
                "1": {"zone_key": "SEC_CONTROL", "x_pct": 14.0, "y_pct": 78.0, "floor": -1},
                "2": {"zone_key": "TOWER_E", "x_pct": 85.0, "y_pct": 15.0, "floor": 0},
                "3": {"zone_key": "TOWER_E", "x_pct": 84.0, "y_pct": 16.0, "floor": 0},
            }
        ),
        encoding="utf-8",
    )

    phys_env = PhysicalAssetEnv(
        placed_assets=[
            {
                "asset_code": "AST-BARRIER-B1",
                "asset_key": "parking_barrier_auto",
                "name": "Barie Hầm B1",
                "category": "infrastructure",
                "zone_key": "SEC_CONTROL",
                "x_pct": 12.0,
                "y_pct": 76.0,
                "floor": -1,
                "portable": False,
                "queue_capacity": 4,
            }
        ],
        personas=personas,
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_dir=str(run_dir),
        run_seed=42,
    )
    world_env = WorldEventEnv(
        zones=zones,
        personas=personas,
        bql_agent_ids=[1, 3],
        run_seed=42,
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_dir=str(run_dir),
    )

    t0 = datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc)
    await world_env.init(t0)

    # Enqueue Tier 2 point/asset shock + Tier 4 Domino rule
    enqueue_event_command(
        run_dir,
        {
            "command_id": "cmd_p2_tier2",
            "injection_tier": "point_asset",
            "template_key": "flood_basement_b1",
            "target_zones": ["SEC_CONTROL"],
            "target_x_pct": 12.0,
            "target_y_pct": 76.0,
            "target_floor": -1,
            "target_asset_code": "AST-BARRIER-B1",
            "asset_damage_delta": 100.0,
            "asset_force_status": "BROKEN",
            "sensory_profile": {
                "sight_radius_pct": 15.0,
                "hearing_radius_pct": 20.0,
                "smell_radius_pct": 15.0,
                "digital_broadcast": False,
                "same_floor_only_sight": True,
            },
            "domino_rules": [
                {
                    "delay_minutes": 10,
                    "condition_asset_status": "BROKEN",
                    "condition_asset_code": "AST-BARRIER-B1",
                    "spawn_template_key": "power_water_outage",
                    "target_zones": ["TOWER_E"],
                }
            ],
            "severity": 0.9,
        },
    )

    # Step 1 (t0 + 5m): WorldEventEnv activates shock & writes asset_damage_commands.json
    t1 = t0 + timedelta(minutes=5)
    await world_env.step(300, t1)
    await phys_env.step(300, t1)

    # Asset must now be BROKEN (FND-02 IPC)
    assert phys_env._assets["AST-BARRIER-B1"]["status"] == "BROKEN"

    # Nearby agent 1 (floor -1, distance ~2.8%) MUST sense the shock
    obs_near = await world_env.observe_world_events(1)
    assert obs_near["ok"] is True
    assert len(obs_near["sensed_events"]) == 1
    assert obs_near["sensed_events"][0]["channel"] == "sight"
    assert obs_near["local_hazard"] is not None

    # Distant agent 2 (floor 0, TOWER_E, distance > 90%) MUST NOT experience telepathy (FND-01 / INV-P02)
    obs_far = await world_env.observe_world_events(2)
    assert obs_far["ok"] is True
    assert obs_far["local_hazard"] is None
    assert obs_far["nearby_severe_hazards"] == []
    assert obs_far["blocked_zones"] == []
    assert obs_far["closed_checkpoints"] == []
    assert obs_far["sensed_events"] == []

    # After BQL issues official warning to TOWER_E, distant agent 2 NOW receives warning
    warn = await world_env.issue_official_warning(1, ["TOWER_E"], "Hầm B1 đang ngập và hỏng barie, cư dân chú ý.")
    assert warn["ok"] is True
    obs_far_after = await world_env.observe_world_events(2)
    assert len(obs_far_after["official_warnings"]) == 1

    # Tier 3: Targeted predicate whisper (only role_code == ENG_LEAD -> agent 3)
    enqueue_event_command(
        run_dir,
        {
            "command_id": "cmd_p2_tier3",
            "injection_tier": "agent_group",
            "template_key": "power_water_outage",
            "target_zones": ["TOWER_E"],
            "target_predicate": {"role_code": "ENG_LEAD"},
            "whisper_thought": "Bạn nhận thấy đồng hồ áp lực tủ điện nhấp nháy bất thường.",
        },
    )
    # Step 2 (t0 + 20m): triggers Tier 3 targeted whisper AND Tier 4 Domino (delay 10m + AST-BARRIER-B1 BROKEN)
    t2 = t0 + timedelta(minutes=20)
    await world_env.step(900, t2)

    whispers = list_whisper_events(run_dir)
    assert [w["agent_id"] for w in whispers] == [3]  # strictly matched ENG_LEAD only

    ev_lines = [json.loads(l) for l in (run_dir / "urban_events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert any(e.get("action") == "world_event_domino_triggered" for e in ev_lines)


# ==================== TC-05 & TC-08: 5-Gate Shock Verification & CLI ====================


def test_tc05_and_tc08_five_gate_verification_readonly_and_cli(tmp_path: Path):
    """Verify all 5 gates in shock_verification.py, llm_role span (INV-H06), 0-byte mutation (INV-H07) & CLI."""
    base_dir = tmp_path / "run_baseline"
    shock_dir = tmp_path / "run_shock"
    for d in (base_dir, shock_dir):
        (d / "state").mkdir(parents=True, exist_ok=True)
        (d / "artifacts").mkdir(parents=True, exist_ok=True)

    # Identical pre-shock events (step_idx=0)
    pre_events = [
        {"seq": 1, "step_idx": 0, "stream": "COMM", "agent_id": 1, "action": "observe_urban_inbox", "ok": True, "summary": "Kiểm tra hộp thư"},
        {"seq": 2, "step_idx": 0, "stream": "COMM", "agent_id": 2, "action": "move_to_zone", "ok": True, "summary": "Di chuyển tới sảnh"},
    ]
    base_post = [
        {"seq": 3, "step_idx": 1, "stream": "COMM", "agent_id": 1, "action": "observe_urban_inbox", "ok": True, "summary": "Bình thường"},
    ]
    shock_post = [
        {
            "seq": 3,
            "step_idx": 1,
            "stream": "WORLD",
            "agent_id": None,
            "action": "world_event_injected",
            "ok": True,
            "summary": "Ngập hầm B1",
            "details": {
                "event_id": "inj_01",
                "template_key": "flood_basement_b1",
                "target_zones": ["SEC_CONTROL"],
                "target_x_pct": 12.0,
                "target_y_pct": 76.0,
                "target_floor": -1,
                "sensory_profile": {"sight_radius_pct": 15.0, "hearing_radius_pct": 20.0, "digital_broadcast": False},
            },
        },
        {"seq": 4, "step_idx": 1, "stream": "ASSET", "agent_id": 1, "action": "checkout_asset_tool", "ok": True, "summary": "Lấy máy bơm", "details": {"asset_code": "AST-FLOODPUMP-01"}},
        {"seq": 5, "step_idx": 1, "stream": "INCIDENT", "agent_id": 1, "action": "manage_incident", "ok": True, "summary": "Xử lý xong ngập", "details": {"status": "RESOLVED", "title": "Rò rỉ nước hầm B1"}},
        {"seq": 6, "step_idx": 1, "stream": "HUMAN", "agent_id": 2, "action": "asset_queue_wait_stress", "ok": True, "summary": "Căng thẳng cao", "details": {"stress_delta": 0.25, "neuroticism": 0.85}},
        {"seq": 7, "step_idx": 1, "stream": "HUMAN", "agent_id": 3, "action": "asset_queue_wait_stress", "ok": True, "summary": "Căng thẳng cao", "details": {"stress_delta": 0.28, "neuroticism": 0.90}},
        {"seq": 8, "step_idx": 1, "stream": "HUMAN", "agent_id": 4, "action": "asset_queue_wait_stress", "ok": True, "summary": "Căng thẳng cao", "details": {"stress_delta": 0.26, "neuroticism": 0.80}},
        {"seq": 9, "step_idx": 1, "stream": "HUMAN", "agent_id": 8, "action": "asset_queue_wait_stress", "ok": True, "summary": "Căng thẳng cao", "details": {"stress_delta": 0.29, "neuroticism": 0.88}},
        {"seq": 10, "step_idx": 1, "stream": "HUMAN", "agent_id": 5, "action": "observe_human_state", "ok": True, "summary": "Bình tĩnh", "details": {"stress_delta": 0.02, "neuroticism": 0.15}},
        {"seq": 11, "step_idx": 1, "stream": "HUMAN", "agent_id": 6, "action": "observe_human_state", "ok": True, "summary": "Bình tĩnh", "details": {"stress_delta": 0.03, "neuroticism": 0.20}},
        {"seq": 12, "step_idx": 1, "stream": "HUMAN", "agent_id": 7, "action": "observe_human_state", "ok": True, "summary": "Bình tĩnh", "details": {"stress_delta": 0.01, "neuroticism": 0.10}},
        {"seq": 13, "step_idx": 1, "stream": "HUMAN", "agent_id": 9, "action": "observe_human_state", "ok": True, "summary": "Bình tĩnh", "details": {"stress_delta": 0.02, "neuroticism": 0.12}},
    ]

    (base_dir / "urban_events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in (pre_events + base_post)) + "\n", encoding="utf-8")
    (shock_dir / "urban_events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in (pre_events + shock_post)) + "\n", encoding="utf-8")
    (shock_dir / "state" / "agent_positions.json").write_text(
        json.dumps({"1": {"zone_key": "SEC_CONTROL", "x_pct": 14.0, "y_pct": 78.0, "floor": -1}, "5": {"zone_key": "TOWER_E", "x_pct": 85.0, "y_pct": 15.0, "floor": 0}}),
        encoding="utf-8",
    )
    (shock_dir / "artifacts" / "llm_spans.jsonl").write_text(
        json.dumps({"span_id": "sp1", "llm_role": "behavior_gpu"}) + "\n" + json.dumps({"span_id": "sp2", "llm_role": "tool_cpu"}) + "\n",
        encoding="utf-8",
    )

    # Snapshot directory mtimes/sizes before verify to assert 0-byte mutation (INV-H07)
    before_files = {str(p): p.stat().st_size for p in sorted(shock_dir.rglob("*")) if p.is_file()}
    report = verify_shock_run(shock_dir, baseline_run_dir=base_dir, inject_step=1, k_bootstrap=12)
    after_files = {str(p): p.stat().st_size for p in sorted(shock_dir.rglob("*")) if p.is_file()}
    assert before_files == after_files

    assert report["calibration_label"] == "UNVERIFIED_EXPLORATORY"
    assert report["overall_status"] == "PASS"
    gates_by_id = {g["gate"]: g for g in report["gates"]}
    assert gates_by_id["G1_ZERO_TELEPATHY"]["passed"] is True
    assert gates_by_id["G2_HETEROGENEITY"]["passed"] is True
    assert gates_by_id["G2_HETEROGENEITY"]["p_value"] < 0.05
    assert gates_by_id["G3_PHYSICAL_GROUNDING_CASCADE"]["passed"] is True
    assert gates_by_id["G3_PHYSICAL_GROUNDING_CASCADE"]["llm_role_span_coverage"] == 1.0
    assert gates_by_id["G4_MATCHED_SEED_AB"]["passed"] is True
    assert gates_by_id["G4_MATCHED_SEED_AB"]["pre_shock_parity"] == 1.0
    assert gates_by_id["G5_MULTISEED_BOOTSTRAP"]["k_bootstrap"] == 12
    assert gates_by_id["G5_MULTISEED_BOOTSTRAP"]["regime"] in {"CONVERGENT", "DIVERGENT"}

    # CLI check (TC-08)
    out_j = tmp_path / "cli_out" / "shock.json"
    out_h = tmp_path / "cli_out" / "shock.html"
    rc = run_verify_shock_cli([str(shock_dir), "--baseline-run-dir", str(base_dir), "--k-bootstrap", "10", "--output-json", str(out_j), "--output-html", str(out_h)])
    assert rc == 0
    assert out_j.is_file() and out_h.is_file()
    assert "UNVERIFIED_EXPLORATORY" in out_h.read_text(encoding="utf-8")


# ==================== TC-06: Progressive Lab Memory, PII Scrub, LRU Quota & Cascade Delete ====================


def test_tc06_progressive_lab_memory_lru_quota_and_cascade_delete(tmp_path: Path):
    """Verify UNVERIFIED_EXPLORATORY enforcement (INV-H05), PII scrub (INV-H07), LRU cap & cascade delete (FND-08)."""
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = UrbanSimProject(slug="lab-mem-test", name="Lab Mem Test")
        session.add(proj)
        session.flush()
        session.add(UrbanSimZone(project_id=proj.id, zone_key="Z1", name="Sảnh chính", zone_type="LOBBY"))
        session.flush()

        # PII scrubbing & forced calibration label
        res = ingest_lab_memory_note(
            session,
            proj.id,
            content="Cư dân SĐT 0912345678 email test@example.vn CCCD 012345678901 báo kẹt thang máy.",
            topic="elevator",
            max_records=5,
        )
        assert res["record"]["calibration_label"] == FORCED_LAB_CALIBRATION_LABEL
        assert "0912345678" not in res["record"]["content"]
        assert "test@example.vn" not in res["record"]["content"]
        assert "012345678901" not in res["record"]["content"]

        # Generate 6 synthetic records with LRU cap = 5 -> total must stay <= 5 and evict >= 2
        gen = generate_synthetic_lab_records(session, proj.id, seed=42, count=6, max_records=5)
        assert gen["calibration_label"] == FORCED_LAB_CALIBRATION_LABEL
        assert gen["evicted_count"] >= 2
        listed = list_lab_memory(session, proj.id)
        assert listed["total_count"] == 5
        assert all(it["calibration_label"] == FORCED_LAB_CALIBRATION_LABEL for it in listed["items"])

        # Cascade delete (FND-08)
        purged = purge_project_lab_memory(session, proj.id)
        assert purged == 5
        assert list_lab_memory(session, proj.id)["total_count"] == 0
