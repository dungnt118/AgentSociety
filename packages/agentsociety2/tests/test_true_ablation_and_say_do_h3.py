"""Tests for Wave H3 True Ablation (tautology-free) & upgraded Say–Do Gap / Distortion Audit."""

from __future__ import annotations

import json
from pathlib import Path

from agentsociety2.evaluation.ablation import evaluate_two_stage_ablation_pillar
from agentsociety2.evaluation.distortion_audit import audit_run_distortions
from agentsociety2.evaluation.say_do_gap import SayDoGapAuditor


def test_true_ablation_never_swaps_to_manipulation_check():
    """INV-H04: Dù công tắc mô-đun có p < 0.05, nếu hành vi đầu ra p >= 0.05 thì vẫn KHÔNG được PASS."""
    res = evaluate_two_stage_ablation_pillar(
        variant_key="no_reflection",
        pillar_name_vi="Tắt Phản tư Phân tầng (L2 Reflection)",
        suite="A",
        downstream_full=[0.50, 0.51, 0.50, 0.49, 0.52],
        downstream_ablated=[0.50, 0.50, 0.51, 0.49, 0.51],
        downstream_metric_name="day2_direct_learning_score",
        downstream_label_vi="Điểm tự học hành vi đầu ra",
        manipulation_full=[4.0, 5.0, 4.0, 5.0, 4.0],
        manipulation_ablated=[0.0, 0.0, 0.0, 0.0, 0.0],
        manipulation_metric_name="grounded_lessons_count",
        manipulation_label_vi="Số bài học rút ra được",
        seed=42,
        n_permutations=2000,
    )
    assert res.tautology_guard_enforced is True
    assert res.manipulation_check is not None
    assert res.manipulation_check_passed is True
    assert res.downstream_outcome is not None
    assert res.downstream_outcome.statistically_significant is False
    assert res.inv_h04_verdict == "FLAG_DECORATIVE_REVIEW"
    assert res.stat.metric_name == "day2_direct_learning_score"


def test_say_do_gap_and_distortion_extract_mind_pulses_and_drainage(tmp_path: Path):
    """SayDoGapAuditor & DistortionAudit đọc mind_pulses.jsonl và SOCIETY_STEP.json để bắt xung lực & drainage."""
    run_dir = tmp_path / "run_h3_audit"
    state_dir = run_dir / "agents" / "agent_1" / "state"
    mem_dir = run_dir / "agents" / "agent_1" / "memory"
    state_dir.mkdir(parents=True)
    mem_dir.mkdir(parents=True)

    (run_dir / "agents" / "agent_1" / "AGENT.json").write_text(
        json.dumps({"id": 1, "name": "Minh BQL", "profile": {"full_name": "Minh BQL", "group_type": "BQL", "role_title": "Lễ tân"}}),
        encoding="utf-8",
    )
    (run_dir / "SOCIETY_STEP.json").write_text(
        json.dumps({"step_count": 10, "drainage_steps_executed": 2, "pending_drainage_items": {"total_pending": 0}}),
        encoding="utf-8",
    )
    (state_dir / "human_state.json").write_text(
        json.dumps({"stress": 0.45, "fatigue": 0.35}),
        encoding="utf-8",
    )
    (state_dir / "mind_pulses.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"step": 2, "emotion_tag": "annoyed", "chosen_impulse": "delay", "contradiction_triggered": True}),
                json.dumps({"step": 9, "emotion_tag": "focused", "chosen_impulse": "act_direct", "contradiction_triggered": False}),
                json.dumps({"step": 10, "emotion_tag": "overwhelmed", "chosen_impulse": "act_direct", "contradiction_triggered": True}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # Claim at step 1, acted on in drainage step 9 (9 > main_step_cutoff 8)
    (mem_dir / "episodes.jsonl").write_text(
        json.dumps({"id": "e1", "type": "commitment", "text": "Tôi sẽ kiểm tra và xử lý phiếu phản ánh cho cư dân ngay.", "step_index": 1, "sim_time": "2026-06-15T08:05:00+07:00"}) + "\n",
        encoding="utf-8",
    )
    (run_dir / "urban_events.jsonl").write_text(
        json.dumps({
            "step_index": 9,
            "sim_time": "2026-06-15T09:10:00+07:00",
            "agent_id": 1,
            "stream": "ATLAS",
            "action": "ask_support",
            "ok": True,
            "summary": "Hỏi EvidenceAtlas quy trình xử lý phiếu phản ánh",
        }) + "\n",
        encoding="utf-8",
    )

    say_do = SayDoGapAuditor().audit_run(run_dir, run_id="run_h3_audit")
    assert len(say_do.pairs) >= 1
    p0 = say_do.pairs[0]
    assert p0.resolved_in_drainage is True
    assert say_do.drainage_resolved_count >= 1
    assert p0.subjective_impulse == "act_direct"

    dist = audit_run_distortions(run_dir, run_id="run_h3_audit")
    mode8 = next(m for m in dist.modes if m.mode_id == "hyper_rationality_index")
    assert "compliance_in_conflict_rate" in mode8.details
    assert mode8.details["compliance_in_conflict_rate"] == 0.5
