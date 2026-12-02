"""Phase 1 Verification Tests: Physical Assets, Domain Packs, Multi-Modal Spatial Engine & Prompt Cache (TC-01..TC-03, TC-08)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.compiler import build_urban_sim_base_rules
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAssetDefinition,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimVehicleFleet,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.domain_packs import (
    apply_domain_pack_to_project,
    ensure_builtin_domain_packs,
    list_domain_packs,
)
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.physical_asset_env import PhysicalAssetEnv
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.contrib.env.urban_spatial_engine import SpatialMovementEngine
from agentsociety2.contrib.env.world_event_env import WorldEventEnv
from agentsociety2.env.router_base import RouterBase


# ==================== TC-01: Idempotent Migration & Pluggable Domain Packs ====================


def test_tc01_idempotent_legacy_db_migration_and_domain_pack(tmp_path: Path):
    """Verify idempotent migration on legacy SQLite DB (FND-06) + 36-item Domain Pack + zero-hardcode apply."""
    db_dir = tmp_path / ".agentsociety"
    db_dir.mkdir(parents=True, exist_ok=True)
    db_file = db_dir / "urban_sim.db"

    # Simulate legacy DB missing domain_pack_key, enable_physical_assets, blueprint_version
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE urban_sim_projects (
            id TEXT PRIMARY KEY,
            slug TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            default_portal_url TEXT NOT NULL DEFAULT '',
            router_type TEXT NOT NULL DEFAULT 'react',
            num_steps INTEGER NOT NULL DEFAULT 8,
            tick_seconds INTEGER NOT NULL DEFAULT 900,
            start_time_iso TEXT NOT NULL DEFAULT '2026-06-15T08:00:00+07:00',
            max_react_turns INTEGER NOT NULL DEFAULT 6,
            max_cost_usd_per_run REAL NOT NULL DEFAULT 5.0,
            pilot_mode INTEGER NOT NULL DEFAULT 1,
            zone_map_image_rel TEXT,
            created_at TEXT NOT NULL DEFAULT '2026-06-15T00:00:00Z',
            updated_at TEXT NOT NULL DEFAULT '2026-06-15T00:00:00Z'
        )
        """
    )
    conn.execute(
        "INSERT INTO urban_sim_projects (id, slug, name) VALUES ('proj_legacy_01', 'legacy-campus', 'Legacy Campus')"
    )
    conn.commit()
    conn.close()

    # Run migrations twice to prove idempotency
    init_urban_sim_db(tmp_path)
    init_urban_sim_db(tmp_path)

    conn = sqlite3.connect(str(db_file))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(urban_sim_projects)").fetchall()}
    assert "domain_pack_key" in cols
    assert "enable_physical_assets" in cols
    assert "blueprint_version" in cols
    indexes = {
        row[1]
        for tbl in ("urban_sim_asset_definitions", "urban_sim_placed_assets", "urban_sim_vehicle_fleet")
        for row in conn.execute(f"PRAGMA index_list({tbl})").fetchall()
    }
    assert "uq_urban_sim_asset_defs_pack_key" in indexes
    assert "uq_urban_sim_placed_assets_project_code" in indexes
    assert "uq_urban_sim_vehicle_fleet_project_code" in indexes
    conn.close()

    engine = get_engine(tmp_path)
    with Session(engine) as session:
        ensure_builtin_domain_packs(session)
        packs = list_domain_packs(session)
        urban_pack = next((p for p in packs if p["pack_key"] == "urban_residential_ops_v1"), None)
        assert urban_pack is not None
        assert urban_pack["total_definitions"] == 36
        assert urban_pack["category_counts"] == {
            "portable_tool": 12,
            "infrastructure": 12,
            "vehicle": 6,
            "cosmetic_prop": 6,
        }

        # Apply pack to a brand-new non-MulberryLane project with arbitrary zones (zero hardcoding)
        proj = UrbanSimProject(slug="custom-plaza", name="Custom Plaza")
        session.add(proj)
        session.flush()
        session.add(
            UrbanSimZone(
                project_id=proj.id,
                zone_key="ZONE_X",
                name="Sảnh Chính Plaza",
                zone_type="LOBBY",
                center_x_pct=30.0,
                center_y_pct=40.0,
            )
        )
        session.add(
            UrbanSimZone(
                project_id=proj.id,
                zone_key="ZONE_Y",
                name="Kỹ thuật Trung tâm",
                zone_type="TECHNICAL",
                center_x_pct=70.0,
                center_y_pct=60.0,
            )
        )
        session.flush()
        v_before = proj.blueprint_version
        res = apply_domain_pack_to_project(session, proj, "urban_residential_ops_v1")
        session.commit()

        assert res["added_assets"] >= 20
        assert res["added_vehicles"] == 6
        assert proj.domain_pack_key == "urban_residential_ops_v1"
        assert proj.blueprint_version == v_before + 1
        placed = session.exec(
            select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == proj.id)
        ).all()
        assert all(a.zone_key in {"ZONE_X", "ZONE_Y"} for a in placed)
        vehs = session.exec(
            select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == proj.id)
        ).all()
        assert len(vehs) == 6
        defs = session.exec(
            select(UrbanSimAssetDefinition).where(
                UrbanSimAssetDefinition.pack_key == "urban_residential_ops_v1"
            )
        ).all()
        assert len(defs) == 36


