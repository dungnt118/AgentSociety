"""Automated tests for Wave H4 (Option 2): Real-Human Grounding Studio & Counterfactual Pre-Release Lab."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentsociety2.agent.persona_grounding import (
    anonymize_interview_text,
    apply_observed_behavior_to_identity_spec,
    compose_guided_interview_text,
    compute_grounding_quality_score,
    extract_observed_behavior_profile,
    ground_persona,
)
from agentsociety2.backend.services.urban_sim.experiments_lab import (
    compare_two_runs_counterfactual,
    compute_pre_release_verdict_and_quality_rubric,
    extract_run_research_metrics,
)
from agentsociety2.backend.services.urban_sim.human_grounding_studio import (
    extract_sim_values_from_run_source,
    get_grounding_studio_templates,
    parse_real_human_batch_payload,
)
from agentsociety2.evaluation.empirical_calibration import (
    compute_human_test_retest_ceiling,
    evaluate_empirical_calibration,
    get_empirical_pack,
)
from agentsociety2.society.models import WhisperStep


def test_guided_interview_pii_scrub_apartment_and_quality_score() -> None:
    tpl = get_grounding_studio_templates()
    composed, filled = compose_guided_interview_text(tpl["sample_guided_modules"])
    assert filled == 6
    assert "0912345678" in composed

    redacted, counts = anonymize_interview_text(composed, scrub_apartment_codes=True)
    assert counts["phone"] >= 1
    assert counts["email"] >= 1
    assert counts["apartment_code"] >= 1
    assert "0912345678" not in redacted
    assert "giamdoc@mulberrylane.vn" not in redacted
    assert "ZA12A01" not in redacted

    q = compute_grounding_quality_score(
        consent_id="CONSENT-ML-2026-001",
        redaction_counts=counts,
        redacted_text=redacted,
        modules_filled=filled,
        has_behavior_logs=True,
        has_holdout_answers=True,
    )
    assert q["score_0_100"] == 100
    assert q["grade"] == "HIGH"
    assert q["pii_residual_detected"] is False


def test_batch_real_human_csv_and_gum_behavior_log_importer() -> None:
    tpl = get_grounding_studio_templates()
    parsed = parse_real_human_batch_payload(
        tpl["sample_batch_csv"],
        fmt="csv",
        personas_by_agent_id={1: {"id": "p1", "agent_id": 1, "full_name": "Giám đốc", "role_code": "BQL_DIRECTOR"}},
        scrub_apartment_codes=True,
    )
    assert parsed["total_rows"] == 5
    assert parsed["valid_count"] == 5
    assert parsed["error_count"] == 0
    assert parsed["total_redactions"]["phone"] >= 3
    assert parsed["total_redactions"]["email"] >= 2
    assert parsed["total_redactions"]["id_number"] >= 1
    assert parsed["total_redactions"]["apartment_code"] >= 2
    assert len(parsed["holdout_distribution"]) == 5

    events = [json.loads(ln) for ln in tpl["sample_behavior_log_jsonl"].splitlines() if ln.strip()]
    prof = extract_observed_behavior_profile(events)
    assert prof["total_events"] == 6
    assert "/login" in prof["struggling_screens"]
    assert "/ext/ticket" in prof["known_screens"]
    assert prof["observed_abandon_rate"] > 0.2

    spec, _ = ground_persona("exploratory_enriched", base_meta={"agent_id": 1, "full_name": "Giám đốc"})
    spec = apply_observed_behavior_to_identity_spec(spec, prof)
    assert spec.l1.friction_thresholds.max_web_retries_before_help == prof["observed_retry_tolerance"]
    assert "tool_workflows" in (spec.initial_epistemic_seed or {})
    assert spec.initial_epistemic_seed["tool_workflows"]["/login"]["status"] == "unknown"
    assert spec.initial_epistemic_seed["tool_workflows"]["/ext/ticket"]["status"] == "mastered"


def test_test_retest_ceiling_and_empirical_calibration_distribution_rubric(tmp_path: Path) -> None:
    tpl = get_grounding_studio_templates()
    rt = tpl["sample_test_retest"]
    ceil_res = compute_human_test_retest_ceiling(rt["wave1"], rt["wave2"], scale_min=0.0, scale_max=1.0)
    assert 0.85 <= ceil_res["test_retest_ceiling"] <= 0.99
    assert ceil_res["pearson_r"] > 0.85
    assert ceil_res["ci95_low"] <= ceil_res["test_retest_ceiling"] <= ceil_res["ci95_high"]

    # Extract values from a run research dashboard
    run_dir = tmp_path / "urbrun_test"
    rd_dir = run_dir / "research_dashboards"
    rd_dir.mkdir(parents=True, exist_ok=True)
    pack = get_empirical_pack("ux_usability_friction_gt")
    matrix = [
        {"agent_id": idx + 1, "overall_frustration_pct": int(round(v * 100)), "overall_happy_pct": int(round((1 - v) * 100))}
        for idx, v in enumerate(pack.holdout_reference_distribution)
    ]
    (rd_dir / "rdash_test.json").write_text(
        json.dumps({"dashboard_id": "rdash_test", "dashboard_name": "Test Dash", "persona_matrix": matrix}),
        encoding="utf-8",
    )
    ext = extract_sim_values_from_run_source(
        run_dir,
        source_mode="run_research_dashboard",
        dashboard_id="rdash_test",
        metric_key="overall_frustration_pct",
    )
    assert len(ext["values"]) == len(pack.holdout_reference_distribution)

    cal_ok = evaluate_empirical_calibration(
        ext["values"],
        pack,
        run_id="urbrun_test",
        source_meta=ext["source_meta"],
    )
    assert cal_ok.promoted is True
    assert cal_ok.calibration_label == "CALIBRATED_EMPIRICAL"
    assert len(cal_ok.distribution_comparison["bin_labels"]) == 8
    assert len(cal_ok.quality_rubric) == 4
    assert all(c["passed"] for c in cal_ok.quality_rubric)

    # Missing consent MUST be refused (INV-H05)
    bad_pack = pack.model_copy(deep=True)
    bad_pack.consent_audit = None
    cal_denied = evaluate_empirical_calibration(ext["values"], bad_pack, run_id="urbrun_test")
    assert cal_denied.promoted is False
    assert cal_denied.calibration_label == "UNVERIFIED_EXPLORATORY"


def test_whisper_step_schema_and_counterfactual_run_comparison_verdict(tmp_path: Path) -> None:
    # Verify WhisperStep validates exact dict structure emitted by compiler.py
    ws_obj = WhisperStep.model_validate(
        {
            "type": "whisper",
            "target_agent_ids": [1, 2],
            "thought": "Nghe nói phần mềm QLTN bản mới đã sửa lỗi OTP.",
            "poignancy": 0.85,
            "branch_label": "counterfactual_b",
        }
    )
    assert ws_obj.target_agent_ids == [1, 2]

    # Build two synthetic run dirs with Research Dashboard results to verify GO / NO_GO & quote diffs
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    for rdir, happy, frust, quote in (
        (dir_a, 28.0, 72.0, "Mắc kẹt ở màn hình đăng nhập rất bực."),
        (dir_b, 68.0, 24.0, "Đăng nhập mượt hơn hẳn, tra cứu sự vụ nhanh."),
    ):
        (rdir / "research_dashboards").mkdir(parents=True, exist_ok=True)
        (rdir / "research_dashboards" / "rdash_exec.json").write_text(
            json.dumps(
                {
                    "dashboard_id": "rdash_exec",
                    "dashboard_name": "Dashboard Lãnh đạo",
                    "cohort_meta": {"responded_n": 2, "zero_mutation_verified_all": True, "model_used": "gpt-6-luna"},
                    "overall_kpis": {
                        "happy_pct_mean": happy,
                        "frustration_pct_mean": frust,
                        "negative_personas_count": 2 if frust > 50 else 0,
                    },
                    "persona_matrix": [
                        {
                            "agent_id": 1,
                            "full_name": "Giám đốc Dự án",
                            "overall_happy_pct": int(happy),
                            "overall_frustration_pct": int(frust),
                            "overall_sentiment": "negative" if frust > 50 else "positive",
                            "headline_quote": quote,
                            "used_fallback": False,
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    run_a = SimpleNamespace(id="run_a", run_number=25, status="COMPLETED", variant_key="control", total_cost_usd=1.0, active_agent_count=2)
    run_b = SimpleNamespace(id="run_b", run_number=26, status="COMPLETED", variant_key="counterfactual", total_cost_usd=1.0, active_agent_count=2)
    cmp_res = compare_two_runs_counterfactual(
        control_run_dir=dir_a,
        treatment_run_dir=dir_b,
        control_run=run_a,  # type: ignore[arg-type]
        treatment_run=run_b,  # type: ignore[arg-type]
    )
    assert len(cmp_res["dashboard_ab_comparisons"]) == 1
    d_ab = cmp_res["dashboard_ab_comparisons"][0]
    assert d_ab["delta_happy_pct"] == 40.0
    assert d_ab["delta_frustration_pct"] == -48.0
    assert len(d_ab["quote_diffs"]) == 1
    assert cmp_res["output_quality_rubric"]["score_0_100"] >= 50

    # Test NO_GO verdict when frustration spikes sharply
    verdict_bad, _ = compute_pre_release_verdict_and_quality_rubric(
        run_metrics=[extract_run_research_metrics(dir_a), extract_run_research_metrics(dir_b)],
        dashboard_ab_comparisons=[{"delta_frustration_pct": 18.5, "delta_happy_pct": -15.0}],
        mean_distortion_score=22.0,
        total_critical_flags=0,
        mean_adherence_rate=0.75,
    )
    assert verdict_bad["verdict"] == "NO_GO"
