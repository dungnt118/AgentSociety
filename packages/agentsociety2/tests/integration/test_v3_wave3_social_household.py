"""Wave 3 Social Layer integration tests (WI-G1 SocialFabricEnv & WI-H1 HouseholdEconomyEnv) for AgentSociety v3."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.app import app
from agentsociety2.backend.services.platform_resources import ensure_platform_seed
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
from agentsociety2.contrib.env._urban_events_sink import reset_seq_cache
from agentsociety2.contrib.env.demego_web_portal import DemegoWebPortalEnv
from agentsociety2.contrib.env.evidence_atlas_support import EvidenceAtlasSupportEnv
from agentsociety2.contrib.env.household_economy_env import HouseholdEconomyEnv
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv
from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv
from agentsociety2.env.router_base import RouterBase


def _sample_zones_cps():
    zones = [
        {"zone_key": "TOWER_A", "name": "Tháp A", "zone_type": "TOWER", "center_x_pct": 18.0, "center_y_pct": 25.0, "polygon_points": [[5, 10], [32, 10], [32, 42], [5, 42]]},
        {"zone_key": "LOBBY", "name": "Sảnh Chính", "zone_type": "LOBBY", "center_x_pct": 52.0, "center_y_pct": 25.0, "polygon_points": [[32, 10], [72, 10], [72, 42], [32, 42]]},
        {"zone_key": "PARK", "name": "Công viên An toàn", "zone_type": "UTILITY", "center_x_pct": 52.0, "center_y_pct": 72.0, "polygon_points": [[32, 42], [75, 42], [75, 90], [32, 90]]},
    ]
    cps = [
        {"checkpoint_key": "CP_TOWER_A", "name": "Sảnh Tháp A", "x_pct": 18.0, "y_pct": 25.0, "zone_key": "TOWER_A", "category": "general"},
        {"checkpoint_key": "CP_LOBBY", "name": "Quầy Lễ tân", "x_pct": 52.0, "y_pct": 25.0, "zone_key": "LOBBY", "category": "service"},
        {"checkpoint_key": "CP_PARK", "name": "Điểm tập kết Công viên", "x_pct": 52.0, "y_pct": 72.0, "zone_key": "PARK", "category": "amenity"},
    ]
    return zones, cps


@pytest.mark.asyncio
async def test_wi_g1_three_channels_digest_top5_and_provenance(tmp_path: Path) -> None:
    """AC-V3-09 & DEC-V3-09=OPT-09-A: 3 channels, top-5 digest + count, InformationItem provenance & life-state guard."""
    zones, _ = _sample_zones_cps()
    run_dir = tmp_path / "run_g1"
    ag3_state = run_dir / "agents" / "agent_0003" / "state"
    ag1_state = run_dir / "agents" / "agent_0001" / "state"
    ag3_state.mkdir(parents=True, exist_ok=True)
    ag1_state.mkdir(parents=True, exist_ok=True)
    events_path = run_dir / "urban_events.jsonl"
    events_path.write_text("", encoding="utf-8")
    reset_seq_cache(events_path)

    personas = [
        {"agent_id": 1, "full_name": "Cư dân An", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"},
        {"agent_id": 2, "full_name": "Cư dân Bình", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"},
        {"agent_id": 3, "full_name": "Cư dân Chi", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "TOWER_A"},
        {"agent_id": 4, "full_name": "Cư dân Dũng", "role_code": "RESIDENT", "role_title": "Cư dân", "group_type": "RESIDENT", "home_zone": "LOBBY"},
    ]
    sf = SocialFabricEnv(
        personas=personas,
        zones=zones,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=42,
    )
    sf.t = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)

    # Channel 1: Co-located talk_to_nearby (agent 1 & 2 & 3 are in TOWER_A, agent 4 is alone in LOBBY)
    talk_res = await sf.talk_to_nearby(agent_id=1, content="Thang máy B đang bảo trì đó nhé!", topic="Thang máy")
    assert talk_res["ok"] is True
    assert talk_res["channel"] == "co_located"
    assert set(talk_res["recipients"]) >= {2, 3}
    root_item_id = talk_res["item_id"]

    # Isolated agent in LOBBY when no one else nearby -> NO_NEARBY_AGENTS
    sf._agent_locations_override[4] = {"zone_key": "LOBBY", "x_pct": 52.0, "y_pct": 25.0}
    alone_res = await sf.talk_to_nearby(agent_id=4, content="Alo")
    assert alone_res["ok"] is False and alone_res["code"] == "NO_NEARBY_AGENTS"

    # Channel 2: Direct contact resident <-> resident (forwarded InformationItem preserves origin_agent_id)
    fwd_res = await sf.share_information_item(agent_id=2, item_id=root_item_id, channel="direct_contact", target_id="4")
    assert fwd_res["ok"] is True
    assert fwd_res["channel"] == "direct_contact"
    fwd_item = sf._info_items[fwd_res["item_id"]]
    assert fwd_item["origin_agent_id"] == 1
    assert fwd_item["parent_item_id"] == root_item_id
    assert len(fwd_item["provenance_chain"]) == 2
    assert fwd_item["credibility"] < sf._info_items[root_item_id]["credibility"]

    # Channel 3: Building chat group -> post 12 items, read returns top-5 digest & remaining_unread_count == 7
    for idx in range(12):
        p_res = await sf.post_building_chat(
            agent_id=1,
            group_id="CHAT_TOWER_A",
            content=f"Tin tòa nhà #{idx + 1}",
            topic=f"Chủ đề {idx + 1}",
        )
        assert p_res["ok"] is True

    # Adjust stress on agent 3 and check top-5 digest cap + score scaling
    (ag3_state / "human_state.json").write_text(json.dumps({"life_state": "ACTIVE", "stress": 0.8}), encoding="utf-8")
    feed_before = await sf.observe_social_feed(agent_id=3)
    assert len(feed_before["digest_top_5"]) == 5
    assert feed_before["remaining_unread_count"] == 7

    read_res = await sf.read_building_chat(agent_id=3, group_id="CHAT_TOWER_A")
    assert len(read_res["digest_top_5"]) == 5
    assert read_res["remaining_unread_count"] == 7

    # Life-state guard blocks hospitalized agent from social posting
    (ag1_state / "life.json").write_text(json.dumps({"life_state": "HOSPITALIZED", "allow_llm": False}), encoding="utf-8")
    blocked_social = await sf.post_building_chat(agent_id=1, group_id="CHAT_TOWER_A", content="Test blocked")
    assert blocked_social["ok"] is False and blocked_social["code"] == "LIFE_STATE_BLOCKED"


@pytest.mark.asyncio
async def test_wi_g1_rumor_diffusion_meets_ac_v3_09_threshold(tmp_path: Path) -> None:
    """AC-V3-09: seeded item reaches >=30% of same-building residents in <=6 daytime ticks via >=2 channels."""
    zones, _ = _sample_zones_cps()
    run_dir = tmp_path / "run_diff"
    run_dir.mkdir(parents=True)
    events_path = run_dir / "urban_events.jsonl"
    events_path.write_text("", encoding="utf-8")
    reset_seq_cache(events_path)

    personas = [
        {
            "agent_id": idx,
            "full_name": f"Cư dân A-{idx}",
            "role_code": "RESIDENT",
            "role_title": "Cư dân",
            "group_type": "RESIDENT",
            "home_zone": "TOWER_A",
        }
        for idx in range(1, 21)
    ]
    psych_map = {
        str(idx): {
            "big_five": {"extraversion": 0.65},
            "capabilities": {"digital_literacy": 0.75},
            "info_channels": ["nhom_chat_toa", "truyen_mieng"],
        }
        for idx in range(1, 21)
    }
    sf = SocialFabricEnv(
        personas=personas,
        zones=zones,
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=2026,
    )
    t0 = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
    sf.t = t0
    root_item = sf.seed_information_item(
        agent_id=1,
        topic="Cắt nước bảo trì",
        content="Nghe nói 14h hôm nay cắt nước tháp A trong 2 giờ.",
        credibility=0.85,
        urgency=0.85,
    )

    for step_i in range(6):
        await sf.step(300, t0 + timedelta(minutes=5 * (step_i + 1)))

    known_by = root_item["known_by"]
    informed_count = len(known_by)
    channels_used = {
        ch
        for entry in known_by.values()
        for ch in (entry.get("channels") or [])
    }
    assert informed_count >= 6, f"Expected >=30% (>=6/20) informed within 6 ticks, got {informed_count}/20"
    assert len(channels_used) >= 2, f"Expected >=2 channels used in diffusion, got {channels_used}"
    for it in sf._info_items.values():
        assert it["origin_agent_id"] == 1


@pytest.mark.asyncio
async def test_wi_h1_wallet_purchase_credit_limit_daily_settlement_and_household_evacuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-V3-10 & DEC-V3-12=OPT-12-A: wallet debit, credit limit, daily settlement, household+dependent evacuation & /state."""
    RouterBase.validate_unique_tool_names(
        [
            UrbanCommAndIncidentEnv,
            HumanStateEnv,
            SocialFabricEnv,
            HouseholdEconomyEnv,
            DemegoWebPortalEnv,
            EvidenceAtlasSupportEnv,
        ]
    )

    ws = tmp_path / "ws_hh"
    ws.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setenv("ADMIN_BACKUP_KEY", "hh-bak-key")
    init_urban_sim_db(ws)
    ensure_platform_seed(ws)

    zones, cps = _sample_zones_cps()
    run_dir = ws / "urban_sim_runs" / "proj_hh" / "run_hh"
    run_dir.mkdir(parents=True)
    events_path = run_dir / "urban_events.jsonl"
    events_path.write_text("", encoding="utf-8")
    reset_seq_cache(events_path)

    hh_cfg_head = {
        "household_id": "HH-A-1001",
        "household_role": "HEAD",
        "dependents": [{"name": "Bé Na", "relation": "child", "age": 7}],
        "wallet": {
            "balance_vnd": 1_000_000.0,
            "credit_limit_vnd": 500_000.0,
            "monthly_income_vnd": 30_000_000.0,
            "daily_expense_vnd": 200_000.0,
        },
        "relationships": [{"target_agent_id": 2, "relation": "household", "strength": 0.98}],
    }
    hh_cfg_member = {"household_id": "HH-A-1001", "household_role": "MEMBER"}

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        p_resp = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "proj_hh",
                "name": "Household City",
                "description": "Test",
                "default_portal_url": "https://portal.example.com",
                "seed_mulberrylane_template": False,
            },
        )
        assert p_resp.status_code == 200
        proj_id = p_resp.json()["project"]["id"]

        for z in zones:
            client.post(f"/api/v1/urban-sim/projects/{proj_id}/zones", json=z)
        for cp in cps:
            client.post(f"/api/v1/urban-sim/projects/{proj_id}/checkpoints", json=cp)

        r1 = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas",
            json={
                "agent_id": 1,
                "full_name": "Anh Tuấn (Chủ hộ)",
                "role_code": "RESIDENT",
                "role_title": "Cư dân",
                "group_type": "RESIDENT",
                "software_access_enabled": False,
                "home_zone": "TOWER_A",
                "social_household": hh_cfg_head,
            },
        )
        r2 = client.post(
            f"/api/v1/urban-sim/projects/{proj_id}/personas",
            json={
                "agent_id": 2,
                "full_name": "Chị Mai (Thành viên)",
                "role_code": "RESIDENT",
                "role_title": "Cư dân",
                "group_type": "RESIDENT",
                "software_access_enabled": False,
                "home_zone": "TOWER_A",
                "social_household": hh_cfg_member,
            },
        )
        assert r1.status_code == 200 and r2.status_code == 200

        # Compile verifies SocialFabricEnv + HouseholdEconomyEnv wired cleanly
        with Session(get_engine(ws)) as sess:
            db_proj = sess.get(UrbanSimProject, proj_id)
            db_pers = list(sess.query(UrbanSimPersona).filter(UrbanSimPersona.project_id == proj_id).all())
            db_zones = list(sess.query(UrbanSimZone).filter(UrbanSimZone.project_id == proj_id).all())
            db_cps = list(sess.query(UrbanSimCheckpoint).filter(UrbanSimCheckpoint.project_id == proj_id).all())
            assert db_proj is not None
            bundle = compile_run_from_db(
                project=db_proj,
                personas=db_pers,
                atlas=None,
                zones=db_zones,
                checkpoints=db_cps,
                run_dir=run_dir,
                workspace_root=ws,
            )
            sess.add(
                UrbanSimRun(
                    id="run_hh",
                    project_id=proj_id,
                    run_number=1,
                    status="RUNNING",
                    run_dir=str(run_dir),
                    total_steps=5,
                    active_agent_count=2,
                )
            )
            sess.commit()

        cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
        mod_map = {m["module_type"]: m["kwargs"] for m in cfg["env_modules"]}
        assert "SocialFabricEnv" in mod_map and "HouseholdEconomyEnv" in mod_map

        hh_env = HouseholdEconomyEnv(**mod_map["HouseholdEconomyEnv"])
        sf_env = SocialFabricEnv(**mod_map["SocialFabricEnv"])
        comm_env = UrbanCommAndIncidentEnv(**mod_map["UrbanCommAndIncidentEnv"])

        # 1. Wallet debit exact amount + credit limit enforcement
        sp_ok = await hh_env.spend_from_wallet(
            agent_id=1,
            amount_vnd=1_200_000.0,
            item_name="Mua nhu yếu phẩm",
            merchant="Siêu thị nội khu",
            connector_ref="connector:shop_api",
        )
        assert sp_ok["ok"] is True
        assert sp_ok["balance_vnd"] == -200_000.0

        sp_over = await hh_env.spend_from_wallet(
            agent_id=2,
            amount_vnd=400_000.0,
            item_name="Đặt hàng vượt hạn mức",
        )
        assert sp_over["ok"] is False and sp_over["code"] == "INSUFFICIENT_FUNDS"
        assert hh_env._wallets["HH-A-1001"]["balance_vnd"] == -200_000.0  # unchanged!

        # 2. Daily income & expense settlement on date rollover (+1_000_000 - 200_000 = +800_000 -> 600_000)
        await hh_env.step(300, datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc))
        await hh_env.step(1800, datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc))
        assert hh_env._wallets["HH-A-1001"]["balance_vnd"] == 600_000.0

        # 3. Household evacuation moves head + member + dependents together into PARK
        evac_res = await hh_env.evacuate_household(
            agent_id=1,
            target_zone="PARK",
            target_checkpoint_key="CP_PARK",
            reason="Cảnh báo cháy tầng 12",
        )
        assert evac_res["ok"] is True
        assert set(evac_res["members_evacuated"]) == {1, 2}
        assert evac_res["dependents_evacuated"] == ["Bé Na"]
        assert hh_env._households["HH-A-1001"]["dependents"][0]["current_zone"] == "PARK"

        # UrbanCommAndIncidentEnv picks up pending evacuation command and moves both members via SpatialMovementEngine
        await comm_env.step(600, datetime(2026, 11, 28, 6, 10, tzinfo=timezone.utc))
        assert comm_env._agent_zones[1] == "PARK"
        assert comm_env._agent_zones[2] == "PARK"

        # Persist and check /state API exposes wallet_balance_vnd, household_id, dependents_count, evacuation_status & social_summary
        await hh_env.to_workspace(run_dir / "env" / "HouseholdEconomyEnv")
        await sf_env.to_workspace(run_dir / "env" / "SocialFabricEnv")
        await comm_env.to_workspace(run_dir / "env" / "UrbanCommAndIncidentEnv")

        st_resp = client.get(f"/api/v1/urban-sim/projects/{proj_id}/runs/run_hh/state")
        assert st_resp.status_code == 200
        body = st_resp.json()
        assert body["social_summary"]["evacuating_households"] == 1
        by_aid = {row["agent_id"]: row for row in body["agent_statuses"]}
        assert by_aid[1]["household_id"] == "HH-A-1001"
        assert by_aid[1]["dependents_count"] == 1
        assert by_aid[1]["wallet_balance_vnd"] == 600_000.0
        assert by_aid[1]["evacuation_status"] == "EVACUATING"
        assert by_aid[2]["household_id"] == "HH-A-1001"
        assert by_aid[2]["evacuation_status"] == "EVACUATING"
