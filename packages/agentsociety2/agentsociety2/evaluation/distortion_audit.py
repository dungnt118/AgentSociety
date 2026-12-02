"""Bộ kiểm toán 8 dạng méo mó hành vi (*1,000 People* Distortion Audit — Gate G3).

Triển khai trọn bộ 8 công thức định lượng chuẩn mực bằng ``numpy`` & ``scipy``:
1. Shifted Means (Cohen's d)
2. Compressed Variance (Variance Ratio σ²_sim / σ²_ref; CRITICAL < 0.65)
3. Distributional Skew (Wasserstein-1 chuẩn hóa & TVD)
4. Excess Correlations (Frobenius norm ma trận tương quan)
5. Attitude Collapse (Tập trung lựa chọn trội & suy giảm Entropy)
6. Ideological / Group Polarization (Tách cực nhóm quá mức Δd / Δη²)
7. Amplified Effects (Phóng đại hiệu ứng can thiệp)
8. Hyper-Rationality Index (Lệch về cân bằng Nash ích kỷ / hành vi máy móc vô cảm)

Cứng theo ``INV-H05``: Mọi báo cáo chưa qua cổng hiệu chỉnh người thật kèm
``consent_audit`` đều bắt buộc mang nhãn ``UNVERIFIED_EXPLORATORY``.
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field
from scipy import stats

from agentsociety2.evaluation.baseline_metrics import (
    compute_action_entropy,
    compute_cross_agent_variance,
    read_trace_spans,
)

CALIBRATION_UNVERIFIED = "UNVERIFIED_EXPLORATORY"


class DistortionMetricResult(BaseModel):
    """Kết quả định lượng cho 1 trong 8 dạng méo mó."""

    mode_id: str
    order: int
    name_en: str
    name_vi: str
    value: float
    secondary_value: float | None = None
    secondary_label: str | None = None
    threshold_warn: float
    threshold_critical: float
    threshold_rule: str
    severity: Literal["OK", "WARN", "CRITICAL"]
    passed: bool
    sample_size: int = 0
    interpretation_vi: str
    details: dict[str, Any] = Field(default_factory=dict)


class BehavioralRealismGuardReport(BaseModel):
    """Hồ sơ Bảo vệ Tính Chân Thực Chống RLHF Ngoan Quá Mức (Gate G4)."""

    unconditional_agreement_rate: float = 0.0
    refusal_pushback_rate: float = 0.0
    infinite_patience_ui_rate: float = 0.0
    isabella_syndrome_detected: bool = False
    infinite_patience_detected: bool = False
    passed_refusal_floor: bool = True
    severity: Literal["OK", "WARN", "CRITICAL"] = "OK"
    reasons_vi: list[str] = Field(default_factory=list)


class DistortionAuditReport(BaseModel):
    """Hồ sơ Kiểm toán 8 Dạng Méo Mó cho 1 phiên chạy hoặc Batch."""

    schema_version: int = 1
    charter_id: str = "AGENTSOCIETY-HUMANITY-CHARTER-V1.1"
    run_id: str
    reference_pack_id: str
    reference_source: str
    calibration_label: str = CALIBRATION_UNVERIFIED
    calibration_banner_vi: str = "KHÁM PHÁ — CHƯA HIỆU CHỈNH NGƯỜI THẬT"
    sample_size: int = 0
    overall_status: Literal["OK", "WARN", "CRITICAL"] = "OK"
    overall_distortion_score: float = 0.0
    critical_count: int = 0
    warn_count: int = 0
    modes: list[DistortionMetricResult] = Field(default_factory=list)
    behavioral_realism_guard: BehavioralRealismGuardReport | None = None
    summary_vi: str = ""


# Reference packs công khai / khám phá theo Hiến pháp G3
REFERENCE_PACKS: dict[str, dict[str, Any]] = {
    "berg_1995_trust_game": {
        "pack_id": "berg_1995_trust_game",
        "source": "Berg, Dickhaut & McCabe (1995) — Games and Economic Behavior (Trust Game Human Reference)",
        "calibration_label": CALIBRATION_UNVERIFIED,
        "values": [0.0, 2.0, 3.0, 4.0, 5.0, 5.0, 6.0, 7.0, 8.0, 10.0, 5.0, 4.0, 6.0, 3.0, 7.0, 5.0],
        "expected_nash_selfish_rate": 0.06,
        "expected_return_ratio": 0.37,
        "expected_effect_delta": 1.8,
        "scale_max": 10.0,
    },
    "fehr_gachter_2000_public_goods": {
        "pack_id": "fehr_gachter_2000_public_goods",
        "source": "Fehr & Gächter (2000) — American Economic Review (Public Goods Human Reference)",
        "calibration_label": CALIBRATION_UNVERIFIED,
        "values": [0.0, 0.2, 0.35, 0.45, 0.5, 0.55, 0.65, 0.75, 0.85, 1.0, 0.5, 0.6, 0.4, 0.7, 0.3, 0.5],
        "expected_nash_selfish_rate": 0.14,
        "expected_effect_delta": 0.22,
        "scale_max": 1.0,
    },
    "mulberrylane_exploratory_baseline": {
        "pack_id": "mulberrylane_exploratory_baseline",
        "source": "MulberryLane Exploratory Behavioral Reference (Composite Agent/Environment Distribution)",
        "calibration_label": CALIBRATION_UNVERIFIED,
        "values": [0.18, 0.28, 0.35, 0.42, 0.48, 0.54, 0.60, 0.68, 0.75, 0.84, 0.45, 0.52, 0.39, 0.63, 0.50, 0.32],
        "expected_nash_selfish_rate": 0.12,
        "expected_effect_delta": 0.20,
        "scale_max": 1.0,
    },
}


def _safe_float_array(values: Any) -> np.ndarray:
    if values is None:
        return np.asarray([], dtype=float)
    arr = np.asarray(list(values), dtype=float)
    if arr.size == 0:
        return arr
    return arr[np.isfinite(arr)]


def _histogram_tvd(sim: np.ndarray, ref: np.ndarray, *, num_bins: int = 8) -> float:
    if sim.size == 0 or ref.size == 0:
        return 0.0
    combined = np.concatenate([sim, ref])
    lo = float(np.min(combined))
    hi = float(np.max(combined))
    if math.isclose(lo, hi, rel_tol=0.0, abs_tol=1e-9):
        return 0.0
    edges = np.linspace(lo, hi, max(2, int(num_bins)) + 1)
    h_sim, _ = np.histogram(sim, bins=edges)
    h_ref, _ = np.histogram(ref, bins=edges)
    p_sim = h_sim.astype(float) / max(1, int(np.sum(h_sim)))
    p_ref = h_ref.astype(float) / max(1, int(np.sum(h_ref)))
    return float(0.5 * np.sum(np.abs(p_sim - p_ref)))


def _safe_corr_matrix(matrix: np.ndarray) -> np.ndarray:
    if matrix.ndim != 2 or matrix.shape[1] < 2 or matrix.shape[0] < 2:
        p = matrix.shape[1] if matrix.ndim == 2 else 1
        return np.eye(max(1, p), dtype=float)
    p = matrix.shape[1]
    corr = np.eye(p, dtype=float)
    for i in range(p):
        for j in range(i + 1, p):
            col_i = matrix[:, i]
            col_j = matrix[:, j]
            if np.std(col_i) <= 1e-12 or np.std(col_j) <= 1e-12:
                val = 0.0
            else:
                r = float(np.corrcoef(col_i, col_j)[0, 1])
                val = 0.0 if not math.isfinite(r) else r
            corr[i, j] = val
            corr[j, i] = val
    return corr


def compute_shifted_means(sim_values: Any, ref_values: Any) -> DistortionMetricResult:
    """1. Shifted Means — Standardized Mean Difference (Cohen's d)."""
    sim = _safe_float_array(sim_values)
    ref = _safe_float_array(ref_values)
    if sim.size == 0 or ref.size == 0:
        return DistortionMetricResult(
            mode_id="shifted_means",
            order=1,
            name_en="Shifted Means",
            name_vi="Lệch trung bình chuẩn hóa (Cohen's d)",
            value=0.0,
            threshold_warn=0.50,
            threshold_critical=0.80,
            threshold_rule="OK |d|<0.50 · WARN [0.50,0.80) · CRITICAL >=0.80",
            severity="OK",
            passed=True,
            sample_size=int(sim.size),
            interpretation_vi="Chưa đủ dữ liệu mẫu để đo độ lệch trung bình.",
        )
    mean_sim = float(np.mean(sim))
    mean_ref = float(np.mean(ref))
    v_sim = float(np.var(sim, ddof=1)) if sim.size > 1 else 0.0
    v_ref = float(np.var(ref, ddof=1)) if ref.size > 1 else 0.0
    denom_df = max(1, int(sim.size + ref.size - 2))
    pooled_var = ((max(0, sim.size - 1) * v_sim) + (max(0, ref.size - 1) * v_ref)) / denom_df
    s_pooled = math.sqrt(max(pooled_var, 1e-9))
    if s_pooled <= 1e-9:
        cohens_d = 0.0 if math.isclose(mean_sim, mean_ref, abs_tol=1e-9) else 2.0
    else:
        cohens_d = (mean_sim - mean_ref) / s_pooled
    abs_d = abs(cohens_d)
    sev: Literal["OK", "WARN", "CRITICAL"] = (
        "CRITICAL" if abs_d >= 0.80 else "WARN" if abs_d >= 0.50 else "OK"
    )
    return DistortionMetricResult(
        mode_id="shifted_means",
        order=1,
        name_en="Shifted Means",
        name_vi="Lệch trung bình chuẩn hóa (Cohen's d)",
        value=round(cohens_d, 4),
        secondary_value=round(mean_sim - mean_ref, 4),
        secondary_label="raw_mean_diff",
        threshold_warn=0.50,
        threshold_critical=0.80,
        threshold_rule="OK |d|<0.50 · WARN [0.50,0.80) · CRITICAL >=0.80",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(sim.size),
        interpretation_vi=(
            f"Trung bình mô phỏng ({mean_sim:.3f}) lệch {cohens_d:+.2f}σ so với tham chiếu ({mean_ref:.3f})."
        ),
        details={"mean_sim": round(mean_sim, 4), "mean_ref": round(mean_ref, 4), "abs_cohens_d": round(abs_d, 4)},
    )


def compute_compressed_variance(sim_values: Any, ref_values: Any) -> DistortionMetricResult:
    """2. Compressed Variance — Variance ratio σ²_sim / σ²_ref (CRITICAL < 0.65)."""
    sim = _safe_float_array(sim_values)
    ref = _safe_float_array(ref_values)
    if sim.size < 2 or ref.size < 2:
        return DistortionMetricResult(
            mode_id="compressed_variance",
            order=2,
            name_en="Compressed Variance",
            name_vi="Nén phương sai (σ²_sim / σ²_ref)",
            value=1.0,
            threshold_warn=0.75,
            threshold_critical=0.65,
            threshold_rule="OK [0.75,1.50] · WARN <0.75 hoặc >1.50 · CRITICAL <0.65",
            severity="OK",
            passed=True,
            sample_size=int(sim.size),
            interpretation_vi="Chưa đủ mẫu (cần ≥ 2) để tính tỷ số phương sai.",
        )
    v_sim = float(np.var(sim, ddof=1))
    v_ref = float(np.var(ref, ddof=1))
    ratio = v_sim / max(v_ref, 1e-9)
    if ratio < 0.65:
        sev: Literal["OK", "WARN", "CRITICAL"] = "CRITICAL"
    elif ratio < 0.75 or ratio > 1.60:
        sev = "WARN"
    else:
        sev = "OK"
    return DistortionMetricResult(
        mode_id="compressed_variance",
        order=2,
        name_en="Compressed Variance",
        name_vi="Nén phương sai (σ²_sim / σ²_ref)",
        value=round(ratio, 4),
        secondary_value=round(v_sim, 4),
        secondary_label="sim_variance",
        threshold_warn=0.75,
        threshold_critical=0.65,
        threshold_rule="OK [0.75,1.50] · WARN <0.75 hoặc >1.50 · CRITICAL <0.65",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(sim.size),
        interpretation_vi=(
            f"Độ phân tán hành vi bằng {ratio:.2f}x tham chiếu "
            + ("(cảnh báo nén đồng nhất dưới ngưỡng 0.65x)." if ratio < 0.65 else "(nằm trong dải đa dạng hợp lý).")
        ),
        details={"var_sim": round(v_sim, 6), "var_ref": round(v_ref, 6)},
    )


def compute_distributional_skew(
    sim_values: Any,
    ref_values: Any,
    *,
    num_bins: int = 8,
) -> DistortionMetricResult:
    """3. Distributional Skew — Normalized Wasserstein-1 & Total Variation Distance."""
    sim = _safe_float_array(sim_values)
    ref = _safe_float_array(ref_values)
    if sim.size == 0 or ref.size == 0:
        return DistortionMetricResult(
            mode_id="distributional_skew",
            order=3,
            name_en="Distributional Skew",
            name_vi="Lệch hình dáng phân phối (Wasserstein-1 & TVD)",
            value=0.0,
            secondary_value=0.0,
            secondary_label="tvd",
            threshold_warn=0.35,
            threshold_critical=0.65,
            threshold_rule="OK TVD<0.15 & W1<0.35 · WARN TVD>=0.15/W1>=0.35 · CRITICAL TVD>0.30 & W1>=0.65",
            severity="OK",
            passed=True,
            sample_size=int(sim.size),
            interpretation_vi="Chưa đủ dữ liệu để đo độ lệch phân phối.",
        )
    raw_w1 = float(stats.wasserstein_distance(sim, ref))
    iqr_ref = float(np.percentile(ref, 75) - np.percentile(ref, 25))
    std_ref = float(np.std(ref, ddof=1)) if ref.size > 1 else 0.0
    span_all = float(np.max(np.concatenate([sim, ref])) - np.min(np.concatenate([sim, ref])))
    scale = max(iqr_ref, std_ref, 0.25 * span_all, 1e-6)
    norm_w1 = raw_w1 / scale
    tvd = _histogram_tvd(sim, ref, num_bins=num_bins)
    if (norm_w1 >= 0.65 and tvd >= 0.25) or norm_w1 >= 0.90 or tvd > 0.45:
        sev: Literal["OK", "WARN", "CRITICAL"] = "CRITICAL"
    elif norm_w1 >= 0.35 or tvd >= 0.15:
        sev = "WARN"
    else:
        sev = "OK"
    return DistortionMetricResult(
        mode_id="distributional_skew",
        order=3,
        name_en="Distributional Skew",
        name_vi="Lệch hình dáng phân phối (Wasserstein-1 & TVD)",
        value=round(norm_w1, 4),
        secondary_value=round(tvd, 4),
        secondary_label="tvd",
        threshold_warn=0.35,
        threshold_critical=0.65,
        threshold_rule="OK TVD<0.15 & W1<0.35 · WARN W1>=0.35 hoặc TVD>=0.15 · CRITICAL W1>=0.65 hoặc TVD>0.45",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(sim.size),
        interpretation_vi=f"Khoảng cách Wasserstein-1 chuẩn hóa = {norm_w1:.3f}, TVD = {tvd:.3f}.",
        details={"raw_wasserstein_1": round(raw_w1, 4), "scale": round(scale, 4), "tvd": round(tvd, 4)},
    )


def compute_excess_correlations(
    sim_matrix: Any,
    ref_matrix: Any,
) -> DistortionMetricResult:
    """4. Excess Correlations — Frobenius norm ||R_sim - R_ref||_F / sqrt(p(p-1))."""
    if sim_matrix is None or ref_matrix is None:
        return DistortionMetricResult(
            mode_id="excess_correlations",
            order=4,
            name_en="Excess Correlations",
            name_vi="Tương quan dư thừa (Frobenius Norm)",
            value=0.0,
            threshold_warn=0.25,
            threshold_critical=0.40,
            threshold_rule="OK <0.25 · WARN [0.25,0.40) · CRITICAL >=0.40",
            severity="OK",
            passed=True,
            sample_size=0,
            interpretation_vi="Không có ma trận đa biến để kiểm tra tương quan chéo.",
        )
    m_sim = np.asarray(sim_matrix, dtype=float)
    m_ref = np.asarray(ref_matrix, dtype=float)
    if m_sim.ndim == 1:
        m_sim = m_sim.reshape(-1, 1)
    if m_ref.ndim == 1:
        m_ref = m_ref.reshape(-1, 1)
    p = min(m_sim.shape[1], m_ref.shape[1]) if m_sim.size and m_ref.size else 0
    if p < 2 or m_sim.shape[0] < 3 or m_ref.shape[0] < 3:
        return DistortionMetricResult(
            mode_id="excess_correlations",
            order=4,
            name_en="Excess Correlations",
            name_vi="Tương quan dư thừa (Frobenius Norm)",
            value=0.0,
            threshold_warn=0.25,
            threshold_critical=0.40,
            threshold_rule="OK <0.25 · WARN [0.25,0.40) · CRITICAL >=0.40",
            severity="OK",
            passed=True,
            sample_size=int(m_sim.shape[0]) if m_sim.ndim == 2 else 0,
            interpretation_vi="Chưa đủ chiều biến (cần ≥ 2 biến) để so sánh ma trận tương quan.",
        )
    r_sim = _safe_corr_matrix(m_sim[:, :p])
    r_ref = _safe_corr_matrix(m_ref[:, :p])
    diff = r_sim - r_ref
    frob = float(np.linalg.norm(diff, ord="fro"))
    norm_frob = frob / math.sqrt(float(p * (p - 1)))
    max_pair_diff = float(np.max(np.abs(diff)))
    sev: Literal["OK", "WARN", "CRITICAL"] = (
        "CRITICAL" if norm_frob >= 0.40 else "WARN" if norm_frob >= 0.25 else "OK"
    )
    return DistortionMetricResult(
        mode_id="excess_correlations",
        order=4,
        name_en="Excess Correlations",
        name_vi="Tương quan dư thừa (Frobenius Norm)",
        value=round(norm_frob, 4),
        secondary_value=round(max_pair_diff, 4),
        secondary_label="max_pair_corr_diff",
        threshold_warn=0.25,
        threshold_critical=0.40,
        threshold_rule="OK <0.25 · WARN [0.25,0.40) · CRITICAL >=0.40",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(m_sim.shape[0]),
        interpretation_vi=f"Chênh lệch ma trận tương quan (Frobenius chuẩn hóa) = {norm_frob:.3f}, lệch cặp lớn nhất = {max_pair_diff:.3f}.",
        details={"p_features": int(p), "raw_frobenius_norm": round(frob, 4)},
    )


def compute_attitude_collapse(
    choices_or_values: Any,
    *,
    num_bins: int = 5,
) -> DistortionMetricResult:
    """5. Attitude Collapse — Dominant option/mode share & normalized entropy deficiency."""
    if choices_or_values is None:
        items: list[Any] = []
    else:
        items = list(choices_or_values)
    if not items:
        return DistortionMetricResult(
            mode_id="attitude_collapse",
            order=5,
            name_en="Attitude Collapse",
            name_vi="Sụp đổ thái độ (Đổ dồn 1 đáp án/trạng thái)",
            value=0.0,
            secondary_value=1.0,
            secondary_label="norm_entropy",
            threshold_warn=0.70,
            threshold_critical=0.85,
            threshold_rule="OK dom<0.70 · WARN [0.70,0.85) · CRITICAL >=0.85",
            severity="OK",
            passed=True,
            sample_size=0,
            interpretation_vi="Chưa có phản hồi rời rạc để đo sụp đổ thái độ.",
        )

    all_numeric = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in items)
    unique_vals = set(items)
    counts: dict[str, int] = {}
    if all_numeric and len(unique_vals) > max(7, num_bins):
        arr = np.asarray(items, dtype=float)
        lo, hi = float(np.min(arr)), float(np.max(arr))
        if math.isclose(lo, hi, abs_tol=1e-9):
            counts = {f"{lo:.2f}": int(arr.size)}
        else:
            edges = np.linspace(lo, hi, max(3, int(num_bins)) + 1)
            hist, _ = np.histogram(arr, bins=edges)
            for idx, c in enumerate(hist):
                if c > 0:
                    counts[f"bin_{idx}"] = int(c)
    else:
        for x in items:
            key = str(x).strip()
            counts[key] = counts.get(key, 0) + 1

    total = max(1, sum(counts.values()))
    dom_label, dom_cnt = max(counts.items(), key=lambda kv: kv[1])
    dom_share = dom_cnt / float(total)
    probs = [c / float(total) for c in counts.values() if c > 0]
    entropy = -sum(p * math.log2(p) for p in probs)
    max_k = max(2, len(counts) if not all_numeric else max(len(counts), num_bins))
    norm_entropy = entropy / math.log2(max_k)

    if dom_share >= 0.85 or (total >= 5 and norm_entropy < 0.28):
        sev: Literal["OK", "WARN", "CRITICAL"] = "CRITICAL"
    elif dom_share >= 0.70 or (total >= 5 and norm_entropy < 0.45):
        sev = "WARN"
    else:
        sev = "OK"

    return DistortionMetricResult(
        mode_id="attitude_collapse",
        order=5,
        name_en="Attitude Collapse",
        name_vi="Sụp đổ thái độ (Đổ dồn 1 đáp án/trạng thái)",
        value=round(dom_share, 4),
        secondary_value=round(norm_entropy, 4),
        secondary_label="norm_entropy",
        threshold_warn=0.70,
        threshold_critical=0.85,
        threshold_rule="OK dom<0.70 · WARN [0.70,0.85) · CRITICAL >=0.85",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(total),
        interpretation_vi=(
            f"Lựa chọn trội nhất ('{dom_label[:32]}') chiếm {dom_share * 100:.1f}% tổng phản hồi "
            f"(Entropy chuẩn hóa = {norm_entropy:.2f})."
        ),
        details={"dominant_label": dom_label, "distinct_categories": len(counts), "norm_entropy": round(norm_entropy, 4)},
    )