# ==================== TC-02: PhysicalAssetEnv, Contention Parity, Damage & Tool Constraint ====================


def test_tc02_tool_uniqueness_and_phase_order():
    """Verify STEP_PHASE_ORDER == 15 and 0 tool-name collisions across all UrbanSim env modules."""
    assert PhysicalAssetEnv.STEP_PHASE_ORDER == 15
    assert WorldEventEnv.STEP_PHASE_ORDER < PhysicalAssetEnv.STEP_PHASE_ORDER < UrbanCommAndIncidentEnv.STEP_PHASE_ORDER
    RouterBase.validate_unique_tool_names(
        [WorldEventEnv, PhysicalAssetEnv, UrbanCommAndIncidentEnv, HumanStateEnv]
    )


def test_tc02_deterministic_contention_replay_parity(tmp_path: Path):
    """Verify concurrent tool contention produces 100% identical winner regardless of arrival order (INV-H03, FND-02)."""
    asset_spec = [
        {
            "asset_code": "AST-MULTI-01",
            "asset_key": "multimeter_clamp",
            "name": "Ampe kìm",
            "category": "portable_tool",
            "zone_key": "TECH_ROOM",
            "portable": True,
            "tags": ["electrical"],
        }
    ]
    env_a = PhysicalAssetEnv(placed_assets=asset_spec, run_dir=str(tmp_path / "run_a"), run_seed=12345)
    env_b = PhysicalAssetEnv(placed_assets=asset_spec, run_dir=str(tmp_path / "run_b"), run_seed=12345)

    res_a = env_a.resolve_batch_checkout_requests([(1, "AST-MULTI-01"), (2, "AST-MULTI-01"), (3, "AST-MULTI-01")], step_idx=2)
    res_b = env_b.resolve_batch_checkout_requests([(3, "AST-MULTI-01"), (2, "AST-MULTI-01"), (1, "AST-MULTI-01")], step_idx=2)

    assert res_a["AST-MULTI-01"]["ok"] is True
    assert res_a["AST-MULTI-01"]["winner_agent_id"] == res_b["AST-MULTI-01"]["winner_agent_id"]


