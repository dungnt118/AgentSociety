"""Tests cho Cổng Hiệu chỉnh Người thật (UNVERIFIED_EXPLORATORY → CALIBRATED_EMPIRICAL)."""

from __future__ import annotations

from agentsociety2.evaluation.distortion_audit import CALIBRATION_UNVERIFIED
from agentsociety2.evaluation.empirical_calibration import (
    CALIBRATION_EMPIRICAL,
    ConsentAuditRecord,
    EmpiricalGroundTruthPack,
    evaluate_empirical_calibration,
    get_empirical_pack,
)
from agentsociety2.skills.analysis.harness.attestation import (
    validate_empirical_calibration_attestation,
)


def test_refuses_promotion_without_valid_consent_even_with_low_tvd() -> None:
    pack = EmpiricalGroundTruthPack(
        pack_id="test_no_consent",
        title_vi="Pack thiếu đồng thuận",
        source="Internal Logs",
        domain_type="survey",
        human_test_retest_ceiling=0.85,
        holdout_reference_distribution=[0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 0.5, 0.3],
        consent_audit=None,
    )
    res = evaluate_empirical_calibration(
        [0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 0.5, 0.3],
        pack,
        run_id="run_test_no_consent",
    )
    assert res.promoted is False
    assert res.calibration_label == CALIBRATION_UNVERIFIED
    assert res.consent_audit_passed is False
    assert any("đồng thuận" in r for r in res.denial_reasons_vi)

    # Even if anonymization_verified is False while consent_id exists -> still blocked
    pack_unscrubbed = pack.model_copy(
        update={
            "consent_audit": ConsentAuditRecord(
                consent_id="CONSENT-123",
                anonymization_verified=False,
                pii_scrubbed=True,
            )
        }
    )
    res2 = evaluate_empirical_calibration(
        [0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 0.5, 0.3],
        pack_unscrubbed,
        run_id="run_test_unscrubbed",
    )
    assert res2.promoted is False
    assert res2.calibration_label == CALIBRATION_UNVERIFIED


def test_refuses_promotion_when_tvd_exceeds_threshold() -> None:
    pack = get_empirical_pack("open_social_pressure_survey_gt")
    # Degenerate constant distribution -> high TVD & low normalized accuracy
    res = evaluate_empirical_calibration(
        [0.99, 0.99, 0.98, 0.99, 0.97, 0.99, 0.98, 0.99],
        pack,
        run_id="run_test_bad_tvd",
    )
    assert res.consent_audit_passed is True
    assert res.thresholds_passed is False
    assert res.promoted is False
    assert res.calibration_label == CALIBRATION_UNVERIFIED


def test_promotes_when_consent_and_holdout_thresholds_pass() -> None:
    pack = get_empirical_pack("open_social_pressure_survey_gt")
    sim_matched = [0.16, 0.23, 0.29, 0.36, 0.43, 0.49, 0.55, 0.61, 0.67, 0.73, 0.79, 0.85, 0.39, 0.50, 0.62, 0.46]
    res = evaluate_empirical_calibration(
        sim_matched,
        pack,
        run_id="run_test_pass",
        baseline_distortion_score=1.40,
    )
    assert res.consent_audit_passed is True
    assert res.thresholds_passed is True
    assert res.promoted is True
    assert res.calibration_label == CALIBRATION_EMPIRICAL
    assert res.holdout_tvd < 0.20
    assert res.normalized_accuracy_vs_ceiling >= 0.80
    assert len(res.attestation_sha256) == 64

    # Harness attestation validator confirms clean pass and blocks spoofed edits
    assert validate_empirical_calibration_attestation(res.model_dump(mode="json")) == []

    spoofed = res.model_dump(mode="json")
    spoofed["consent_audit_passed"] = False
    spoofed["consent_audit"] = None
    assert len(validate_empirical_calibration_attestation(spoofed)) >= 1