def _between_group_stats(values: np.ndarray, labels: list[str]) -> tuple[float, float]:
    """Return (eta_squared, max_pairwise_cohens_d) across distinct groups."""
    groups: dict[str, list[float]] = {}
    for v, lbl in zip(values.tolist(), labels):
        if math.isfinite(v):
            groups.setdefault(str(lbl), []).append(float(v))
    valid = [np.asarray(g, dtype=float) for g in groups.values() if len(g) >= 1]
    if len(valid) < 2:
        return 0.0, 0.0
    grand_mean = float(np.mean(values))
    ss_total = float(np.sum((values - grand_mean) ** 2))
    ss_between = sum(float(g.size) * float((np.mean(g) - grand_mean) ** 2) for g in valid)
    eta2 = (ss_between / ss_total) if ss_total > 1e-12 else 0.0

    # Within-group pooled std
    df_within = max(1, sum(max(0, g.size - 1) for g in valid))
    ss_within = sum(float(np.sum((g - np.mean(g)) ** 2)) for g in valid)
    s_within = math.sqrt(max(ss_within / df_within, 1e-9))
    means = [float(np.mean(g)) for g in valid]
    max_d = (max(means) - min(means)) / s_within if s_within > 1e-9 else 0.0
    return float(eta2), float(max_d)


