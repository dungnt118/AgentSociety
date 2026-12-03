"""Phase 5 (WI-11) Automated Tests: Pre-Baked Branching LRU/Cascade (FND-08), Live-Shock RBAC 403/429 & WS Pub/Sub."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.routers import urban_sim as urban_sim_router
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.showroom_director import (
    ShowroomDirectorService,
)
from agentsociety2.backend.services.urban_sim.state_stream_protocol import (
    GLOBAL_PAIRING_MANAGER,
)


def _seed_showroom_project(tmp_path: Path) -> tuple[str, str]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    run_dir = tmp_path / "runs" / "urbrun_p5_test"
    (run_dir / "env" / "WorldEventEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "PhysicalAssetEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "WorldEventEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps({"active_events": [], "zone_hazards": {}, "blocked_zones": [], "closed_checkpoints": []}),
        encoding="utf-8",
    )
    (run_dir / "env" / "PhysicalAssetEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps({"step_idx": 1, "assets": {}, "vehicles": {}, "agent_inventory": {}}),
        encoding="utf-8",
    )

    with Session(engine) as session:
        proj = UrbanSimProject(slug="p5-showroom-test", name="Dự án Test Showroom Pha 5", enable_physical_assets=True)
        session.add(proj)
        session.flush()
        session.add(
            UrbanSimZone(project_id=proj.id, zone_key="SEC_CONTROL", name="Hầm B1 & An ninh", zone_type="SECURITY", center_x_pct=20.0, center_y_pct=80.0, sort_order=1)
        )
        session.add(
            UrbanSimZone(project_id=proj.id, zone_key="TOWER_FAR", name="Tháp Xa Cư dân", zone_type="RESIDENTIAL", center_x_pct=90.0, center_y_pct=15.0, sort_order=2)
        )
        session.add(
            UrbanSimPlacedAsset(
                project_id=proj.id,
                asset_code="AST-BARRIER-B1",
                asset_key="barrier_gate",
                name="Barie Hầm B1",
                category="infrastructure",
                zone_key="SEC_CONTROL",
                x_pct=21.0,
                y_pct=79.0,
                floor=-1,
                status="AVAILABLE",
            )
        )
        session.add(
            UrbanSimPersona(
                project_id=proj.id,
                agent_id=9,
                full_name="Kỹ sư trưởng B1",
                role_code="ENG_LEAD",
                role_title="Kỹ sư trưởng Vận hành",
                department="Kỹ thuật",
                home_zone="SEC_CONTROL",
            )
        )
        session.add(
            UrbanSimPersona(
                project_id=proj.id,
                agent_id=14,
                full_name="Cư dân Tháp Xa",
                role_code="RESIDENT",
                role_title="Cư dân Tháp Xa",
                department="Cư dân",
                home_zone="TOWER_FAR",
            )
        )
        run = UrbanSimRun(id="urbrun_p5_test", project_id=proj.id, status="completed", run_dir=str(run_dir), step_count=3)
        session.add(run)
        session.commit()
        return proj.id, run.id


def test_wi11_prebaked_branching_lru_quota_and_cascade_purge(tmp_path: Path):
    """FND-08: Pre-Baked Branch cache enforces per-project LRU quota & cascade purge on delete."""
    pid, rid = _seed_showroom_project(tmp_path)
    director = ShowroomDirectorService(max_branches_per_project=5)
    engine = get_engine(tmp_path)

    with Session(engine) as session:
        cat = director.list_or_build_prebaked_branches(session, tmp_path, pid, rid)
        assert len(cat["branches"]) == 4
        assert cat["calibration_label"] == "UNVERIFIED_EXPLORATORY"

        # Add 3 extra custom branches -> quota 5 must evict 2 oldest (branch_baseline & branch_flood_and_barrier)
        evicted_total = 0
        for i in range(3):
            evicted_total += director.register_branch_lru(pid, {"branch_id": f"custom_{i}", "title": f"Nhánh {i}"})
        assert evicted_total == 2

        after_lru = director.list_or_build_prebaked_branches(session, tmp_path, pid, rid)
        surviving_ids = [b["branch_id"] for b in after_lru["branches"]]
        assert len(surviving_ids) == 5
        assert "branch_baseline" not in surviving_ids

        res = director.activate_prebaked_branch(session, tmp_path, pid, rid, "branch_power_outage_tech")
        assert res["vfx_ms"] <= 200.0
        assert res["calibration_label"] == "UNVERIFIED_EXPLORATORY"
        assert director.get_active_overlay(pid, rid) is not None

    removed = director.purge_project_showroom_cache(pid)
    assert removed == 5
    assert director.get_active_overlay(pid, rid) is None


def test_wi11_live_shock_rbac_403_rate_limit_429_and_latency_sla(tmp_path: Path, monkeypatch):
    """AC-10 + FND-04: Kiosk read-only/missing token -> 403; Presenter Remote -> <=1.5s & zero telepathy; burst -> 429."""
    pid, rid = _seed_showroom_project(tmp_path)
    monkeypatch.setattr(urban_sim_router, "_ws_root", lambda: tmp_path)

    app = FastAPI()
    app.include_router(urban_sim_router.router)
    client = TestClient(app)

    kiosk = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="kiosk_readonly", ttl_seconds=300)
    remote = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="presenter_remote", ttl_seconds=300)

    # 1. Missing token -> 403
    r_no = client.post(
        f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/showroom/live-shock",
        json={"shock_kind": "flood", "label": "Ngập thử", "target_zone": "SEC_CONTROL"},
    )
    assert r_no.status_code == 403

    # 2. Kiosk read-only token -> 403 FORBIDDEN_READONLY
    r_kiosk = client.post(
        f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/showroom/live-shock",
        headers={"X-Showroom-Token": kiosk["token"]},
        json={"shock_kind": "flood", "label": "Ngập thử", "target_zone": "SEC_CONTROL"},
    )
    assert r_kiosk.status_code == 403

    # 3. Exchange 6-char pairing code -> receives signed presenter_remote token
    r_ex = client.post(
        f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/stream/pairing-tokens/exchange",
        json={"pairing_code": remote["pairing_code"]},
    )
    assert r_ex.status_code == 200
    exchanged_tok = r_ex.json()["pairing"]["token"]

    # 4. Valid Presenter Remote Live-Shock -> 200, VFX <= 200ms, reaction <= 1500ms, zero telepathy
    r_ok = client.post(
        f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/showroom/live-shock",
        headers={"X-Showroom-Token": exchanged_tok},
        json={"shock_kind": "broken_asset", "label": "Hỏng Barie B1 Live", "target_zone": "SEC_CONTROL", "asset_code": "AST-BARRIER-B1"},
    )
    assert r_ok.status_code == 200
    ov = r_ok.json()["overlay"]
    assert ov["vfx_ms"] <= 200.0
    assert ov["reaction_ms"] <= 1500.0
    assert ov["calibration_label"] == "UNVERIFIED_EXPLORATORY"
    assert ov["zero_telepathy_enforced"] is True
    reacted_ids = {a["agent_id"] for a in ov["first_reactions"]}
    assert 9 in reacted_ids
    assert 14 not in reacted_ids  # Far tower resident unaffected (0% telepathy)

    # 5. Rate-limit enforcement: 6 total allowed in 10s window -> 7th returns 429
    statuses = []
    for i in range(6):
        rr = client.post(
            f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/showroom/live-shock",
            headers={"X-Showroom-Token": exchanged_tok},
            json={"shock_kind": "power_water_outage", "label": f"Burst {i}", "target_zone": "SEC_CONTROL"},
        )
        statuses.append(rr.status_code)
    assert 429 in statuses


def test_wi11_ws_pubsub_remote_to_kiosk_broadcast(tmp_path: Path, monkeypatch):
    """WI-11 + AC-10: Presenter Remote WS commands & Live-Shock broadcast immediately to connected Kiosk WS."""
    pid, rid = _seed_showroom_project(tmp_path)
    monkeypatch.setattr(urban_sim_router, "_ws_root", lambda: tmp_path)

    app = FastAPI()
    app.include_router(urban_sim_router.router)
    client = TestClient(app)

    kiosk = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="kiosk_readonly", ttl_seconds=300)
    remote = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="presenter_remote", ttl_seconds=300)

    with client.websocket_connect(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/stream?token={kiosk['token']}&hz=5") as ws_kiosk:
        snap_k = ws_kiosk.receive_json()
        assert snap_k["type"] == "snapshot"
        assert snap_k["client_role"] == "kiosk_readonly"

        with client.websocket_connect(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/stream?token={remote['token']}&hz=5") as ws_remote:
            _ = ws_remote.receive_json()
            ws_remote.send_json({"type": "remote_command", "action": "toggle_xray", "payload": {"open": True}})
            ack = ws_remote.receive_json()
            assert ack["type"] in {"control_ack", "showroom_directive"}

        # Kiosk must receive the broadcasted directive
        k_msg = ws_kiosk.receive_json()
        assert k_msg["type"] == "showroom_directive"
        assert k_msg["action"] == "toggle_xray"
        assert k_msg["payload"]["open"] is True
