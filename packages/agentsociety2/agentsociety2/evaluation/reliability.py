"""Khung đo Độ Tin Cậy Test–Retest, TVD & Phân Loại Hội Tụ / Phân Kỳ (Gate G3).

Cung cấp:
- ``compute_tvd``: Total Variation Distance (hỗ trợ cả phân phối rời rạc & liên tục
  qua shared bins) kèm thang đánh giá chuẩn Hiến pháp (``STRONG < 0.15``,
  ``MODERATE 0.15–0.30``, ``WEAK > 0.30``).
- ``compute_normalized_agreement``: Chuẩn hóa độ khớp theo Trần tự nhất quán
  con người (``Human Test–Retest Ceiling``).
- ``classify_convergent_divergent``: Phân loại Hội tụ (``CONVERGENT``) vs Phân kỳ
  (``DIVERGENT``) qua bootstrap 1.000 mẫu & phân cụm KMeans/Silhouette, xuất Bản đồ
  Phân phối Kịch bản (``scenario_distribution_map``) kèm cảnh báo đỏ không dùng 1
  phiên chạy đơn lẻ khi Phân kỳ.
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Literal

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

from agentsociety2.evaluation.distortion_audit import CALIBRATION_UNVERIFIED


def tvd_band_label(tvd: float) -> Literal["STRONG", "MODERATE", "WEAK"]:
    if tvd < 0.15:
        return "STRONG"
    if tvd <= 0.30:
        return "MODERATE"
    return "WEAK"


def compute_tvd(
    p: Any,
    q: Any,
    *,
    num_bins: int = 10,
    value_range: tuple[float, float] | None = None,
    discrete_counts: bool = False,
) -> dict[str, Any]:
    """Tính Total Variation Distance (TVD ∈ [0, 1]) cho cả phân phối rời rạc & liên tục."""
    if isinstance(p, dict) and isinstance(q, dict):
        keys = sorted(set(p.keys()) | set(q.keys()))
        if not keys:
            return {"tvd": 0.0, "band": "STRONG", "mode": "discrete_dict", "bins_or_keys": 0}
        vp = np.asarray([max(0.0, float(p.get(k, 0.0))) for k in keys], dtype=float)
        vq = np.asarray([max(0.0, float(q.get(k, 0.0))) for k in keys], dtype=float)
        vp = vp / max(float(np.sum(vp)), 1e-12)
        vq = vq / max(float(np.sum(vq)), 1e-12)
        tvd = float(0.5 * np.sum(np.abs(vp - vq)))
        return {
            "tvd": round(tvd, 6),
            "band": tvd_band_label(tvd),
            "mode": "discrete_dict",
            "bins_or_keys": len(keys),
        }

    ap = np.asarray(list(p), dtype=float)
    aq = np.asarray(list(q), dtype=float)
    ap = ap[np.isfinite(ap)]
    aq = aq[np.isfinite(aq)]
    if ap.size == 0 or aq.size == 0:
        return {"tvd": 0.0, "band": "STRONG", "mode": "empty", "bins_or_keys": 0}

    # Check if explicit discrete probability vector (sums ~ 1.0 & same length & non-negative)
    if (
        not discrete_counts
        and ap.size == aq.size
        and ap.size >= 2
        and np.all(ap >= 0.0)
        and np.all(aq >= 0.0)
        and abs(float(np.sum(ap)) - 1.0) < 1e-3
        and abs(float(np.sum(aq)) - 1.0) < 1e-3
        and value_range is None
    ):
        tvd = float(0.5 * np.sum(np.abs(ap - aq)))
        return {
            "tvd": round(tvd, 6),
            "band": tvd_band_label(tvd),
            "mode": "probability_vector",
            "bins_or_keys": int(ap.size),
        }

    if value_range is not None:
        lo, hi = float(value_range[0]), float(value_range[1])
    else:
        combined = np.concatenate([ap, aq])
        lo, hi = float(np.min(combined)), float(np.max(combined))
    if math.isclose(lo, hi, abs_tol=1e-12):
        return {"tvd": 0.0, "band": "STRONG", "mode": "continuous_degenerate", "bins_or_keys": 1}

    edges = np.linspace(lo, hi, max(2, int(num_bins)) + 1)
    hp, _ = np.histogram(ap, bins=edges)
    hq, _ = np.histogram(aq, bins=edges)
    vp = hp.astype(float) / max(1.0, float(np.sum(hp)))
    vq = hq.astype(float) / max(1.0, float(np.sum(hq)))
    tvd = float(0.5 * np.sum(np.abs(vp - vq)))
    return {
        "tvd": round(tvd, 6),
        "band": tvd_band_label(tvd),
        "mode": "continuous_histogram",
        "bins_or_keys": int(num_bins),
    }


def compute_normalized_agreement(
    sim_accuracy: float,
    human_test_retest_ceiling: float | None,
    *,
    ceiling_source: str | None = None,
) -> dict[str, Any]:
    """Tính NormAcc = Acc_sim / Ceiling_human; không tự tách khỏi trần người thật."""
    sim_acc = max(0.0, min(1.0, float(sim_accuracy)))
    if human_test_retest_ceiling is None or float(human_test_retest_ceiling) <= 1e-9:
        return {
            "sim_accuracy": round(sim_acc, 4),
            "human_test_retest_ceiling": None,
            "normalized_agreement": None,
            "ceiling_source": ceiling_source or "Chưa có dữ liệu Test–Retest người thật (G4)",
            "calibration_label": CALIBRATION_UNVERIFIED,
        }
    ceil = max(1e-6, min(1.0, float(human_test_retest_ceiling)))
    norm_acc = sim_acc / ceil
    return {
        "sim_accuracy": round(sim_acc, 4),
        "human_test_retest_ceiling": round(ceil, 4),
        "normalized_agreement": round(norm_acc, 4),
        "ceiling_source": ceiling_source or "Published Human Test–Retest Ceiling",
        "calibration_label": CALIBRATION_UNVERIFIED,
    }


def classify_convergent_divergent(
    run_vectors: list[dict[str, float]] | np.ndarray,
    *,
    run_ids: list[str] | None = None,
    metric_names: list[str] | None = None,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Phân loại tập N lượt chạy thành CONVERGENT (mean + CI 95%) vs DIVERGENT (Scenario Map)."""
    if isinstance(run_vectors, np.ndarray):
        mat = np.asarray(run_vectors, dtype=float)
        if mat.ndim == 1:
            mat = mat.reshape(-1, 1)
        cols = metric_names or [f"metric_{i}" for i in range(mat.shape[1])]
    else:
        rows = [r for r in (run_vectors or []) if isinstance(r, dict)]
        if not rows:
            return {
                "classification": "INSUFFICIENT_RUNS",
                "single_run_warning": False,
                "runs_count": 0,
                "inter_run_dispersion": 0.0,
                "silhouette_score": 0.0,
                "metric_ci95": {},
                "scenario_distribution_map": [],
                "summary_vi": "Chưa có dữ liệu đa lượt chạy để phân loại Hội tụ / Phân kỳ.",
            }
        cols = metric_names or sorted(
            {
                k
                for r in rows
                for k, v in r.items()
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
            }
        )
        if not cols:
            cols = ["value"]
        mat = np.asarray(
            [[float(r.get(c, 0.0) or 0.0) for c in cols] for r in rows],
            dtype=float,
        )

    n_runs = int(mat.shape[0])
    resolved_ids = run_ids if (run_ids and len(run_ids) == n_runs) else [f"run_{i + 1}" for i in range(n_runs)]

    if n_runs < 3:
        ci_only = {
            c: {
                "mean": round(float(np.mean(mat[:, idx])), 4),
                "ci95_low": round(float(np.mean(mat[:, idx])), 4),
                "ci95_high": round(float(np.mean(mat[:, idx])), 4),
                "std": round(float(np.std(mat[:, idx], ddof=1)) if n_runs > 1 else 0.0, 4),
            }
            for idx, c in enumerate(cols)
        }
        return {
            "classification": "INSUFFICIENT_RUNS",
            "single_run_warning": False,
            "runs_count": n_runs,
            "inter_run_dispersion": 0.0,
            "silhouette_score": 0.0,
            "metric_ci95": ci_only,
            "scenario_distribution_map": [
                {
                    "cluster_id": 1,
                    "label_vi": "Nhóm hiện có (cần ≥ 3 lượt để kiểm định Hội tụ/Phân kỳ)",
                    "probability": 1.0,
                    "run_count": n_runs,
                    "run_ids": resolved_ids,
                    "centroid_metrics": {c: ci_only[c]["mean"] for c in cols},
                }
            ],
            "summary_vi": f"Mới có {n_runs} lượt chạy (cần ≥ 3 lượt để kết luận Hội tụ hay Phân kỳ).",
        }

    # Bootstrap 1.000 mẫu cho CI 95% của từng metric
    rng = np.random.default_rng(int(seed))
    boot_iters = max(200, int(n_bootstrap))
    metric_ci95: dict[str, dict[str, float]] = {}
    cvs: list[float] = []
    for idx, col in enumerate(cols):
        arr = mat[:, idx]
        boot_idx = rng.integers(0, n_runs, size=(boot_iters, n_runs))
        boot_means = np.mean(arr[boot_idx], axis=1)
        lo, hi = np.percentile(boot_means, [2.5, 97.5])
        mean_v = float(np.mean(arr))
        std_v = float(np.std(arr, ddof=1))
        cvs.append(std_v / max(abs(mean_v), 0.15))
        metric_ci95[col] = {
            "mean": round(mean_v, 4),
            "std": round(std_v, 4),
            "ci95_low": round(float(lo), 4),
            "ci95_high": round(float(hi), 4),
        }

    # Standardize columns with positive variance for clustering & dispersion
    stds = np.std(mat, axis=0, ddof=1)
    means = np.mean(mat, axis=0)
    active_mask = stds > 1e-8
    if not np.any(active_mask):
        return {
            "classification": "CONVERGENT",
            "single_run_warning": False,
            "runs_count": n_runs,
            "inter_run_dispersion": 0.0,
            "silhouette_score": 0.0,
            "metric_ci95": metric_ci95,
            "scenario_distribution_map": [
                {
                    "cluster_id": 1,
                    "label_vi": "Quỹ đạo Hội tụ duy nhất",
                    "probability": 1.0,
                    "run_count": n_runs,
                    "run_ids": resolved_ids,
                    "centroid_metrics": {c: metric_ci95[c]["mean"] for c in cols},
                }
            ],
            "summary_vi": f"Cả {n_runs} lượt chạy hội tụ hoàn toàn vào cùng 1 quỹ đạo ổn định.",
        }

    # Combine normalized dispersion: scale-aware CV dispersion
    inter_run_dispersion = round(float(statistics.fmean(cvs)), 4)

    z_mat = (mat[:, active_mask] - means[active_mask]) / stds[active_mask]
    best_k = 1
    best_sil = 0.0
    best_labels = np.zeros(n_runs, dtype=int)

    if n_runs >= 4:
        max_k = min(3, n_runs - 1)
        for k in range(2, max_k + 1):
            km = KMeans(n_clusters=k, n_init=10, random_state=int(seed))
            lbls = km.fit_predict(z_mat)
            unique_lbls, counts = np.unique(lbls, return_counts=True)
            if len(unique_lbls) < 2 or int(np.min(counts)) < max(2, int(0.18 * n_runs)):
                continue
            sil = float(silhouette_score(z_mat, lbls))
            if sil > best_sil:
                best_sil = sil
                best_k = k
                best_labels = lbls

    # Phân định Hội tụ vs Phân kỳ: phân cụm rõ nét (silhouette >= 0.48) HOẶC hệ số phân tán đa trục cao
    is_divergent = bool((best_k >= 2 and best_sil >= 0.48) and (inter_run_dispersion >= 0.18 or best_sil >= 0.58))
    if not is_divergent and inter_run_dispersion >= 0.45 and best_k >= 2 and best_sil >= 0.38:
        is_divergent = True

    if is_divergent:
        clusters: list[dict[str, Any]] = []
        for cid in sorted(set(best_labels.tolist())):
            mask = best_labels == cid
            c_runs = [resolved_ids[i] for i, flag in enumerate(mask) if flag]
            c_mat = mat[mask]
            centroid = {cols[j]: round(float(np.mean(c_mat[:, j])), 4) for j in range(len(cols))}
            top_pair = ", ".join(f"{k}={v}" for k, v in list(centroid.items())[:3])
            clusters.append(
                {
                    "cluster_id": int(cid) + 1,
                    "label_vi": f"Nhánh tương lai #{int(cid) + 1} ({top_pair})",
                    "probability": round(len(c_runs) / float(n_runs), 4),
                    "run_count": len(c_runs),
                    "run_ids": c_runs,
                    "centroid_metrics": centroid,
                }
            )
        clusters.sort(key=lambda c: -float(c["probability"]))
        return {
            "classification": "DIVERGENT",
            "single_run_warning": True,
            "runs_count": n_runs,
            "inter_run_dispersion": inter_run_dispersion,
            "silhouette_score": round(best_sil, 4),
            "metric_ci95": metric_ci95,
            "scenario_distribution_map": clusters,
            "summary_vi": (
                f"CẢNH BÁO PHÂN KỲ across {n_runs} lượt chạy (Silhouette={best_sil:.2f}, độ phân tán={inter_run_dispersion:.2f}): "
                f"tách thành {len(clusters)} nhánh tương lai khác nhau — tuyệt đối KHÔNG dựa vào 1 lượt chạy đơn lẻ."
            ),
        }

    return {
        "classification": "CONVERGENT",
        "single_run_warning": False,
        "runs_count": n_runs,
        "inter_run_dispersion": inter_run_dispersion,
        "silhouette_score": round(best_sil, 4),
        "metric_ci95": metric_ci95,
        "scenario_distribution_map": [
            {
                "cluster_id": 1,
                "label_vi": "Quỹ đạo Hội tụ chính (tin cậy đọc Trung bình & CI 95%)",
                "probability": 1.0,
                "run_count": n_runs,
                "run_ids": resolved_ids,
                "centroid_metrics": {c: metric_ci95[c]["mean"] for c in cols},
            }
        ],
        "summary_vi": (
            f"Các lượt chạy HỘI TỤ ổn định (N={n_runs}, độ phân tán={inter_run_dispersion:.2f}, Silhouette={best_sil:.2f}) — "
            "an toàn đọc giá trị trung bình kèm khoảng tin cậy 95%."
        ),
    }