@pytest.mark.asyncio
async def test_tc02_damage_repair_and_missing_required_tool_ablation(tmp_path: Path):
    """Verify atomic damage commands, repair workflow, MISSING_REQUIRED_TOOL (INV-P01) & Ablation (INV-H04)."""
    run_dir = tmp_path / "run_phys"
    run_dir.mkdir(parents=True, exist_ok=True)
    personas = [
        {"agent_id": 1, "full_name": "Kỹ thuật An", "role_code": "ENG_LEAD", "role_title": "Trưởng kỹ thuật", "group_type": "BQL", "home_zone": "TECH_ROOM"},
        {"agent_id": 2, "full_name": "Cư dân Bình", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"},
    ]
    zones = [
        {"zone_key": "TECH_ROOM", "name": "Phòng Kỹ thuật", "zone_type": "TECHNICAL", "center_x_pct": 15.0, "center_y_pct": 50.0},
        {"zone_key": "TOWER_A", "name": "Tháp ZA", "zone_type": "TOWER", "center_x_pct": 50.0, "center_y_pct": 50.0},
    ]
    placed_assets = [
        {
            "asset_code": "AST-MULTI-01",
            "asset_key": "multimeter_clamp",
            "name": "Đồng hồ đo điện",
            "category": "portable_tool",
            "zone_key": "TECH_ROOM",
            "portable": True,
            "required_roles": ["ENG_LEAD", "ENG_STAFF"],
            "tags": ["electrical", "repair"],
        },
        {
            "asset_code": "AST-ELEV-ZA-01",
            "asset_key": "elevator_passenger",
            "name": "Thang máy Tháp ZA",
            "category": "infrastructure",
            "zone_key": "TOWER_A",
            "portable": False,
            "queue_capacity": 1,
            "tags": ["elevator"],
            "repair_tags": ["electrical", "elevator"],
        },
    ]

    phys_env = PhysicalAssetEnv(
        placed_assets=placed_assets,
        personas=personas,
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_dir=str(run_dir),
        run_seed=42,
    )
    comm_env = UrbanCommAndIncidentEnv(
        personas=personas,
        zones=zones,
        bql_agent_ids=[1],
        resident_agent_ids=[2],
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_seed=42,
    )
    now_dt = datetime(2026, 6, 15, 8, 15, tzinfo=timezone.utc)
    comm_env.t = now_dt
    phys_env.t = now_dt

    # 1. Atomic damage command breaks elevator
    cmd_path = run_dir / "state" / "asset_damage_commands.json"
    cmd_path.parent.mkdir(parents=True, exist_ok=True)
    cmd_path.write_text(
        json.dumps([{"asset_code": "AST-ELEV-ZA-01", "force_status": "BROKEN", "damage_delta": 100.0, "reason": "Mất pha tủ điện"}]),
        encoding="utf-8",
    )
    await phys_env.step(300, now_dt)
    use_broken = await phys_env.interact_infrastructure(2, "AST-ELEV-ZA-01", "use")
    assert use_broken["ok"] is False
    assert use_broken["code"] == "ASSET_BROKEN"

    # 2. Repair without tool fails with MISSING_REQUIRED_TOOL
    rep_fail = await phys_env.interact_infrastructure(1, "AST-ELEV-ZA-01", "repair")
    assert rep_fail["ok"] is False
    assert rep_fail["code"] == "MISSING_REQUIRED_TOOL"

    # 3. Electrical incident resolution blocked without tool (INV-P01)
    rep = await comm_env.report_resident_incident(
        2,
        title="Chập điện tủ điện hành lang Tháp ZA",
        description="Bóng đèn hành lang nhấp nháy và tủ điện bốc mùi khét",
        zone_key="TOWER_A",
        recipient_agent_id=1,
    )
    inc_id = rep["incident"]["incident_id"]
    res_blocked = await comm_env.manage_incident(1, inc_id, new_status="RESOLVED", resolution_note="Đã kiểm tra xong")
    assert res_blocked["ok"] is False
    assert res_blocked["code"] == "MISSING_REQUIRED_TOOL"

    # 4. Checkout electrical tool -> repair & incident resolution now succeed
    co = await phys_env.checkout_asset_tool(1, "AST-MULTI-01", note="Đi xử lý chập điện")
    assert co["ok"] is True
    rep_ok = await phys_env.interact_infrastructure(1, "AST-ELEV-ZA-01", "repair")
    assert rep_ok["ok"] is True
    res_ok = await comm_env.manage_incident(1, inc_id, new_status="RESOLVED", resolution_note="Đã đo mạch và khắc phục")
    assert res_ok["ok"] is True
    assert res_ok["incident"]["status"] == "RESOLVED"

    # 5. Quantitative Ablation (INV-H04): without PhysicalAssetEnv IPC state, resolution is NOT blocked (0% vs 100% blocked)
    run_dir_no_phys = tmp_path / "run_no_phys"
    run_dir_no_phys.mkdir(parents=True, exist_ok=True)
    comm_no_phys = UrbanCommAndIncidentEnv(
        personas=personas,
        zones=zones,
        bql_agent_ids=[1],
        resident_agent_ids=[2],
        events_log_path=str(run_dir_no_phys / "urban_events.jsonl"),
        run_seed=42,
    )
    comm_no_phys.t = now_dt
    rep2 = await comm_no_phys.report_resident_incident(
        2, title="Chập điện tủ điện hành lang Tháp ZA", description="Tủ điện lỗi", zone_key="TOWER_A", recipient_agent_id=1
    )
    ablation_res = await comm_no_phys.manage_incident(1, rep2["incident"]["incident_id"], new_status="RESOLVED")
    assert ablation_res["ok"] is True  # proves PhysicalAssetEnv has real quantitative effect (0% vs 100% block)


# ==================== TC-03: Multi-Modal Spatial Routing, Floor in agent_positions & Queue Stress ====================


@pytest.mark.asyncio
async def test_tc03_multimodal_routing_floor_and_queue_stress(tmp_path: Path):
    """Verify Multi-Modal ETA (emergency < service_ev < walk), floor in agent_positions.json (FND-01), and queue stress."""
    zones_dict = {
        "LOBBY_MAIN": {"center_x_pct": 50.0, "center_y_pct": 80.0, "zone_type": "LOBBY"},
        "SEC_CONTROL": {"center_x_pct": 15.0, "center_y_pct": 80.0, "zone_type": "SECURITY"},
        "TOWER_E": {"center_x_pct": 85.0, "center_y_pct": 15.0, "zone_type": "TOWER"},
    }
    engine = SpatialMovementEngine(
        zones=zones_dict,
        checkpoints={},
        personas={1: {"agent_id": 1, "age": 30}},
        map_width_m=400.0,
    )
    start_pos = {"zone_key": "SEC_CONTROL", "x_pct": 15.0, "y_pct": 80.0, "floor": -1}
    walk_plan = engine.start_move(
        agent_id=1, current_pos=start_pos, target_zone="TOWER_E", target_xy=(85.0, 15.0), travel_mode="walk"
    )
    ev_plan = engine.start_move(
        agent_id=1, current_pos=start_pos, target_zone="TOWER_E", target_xy=(85.0, 15.0), travel_mode="service_ev"
    )
    emerg_plan = engine.start_move(
        agent_id=1, current_pos=start_pos, target_zone="TOWER_E", target_xy=(85.0, 15.0), travel_mode="emergency"
    )
    assert emerg_plan["segment"]["eta_seconds"] < ev_plan["segment"]["eta_seconds"] < walk_plan["segment"]["eta_seconds"]
    assert engine.nodes["zone:SEC_CONTROL"]["floor"] == -1
    assert engine.nodes["zone:TOWER_E"]["floor"] == 0

    # Verify agent_positions.json writes floor alongside zone_key (FND-01)
    run_dir = tmp_path / "run_queue"
    run_dir.mkdir(parents=True, exist_ok=True)
    personas = [
        {"agent_id": 1, "full_name": "Cư dân A", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "SEC_CONTROL"},
        {"agent_id": 2, "full_name": "Cư dân B (lo âu cao)", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_E"},
        {"agent_id": 3, "full_name": "Cư dân C (bình tĩnh)", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_E"},
    ]
    zones_list = [
        {"zone_key": "SEC_CONTROL", "name": "Hầm B1", "zone_type": "SECURITY", "center_x_pct": 15.0, "center_y_pct": 80.0},
        {"zone_key": "TOWER_E", "name": "Tháp E", "zone_type": "TOWER", "center_x_pct": 85.0, "center_y_pct": 15.0},
    ]
    comm_env = UrbanCommAndIncidentEnv(
        personas=personas,
        zones=zones_list,
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_seed=77,
    )
    t0 = datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc)
    await comm_env.step(300, t0)
    pos_json = json.loads((run_dir / "state" / "agent_positions.json").read_text(encoding="utf-8"))
    assert "zone_key" in pos_json["1"]
    assert "floor" in pos_json["1"]

    # Verify queue saturation + HumanStateEnv queue-wait stress scaled by neuroticism
    phys_env = PhysicalAssetEnv(
        placed_assets=[
            {
                "asset_code": "AST-BARRIER-B1",
                "asset_key": "parking_barrier_auto",
                "name": "Barie Hầm B1",
                "category": "infrastructure",
                "zone_key": "SEC_CONTROL",
                "portable": False,
                "queue_capacity": 1,
                "status": "AVAILABLE",
            }
        ],
        personas=personas,
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_dir=str(run_dir),
        run_seed=77,
    )
    r1 = await phys_env.interact_infrastructure(1, "AST-BARRIER-B1", "use")
    assert r1["queued"] is False
    # Saturate queue with agents 2 and 3, then mark barrier BROKEN so both stay waiting
    r2 = await phys_env.interact_infrastructure(2, "AST-BARRIER-B1", "use")
    r3 = await phys_env.interact_infrastructure(3, "AST-BARRIER-B1", "use")
    assert r2["queued"] is True and r3["queued"] is True
    (run_dir / "state" / "asset_damage_commands.json").write_text(
        json.dumps([{"asset_code": "AST-BARRIER-B1", "force_status": "BROKEN", "reason": "Kẹt barie"}]),
        encoding="utf-8",
    )
    await phys_env.step(300, t0)

    hs_env = HumanStateEnv(
        personas=personas,
        psych_map={
            2: {"big_five": {"neuroticism": 0.95}},
            3: {"big_five": {"neuroticism": 0.10}},
        },
        events_log_path=str(run_dir / "urban_events.jsonl"),
        run_dir=str(run_dir),
        run_seed=77,
    )
    s2_before = hs_env._states[2]["stress"]
    s3_before = hs_env._states[3]["stress"]
    await hs_env.step(300, t0)
    delta_high_neuro = hs_env._states[2]["stress"] - s2_before
    delta_low_neuro = hs_env._states[3]["stress"] - s3_before
    assert delta_high_neuro > delta_low_neuro > 0.0


# ==================== TC-08 (Phase 1 slice): Prompt Prefix Cache Invariant (INV-H02) ====================


def test_tc08_base_rules_prefix_byte_identical():
    """Verify build_urban_sim_base_rules stays 100% agent-agnostic and byte-identical (INV-H02)."""
    r1 = build_urban_sim_base_rules(project_name="MulberryLane", receptionist_id=3)
    r2 = build_urban_sim_base_rules(project_name="MulberryLane", receptionist_id=3)
    assert r1 == r2
    assert "AST-MULTI-01" not in r1
    assert "agent_inventory" not in r1


def test_compile_run_from_db_includes_physical_asset_env(tmp_path: Path):
    """Regression test: compile_run_from_db works with both explicit session and session=None fallback."""
    from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPersona

    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        ensure_builtin_domain_packs(session)
        proj = UrbanSimProject(
            slug="compile-phys-test",
            name="Compile Physical Assets Test",
            enable_physical_assets=True,
        )
        session.add(proj)
        session.flush()
        zone = UrbanSimZone(
            project_id=proj.id,
            zone_key="LOBBY",
            name="Sảnh chính",
            zone_type="LOBBY",
            sort_order=1,
        )
        persona = UrbanSimPersona(
            project_id=proj.id,
            agent_id=1,
            full_name="Lễ tân A",
            role_code="BQL_RECEPTIONIST",
            role_title="Lễ tân",
            department="BQL",
            group_type="BQL",
            software_access_enabled=False,
            is_pilot_member=True,
            is_active=True,
            home_zone="LOBBY",
        )
        session.add(zone)
        session.add(persona)
        session.flush()
        apply_domain_pack_to_project(session, proj, "urban_residential_ops_v1", replace_existing=True)
        session.commit()
        session.refresh(proj)

        # Path 1: explicit session passed (production lifecycle.start_run path)
        b1 = compile_run_from_db(
            project=proj,
            personas=[persona],
            atlas=None,
            zones=[zone],
            run_dir=tmp_path / "run_with_session",
            workspace_root=tmp_path,
            session=session,
        )
        cfg1 = json.loads(b1.config_path.read_text(encoding="utf-8"))
        phys1 = [m for m in cfg1["env_modules"] if m.get("module_type") == "PhysicalAssetEnv"]
        assert len(phys1) == 1
        assert len(phys1[0]["kwargs"]["placed_assets"]) > 0
        assert len(phys1[0]["kwargs"]["vehicles"]) > 0

        # Path 2: session=None fallback via workspace_root
        b2 = compile_run_from_db(
            project=proj,
            personas=[persona],
            atlas=None,
            zones=[zone],
            run_dir=tmp_path / "run_fallback_session",
            workspace_root=tmp_path,
        )
        cfg2 = json.loads(b2.config_path.read_text(encoding="utf-8"))
        phys2 = [m for m in cfg2["env_modules"] if m.get("module_type") == "PhysicalAssetEnv"]
        assert len(phys2) == 1
        assert len(phys2[0]["kwargs"]["placed_assets"]) == len(phys1[0]["kwargs"]["placed_assets"])

