"""Integration tests for Cinema Replay Playback Compiler, Security, Cache & API (L1-RP-01..06)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentsociety2.backend.app import app
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.playback import (
    _PLAYBACK_CACHE,
    build_run_playback,
    evict_playback_cache,
)
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv


def _setup_project_and_run(
    tmp_path: Path,
    *,
    slug: str,
    run_id: str,
    step_count: int = 2,
    total_steps: int = 2,
    web_app_preset: str = "demego_qltn_pilot",
) -> tuple[str, str, Path]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    run_dir = (tmp_path / "urban_sim_runs" / slug / run_id).resolve()
    (run_dir / "init").mkdir(parents=True, exist_ok=True)
    (run_dir / "replay").mkdir(parents=True, exist_ok=True)
    (run_dir / "artifacts" / "screenshots").mkdir(parents=True, exist_ok=True)

    from sqlmodel import Session

    with Session(engine) as sess:
        proj = UrbanSimProject(
            id=f"proj_{slug}",
            slug=slug,
            name=f"Project {slug}",
            default_portal_url="https://erp.example.com" if web_app_preset != "no_web_app" else "",
            tick_seconds=600,
            start_time_iso="2026-11-26T08:00:00+07:00",
        )
        sess.add(proj)
        sess.flush()
        sess.add(
            UrbanSimZone(
                project_id=proj.id,
                zone_key="LOBBY_MAIN",
                name="Sảnh chính",
                zone_type="LOBBY",
                center_x_pct=50.0,
                center_y_pct=80.0,
                polygon_points_json=json.dumps([[35, 70], [65, 70], [65, 90], [35, 90]]),
            )
        )
        sess.add(
            UrbanSimZone(
                project_id=proj.id,
                zone_key="SEC_CONTROL",
                name="Hầm B1",
                zone_type="SECURITY",
                center_x_pct=20.0,
                center_y_pct=80.0,
                polygon_points_json=json.dumps([[10, 70], [30, 70], [30, 90], [10, 90]]),
            )
        )
        sess.add(
            UrbanSimPersona(
                project_id=proj.id,
                agent_id=1,
                full_name="Giám đốc BQL",
                role_code="BQL_DIRECTOR",
                role_title="Giám đốc",
                department="Ban Quản lý",
                group_type="BQL",
                home_zone="LOBBY_MAIN",
                avatar_icon="👔",
            )
        )
        sess.add(
            UrbanSimPersona(
                project_id=proj.id,
                agent_id=99,
                full_name="Persona Không Chạy (Ghost)",
                role_code="RESIDENT",
                role_title="Cư dân",
                department="Cư dân",
                group_type="RESIDENT",
                home_zone="SEC_CONTROL",
            )
        )
        sess.add(
            UrbanSimRun(
                id=run_id,
                project_id=proj.id,
                run_number=1,
                run_dir=str(run_dir),
                status="COMPLETED",
                step_count=step_count,
                total_steps=total_steps,
                active_agent_count=1,
            )
        )
        sess.commit()
        return proj.id, run_id, run_dir


def test_l1_rp_01_v2_legacy_run_compat_and_no_ghost_agents(tmp_path: Path, monkeypatch):
    """L1-RP-01: v2 DemegoWebPortalEnv run without human_state/polyline/v3_manifest compiles cleanly & excludes DB ghosts."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="v2legacy", run_id="urbrun_v2_01")

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "env_modules": [{"module_type": "DemegoWebPortalEnv", "kwargs": {}}],
                "agents": [
                    {
                        "agent_id": 1,
                        "kwargs": {
                            "id": 1,
                            "profile": {"id": 1, "name": "NV v2", "group_type": "BQL", "home_zone": "LOBBY_MAIN"},
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    # 1 move event WITHOUT polyline / depart_sim / arrive_sim (v2 legacy)
    ev = {
        "seq": 1,
        "stream": "COMM",
        "agent_id": 1,
        "agent_name": "NV v2",
        "action": "move_to_zone",
        "summary": "NV v2 di chuyển sang Hầm B1",
        "ok": True,
        "sim_time": "2026-11-26T08:00:00+07:00",
        "details": {"from_zone": "LOBBY_MAIN", "to_zone": "SEC_CONTROL"},
    }
    (run_dir / "urban_events.jsonl").write_text(json.dumps(ev) + "\n", encoding="utf-8")
    (run_dir / "replay" / "core_simulation_timeline.00.jsonl").write_text(
        json.dumps({"step": 0, "t": "2026-11-26T08:00:00+07:00"}) + "\n",
        encoding="utf-8",
    )
    (run_dir / "replay" / "urban_comm_and_incident_agent_state.00.jsonl").write_text(
        json.dumps(
            {
                "step": 1,
                "t": "2026-11-26T08:00:00+07:00",
                "agent_id": 1,
                "current_zone": "SEC_CONTROL",
                "current_x_pct": 20.0,
                "current_y_pct": 80.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        resp = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback")
        assert resp.status_code == 200
        body = resp.json()
        assert body["meta"]["web_app_enabled"] is True
        assert body["meta"]["web_app_name"] == "Demego QLTN"
        agent_ids = [a["agent_id"] for a in body["agents"]]
        assert agent_ids == [1]  # Ghost agent 99 from DB must NOT appear
        assert body["agents"][0]["avatar_icon"] == "👔"  # Enriched from DB persona
        assert len(body["movement_segments"]) == 1
        seg = body["movement_segments"][0]
        assert len(seg["polyline"]) == 2
        assert seg["arrive_ms"] > seg["depart_ms"]


@pytest.mark.asyncio
async def test_l1_rp_02_v3_resumed_duplicate_step_and_step_idx_persist(tmp_path: Path, monkeypatch):
    """L1-RP-02: Join strictly by t_ms UTC handles 0-based timeline vs 1-based env and Resume duplicate step=1; _step_idx persists."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="resumedrun", run_id="urbrun_res_01", step_count=2, total_steps=2)

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "env_modules": [{"module_type": "UrbanCommAndIncidentEnv", "kwargs": {}}],
                "agents": [{"agent_id": 1, "kwargs": {"id": 1, "profile": {"id": 1, "name": "BQL 1", "group_type": "BQL", "home_zone": "LOBBY_MAIN"}}}],
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "replay" / "core_simulation_timeline.00.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"step": 0, "t": "2026-11-26T08:00:00+07:00"}),
                json.dumps({"step": 1, "t": "2026-11-26T08:10:00+07:00"}),
                json.dumps({"step": 2, "t": "2026-11-26T08:20:00+07:00"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # Simulate Pause/Resume resetting env step=1 in shard 00 & shard ff for different timestamps
    (run_dir / "replay" / "urban_comm_and_incident_agent_state.00.jsonl").write_text(
        json.dumps({"step": 1, "t": "2026-11-26T08:00:00+07:00", "agent_id": 1, "current_zone": "LOBBY_MAIN", "current_x_pct": 50.0, "current_y_pct": 80.0}) + "\n",
        encoding="utf-8",
    )
    (run_dir / "replay" / "urban_comm_and_incident_agent_state.ff.jsonl").write_text(
        json.dumps({"step": 1, "t": "2026-11-26T08:10:00+07:00", "agent_id": 1, "current_zone": "SEC_CONTROL", "current_x_pct": 20.0, "current_y_pct": 80.0}) + "\n",
        encoding="utf-8",
    )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        data = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback").json()
    ticks = data["ticks"]
    assert len(ticks) == 3
    assert ticks[0]["agents"]["1"]["zone"] == "LOBBY_MAIN"
    assert ticks[1]["agents"]["1"]["zone"] == "SEC_CONTROL"
    # Tick 3 had timeline marker without agent_state row -> carried forward cleanly
    assert ticks[2]["agents"]["1"]["zone"] == "SEC_CONTROL"

    # Verify UrbanCommAndIncidentEnv to_workspace/restore persists _step_idx and tolerates legacy ENV_STATE without step_idx
    env_ws = tmp_path / "env_comm_test"
    env = UrbanCommAndIncidentEnv(
        project_name="Test",
        scenario_brief="Test",
        personas=[{"agent_id": 1, "full_name": "BQL 1", "role_code": "BQL_STAFF", "role_title": "BQL", "group_type": "BQL", "home_zone": "LOBBY_MAIN", "software_access_enabled": True}],
        zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh", "center_x_pct": 50.0, "center_y_pct": 80.0}],
        checkpoints=[],
    )
    await env.step(600, datetime.fromisoformat("2026-11-26T08:00:00+07:00"))
    await env.step(600, datetime.fromisoformat("2026-11-26T08:10:00+07:00"))
    assert env._step_idx == 2
    await env.to_workspace(env_ws)

    env2 = UrbanCommAndIncidentEnv(
        project_name="Test",
        scenario_brief="Test",
        personas=[{"agent_id": 1, "full_name": "BQL 1", "role_code": "BQL_STAFF", "role_title": "BQL", "group_type": "BQL", "home_zone": "LOBBY_MAIN", "software_access_enabled": True}],
        zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh", "center_x_pct": 50.0, "center_y_pct": 80.0}],
        checkpoints=[],
    )
    assert await env2.restore(env_ws) is True
    assert env2._step_idx == 2

    # Legacy state without step_idx restores cleanly to 0 (OBS-03)
    st_path = env_ws / "state" / "ENV_STATE.json"
    st_data = json.loads(st_path.read_text(encoding="utf-8"))
    st_data.pop("step_idx", None)
    st_path.write_text(json.dumps(st_data), encoding="utf-8")
    env3 = UrbanCommAndIncidentEnv(
        project_name="Test",
        scenario_brief="Test",
        personas=[{"agent_id": 1, "full_name": "BQL 1", "role_code": "BQL_STAFF", "role_title": "BQL", "group_type": "BQL", "home_zone": "LOBBY_MAIN", "software_access_enabled": True}],
        zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh", "center_x_pct": 50.0, "center_y_pct": 80.0}],
        checkpoints=[],
    )
    assert await env3.restore(env_ws) is True
    assert env3._step_idx == 0


def test_l1_rp_03_adaptive_tick_world_hazard_reconstruction_and_tz(tmp_path: Path, monkeypatch):
    """L1-RP-03: Adaptive tick duration_ms, WORLD event hazard reconstruction (without world_event_env_state), and +07:00 tz."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="worldhz", run_id="urbrun_whz_01", step_count=3, total_steps=3)

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "env_modules": [{"module_type": "WorldEventEnv", "kwargs": {}}],
                "agents": [{"agent_id": 1, "kwargs": {"id": 1, "profile": {"id": 1, "name": "BQL 1", "group_type": "BQL", "home_zone": "LOBBY_MAIN"}}}],
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "replay" / "core_simulation_timeline.00.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"step": 0, "t": "2026-11-26T08:00:00+07:00"}),
                json.dumps({"step": 1, "t": "2026-11-26T08:05:00+07:00"}),   # 300s
                json.dumps({"step": 2, "t": "2026-11-26T08:25:00+07:00"}),   # 1200s
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    world_ev = {
        "seq": 1,
        "stream": "WORLD",
        "agent_id": None,
        "action": "world_event_started",
        "summary": "Ngập hầm B1",
        "ok": True,
        "sim_time": "2026-11-26T08:00:00+07:00",
        "details": {"event_id": "ev_flood_1", "template_key": "flood_basement_b1", "target_zones": ["SEC_CONTROL"]},
    }
    (run_dir / "urban_events.jsonl").write_text(json.dumps(world_ev) + "\n", encoding="utf-8")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        data = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback").json()

    assert data["meta"]["tz_offset_minutes"] == 420
    ticks = data["ticks"]
    assert ticks[0]["duration_ms"] == 300_000
    assert ticks[1]["duration_ms"] == 1_200_000
    # 08:00 -> onset phase of flood_basement_b1 (severity 0.8/0.7 scaling -> 0.45*0.8/0.7=0.5143)
    assert "SEC_CONTROL" in ticks[0]["zone_hazards"]
    assert ticks[0]["zone_hazards"]["SEC_CONTROL"]["hazard_level"] == pytest.approx(0.5143, abs=0.01)
    # 08:25 -> peak phase (25 min >= 15 min, 0.85*0.8/0.7=0.9714) -> block_zone = True
    assert "SEC_CONTROL" in ticks[2]["blocked_zones"]
    assert ticks[2]["zone_hazards"]["SEC_CONTROL"]["hazard_level"] == pytest.approx(0.9714, abs=0.01)


def test_l1_rp_04_max_events_truncation_keeps_full_movements_and_non_overlap(tmp_path: Path, monkeypatch):
    """L1-RP-04: max_events truncation preserves all movement_segments (incl. explore_curious_location), hotspots & non-overlap pacing."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="trunc", run_id="urbrun_tr_01", step_count=2, total_steps=2)

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps({"agents": [{"agent_id": 1, "kwargs": {"id": 1, "profile": {"id": 1, "name": "BQL 1", "group_type": "BQL", "home_zone": "LOBBY_MAIN"}}}]}),
        encoding="utf-8",
    )
    (run_dir / "replay" / "core_simulation_timeline.00.jsonl").write_text(
        json.dumps({"step": 0, "t": "2026-11-26T08:00:00+07:00"})
        + "\n"
        + json.dumps({"step": 1, "t": "2026-11-26T08:10:00+07:00"})
        + "\n",
        encoding="utf-8",
    )

    ev_lines: list[str] = []
    # 130 COMM messages first, then 20 movements at the end (including explore_curious_location & multi-tick in_transit)
    for i in range(1, 131):
        ev_lines.append(
            json.dumps(
                {
                    "seq": i,
                    "stream": "COMM",
                    "agent_id": 1,
                    "action": "send_urban_message",
                    "summary": f"Msg {i}",
                    "ok": True,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    "wall_time": f"2026-11-26T01:00:{i % 50:02d}+00:00",
                    "details": {},
                }
            )
        )
    for j in range(131, 151):
        act = "explore_curious_location" if j == 150 else "move_to_zone"
        ev_lines.append(
            json.dumps(
                {
                    "seq": j,
                    "stream": "COMM",
                    "agent_id": 1,
                    "action": act,
                    "summary": f"Move {j}",
                    "ok": True,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    # Huge wall_time pause jump at j==140
                    "wall_time": "2026-11-26T03:00:00+00:00" if j >= 140 else f"2026-11-26T01:01:{j % 50:02d}+00:00",
                    "details": {
                        "from_zone": "LOBBY_MAIN",
                        "to_zone": "SEC_CONTROL",
                        "polyline": [[50, 80], [20, 80]],
                        "in_transit": j == 149,
                        "depart_sim": "2026-11-26T08:00:00+07:00",
                        "arrive_sim": "2026-11-26T08:25:00+07:00" if j == 149 else "2026-11-26T08:02:00+07:00",
                    },
                }
            )
        )
    # Plus an incomplete trailing line (no newline) simulating active writer
    raw_content = "\n".join(ev_lines) + '\n{"seq": 999, "truncated_trailing_line": true'
    (run_dir / "urban_events.jsonl").write_text(raw_content, encoding="utf-8")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        data = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback?max_events=100").json()

    assert data["meta"]["stats"]["total_events_count"] == 150
    assert data["meta"]["stats"]["returned_events_count"] == 100
    assert data["meta"]["stats"]["truncated_events"] is True
    segs = data["movement_segments"]
    assert len(segs) == 20
    assert any(s["action"] == "explore_curious_location" for s in segs)
    # Multi-tick in_transit keeps full raw length (> 1 tick 600s)
    it_seg = next(s for s in segs if s["in_transit"])
    assert (it_seg["paced_arrive_ms"] - it_seg["paced_depart_ms"]) >= 1_500_000
    # Strict per-agent non-overlap invariant
    for idx in range(1, len(segs)):
        assert segs[idx]["paced_depart_ms"] >= segs[idx - 1]["paced_arrive_ms"]


def test_l1_rp_05_lru_cache_max_events_key_and_delete_run_eviction(tmp_path: Path, monkeypatch):
    """L1-RP-05: Cache separates max_events keys (no cache poisoning) and evicts on delete_run -> 404."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    _PLAYBACK_CACHE.clear()
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="cachedel", run_id="urbrun_cd_01")
    (run_dir / "init" / "init_config.json").write_text(
        json.dumps({"agents": [{"agent_id": 1, "kwargs": {"id": 1, "profile": {"id": 1, "name": "BQL 1", "group_type": "BQL", "home_zone": "LOBBY_MAIN"}}}]}),
        encoding="utf-8",
    )
    lines = [
        json.dumps({"seq": i, "stream": "COMM", "agent_id": 1, "action": "send_urban_message", "summary": f"S{i}", "sim_time": "2026-11-26T08:00:00+07:00", "details": {}})
        for i in range(1, 251)
    ]
    (run_dir / "urban_events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        d100 = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback?max_events=100").json()
        d250 = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback?max_events=250").json()
        assert len(d100["event_cues"]) == 100
        assert len(d250["event_cues"]) == 250

        resolved_str = str(run_dir.resolve())
        assert (resolved_str, 100) in _PLAYBACK_CACHE
        assert (resolved_str, 250) in _PLAYBACK_CACHE

        del_res = client.delete(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}")
        assert del_res.status_code == 200
        assert not any(k[0] == resolved_str for k in _PLAYBACK_CACHE)

        not_found = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback")
        assert not_found.status_code == 404


def test_l1_rp_06_screenshot_security_cache_headers_and_redaction(tmp_path: Path, monkeypatch):
    """L1-RP-06: Blocks ../traversal and .svg screenshots, strips query tokens, extracts assigned_to_id, and applies Cache-Control (OBS-01)."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    pid, rid, run_dir = _setup_project_and_run(tmp_path, slug="secshot", run_id="urbrun_ss_01")

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "agents": [
                    {"agent_id": 1, "kwargs": {"id": 1, "profile": {"id": 1, "name": "BQL 1", "group_type": "BQL", "home_zone": "LOBBY_MAIN"}}},
                    {"agent_id": 5, "kwargs": {"id": 5, "profile": {"id": 5, "name": "NV 5", "group_type": "BQL", "home_zone": "SEC_CONTROL"}}},
                ]
            }
        ),
        encoding="utf-8",
    )
    shots_dir = run_dir / "artifacts" / "screenshots"
    valid_shot = shots_dir / "agent_1_s1_home.jpg"
    valid_shot.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 20_000)
    latest_shot = shots_dir / "agent_1_latest.jpg"
    latest_shot.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 20_000)
    (shots_dir / "evil.svg").write_text("<svg onload=alert(1)/>", encoding="utf-8")
    (run_dir / "secret.jpg").write_bytes(b"SECRET")
    (run_dir / "init" / "snap.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    (run_dir / "init" / "digital_map_snapshot.json").write_text(
        json.dumps({"has_digital_map": True, "snapshot_image_filename": "snap.png", "zones": []}),
        encoding="utf-8",
    )

    events = [
        {
            "seq": 1,
            "stream": "WEB",
            "agent_id": 1,
            "action": "navigate_web_path",
            "summary": "Mở https://erp.example.com/auth?token=supersecret123",
            "ok": True,
            "sim_time": "2026-11-26T08:00:00+07:00",
            "screenshot_file": "../secret.jpg",
            "details": {"url": "https://erp.example.com/auth?token=supersecret123"},
        },
        {
            "seq": 2,
            "stream": "WEB",
            "agent_id": 1,
            "action": "click_web_text",
            "summary": "SVG test",
            "ok": False,
            "sim_time": "2026-11-26T08:00:00+07:00",
            "screenshot_file": "evil.svg",
            "details": {"url": "https://erp.example.com/orders?api_key=abc"},
        },
        {
            "seq": 3,
            "stream": "INCIDENT",
            "agent_id": 1,
            "action": "manage_incident",
            "summary": "Giao việc cho NV 5",
            "ok": True,
            "sim_time": "2026-11-26T08:00:00+07:00",
            "screenshot_file": "agent_1_s1_home.jpg",
            "details": {"assigned_to_id": 5, "incident_id": "INC-0001", "zone_key": "SEC_CONTROL"},
        },
    ]
    (run_dir / "urban_events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        data = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/playback").json()
        cues = data["event_cues"]
        assert cues[0]["screenshot_url"] is None
        assert "supersecret123" not in cues[0]["summary"]
        assert cues[0]["url"] == "https://erp.example.com/auth"
        assert cues[1]["screenshot_url"] is None
        assert cues[1]["screenshot_status"] == "BLOCKED_UNSAFE"
        assert cues[1]["url"] == "https://erp.example.com/orders"
        assert cues[2]["recipient_id"] == 5
        assert cues[2]["zone_key"] == "SEC_CONTROL"
        assert cues[2]["screenshot_url"].endswith("/agent_1_s1_home.jpg")
        assert cues[2]["screenshot_status"] == "READY"

        # Cache-Control headers check (OBS-01)
        r_shot = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/screenshots/agent_1_s1_home.jpg")
        assert r_shot.status_code == 200
        assert "max-age=3600" in (r_shot.headers.get("cache-control") or "")

        r_latest = client.get(f"/api/v1/urban-sim/projects/{pid}/runs/{rid}/screenshots/agent_1_latest.jpg")
        assert r_latest.status_code == 200
        assert "max-age=3600" not in (r_latest.headers.get("cache-control") or "")
        evict_playback_cache(run_dir)
