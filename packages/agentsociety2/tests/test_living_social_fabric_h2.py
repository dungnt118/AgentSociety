"""Tests cho Living SocialFabricEnv & Emotional Contagion -> HumanStateEnv (Wave H2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agentsociety2.contrib.env.human_state_env import HumanStateEnv
from agentsociety2.contrib.env.social_fabric_env import SocialFabricEnv


def _sample_social_setup(run_dir: Path) -> tuple[list[dict], dict[int, dict]]:
    personas = [
        {"agent_id": 1, "full_name": "Lan (Lễ tân)", "role_title": "Lễ tân", "home_zone": "LOBBY", "group_type": "BQL"},
        {"agent_id": 2, "full_name": "Minh (Kỹ thuật)", "role_title": "Kỹ sư", "home_zone": "LOBBY", "group_type": "BQL"},
        {"agent_id": 3, "full_name": "Hoa (Cư dân)", "role_title": "Cư dân", "home_zone": "LOBBY", "group_type": "RESIDENT"},
        {"agent_id": 4, "full_name": "Tuấn (An ninh)", "role_title": "An ninh", "home_zone": "TOWER_A", "group_type": "BQL"},
    ]
    psych_map = {
        1: {"big_five": {"neuroticism": 0.85, "conscientiousness": 0.7, "agreeableness": 0.65, "extraversion": 0.6}, "trust_baseline": 0.55},
        2: {"big_five": {"neuroticism": 0.30, "conscientiousness": 0.40, "agreeableness": 0.50, "extraversion": 0.55}, "trust_baseline": 0.50},
        3: {"big_five": {"neuroticism": 0.75, "conscientiousness": 0.42, "agreeableness": 0.45, "extraversion": 0.7}, "trust_baseline": 0.45},
        4: {"big_five": {"neuroticism": 0.25, "conscientiousness": 0.60, "agreeableness": 0.75, "extraversion": 0.5}, "trust_baseline": 0.60},
    }
    for aid in (1, 2, 3, 4):
        (run_dir / "agents" / f"agent_{aid:04d}" / "state").mkdir(parents=True, exist_ok=True)
    return personas, psych_map


def _edge(sf: SocialFabricEnv, src: int, dst: int) -> dict:
    for r in sf._relationships[src]:
        if int(r["target_agent_id"]) == dst:
            return r
    raise KeyError((src, dst))


@pytest.mark.asyncio
async def test_trust_evolution_broken_promise_and_mundane_chat(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_social_h2"
    personas, psych_map = _sample_social_setup(run_dir)
    events_path = run_dir / "urban_events.jsonl"
    sf = SocialFabricEnv(
        personas=personas,
        zones=[{"zone_key": "LOBBY", "name": "Sảnh chính"}, {"zone_key": "TOWER_A", "name": "Tòa A"}],
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=42,
        social_cooldown_minutes=0,
    )
    sf._bind_workspace(run_dir / "env" / "SocialFabricEnv")

    base_t = datetime(2026, 6, 15, 9, 0, tzinfo=UTC)
    sf.t = base_t
    await sf.step(300, base_t)
    trust_init_12 = float(_edge(sf, 1, 2)["trust_score"])

    # Minh hứa sẽ kiểm tra ngay cho Lan -> tạo pending commitment
    res_p = await sf.message_contact(1, 2, "Nhờ anh Minh xem giúp van nước tầng 3.")
    assert res_p["ok"] is True
    await sf.message_contact(2, 1, "Để tôi kiểm tra ngay chút nữa tôi báo lại chị Lan nhé!")
    assert any(cm["status"] == "open" and cm["promiser_id"] == 2 for cm in sf._pending_social_commitments)

    # Trôi qua 3 bước không phản hồi -> vỡ lời hứa, trust của Lan dành cho Minh giảm mạnh
    for i in range(1, 4):
        await sf.step(300, base_t + timedelta(minutes=10 * i))

    edge_12_after_break = _edge(sf, 1, 2)
    assert edge_12_after_break["broken_promise_count"] >= 1
    assert float(edge_12_after_break["trust_score"]) < trust_init_12
    assert edge_12_after_break["last_sentiment"] == "resentful"

    # Trò chuyện đời thường socialize_mundane làm ấm quan hệ giữa Lan và Hoa
    trust_13_before = float(_edge(sf, 1, 3)["trust_score"])
    warm_res = await sf.socialize_mundane(1, "Sáng nay uống cà phê chưa em?", target_agent_id=3)
    assert warm_res["ok"] is True
    assert float(_edge(sf, 1, 3)["trust_score"]) > trust_13_before
    assert sf._mundane_chats_count == 1

    # Round-trip to_workspace / restore bảo toàn đầy đủ trạng thái H2
    await sf.to_workspace()
    sf2 = SocialFabricEnv(personas=personas, psych_map=psych_map, run_seed=42)
    assert await sf2.restore(run_dir / "env" / "SocialFabricEnv") is True
    assert _edge(sf2, 1, 2)["broken_promise_count"] >= 1
    assert sf2._mundane_chats_count == 1


@pytest.mark.asyncio
async def test_perspective_rumor_drift_and_emotional_contagion_to_human_state(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_rumor_contagion"
    personas, psych_map = _sample_social_setup(run_dir)
    events_path = run_dir / "urban_events.jsonl"
    sf = SocialFabricEnv(
        personas=personas,
        zones=[{"zone_key": "LOBBY", "name": "Sảnh chính"}],
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=99,
        social_cooldown_minutes=0,
    )
    sf._bind_workspace(run_dir / "env" / "SocialFabricEnv")
    hs = HumanStateEnv(
        personas=personas,
        psych_map=psych_map,
        events_log_path=str(events_path),
        run_dir=str(run_dir),
        run_seed=99,
    )
    t0 = datetime(2026, 6, 15, 9, 0, tzinfo=UTC)
    await hs.step(300, t0)
    lan_stress_before = hs._states[1]["stress"]

    # Hop 0 -> Hop 1 -> Hop 2 (tới Hoa có neuroticism=0.75 -> rumor drift tất định)
    seed_it = sf.seed_information_item(4, "Áp lực nước", "Bơm nước tầng hầm B1 đang bảo trì, dự kiến 11h xong.")
    hop1 = await sf.message_contact(4, 2, seed_it["content"], topic=seed_it["topic"], parent_item_id=seed_it["item_id"])
    hop2 = await sf.share_information_item(2, hop1["item_id"], "direct_contact", target_id="3")
    assert hop2["ok"] is True
    hop2_item = sf._info_items[hop2["item_id"]]
    assert hop2_item["hop_count"] == 2
    assert float(hop2_item["drift_score"]) > 0.0
    assert hop2_item["original_content"] == seed_it["content"]
    assert sf._rumor_drift_count >= 1

    # Tin nhắn căng thẳng/giận dữ truyền sang Lan -> tạo social_contagion_feedback.json -> HumanStateEnv tăng stress
    await sf.message_contact(3, 1, "Quá tải rồi! Mất nước, lỗi ầm ĩ, cư dân đang khiếu nại rất bực và gay gắt!")
    await sf.step(300, t0 + timedelta(minutes=5))
    cg_file = run_dir / "agents" / "agent_0001" / "state" / "social_contagion_feedback.json"
    assert cg_file.is_file()
    cg_payload = json.loads(cg_file.read_text(encoding="utf-8"))
    assert float(cg_payload["stress_delta"]) > 0.0

    await hs.step(300, t0 + timedelta(minutes=10))
    assert hs._states[1]["stress"] > lan_stress_before
    ev_lines = events_path.read_text(encoding="utf-8")
    assert '"rumor_perspective_drift"' in ev_lines
    assert '"emotional_contagion_impact"' in ev_lines
