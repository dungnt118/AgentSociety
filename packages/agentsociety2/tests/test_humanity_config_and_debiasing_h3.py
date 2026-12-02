"""Unit & integration checks for Wave H3 3-Layer Parameterized Humanity Profile and Behavioral De-Biasing."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from agentsociety2.agent.humanity_config import (
    BehavioralEconomicsTraits,
    HumanityMechanicsConfig,
    merge_humanity_mechanics_config,
    parse_humanity_mechanics_config,
    render_behavioral_framing_block,
    sample_behavioral_economics_traits,
)
from agentsociety2.agent.identity import PersonIdentitySpec, render_iss_block
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import UrbanSimPersona, UrbanSimProject
from agentsociety2.contrib.agent.public_goods_agent import PublicGoodsAgent
from agentsociety2.contrib.agent.trust_game_agent import TrustGameAgent
from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv


def test_humanity_config_merge_priority_and_seeded_sampling():
    """Tầng 3 Experiment Override ghi đè đúng Tầng 1 Project và giữ nguyên các khóa khác."""
    proj_cfg = parse_humanity_mechanics_config(
        {
            "work_friction_stress_scale": 1.4,
            "emotional_contagion_scale": 0.8,
            "population_prior_preset": "high_trust_cooperative",
        }
    )
    assert proj_cfg.population_prior.reciprocity.mean > 0.70

    merged = merge_humanity_mechanics_config(
        proj_cfg,
        {
            "emotional_contagion_scale": 0.2,
            "enable_reflection": False,
            "population_prior_preset": "pragmatic_cautious",
        },
    )
    assert merged.work_friction_stress_scale == 1.4
    assert merged.emotional_contagion_scale == 0.2
    assert merged.enable_reflection is False
    assert merged.population_prior.present_bias.mean > 0.60

    t1 = sample_behavioral_economics_traits(seed=42, agent_id=7, population_prior=merged.population_prior)
    t2 = sample_behavioral_economics_traits(seed=42, agent_id=7, population_prior=merged.population_prior)
    assert t1.model_dump() == t2.model_dump()


def test_env_mechanics_scales_affect_runtime_and_restore(tmp_path: Path):
    """Tham số hóa Tầng 1/3 thực sự tác động tới stress ma sát, tam sao thất bản và sống sót qua to_workspace/restore."""
    r1 = tmp_path / "r1"
    r1.mkdir()
    agent_dir = r1 / "agents" / "agent_0001" / "state"
    agent_dir.mkdir(parents=True)
    (agent_dir / "step_friction_feedback.json").write_text(
        json.dumps({"step_count": 1, "web_error_count": 2, "permission_denied_count": 0, "unhelpful_support_count": 0, "task_resolved_count": 0, "social_conflict_count": 0}),
        encoding="utf-8",
    )

    personas = [{"agent_id": 1, "full_name": "Nguyen A", "role_code": "BQL_STAFF", "group_type": "BQL", "home_zone": "LOBBY"}]
    env_low = HumanStateEnv(personas=personas, run_dir=str(r1), run_seed=42, work_friction_stress_scale=0.5)
    env_high = HumanStateEnv(personas=personas, run_dir=str(r1), run_seed=42, work_friction_stress_scale=2.0)

    t0 = datetime(2026, 6, 15, 9, 0)
    asyncio.run(env_low.step(300, t0))
    asyncio.run(env_high.step(300, t0))
    assert env_high._states[1]["stress"] > env_low._states[1]["stress"]

    ws_hs = tmp_path / "ws_hs"
    ws_hs.mkdir()
    asyncio.run(env_high.to_workspace(ws_hs))
    env_restored = HumanStateEnv(personas=personas, run_dir=str(r1), work_friction_stress_scale=1.0)
    assert asyncio.run(env_restored.restore(ws_hs)) is True
    assert env_restored._work_friction_stress_scale == 2.0

    # Rumor drift intensity = 0.0 -> zero drift even at hop >= 2
    sf_zero = SocialFabricEnv(
        personas=personas,
        zones=[{"zone_key": "LOBBY", "name": "Lobby"}],
        run_dir=str(r1),
        rumor_drift_min_hop=2,
        rumor_drift_intensity=0.0,
        broken_promise_expiry_ticks=5,
    )
    sf_high = SocialFabricEnv(
        personas=personas,
        zones=[{"zone_key": "LOBBY", "name": "Lobby"}],
        run_dir=str(r1),
        rumor_drift_min_hop=2,
        rumor_drift_intensity=1.8,
        broken_promise_expiry_ticks=5,
    )
    parent_msg = {
        "root_item_id": "msg_1",
        "hop_count": 2,
        "original_content": "Thang máy tòa A vừa báo lỗi cửa tầng 5, kỹ thuật đang kiểm tra",
        "content": "Thang máy tòa A vừa báo lỗi cửa tầng 5, kỹ thuật đang kiểm tra",
    }
    txt0, markers0, drift0 = sf_zero._apply_perspective_rumor_drift(actor_id=1, parent_item=parent_msg, source_channel="chat")
    txt1, markers1, drift1 = sf_high._apply_perspective_rumor_drift(actor_id=1, parent_item=parent_msg, source_channel="chat")
    assert txt0 == parent_msg["content"]
    assert markers0 == []
    assert drift0 == 0.0
    assert len(markers1) >= 1 and drift1 > 0.0
    ws_sf = tmp_path / "ws_sf"
    ws_sf.mkdir()
    asyncio.run(sf_high.to_workspace(ws_sf))
    sf_restored = SocialFabricEnv(personas=personas, zones=[{"zone_key": "LOBBY", "name": "Lobby"}], run_dir=str(r1))
    assert asyncio.run(sf_restored.restore(ws_sf)) is True
    assert sf_restored._broken_promise_expiry_ticks == 5
    assert sf_restored._rumor_drift_intensity == 1.8


def test_behavioral_economics_debiasing_framing_and_parser_safety(tmp_path: Path):
    """TrustGameAgent & PublicGoodsAgent dựng khung tự nhiên khi có behavioral_economics và parse số nguyên an toàn."""
    be = BehavioralEconomicsTraits(reciprocity=0.82, inequity_aversion=0.76, risk_tolerance=0.61, satisficing=0.70, present_bias=0.40)
    block = render_behavioral_framing_block(be, language="en")
    assert "reciprocity=0.82" in block
    assert "inequity_aversion=0.76" in block

    tg_ws = tmp_path / "tg_ws"
    TrustGameAgent.create(
        tg_ws,
        profile={
            "id": 1,
            "name": "Minh",
            "age": 34,
            "gender": "Female",
            "education": "Bachelor",
            "occupation": "Accountant",
            "personality": "Warm",
            "behavioral_economics": be.model_dump(),
        },
        config={"role": "Trustor", "num_rounds": 1, "initial_funds": 10, "multiplication_factor": 3, "partner_name": "Lan"},
    )
    dummy_proxy = SimpleNamespace(
        env=None,
        llm=SimpleNamespace(
            default=SimpleNamespace(model_name="mock-cpu"),
            behavior=SimpleNamespace(model_name="mock-gpu"),
            coder=None,
            dual_model_active=True,
        ),
        embedding=None,
    )
    tg = asyncio.run(TrustGameAgent.from_workspace(tg_ws, service_proxy=dummy_proxy))
    t_prompt = tg._build_trustor_prompt(1, 10, 3, 1, 10, "")
    assert "Human Decision Tendencies" in t_prompt
    assert "Maximize your total coins" not in t_prompt
    assert tg._parse_amount("After weighing trust and fairness, Amount: 6", "Trustor", 10) == 6

    pg_ws = tmp_path / "pg_ws"
    PublicGoodsAgent.create(
        pg_ws,
        profile={"id": 2, "name": "Lan", "behavioral_economics": be.model_dump()},
        config={"num_rounds": 1, "num_agents": 4, "initial_endowment": 20, "public_pool_multiplier": 1.6},
    )
    pg = asyncio.run(PublicGoodsAgent.from_workspace(pg_ws, service_proxy=dummy_proxy))
    assert pg._behavioral_framing_block() != ""


def test_compiler_respects_pinned_and_embeds_humanity_config(tmp_path: Path):
    """Compiler nạp config Tầng 1+3 vào v3_manifest.json, steps.yaml và tôn trọng cờ pinned ở Tầng 2."""
    spec_pinned = PersonIdentitySpec()
    spec_pinned.l0.behavioral_economics = BehavioralEconomicsTraits(
        reciprocity=0.91, inequity_aversion=0.88, risk_tolerance=0.22, satisficing=0.65, present_bias=0.33, pinned=True
    )
    spec_unpinned = PersonIdentitySpec()

    proj = UrbanSimProject(
        id="proj_test_h3",
        slug="test-h3",
        name="Test H3",
        default_portal_url="",
        web_app_profile_json=json.dumps({"preset_key": "no_web_app", "enabled": False}),
        adaptive_tick_enabled=True,
        fractal_drainage_steps=2,
        humanity_mechanics_json=HumanityMechanicsConfig(
            work_friction_stress_scale=1.35,
            fractal_hot_stress_threshold=0.68,
            population_prior_preset="high_trust_cooperative",
        ).model_dump_json(),
    )
    p1 = UrbanSimPersona(
        id="per_1",
        project_id="proj_test_h3",
        agent_id=1,
        full_name="Pinned Agent",
        role_code="RESIDENT",
        role_title="Cu dan",
        group_type="RESIDENT",
        software_access_enabled=False,
        is_pilot_member=True,
        is_active=True,
        home_zone="LOBBY",
        identity_spec_json=spec_pinned.model_dump_json(),
    )
    p2 = UrbanSimPersona(
        id="per_2",
        project_id="proj_test_h3",
        agent_id=2,
        full_name="Unpinned Agent",
        role_code="RESIDENT",
        role_title="Cu dan",
        group_type="RESIDENT",
        software_access_enabled=False,
        is_pilot_member=True,
        is_active=True,
        home_zone="LOBBY",
        identity_spec_json=spec_unpinned.model_dump_json(),
    )
    run_dir = tmp_path / "run_h3"
    bundle = compile_run_from_db(
        project=proj,
        personas=[p1, p2],
        atlas=None,
        zones=[],
        checkpoints=[],
        connectors=[],
        event_templates=[],
        event_schedules=[],
        run_seed=99,
        disable_portal_env=True,
        humanity_overrides={
            "population_prior_preset": "pragmatic_cautious",
            "emotional_contagion_scale": 0.4,
            "enable_reflection": False,
        },
        run_dir=run_dir,
        workspace_root=tmp_path,
    )
    manifest = json.loads((run_dir / "init" / "v3_manifest.json").read_text(encoding="utf-8"))
    assert manifest["humanity_mechanics_config"]["work_friction_stress_scale"] == 1.35
    assert manifest["humanity_mechanics_config"]["emotional_contagion_scale"] == 0.4
    assert manifest["humanity_mechanics_config"]["enable_reflection"] is False

    cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
    agents = {a["agent_id"]: a["kwargs"] for a in cfg["agents"]}
    assert agents[1]["profile"]["behavioral_economics"]["reciprocity"] == 0.91
    assert agents[1]["profile"]["behavioral_economics"]["pinned"] is True
    assert agents[2]["enable_reflection"] is False

    # ISS block includes behavioral tendencies
    iss_rendered = render_iss_block(spec_pinned)
    assert iss_rendered["L0_innate"]["behavioral_economics"]["reciprocity"] == 0.91
    assert iss_rendered["L0_innate"]["behavioral_economics"]["pinned"] is True
