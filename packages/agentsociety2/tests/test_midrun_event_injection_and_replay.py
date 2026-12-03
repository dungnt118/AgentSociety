"""Automated L1 Verification for Mid-Run Event Injection (Fire/Explosion), Multi-Modal Sensory Exposure (INV-P02),
SocialFabric/HumanState Propagation, and Exact Per-Tick Playback Reconstruction.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agentsociety2.backend.services.urban_sim.playback import build_run_playback
from agentsociety2.backend.services.urban_sim.world_events import (
    DEFAULT_EVENT_TEMPLATES,
    enqueue_event_command,
)
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv
from agentsociety2.contrib.env.world_event_env import WorldEventEnv


@pytest.mark.asyncio
async def test_midrun_fire_explosion_zero_telepathy_and_exact_replay_ticks(tmp_path: Path):
    """Steps 1-2 clean (0 events); inject gas_explosion at Step 3 -> nearby agents sense & stress rises,
    far agent stays unaware (0% telepathy), and playback.py reconstructs ticks 1-2 clean & ticks 3-4 burning."""
    run_dir = tmp_path / "runs" / "urbrun_midrun_test"
    (run_dir / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "replay").mkdir(parents=True, exist_ok=True)
    (run_dir / "init").mkdir(parents=True, exist_ok=True)

    zones = [
        {"zone_key": "TOWER_A", "name": "Zen Tower — Tháp ZA", "center_x_pct": 47.5, "center_y_pct": 51.8, "zone_type": "RESIDENTIAL"},
        {"zone_key": "LOBBY_MAIN", "name": "Sảnh Lễ tân Trung tâm", "center_x_pct": 49.0, "center_y_pct": 81.5, "zone_type": "PUBLIC"},
        {"zone_key": "TOWER_C", "name": "Fantasy Tower (CT1C)", "center_x_pct": 16.8, "center_y_pct": 16.3, "zone_type": "RESIDENTIAL"},
    ]
    personas = [
        {"agent_id": 12, "full_name": "Bà Thúy (ZA)", "role_code": "RESIDENT", "role_title": "Cư dân", "home_zone": "TOWER_A", "group_type": "RESIDENT"},
        {"agent_id": 3, "full_name": "Lễ tân Sảnh", "role_code": "BQL_RECEPTIONIST", "role_title": "Lễ tân", "home_zone": "LOBBY_MAIN", "group_type": "BQL"},
        {"agent_id": 14, "full_name": "Chị Linh (CT1C)", "role_code": "RESIDENT", "role_title": "Cư dân", "home_zone": "TOWER_C", "group_type": "RESIDENT"},
    ]

    # Persist fixed agent positions
    positions = {
        "12": {"agent_id": 12, "zone_key": "TOWER_A", "x_pct": 47.5, "y_pct": 51.8, "floor": 0},
        "3": {"agent_id": 3, "zone_key": "LOBBY_MAIN", "x_pct": 49.0, "y_pct": 81.5, "floor": 0},
        "14": {"agent_id": 14, "zone_key": "TOWER_C", "x_pct": 16.8, "y_pct": 16.3, "floor": 0},
    }
    (run_dir / "state" / "agent_positions.json").write_text(json.dumps(positions, ensure_ascii=False), encoding="utf-8")

    events_log = run_dir / "urban_events.jsonl"
    world_env = WorldEventEnv(
        templates=list(DEFAULT_EVENT_TEMPLATES),
        schedules=[],
        zones=zones,
        checkpoints=[],
        personas=personas,
        events_log_path=str(events_log),
        run_dir=str(run_dir),
    )
    human_env = HumanStateEnv(
        personas=personas,
        events_log_path=str(events_log),
        run_dir=str(run_dir),
    )
    social_env = SocialFabricEnv(
        personas=personas,
        zones=zones,
        events_log_path=str(events_log),
        run_dir=str(run_dir),
    )

    tz7 = timezone(timedelta(hours=7))
    t0 = datetime(2026, 11, 26, 8, 0, 0, tzinfo=tz7)
    await world_env.init(t0)
    await human_env.init(t0)
    await social_env.init(t0)

    timeline_rows = []
    # Steps 1 & 2: Clean normal operations (0 events)
    for idx in range(2):
        ti = t0 + timedelta(minutes=10 * idx)
        await world_env.step(600, ti)
        await human_env.step(600, ti)
        await social_env.step(600, ti)
        timeline_rows.append({"t": ti.isoformat(), "step": idx + 1})

    haz_before = json.loads((run_dir / "state" / "world_hazards.json").read_text(encoding="utf-8"))
    assert haz_before["active_events"] == []
    assert haz_before["agent_sensory_exposures"] == {}
    stress_before = {aid: float(human_env._states[aid]["stress"]) for aid in (12, 3, 14)}

    # MID-RUN INJECTION after Step 2 -> applied at Step 3 (08:20)
    enqueue_event_command(
        run_dir,
        {
            "command_id": "cmd_midrun_fire_0820",
            "injection_tier": "zone",
            "template_key": "gas_explosion",
            "target_zones": ["TOWER_A"],
            "severity": 0.92,
            "sensory_profile": {
                "sight_radius_pct": 20,
                "hearing_radius_pct": 42,
                "smell_radius_pct": 30,
                "digital_broadcast": False,
                "same_floor_only_sight": True,
            },
            "note": "Tiêm giữa chừng lúc 08:20 (Bước 3): Cháy nổ kỹ thuật Tháp ZA",
        },
    )

    # Steps 3 & 4: Mid-run Fire/Explosion erupts & propagates
    for idx in (2, 3):
        ti = t0 + timedelta(minutes=10 * idx)
        await world_env.step(600, ti)
        await human_env.step(600, ti)
        await social_env.step(600, ti)
        timeline_rows.append({"t": ti.isoformat(), "step": idx + 1})

    await world_env.to_workspace(run_dir / "env" / "WorldEventEnv")

    haz_after = json.loads((run_dir / "state" / "world_hazards.json").read_text(encoding="utf-8"))
    assert len(haz_after["active_events"]) == 1
    assert haz_after["active_events"][0]["template_key"] == "gas_explosion"
    assert haz_after["active_events"][0]["applied_tick"] == 3

    exposures = haz_after["agent_sensory_exposures"]
    # Agent 12 at TOWER_A (dist 0%) -> sight; Agent 3 at LOBBY_MAIN (dist ~29.7%) -> hearing; Agent 14 at TOWER_C (dist ~47%) -> NOT exposed (0% telepathy!)
    assert "12" in exposures and exposures["12"][0]["channel"] == "sight"
    assert "3" in exposures and exposures["3"][0]["channel"] in {"hearing", "smell"}
    assert "14" not in exposures

    # Stress must increase for exposed agents 12 & 3, while unexposed agent 14 does not get hazard stress
    assert float(human_env._states[12]["stress"]) > stress_before[12]
    assert float(human_env._states[3]["stress"]) > stress_before[3]

    # Write minimal timeline replay table & verify playback.py reconstructs exact before/after ticks
    (run_dir / "replay" / "core_simulation_timeline.jsonl").write_text(
        "\n".join(json.dumps(r) for r in timeline_rows) + "\n",
        encoding="utf-8",
    )
    (run_dir / "init" / "init_config.json").write_text(
        json.dumps({"agents": [], "env_modules": []}, ensure_ascii=False),
        encoding="utf-8",
    )

    payload = build_run_playback(
        run_dir=run_dir,
        project_id="proj_test",
        project_name="MulberryLane Test",
        run_id="urbrun_midrun_test",
        run_status="COMPLETED",
        run_step_count=4,
        run_total_steps=4,
        project_tick_seconds=600,
        project_start_time_iso=t0.isoformat(),
        project_map_meta={"image_url": None, "map_aspect_ratio": 1.6},
        project_zones=zones,
        project_checkpoints=[],
        project_personas=personas,
        project_web_app_name="MulberryLane",
        project_web_app_enabled=False,
    )

    assert len(payload["ticks"]) == 4
    # Ticks 1 & 2 MUST be 100% clean (0 active_events!)
    assert payload["ticks"][0]["active_events"] == []
    assert payload["ticks"][1]["active_events"] == []
    # Ticks 3 & 4 MUST show gas_explosion!
    assert len(payload["ticks"][2]["active_events"]) == 1
    assert payload["ticks"][2]["active_events"][0]["template_key"] == "gas_explosion"
    assert len(payload["ticks"][3]["active_events"]) == 1
    # injected_events marker must exist at applied_tick == 3
    assert len(payload["injected_events"]) == 1
    assert payload["injected_events"][0]["applied_tick"] == 3
    assert payload["injected_events"][0]["template_key"] == "gas_explosion"
    # Awareness on Tick 3: #12 sight, #3 hearing/smell, #14 None (0% telepathy!)
    assert payload["ticks"][2]["agents"]["12"]["awareness_channel"] == "sight"
    assert payload["ticks"][2]["agents"]["3"]["awareness_channel"] in {"hearing", "smell"}
    assert payload["ticks"][2]["agents"]["14"]["awareness_channel"] is None