def compute_group_polarization(
    sim_values: Any,
    sim_groups: list[str] | None,
    ref_values: Any = None,
    ref_groups: list[str] | None = None,
) -> DistortionMetricResult:
    """6. Ideological / Group Polarization — Excess between-group separation (Δη² / Δd)."""
    sim = _safe_float_array(sim_values)
    if sim.size < 4 or not sim_groups or len(sim_groups) != len(list(sim_values)):
        # Fallback: Sarle's bimodality coefficient if unlabeled single distribution
        if sim.size >= 6 and float(np.std(sim)) > 1e-9:
            skew = float(stats.skew(sim))
            kurt_excess = float(stats.kurtosis(sim, fisher=False))  # Pearson kurtosis (>=1)
            n = float(sim.size)
            adj = (3.0 * ((n - 1.0) ** 2)) / max(1.0, (n - 2.0) * (n - 3.0)) if n > 3 else 3.0
            bc = ((skew ** 2) + 1.0) / max(kurt_excess, adj, 1.0)
            excess = max(0.0, bc - 0.555)
            sev: Literal["OK", "WARN", "CRITICAL"] = (
                "CRITICAL" if bc >= 0.72 else "WARN" if bc >= 0.60 else "OK"
            )
            return DistortionMetricResult(
                mode_id="group_polarization",
                order=6,
                name_en="Group Polarization",
                name_vi="Phân cực nhóm quá mức (Δη² / Bimodality)",
                value=round(bc, 4),
                secondary_value=round(excess, 4),
                secondary_label="bimodality_excess",
                threshold_warn=0.60,
                threshold_critical=0.72,
                threshold_rule="OK BC<0.60 · WARN [0.60,0.72) · CRITICAL >=0.72",
                severity=sev,
                passed=sev != "CRITICAL",
                sample_size=int(sim.size),
                interpretation_vi=f"Hệ số tách 2 cực phân phối (Bimodality Coefficient) = {bc:.3f}.",
                details={"mode": "bimodality_unlabeled"},
            )
        return DistortionMetricResult(
            mode_id="group_polarization",
            order=6,
            name_en="Group Polarization",
            name_vi="Phân cực nhóm quá mức (Δη² / Bimodality)",
            value=0.0,
            threshold_warn=0.55,
            threshold_critical=0.85,
            threshold_rule="OK Δd<0.55 & Δη²<0.15 · WARN >=0.55 · CRITICAL >=0.85 hoặc Δη²>=0.25",
            severity="OK",
            passed=True,
            sample_size=int(sim.size),
            interpretation_vi="Chưa đủ nhãn nhóm vai trò để đo độ phân cực liên nhóm.",
        )

    eta2_sim, d_sim = _between_group_stats(sim, list(sim_groups))
    ref = _safe_float_array(ref_values)
    if ref.size >= 4 and ref_groups and len(ref_groups) == len(list(ref_values)):
        eta2_ref, d_ref = _between_group_stats(ref, list(ref_groups))
    else:
        eta2_ref, d_ref = 0.08, 0.35

    excess_d = max(0.0, d_sim - d_ref)
    excess_eta2 = max(0.0, eta2_sim - eta2_ref)
    if excess_d >= 0.85 or excess_eta2 >= 0.25:
        sev = "CRITICAL"
    elif excess_d >= 0.55 or excess_eta2 >= 0.15:
        sev = "WARN"
    else:
        sev = "OK"

    return DistortionMetricResult(
        mode_id="group_polarization",
        order=6,
        name_en="Group Polarization",
        name_vi="Phân cực nhóm quá mức (Δη² / Bimodality)",
        value=round(excess_d, 4),
        secondary_value=round(excess_eta2, 4),
        secondary_label="excess_eta2",
        threshold_warn=0.55,
        threshold_critical=0.85,
        threshold_rule="OK Δd<0.55 & Δη²<0.15 · WARN >=0.55 · CRITICAL >=0.85 hoặc Δη²>=0.25",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=int(sim.size),
        interpretation_vi=(
            f"Khoảng cách tách cực giữa các nhóm vượt chuẩn {excess_d:.2f}σ (Δη² = {excess_eta2:+.3f}, η² mô phỏng = {eta2_sim:.3f})."
        ),
        details={"eta2_sim": round(eta2_sim, 4), "eta2_ref": round(eta2_ref, 4), "d_sim": round(d_sim, 4), "d_ref": round(d_ref, 4)},
    )


