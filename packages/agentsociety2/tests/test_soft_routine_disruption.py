"""Tests for G1 Soft Routine Disruption (human state + L2 concerns + deterministic seed)."""

from __future__ import annotations

from agentsociety2.backend.services.urban_sim.routine_compiler import (
    evaluate_soft_routine_disruption,
)


def test_soft_routine_disruption_respects_stress_fatigue_and_sleep() -> None:
    """Stress/fatigue vượt ngưỡng làm gián đoạn lịch làm việc mềm nhưng không phá giấc ngủ bình thường."""
    work_slot = {"activity": "morning_operations", "idle_skip": False}
    sleep_slot = {"activity": "sleep", "idle_skip": True}

    calm = evaluate_soft_routine_disruption(
        work_slot,
        {"stress": 0.25, "fatigue": 0.3, "hunger": 0.2, "life_state": "ACTIVE"},
        stress_threshold=0.72,
        fatigue_threshold=0.75,
        seed=42,
        agent_id=3,
    )
    assert calm["disrupted"] is False

    stressed = evaluate_soft_routine_disruption(
        work_slot,
        {"stress": 0.85, "fatigue": 0.4, "hunger": 0.2, "life_state": "ACTIVE"},
        stress_threshold=0.72,
        fatigue_threshold=0.75,
        seed=42,
        agent_id=3,
    )
    assert stressed["disrupted"] is True
    assert stressed["trigger"] == "high_stress"
    assert "căng thẳng" in stressed["reason_vi"].lower()

    # Sleep slot bình thường không bị phá vỡ dù stress cao nếu không có sự cố khẩn cấp
    sleep_calm = evaluate_soft_routine_disruption(
        sleep_slot,
        {"stress": 0.85, "fatigue": 0.8, "life_state": "ACTIVE"},
        seed=42,
        agent_id=3,
    )
    assert sleep_calm["disrupted"] is False

    # Sự cố khẩn cấp bên ngoài có thể phá vỡ cả lúc ngủ
    urgent = evaluate_soft_routine_disruption(
        sleep_slot,
        {"stress": 0.2, "fatigue": 0.2, "life_state": "ACTIVE"},
        external_event={"urgent": True, "title": "Báo cháy giả tại Tháp A"},
        seed=42,
        agent_id=3,
    )
    assert urgent["disrupted"] is True
    assert urgent["trigger"] == "external_urgent_event"
