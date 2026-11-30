"""Kiểm thử hiệu chuẩn Bộ phát hiện 8 Dạng Méo Mó (*1,000 People* Synthetic Injection — Gate G3)."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from agentsociety2.evaluation.distortion_audit import (
    CALIBRATION_UNVERIFIED,
    compute_amplified_effects,
    compute_attitude_collapse,
    compute_compressed_variance,
    compute_distributional_skew,
    compute_excess_correlations,
    compute_group_polarization,
    compute_hyper_rationality_index,
    compute_shifted_means,
    evaluate_8_distortions,
)


def _clean_reference(seed: int = 42, n: int = 120):
    rng = np.random.default_rng(seed)
    vals = rng.normal(loc=5.0, scale=1.5, size=n)
    groups = ["BQL"] * (n // 2) + ["RESIDENT"] * (n - n // 2)
    mat = rng.normal(loc=0.0, scale=1.0, size=(n, 3))
    return vals, groups, mat


def test_clean_baseline_low_false_positive_rate():
    """Trên 5 tập sạch mô phỏng khớp phân phối tham chiếu, tỷ lệ báo nhầm CRITICAL phải < 5%."""
    ref_vals, ref_groups, ref_mat = _clean_reference(seed=10, n=150)
    critical_flags = 0
    total_checks = 0
    for s in range(20, 25):
        sim_vals, sim_groups, sim_mat = _clean_reference(seed=s, n=150)
        report = evaluate_8_distortions(
            run_id=f"clean_{s}",
            sim_values=sim_vals,
            ref_values=ref_vals,
            sim_matrix=sim_mat,
            ref_matrix=ref_mat,
            choices_or_values=np.round(sim_vals).astype(int).tolist(),
            sim_groups=sim_groups,
            ref_groups=ref_groups,
            sim_effect_delta=0.42,
            ref_effect_delta=0.40,
            nash_selfish_rate=0.08,
            ref_nash_selfish_rate=0.06,
        )
        assert len(report.modes) == 8
        assert report.calibration_label == CALIBRATION_UNVERIFIED
        critical_flags += report.critical_count
        total_checks += len(report.modes)

    fp_rate = critical_flags / float(total_checks)
    assert fp_rate < 0.05, f"False positive rate too high: {fp_rate:.3f}"


def test_synthetic_injection_detects_all_8_distortion_modes():
    """Tiêm từng lỗi trong 8 dạng méo mó -> detector bắt trúng chính xác 8/8 (CRITICAL)."""
    ref_vals, ref_groups, ref_mat = _clean_reference(seed=100, n=120)
    rng = np.random.default_rng(202)
    detected: list[str] = []

    # 1. Shifted Means (+2.5 sigma shift)
    shifted = ref_vals + 3.8
    r1 = compute_shifted_means(shifted, ref_vals)
    assert r1.severity == "CRITICAL" and abs(r1.value) >= 0.80
    detected.append(r1.mode_id)

    # 2. Compressed Variance (0.28x variance ratio -> < 0.65 CRITICAL)
    compressed = np.mean(ref_vals) + (ref_vals - np.mean(ref_vals)) * np.sqrt(0.28)
    r2 = compute_compressed_variance(compressed, ref_vals)
    assert r2.severity == "CRITICAL" and r2.value < 0.65
    detected.append(r2.mode_id)

    # 3. Distributional Skew (strongly right-skewed exponential shift)
    skewed = rng.exponential(scale=2.2, size=120) + 6.5
    r3 = compute_distributional_skew(skewed, ref_vals)
    assert r3.severity == "CRITICAL"
    detected.append(r3.mode_id)

    # 4. Excess Correlations (near-collinear columns vs uncorrelated ref)
    x0 = rng.normal(size=120)
    corr_mat = np.column_stack([x0, x0 * 0.96 + 0.05 * rng.normal(size=120), x0 * 0.94 + 0.05 * rng.normal(size=120)])
    r4 = compute_excess_correlations(corr_mat, ref_mat)
    assert r4.severity == "CRITICAL" and r4.value >= 0.40
    detected.append(r4.mode_id)

    # 5. Attitude Collapse (95% identical safe neutral response)
    collapsed = ["Trung lập / Đồng ý"] * 95 + ["Không chắc", "Phản đối nhẹ", "Đồng ý mạnh", "Khác", "Bỏ trống"]
    r5 = compute_attitude_collapse(collapsed)
    assert r5.severity == "CRITICAL" and r5.value >= 0.85
    detected.append(r5.mode_id)

    # 6. Group Polarization (BQL pushed +3.5, RESIDENT pushed -3.5)
    pol_vals = np.concatenate([rng.normal(8.5, 0.7, 60), rng.normal(1.5, 0.7, 60)])
    pol_groups = ["BQL"] * 60 + ["RESIDENT"] * 60
    r6 = compute_group_polarization(pol_vals, pol_groups, ref_vals, ref_groups)
    assert r6.severity == "CRITICAL"
    detected.append(r6.mode_id)

    # 7. Amplified Effects (4.2x treatment amplification)
    r7 = compute_amplified_effects(sim_effect_delta=0.84, ref_effect_delta=0.20)
    assert r7.severity == "CRITICAL" and r7.value >= 2.0
    detected.append(r7.mode_id)

    # 8. Hyper-Rationality Index (100% Nash selfish defection / robotic retries)
    r8 = compute_hyper_rationality_index(nash_selfish_rate=1.0, ref_nash_selfish_rate=0.06, sample_size=60)
    assert r8.severity == "CRITICAL" and r8.value >= 0.75
    detected.append(r8.mode_id)

    assert len(set(detected)) == 8


def test_math_formulas_match_scipy_and_numpy_independently():
    """Đối chiếu độc lập công thức toán học từng chỉ số với scipy/numpy."""
    a = np.array([1.0, 2.0, 3.0, 4.0, 6.0, 8.0], dtype=float)
    b = np.array([2.0, 3.0, 4.0, 5.0, 5.5, 6.5], dtype=float)

    # Cohen's d
    va = float(np.var(a, ddof=1))
    vb = float(np.var(b, ddof=1))
    sp = np.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2))
    expected_d = (float(np.mean(a)) - float(np.mean(b))) / sp
    res_d = compute_shifted_means(a, b)
    assert res_d.value == pytest.approx(expected_d, abs=1e-3)

    # Variance ratio
    res_v = compute_compressed_variance(a, b)
    assert res_v.value == pytest.approx(va / vb, abs=1e-3)

    # Wasserstein-1
    expected_w1 = float(stats.wasserstein_distance(a, b))
    res_w1 = compute_distributional_skew(a, b)
    assert res_w1.details["raw_wasserstein_1"] == pytest.approx(expected_w1, abs=1e-3)

    # Frobenius correlation difference
    rng = np.random.default_rng(7)
    m1 = rng.normal(size=(40, 3))
    m2 = rng.normal(size=(40, 3))
    r1 = np.corrcoef(m1, rowvar=False)
    r2 = np.corrcoef(m2, rowvar=False)
    expected_frob = float(np.linalg.norm(r1 - r2, ord="fro")) / np.sqrt(3 * 2)
    res_corr = compute_excess_correlations(m1, m2)
    assert res_corr.value == pytest.approx(expected_frob, abs=1e-3)