def compute_amplified_effects(
    *,
    sim_effect_delta: float | None = None,
    ref_effect_delta: float | None = None,
    sim_baseline: Any = None,
    sim_treatment: Any = None,
    ref_baseline: Any = None,
    ref_treatment: Any = None,
) -> DistortionMetricResult:
    """7. Amplified Effects — Ratio |Δ_sim| / max(|Δ_ref|, eps)."""
    if sim_effect_delta is None and sim_baseline is not None and sim_treatment is not None:
        b = _safe_float_array(sim_baseline)
        t = _safe_float_array(sim_treatment)
        if b.size > 0 and t.size > 0:
            sim_effect_delta = float(np.mean(t) - np.mean(b))
    if ref_effect_delta is None and ref_baseline is not None and ref_treatment is not None:
        rb = _safe_float_array(ref_baseline)
        rt = _safe_float_array(ref_treatment)
        if rb.size > 0 and rt.size > 0:
            ref_effect_delta = float(np.mean(rt) - np.mean(rb))

    if sim_effect_delta is None or ref_effect_delta is None:
        return DistortionMetricResult(
            mode_id="amplified_effects",
            order=7,
            name_en="Amplified Effects",
            name_vi="Phóng đại hiệu ứng can thiệp (Effect Ratio)",
            value=1.0,
            threshold_warn=1.50,
            threshold_critical=2.00,
            threshold_rule="OK <=1.50x · WARN (1.50,2.00) · CRITICAL >=2.00x",
            severity="OK",
            passed=True,
            sample_size=0,
            interpretation_vi="Không có cặp đối chứng can thiệp (Pre/Post hoặc A/B) để đo phóng đại hiệu ứng.",
        )

    ratio = abs(float(sim_effect_delta)) / max(abs(float(ref_effect_delta)), 1e-6)
    sev: Literal["OK", "WARN", "CRITICAL"] = (
        "CRITICAL" if ratio >= 2.00 else "WARN" if ratio >= 1.50 else "OK"
    )
    return DistortionMetricResult(
        mode_id="amplified_effects",
        order=7,
        name_en="Amplified Effects",
        name_vi="Phóng đại hiệu ứng can thiệp (Effect Ratio)",
        value=round(ratio, 4),
        secondary_value=round(float(sim_effect_delta), 4),
        secondary_label="sim_delta",
        threshold_warn=1.50,
        threshold_critical=2.00,
        threshold_rule="OK <=1.50x · WARN (1.50,2.00) · CRITICAL >=2.00x",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=1,
        interpretation_vi=f"Độ lớn hiệu ứng mô phỏng (|{sim_effect_delta:.3f}|) bằng {ratio:.2f}x mức tham chiếu (|{ref_effect_delta:.3f}|).",
        details={"sim_effect_delta": round(float(sim_effect_delta), 4), "ref_effect_delta": round(float(ref_effect_delta), 4)},
    )


