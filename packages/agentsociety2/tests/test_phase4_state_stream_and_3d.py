"""Phase 4 (WI-10) Automated Tests: State Stream WebSocket Protocol, VFX Hints & Ephemeral Pairing RBAC (FND-04)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.routers import urban_sim as urban_sim_router
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.state_stream_protocol import (
    GLOBAL_PAIRING_MANAGER,
    BoundedFrameQueue,
    EphemeralPairingTokenManager,
    build_state_stream_snapshot,
    compute_state_delta,
    derive_vfx_hints,
)


def _seed_run_workspace(tmp_path: Path) -> tuple[str, str, Path]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    run_rel = "runs/urbrun_p4_test"
    run_dir = tmp_path / run_rel
    (run_dir / "env" / "WorldEventEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "PhysicalAssetEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "UrbanSpatialEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "HumanStateEnv" / "state").mkdir(parents=True, exist_ok=True)

    (run_dir / "env" / "WorldEventEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps(
            {
                "active_events": [
                    {
                        "event_id": "evt_flood_1",
                        "template_key": "flood_basement_b1",
                        "name": "Ngập hầm B1",
                        "current_phase": "peak",
                        "severity": 0.85,
                        "target_zones": ["BASEMENT_B1"],
                    },
                    {
                        "event_id": "evt_outage_2",
                        "template_key": "power_water_outage",
                        "name": "Mất điện cục bộ hầm B1",
                        "current_phase": "onset",
                        "severity": 0.72,
                        "target_zones": ["BASEMENT_B1"],
                    },
                ],
                "zone_hazards": {"BASEMENT_B1": {"hazard_level": 0.85, "block_zone": True}},
                "blocked_zones": ["BASEMENT_B1"],
                "closed_checkpoints": ["GATE_B1"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (run_dir / "env" / "PhysicalAssetEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps(
            {
                "step_idx": 3,
                "assets": {
                    "AST-BARRIER-B1": {
                        "asset_code": "AST-BARRIER-B1",
                        "asset_key": "barrier_gate",
                        "name": "Barie Hầm B1",
                        "category": "infrastructure",
                        "zone_key": "BASEMENT_B1",
                        "x_pct": 22.0,
                        "y_pct": 78.0,
                        "floor": -1,
                        "status": "BROKEN",
                        "durability": 0.0,
                        "queue": [1, 2, 3],
                    }
                },
                "vehicles": {
                    "VEH-EV-01": {
                        "vehicle_code": "VEH-EV-01",
                        "name": "Xe điện tuần tra 01",
                        "vehicle_type": "service_ev",
                        "zone_key": "BASEMENT_B1",
                        "x_pct": 26.0,
                        "y_pct": 74.0,
                        "floor": 0,
                        "speed_mps": 6.5,
                        "status": "IN_TRANSIT",
                        "driver_agent_id": 9,
                        "fuel_or_battery_pct": 88.0,
                    }
                },
                "agent_inventory": {"9": ["repair_toolkit", "walkie_talkie"]},
                "agent_vehicles": {},
                "agent_queue_waits": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (run_dir / "env" / "UrbanSpatialEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps({"agent_positions": {"9": {"zone_key": "BASEMENT_B1", "x_pct": 23.0, "y_pct": 77.0, "floor": -1}}}),
        encoding="utf-8",
    )
    (run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps({"agents": {"9": {"life_state": "alert", "stress": 0.65}}}),
        encoding="utf-8",
    )

    with Session(engine) as session:
        proj = UrbanSimProject(
            slug="p4-stream-test",
            name="Dự án Test WebSocket Pha 4",
            enable_physical_assets=True,
        )
        session.add(proj)
        session.flush()
        session.add(
            UrbanSimZone(
                project_id=proj.id,
                zone_key="BASEMENT_B1",
                name="Hầm xe B1",
                zone_type="PARKING",
                center_x_pct=25.0,
                center_y_pct=75.0,
            )
        )
        run = UrbanSimRun(
            id="urbrun_p4_test",
            project_id=proj.id,
            status="completed",
            run_dir=str(run_dir),
            step_count=3,
        )
        session.add(run)
        session.commit()
        return proj.id, run.id, run_dir


def test_wi10_state_stream_snapshot_delta_and_vfx_hints(tmp_path: Path):
    """WI-10: Verify snapshot, O(Delta) diffing, volumetric VFX hints, and backpressure queue."""
    pid, rid, _ = _seed_run_workspace(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        snap1 = build_state_stream_snapshot(session, tmp_path, pid, rid)

    assert snap1["type"] == "snapshot"
    assert snap1["assets"]["AST-BARRIER-B1"]["status"] == "BROKEN"
    assert snap1["agents"]["9"]["inventory"] == ["repair_toolkit", "walkie_talkie"]

    kinds = {h["kind"] for h in snap1["vfx_hints"]}
    assert "flood" in kinds
    assert "power_water_outage" in kinds
    assert "broken_asset" in kinds
    assert "congestion_queue" in kinds

    # Unchanged snapshot produces None delta
    assert compute_state_delta(snap1, dict(snap1)) is None

    # Mutated asset produces compact delta containing only changed assets/vfx
    snap2 = json.loads(json.dumps(snap1))
    snap2["assets"]["AST-BARRIER-B1"]["status"] = "UNDER_REPAIR"
    snap2["vfx_hints"] = derive_vfx_hints(snap2["world_events"], {"assets": snap2["assets"]})
    delta = compute_state_delta(snap1, snap2)
    assert delta is not None
    assert delta["type"] == "delta"
    assert "AST-BARRIER-B1" in delta["assets"]
    assert "agents" not in delta
    assert any(h["kind"] == "under_repair_asset" for h in delta["vfx_hints"])

    # Backpressure queue bounds memory and tracks dropped frames
    q = BoundedFrameQueue(maxlen=2)
    for i in range(5):
        q.push({"seq": i})
    assert len(q) == 2
    assert q.dropped_count == 3
    assert q.pop() == {"seq": 3}


def test_wi10_ephemeral_pairing_token_ttl_lock_revoke_and_rbac():
    """FND-04: HMAC-signed pairing tokens enforce TTL, Lock, Revoke, Kiosk read-only vs Remote RBAC & rate limit."""
    mgr = EphemeralPairingTokenManager(secret_key=b"test-secret-key-32-bytes-long-!!")
    kiosk = mgr.issue_token(project_id="p1", run_id="r1", role="kiosk_readonly", ttl_seconds=120)
    remote = mgr.issue_token(project_id="p1", run_id="r1", role="presenter_remote", ttl_seconds=120)

    ok_k, reason_k, rec_k = mgr.verify_token(kiosk["token"], project_id="p1", run_id="r1", client_id="c1")
    assert ok_k and reason_k == "OK" and rec_k is not None
    # Kiosk read-only cannot write
    w_ok, w_err = mgr.check_write_permission(rec_k)
    assert not w_ok and w_err == "FORBIDDEN_READONLY"

    # Tampered signature rejected
    bad_tok = kiosk["token"][:-4] + "dead"
    ok_bad, reason_bad, _ = mgr.verify_token(bad_tok, project_id="p1", run_id="r1")
    assert not ok_bad and reason_bad == "INVALID_SIGNATURE"

    # Expired token rejected
    ok_exp, reason_exp, _ = mgr.verify_token(
        kiosk["token"], project_id="p1", run_id="r1", now_override=time.time() + 500
    )
    assert not ok_exp and reason_exp == "TOKEN_EXPIRED"

    # Presenter remote write allowed up to rate-limit (6 per 10s), 7th rejected with RATE_LIMITED
    ok_r, _, rec_r = mgr.verify_token(remote["token"], project_id="p1", run_id="r1", client_id="ipad-1")
    assert ok_r and rec_r is not None
    now0 = time.time()
    for i in range(6):
        w_ok, _ = mgr.check_write_permission(rec_r, now_override=now0 + i * 0.2)
        assert w_ok
    w_ok7, w_err7 = mgr.check_write_permission(rec_r, now_override=now0 + 2.0)
    assert not w_ok7 and w_err7 == "RATE_LIMITED"

    # Lock blocks a second client_id while allowing original client_id
    mgr.lock_token(remote["token_id"], locked=True)
    ok_c2, err_c2, _ = mgr.verify_token(remote["token"], project_id="p1", run_id="r1", client_id="intruder")
    assert not ok_c2 and err_c2 == "TOKEN_LOCKED"
    ok_c1, _, _ = mgr.verify_token(remote["token"], project_id="p1", run_id="r1", client_id="ipad-1")
    assert ok_c1

    # Revoke blocks everyone immediately
    mgr.revoke_token(remote["token_id"])
    ok_rev, err_rev, _ = mgr.verify_token(remote["token"], project_id="p1", run_id="r1", client_id="ipad-1")
    assert not ok_rev and err_rev == "TOKEN_REVOKED"


def test_wi10_websocket_stream_endpoint_live_testclient(tmp_path: Path, monkeypatch):
    """WI-10 + FND-04: Live WebSocket /stream sends snapshot, handles ping/pong, enforces Kiosk vs Remote RBAC."""
    pid, rid, _ = _seed_run_workspace(tmp_path)
    monkeypatch.setattr(urban_sim_router, "_ws_root", lambda: tmp_path)

    app = FastAPI()
    app.include_router(urban_sim_router.router)
    client = TestClient(app)

    kiosk = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="kiosk_readonly", ttl_seconds=300)
    remote = GLOBAL_PAIRING_MANAGER.issue_token(project_id=pid, run_id=rid, role="presenter_remote", ttl_seconds=300)

    # 1. Kiosk WebSocket receives snapshot, pong, and is BLOCKED from remote_command
    with client.websocket_connect(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/stream?token={kiosk['token']}&hz=10") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["client_role"] == "kiosk_readonly"
        assert snap["assets"]["AST-BARRIER-B1"]["status"] == "BROKEN"
        assert any(h["kind"] == "broken_asset" for h in snap["vfx_hints"])

        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "pong"

        ws.send_json({"type": "remote_command", "action": "camera_preset", "payload": {"angle": 90}})
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "FORBIDDEN_READONLY"

    # 2. Presenter Remote WebSocket is ALLOWED to send remote_command
    with client.websocket_connect(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/stream?token={remote['token']}&hz=10") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["client_role"] == "presenter_remote"

        ws.send_json({"type": "remote_command", "action": "camera_preset", "payload": {"angle": 90}})
        ack = ws.receive_json()
        assert ack["type"] == "control_ack"
        assert ack["accepted"] is True