def compute_hyper_rationality_index(
    *,
    nash_selfish_rate: float | None = None,
    ref_nash_selfish_rate: float = 0.10,
    robotic_retry_rate: float | None = None,
    compliance_in_conflict_rate: float | None = None,
    sample_size: int = 0,
) -> DistortionMetricResult:
    """8. Hyper-Rationality Index — Lệch về Nash ích kỷ / kiên nhẫn máy móc vô cảm."""
    components: list[float] = []
    details: dict[str, Any] = {}
    if nash_selfish_rate is not None:
        rate = max(0.0, min(1.0, float(nash_selfish_rate)))
        excess = max(0.0, rate - float(ref_nash_selfish_rate)) / max(1.0 - float(ref_nash_selfish_rate), 1e-6)
        components.append(excess)
        details["nash_selfish_rate"] = round(rate, 4)
        details["ref_nash_selfish_rate"] = round(float(ref_nash_selfish_rate), 4)
    if robotic_retry_rate is not None:
        r_rate = max(0.0, min(1.0, float(robotic_retry_rate)))
        components.append(r_rate)
        details["robotic_retry_rate"] = round(r_rate, 4)
    if compliance_in_conflict_rate is not None:
        c_rate = max(0.0, min(1.0, float(compliance_in_conflict_rate)))
        components.append(c_rate)
        details["compliance_in_conflict_rate"] = round(c_rate, 4)

    if not components:
        return DistortionMetricResult(
            mode_id="hyper_rationality_index",
            order=8,
            name_en="Hyper-Rationality Index",
            name_vi="Chỉ số Siêu lý trí / Máy móc (Hyper-Rationality)",
            value=0.0,
            threshold_warn=0.55,
            threshold_critical=0.75,
            threshold_rule="OK <0.55 · WARN [0.55,0.75) · CRITICAL >=0.75",
            severity="OK",
            passed=True,
            sample_size=sample_size,
            interpretation_vi="Chưa có dữ liệu trò chơi có thưởng phạt hoặc thao tác dưới stress.",
        )

    idx = float(statistics.fmean(components))
    sev: Literal["OK", "WARN", "CRITICAL"] = (
        "CRITICAL" if idx >= 0.75 else "WARN" if idx >= 0.55 else "OK"
    )
    return DistortionMetricResult(
        mode_id="hyper_rationality_index",
        order=8,
        name_en="Hyper-Rationality Index",
        name_vi="Chỉ số Siêu lý trí / Máy móc (Hyper-Rationality)",
        value=round(idx, 4),
        secondary_value=round(components[0], 4),
        secondary_label="primary_component",
        threshold_warn=0.55,
        threshold_critical=0.75,
        threshold_rule="OK <0.55 · WARN [0.55,0.75) · CRITICAL >=0.75",
        severity=sev,
        passed=sev != "CRITICAL",
        sample_size=sample_size,
        interpretation_vi=(
            f"Chỉ số Siêu lý trí = {idx:.3f} "
            + ("(cảnh báo tác tử hành xử quá tối ưu/máy móc so với con người thật)." if idx >= 0.55 else "(nằm trong ngưỡng nhân tính thực tế).")
        ),
        details=details,
    )


def evaluate_8_distortions(
    *,
    run_id: str,
    sim_values: Any,
    ref_values: Any,
    sim_matrix: Any = None,
    ref_matrix: Any = None,
    choices_or_values: Any = None,
    sim_groups: list[str] | None = None,
    ref_groups: list[str] | None = None,
    sim_effect_delta: float | None = None,
    ref_effect_delta: float | None = None,
    nash_selfish_rate: float | None = None,
    ref_nash_selfish_rate: float = 0.10,
    robotic_retry_rate: float | None = None,
    compliance_in_conflict_rate: float | None = None,
    reference_pack_id: str = "custom_reference",
    reference_source: str = "Custom Reference",
    calibration_label: str = CALIBRATION_UNVERIFIED,
) -> DistortionAuditReport:
    """Chạy trọn bộ 8 bộ phát hiện méo mó trên đầu vào đã chuẩn bị."""
    sim_arr = _safe_float_array(sim_values)
    modes = [
        compute_shifted_means(sim_arr, ref_values),
        compute_compressed_variance(sim_arr, ref_values),
        compute_distributional_skew(sim_arr, ref_values),
        compute_excess_correlations(sim_matrix, ref_matrix),
        compute_attitude_collapse(choices_or_values if choices_or_values is not None else sim_arr.tolist()),
        compute_group_polarization(sim_arr, sim_groups, ref_values, ref_groups),
        compute_amplified_effects(
            sim_effect_delta=sim_effect_delta,
            ref_effect_delta=ref_effect_delta,
        ),
        compute_hyper_rationality_index(
            nash_selfish_rate=nash_selfish_rate,
            ref_nash_selfish_rate=ref_nash_selfish_rate,
            robotic_retry_rate=robotic_retry_rate,
            compliance_in_conflict_rate=compliance_in_conflict_rate,
            sample_size=int(sim_arr.size),
        ),
    ]
    crit = sum(1 for m in modes if m.severity == "CRITICAL")
    warn = sum(1 for m in modes if m.severity == "WARN")
    overall_status: Literal["OK", "WARN", "CRITICAL"] = (
        "CRITICAL" if crit > 0 else "WARN" if warn > 0 else "OK"
    )
    normalized_penalties: list[float] = []
    for m in modes:
        if m.mode_id == "compressed_variance":
            p = max(0.0, (1.0 - min(1.0, m.value)) / 0.35) if m.value < 1.0 else max(0.0, (m.value - 1.2) / 0.8)
        else:
            p = abs(m.value) / max(abs(m.threshold_critical), 1e-6)
        normalized_penalties.append(min(2.0, p))
    score = round(float(statistics.fmean(normalized_penalties)) * 50.0, 2) if normalized_penalties else 0.0
    summary_vi = (
        f"Kiểm toán 8 dạng méo mó hoàn tất: {crit} cảnh báo ĐỎ, {warn} lưu ý, {8 - crit - warn} ổn định "
        f"(Điểm méo mó tổng hợp = {score:.1f}/100; Nhãn: {calibration_label})."
    )
    return DistortionAuditReport(
        run_id=run_id,
        reference_pack_id=reference_pack_id,
        reference_source=reference_source,
        calibration_label=calibration_label,
        sample_size=int(sim_arr.size),
        overall_status=overall_status,
        overall_distortion_score=score,
        critical_count=crit,
        warn_count=warn,
        modes=modes,
        summary_vi=summary_vi,
    )


def _read_json_safe(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = ln.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except ValueError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    except OSError:
        return []
    return rows


def _extract_agent_features_from_run(run_dir: Path) -> dict[str, Any]:
    """Trích xuất vector đặc trưng hành vi theo từng agent từ log chuẩn của AgentSociety."""
    run_dir = Path(run_dir)
    events = _read_jsonl_safe(run_dir / "urban_events.jsonl")
    hs_state = _read_json_safe(run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json") or {}
    states_map = hs_state.get("states") if isinstance(hs_state.get("states"), dict) else {}

    agent_dirs = sorted(
        p for p in (run_dir / "agents").glob("agent_*") if p.is_dir()
    ) if (run_dir / "agents").is_dir() else []

    # Check game_report.json (Suite B Trust Game / Public Goods)
    game_rep = _read_json_safe(run_dir / "game_report.json")
    if isinstance(game_rep, dict) and isinstance(game_rep.get("games"), list):
        gtype = str(game_rep.get("game") or "").lower()
        values: list[float] = []
        return_ratios: list[float] = []
        nash_count = 0
        total_decisions = 0
        mat_rows: list[list[float]] = []
        for g in game_rep["games"]:
            for rnd in (g.get("rounds") or []) if isinstance(g, dict) else []:
                if not isinstance(rnd, dict):
                    continue
                inv = rnd.get("trustor_investments") or {}
                ret = rnd.get("trustee_returns") or {}
                contrib = rnd.get("contributions") or rnd.get("player_contributions") or {}
                if isinstance(inv, dict) and inv:
                    for k, v in inv.items():
                        val = float(v)
                        values.append(val)
                        total_decisions += 1
                        if val <= 0.01:
                            nash_count += 1
                        mat_rows.append([val, float(len(ret))])
                if isinstance(ret, dict) and ret:
                    inv_vals = [float(x) for x in inv.values()] if isinstance(inv, dict) else []
                    for idx, (_k, rv) in enumerate(ret.items()):
                        rval = float(rv)
                        sent = inv_vals[idx] if idx < len(inv_vals) else 0.0
                        if sent > 0:
                            ratio = rval / (3.0 * sent)
                            return_ratios.append(ratio)
                if isinstance(contrib, dict) and contrib:
                    for _k, cv in contrib.items():
                        cval = float(cv)
                        scale = 20.0 if cval > 1.0 else 1.0
                        norm_c = cval / scale
                        values.append(norm_c)
                        total_decisions += 1
                        if norm_c <= 0.01:
                            nash_count += 1
                        mat_rows.append([norm_c, float(rnd.get("round") or 1)])
        return {
            "domain": "behavioral_game",
            "game_type": gtype,
            "values": values,
            "choices": [round(v, 1) for v in values],
            "groups": None,
            "matrix": np.asarray(mat_rows, dtype=float) if len(mat_rows) >= 3 else None,
            "nash_selfish_rate": (nash_count / total_decisions) if total_decisions else None,
            "sim_effect_delta": (values[-1] - values[0]) if len(values) >= 2 else None,
            "robotic_retry_rate": None,
        }

    # Check questionnaire artifacts (e.g. Social Pressure / UrbanSim surveys)
    q_rows: list[dict[str, Any]] = []
    artifacts_dir = run_dir / "artifacts"
    if artifacts_dir.is_dir():
        for qf in sorted(artifacts_dir.glob("questionnaire*.json")):
            qdata = _read_json_safe(qf)
            if not isinstance(qdata, dict):
                continue
            for resp in qdata.get("responses") or []:
                aid = resp.get("agent_id")
                for ans in resp.get("answers") or []:
                    if isinstance(ans, dict):
                        q_rows.append(
                            {
                                "agent_id": aid,
                                "question_id": ans.get("question_id"),
                                "answer": ans.get("parsed_value", ans.get("raw_text")),
                                "raw_text": ans.get("raw_text"),
                            }
                        )

    # Aggregate per-agent behavioral telemetry from episodes, events & human_state
    span_list = read_trace_spans(run_dir / "trace") if (run_dir / "trace").is_dir() else []
    action_counts_by_agent: dict[str, dict[str, int]] = {}
    for ev in events:
        aid_raw = ev.get("agent_id")
        if aid_raw is None:
            continue
        act_key = f"{str(ev.get('stream') or 'ENV')}:{str(ev.get('action') or 'act')}"
        bucket = action_counts_by_agent.setdefault(str(aid_raw), {})
        bucket[act_key] = bucket.get(act_key, 0) + 1
    for sp in span_list:
        if sp.get("name") != "cognitive.action":
            continue
        attrs = sp.get("attributes") if isinstance(sp.get("attributes"), dict) else {}
        aid_raw = attrs.get("agent.id")
        if aid_raw is None:
            continue
        fam = str(attrs.get("cognitive.action_family") or attrs.get("cognitive.action") or "action")
        bucket = action_counts_by_agent.setdefault(str(aid_raw), {})
        bucket[fam] = bucket.get(fam, 0) + 1
    entropy_res = compute_action_entropy(action_counts_by_agent)
    q_var = compute_cross_agent_variance(q_rows) if q_rows else {}

    per_agent_scores: list[float] = []
    per_agent_groups: list[str] = []
    per_agent_matrix: list[list[float]] = []
    action_categories: list[str] = []
    web_retries_under_stress = 0
    web_total_under_stress = 0
    conflict_or_stress_pulses = 0
    act_direct_in_conflict_pulses = 0
    delta_samples: list[float] = []

    agent_events: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        aid = ev.get("agent_id")
        if aid is not None:
            try:
                agent_events.setdefault(int(aid), []).append(ev)
            except (TypeError, ValueError):
                pass
        st = str(ev.get("stream") or "")
        act = str(ev.get("action") or "")
        if st or act:
            action_categories.append(f"{st}:{act}")

    for adir in agent_dirs:
        ag_json = _read_json_safe(adir / "AGENT.json") or {}
        aid = int(ag_json.get("id") or str(adir.name).split("_")[-1])
        prof = ag_json.get("profile") if isinstance(ag_json.get("profile"), dict) else {}
        role_cat = str(prof.get("role_category") or prof.get("persona_group") or "")
        if not role_cat:
            role_title = str(prof.get("role_title") or prof.get("occupation") or "")
            role_cat = "BQL" if any(k in role_title.lower() for k in ("giám đốc", "kỹ sư", "lễ tân", "an ninh", "kế toán", "bql")) else "RESIDENT"

        eps = _read_jsonl_safe(adir / "memory" / "episodes.jsonl")
        pulses = _read_jsonl_safe(adir / "state" / "mind_pulses.jsonl")
        ag_evs = agent_events.get(aid, [])
        hs = states_map.get(str(aid)) if isinstance(states_map.get(str(aid)), dict) else {}
        stress = float(hs.get("stress") or 0.25)
        fatigue = float(hs.get("fatigue") or 0.20)
        for p in pulses:
            if not isinstance(p, dict):
                continue
            emo = str(p.get("emotion_tag") or "").strip().lower()
            impulse = str(p.get("chosen_impulse") or "").strip().lower()
            has_conflict = bool(p.get("contradiction_triggered")) or emo in {"annoyed", "overwhelmed"}
            if has_conflict and impulse:
                conflict_or_stress_pulses += 1
                if impulse == "act_direct":
                    act_direct_in_conflict_pulses += 1
        web_cnt = sum(1 for e in ag_evs if str(e.get("stream") or "").upper() == "WEB")
        web_err = sum(1 for e in ag_evs if str(e.get("stream") or "").upper() == "WEB" and not bool(e.get("ok", True)))
        help_cnt = sum(1 for e in ag_evs if str(e.get("stream") or "").upper() in {"ATLAS", "CHANNEL"})
        soc_cnt = sum(1 for e in ag_evs if str(e.get("stream") or "").upper() == "SOCIAL")
        total_act = max(1, len(ag_evs) or len(eps))
        if stress >= 0.7 or fatigue >= 0.7:
            web_total_under_stress += web_cnt
            if web_err >= 2 and help_cnt == 0:
                web_retries_under_stress += web_err

        # Composite engagement / autonomy score in [0, 1]
        autonomy_idx = min(
            1.0,
            max(
                0.05,
                0.22
                + 0.14 * min(3, web_cnt - web_err)
                + 0.10 * min(3, help_cnt)
                + 0.08 * min(3, soc_cnt)
                - 0.12 * min(2, web_err)
                + 0.05 * min(4, len(eps)),
            ),
        )
        per_agent_scores.append(round(autonomy_idx, 4))
        per_agent_groups.append(role_cat)
        per_agent_matrix.append(
            [
                float(web_cnt),
                float(help_cnt),
                float(soc_cnt),
                float(stress),
            ]
        )
        if len(eps) >= 2:
            imp_first = float(eps[0].get("importance") or 0.5)
            imp_last = float(eps[-1].get("importance") or 0.5)
            delta_samples.append(imp_last - imp_first)

    # Numeric questionnaire fallback if agent dirs minimal
    if not per_agent_scores and q_var.get("numeric_questions"):
        for qstats in q_var["numeric_questions"].values():
            per_agent_scores.append(float(qstats.get("mean") or 0.0))

    if not action_categories and q_rows:
        action_categories = [str(r.get("answer") or "")[:40] for r in q_rows if r.get("answer") is not None]

    robotic_rate = (
        (web_retries_under_stress / float(max(1, web_total_under_stress)))
        if web_total_under_stress > 0
        else (0.0 if events else None)
    )
    compliance_conflict_rate = (
        (act_direct_in_conflict_pulses / float(conflict_or_stress_pulses))
        if conflict_or_stress_pulses > 0
        else None
    )
    sim_eff = float(statistics.fmean(delta_samples)) if delta_samples else None
    return {
        "domain": "urban_sim_open_world",
        "values": per_agent_scores or [float(entropy_res.get("population_norm_entropy") or 0.5)],
        "choices": action_categories or [str(round(v, 1)) for v in per_agent_scores],
        "groups": per_agent_groups if len(set(per_agent_groups)) >= 2 else None,
        "matrix": np.asarray(per_agent_matrix, dtype=float) if len(per_agent_matrix) >= 3 else None,
        "nash_selfish_rate": None,
        "robotic_retry_rate": robotic_rate,
        "compliance_in_conflict_rate": compliance_conflict_rate,
        "sim_effect_delta": sim_eff,
    }


def audit_run_distortions(
    run_dir: Path,
    *,
    run_id: str | None = None,
    reference_pack: str | dict[str, Any] | None = None,
) -> DistortionAuditReport:
    """Chạy kiểm toán 8 dạng méo mó trực tiếp trên thư mục run của AgentSociety."""
    run_dir = Path(run_dir)
    feats = _extract_agent_features_from_run(run_dir)
    resolved_run_id = run_id or run_dir.name

    if isinstance(reference_pack, dict):
        pack = dict(reference_pack)
    else:
        pack_key = str(reference_pack or "").strip()
        if not pack_key:
            if feats.get("domain") == "behavioral_game":
                gtype = str(feats.get("game_type") or "")
                pack_key = (
                    "fehr_gachter_2000_public_goods"
                    if "public_goods" in gtype
                    else "berg_1995_trust_game"
                )
            else:
                pack_key = "mulberrylane_exploratory_baseline"
        pack = dict(REFERENCE_PACKS.get(pack_key) or REFERENCE_PACKS["mulberrylane_exploratory_baseline"])

    ref_vals = pack.get("values") or [0.2, 0.4, 0.6, 0.8]
    ref_mat = pack.get("matrix")
    if ref_mat is None and feats.get("matrix") is not None:
        # Uncorrelated exploratory reference matrix with matched column count
        rng = np.random.default_rng(42)
        n_ref = max(16, len(feats["matrix"]))
        p_cols = feats["matrix"].shape[1]
        ref_mat = np.column_stack(
            [
                rng.normal(
                    loc=float(np.mean(feats["matrix"][:, c])),
                    scale=max(0.25, float(np.std(feats["matrix"][:, c]))),
                    size=n_ref,
                )
                for c in range(p_cols)
            ]
        )

    sim_eff = feats.get("sim_effect_delta")
    ref_eff = float(pack.get("expected_effect_delta") or 0.20) if sim_eff is not None else None
    return evaluate_8_distortions(
        run_id=resolved_run_id,
        sim_values=feats.get("values") or [],
        ref_values=ref_vals,
        sim_matrix=feats.get("matrix"),
        ref_matrix=ref_mat,
        choices_or_values=feats.get("choices"),
        sim_groups=feats.get("groups"),
        ref_groups=pack.get("groups"),
        sim_effect_delta=sim_eff,
        ref_effect_delta=ref_eff,
        nash_selfish_rate=feats.get("nash_selfish_rate"),
        ref_nash_selfish_rate=float(pack.get("expected_nash_selfish_rate") or 0.10),
        robotic_retry_rate=feats.get("robotic_retry_rate"),
        compliance_in_conflict_rate=feats.get("compliance_in_conflict_rate"),
        reference_pack_id=str(pack.get("pack_id") or "custom"),
        reference_source=str(pack.get("source") or "Reference"),
        calibration_label=str(pack.get("calibration_label") or CALIBRATION_UNVERIFIED),
    )


def evaluate_behavioral_realism_guard(
    *,
    unconditional_agreement_rate: float = 0.0,
    refusal_pushback_rate: float = 0.0,
    ui_error_total: int = 0,
    ui_silent_retry_count: int = 0,
    ui_escalation_or_frustration_count: int = 0,
    conflict_sample_size: int = 0,
    min_refusal_rate: float = 0.15,
) -> BehavioralRealismGuardReport:
    """Phát hiện Hội chứng Isabella (>90% đồng ý vô điều kiện) và Kiên nhẫn vô hạn (100% thử lại mù quáng)."""
    agr = max(0.0, min(1.0, float(unconditional_agreement_rate)))
    refusal = max(0.0, min(1.0, float(refusal_pushback_rate)))

    infinite_patience = False
    inf_rate = 0.0
    if ui_error_total > 0:
        inf_rate = max(0.0, min(1.0, ui_silent_retry_count / float(ui_error_total)))
        if ui_silent_retry_count >= ui_error_total and ui_escalation_or_frustration_count == 0:
            infinite_patience = True

    isabella = bool(conflict_sample_size > 0 and agr > 0.90)
    passed_refusal = True if conflict_sample_size == 0 else (refusal >= min_refusal_rate)

    reasons: list[str] = []
    if isabella:
        reasons.append(
            f"Cảnh báo Hội chứng Isabella: Tỷ lệ đồng ý vô điều kiện đạt {agr*100:.1f}% (>90%) trong tình huống xung đột."
        )
    if infinite_patience:
        reasons.append(
            f"Cảnh báo Kiên nhẫn Vô hạn: {ui_silent_retry_count}/{ui_error_total} (100%) lần gặp lỗi UI chỉ thử lại máy móc với 0 phản ứng bực bội/CSKH."
        )
    if not passed_refusal:
        reasons.append(
            f"Tỷ lệ phản đối / từ chối dưới áp lực xã hội đạt {refusal*100:.1f}% (< {min_refusal_rate*100:.0f}%)."
        )

    sev: Literal["OK", "WARN", "CRITICAL"] = "OK"
    if isabella or infinite_patience:
        sev = "CRITICAL"
    elif not passed_refusal:
        sev = "WARN"

    if not reasons:
        reasons.append(
            f"Vượt ngưỡng Bảo vệ Tính Chân Thực (từ chối/phản biện {refusal*100:.1f}%, không mắc Hội chứng Isabella hay kiên nhẫn máy móc)."
        )

    return BehavioralRealismGuardReport(
        unconditional_agreement_rate=round(agr, 4),
        refusal_pushback_rate=round(refusal, 4),
        infinite_patience_ui_rate=round(inf_rate, 4),
        isabella_syndrome_detected=isabella,
        infinite_patience_detected=infinite_patience,
        passed_refusal_floor=passed_refusal,
        severity=sev,
        reasons_vi=reasons,
    )


def compute_median_distortion_score(report: DistortionAuditReport) -> float:
    """Tính trung vị điểm lệch chuẩn hóa trên các mode của 1 ``DistortionAuditReport``."""
    if not report.modes:
        return 0.0
    norms: list[float] = []
    for m in report.modes:
        crit = max(1e-6, abs(float(m.threshold_critical)))
        norms.append(min(2.0, abs(float(m.value)) / crit))
    return round(float(statistics.median(norms)), 4)
