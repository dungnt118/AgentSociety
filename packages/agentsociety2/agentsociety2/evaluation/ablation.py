"""Bộ Chạy Cắt Bỏ Tự Động & Kiểm Định Thống Kê (`AblationRunner` — Gate G3 / INV-H04).

Hỗ trợ:
- Khai báo ma trận biến thể chuẩn (``full``, ``no_iss_l2``, ``substring_retrieval``,
  ``no_reflection``, ``no_contradiction``, ``no_epistemic_map``) từ YAML/JSON.
- Kiểm soát ngân sách cứng ``max_cost_usd`` (ngừng an toàn trước khi vượt trần).
- Kiểm định phi tham số & hoán vị: **Mann-Whitney U**, **Wilcoxon signed-rank**,
  **Permutation test** (10.000 lượt có seed cố định) + **Cohen's d** & **Cliff's δ**.
- Đánh giá tự động điều khoản ``INV-H04`` (cờ ``FLAG_DECORATIVE_REVIEW`` nếu p >= 0.05).
"""

from __future__ import annotations

import html
import json
import math
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import BaseModel, Field
from scipy import stats

from agentsociety2.evaluation.distortion_audit import CALIBRATION_UNVERIFIED

STANDARD_ABLATION_OVERRIDES: dict[str, dict[str, Any]] = {
    "full": {
        "enable_g2_memory": True,
        "enable_iss_l2": True,
        "enable_epistemic_map": True,
        "enable_3d_retrieval": True,
        "enable_reflection": True,
        "enable_contradiction_supersession": True,
    },
    "no_iss_l2": {
        "enable_g2_memory": True,
        "enable_iss_l2": False,
        "enable_epistemic_map": True,
        "enable_3d_retrieval": True,
        "enable_reflection": True,
        "enable_contradiction_supersession": True,
    },
    "substring_retrieval": {
        "enable_g2_memory": True,
        "enable_iss_l2": True,
        "enable_epistemic_map": True,
        "enable_3d_retrieval": False,
        "enable_reflection": True,
        "enable_contradiction_supersession": True,
    },
    "no_reflection": {
        "enable_g2_memory": True,
        "enable_iss_l2": True,
        "enable_epistemic_map": True,
        "enable_3d_retrieval": True,
        "enable_reflection": False,
        "enable_contradiction_supersession": False,
    },
    "no_contradiction": {
        "enable_g2_memory": True,
        "enable_iss_l2": True,
        "enable_epistemic_map": True,
        "enable_3d_retrieval": True,
        "enable_reflection": True,
        "enable_contradiction_supersession": False,
    },
    "no_epistemic_map": {
        "enable_g2_memory": True,
        "enable_iss_l2": True,
        "enable_epistemic_map": False,
        "enable_3d_retrieval": True,
        "enable_reflection": True,
        "enable_contradiction_supersession": True,
    },
}


class AblationVariantSpec(BaseModel):
    variant_key: str
    pillar_name_vi: str = ""
    suite: str = "A"
    primary_metric: str = "score"
    higher_is_better: bool = True
    paired_with_full: bool = False
    seeds: list[int] = Field(default_factory=lambda: [101, 102, 103, 104, 105])
    agent_config_overrides: dict[str, Any] = Field(default_factory=dict)


class AblationConfig(BaseModel):
    name: str = "Humanity Charter G1+G2 Ablation Study"
    max_cost_usd: float = 5.0
    seed: int = 42
    n_permutations: int = 10000
    variants: list[AblationVariantSpec] = Field(default_factory=list)


class AblationMetricStat(BaseModel):
    metric_name: str
    full_mean: float
    full_std: float
    ablated_mean: float
    ablated_std: float
    delta_full_minus_ablated: float
    mann_whitney_u: float | None = None
    mann_whitney_p: float | None = None
    wilcoxon_stat: float | None = None
    wilcoxon_p: float | None = None
    permutation_p: float
    primary_p_value: float
    cohens_d: float
    cliffs_delta: float
    effect_magnitude: Literal["negligible", "small", "medium", "large"]
    statistically_significant: bool


class AblationVariantResult(BaseModel):
    variant_key: str
    pillar_name_vi: str
    suite: str
    primary_metric: str
    runs_executed: int = 0
    spent_usd: float = 0.0
    stat: AblationMetricStat | None = None
    manipulation_check: AblationMetricStat | None = None
    downstream_outcome: AblationMetricStat | None = None
    manipulation_check_label_vi: str = ""
    downstream_label_vi: str = ""
    manipulation_check_passed: bool = True
    tautology_guard_enforced: bool = True
    inv_h04_verdict: Literal["PASS_SIGNIFICANT", "FLAG_DECORATIVE_REVIEW", "BASELINE_REFERENCE", "BUDGET_STOPPED"]
    summary_vi: str = ""


class AblationStudyReport(BaseModel):
    schema_version: int = 1
    charter_id: str = "AGENTSOCIETY-HUMANITY-CHARTER-V1.1"
    name: str
    calibration_label: str = CALIBRATION_UNVERIFIED
    max_cost_usd: float
    total_spent_usd: float
    budget_stopped: bool = False
    pillars_tested: int = 0
    pillars_significant: int = 0
    all_core_pillars_passed: bool = False
    results: list[AblationVariantResult] = Field(default_factory=list)


def _cliffs_delta(x: np.ndarray, y: np.ndarray) -> tuple[float, Literal["negligible", "small", "medium", "large"]]:
    if x.size == 0 or y.size == 0:
        return 0.0, "negligible"
    diff = x[:, None] - y[None, :]
    gt = int(np.sum(diff > 0))
    lt = int(np.sum(diff < 0))
    delta = (gt - lt) / float(x.size * y.size)
    ad = abs(delta)
    if ad >= 0.474:
        mag: Literal["negligible", "small", "medium", "large"] = "large"
    elif ad >= 0.33:
        mag = "medium"
    elif ad >= 0.147:
        mag = "small"
    else:
        mag = "negligible"
    return float(delta), mag


def compare_ablation_samples(
    full_values: list[float] | np.ndarray,
    ablated_values: list[float] | np.ndarray,
    *,
    metric_name: str = "primary_metric",
    paired: bool = False,
    n_permutations: int = 10000,
    seed: int = 42,
) -> AblationMetricStat:
    """So sánh thống kê biến thể ``full`` vs biến thể tháo bỏ (Mann-Whitney U, Wilcoxon, Permutation, Cohen's d, Cliff's δ)."""
    x = np.asarray(list(full_values), dtype=float)
    y = np.asarray(list(ablated_values), dtype=float)
    x = x[np.isfinite(x)]
    y = y[np.isfinite(y)]
    if x.size == 0 or y.size == 0:
        raise ValueError("Both full_values and ablated_values must be non-empty")

    mx, my = float(np.mean(x)), float(np.mean(y))
    sx = float(np.std(x, ddof=1)) if x.size > 1 else 0.0
    sy = float(np.std(y, ddof=1)) if y.size > 1 else 0.0
    delta = mx - my

    df_p = max(1, int(x.size + y.size - 2))
    sp = math.sqrt(max(((max(0, x.size - 1) * (sx ** 2)) + (max(0, y.size - 1) * (sy ** 2))) / df_p, 1e-12))
    if sp <= 1e-6:
        cohens_d = 0.0 if math.isclose(mx, my, abs_tol=1e-9) else (2.5 if delta > 0 else -2.5)
    else:
        cohens_d = delta / sp

    cdelta, mag = _cliffs_delta(x, y)

    # Mann-Whitney U
    try:
        mw_u, mw_p = stats.mannwhitneyu(x, y, alternative="two-sided")
        mw_u_f, mw_p_f = float(mw_u), float(mw_p)
    except ValueError:
        mw_u_f, mw_p_f = None, 1.0

    # Wilcoxon signed-rank when paired & equal length & non-all-zero diffs
    w_stat_f: float | None = None
    w_p_f: float | None = None
    if paired and x.size == y.size:
        diffs = x - y
        if np.any(np.abs(diffs) > 1e-12):
            try:
                ws, wp = stats.wilcoxon(x, y, alternative="two-sided", zero_method="wilcox")
                w_stat_f, w_p_f = float(ws), float(wp)
            except ValueError:
                w_stat_f, w_p_f = None, None
        else:
            w_stat_f, w_p_f = 0.0, 1.0

    # Permutation test (paired sign-flip if paired, else pooled shuffle)
    rng = np.random.default_rng(int(seed))
    n_perm = max(200, int(n_permutations))
    obs_abs = abs(delta)
    if paired and x.size == y.size:
        diffs = x - y
        signs = rng.choice([-1.0, 1.0], size=(n_perm, diffs.size))
        perm_stats = np.abs(np.mean(signs * diffs[None, :], axis=1))
        perm_p = float((int(np.sum(perm_stats >= obs_abs - 1e-12)) + 1) / float(n_perm + 1))
    else:
        pooled = np.concatenate([x, y])
        n_x = x.size
        exceed = 0
        for _ in range(n_perm):
            perm = rng.permutation(pooled)
            d_perm = abs(float(np.mean(perm[:n_x]) - np.mean(perm[n_x:])))
            if d_perm >= obs_abs - 1e-12:
                exceed += 1
        perm_p = float((exceed + 1) / float(n_perm + 1))

    cand_ps = [p for p in (w_p_f, mw_p_f, perm_p) if p is not None and math.isfinite(p)]
    if paired and w_p_f is not None:
        primary_p = w_p_f
    elif mw_p_f is not None:
        primary_p = min(mw_p_f, perm_p) if x.size >= 5 and y.size >= 5 else perm_p
    else:
        primary_p = min(cand_ps) if cand_ps else 1.0

    sig = bool(primary_p < 0.05)
    return AblationMetricStat(
        metric_name=metric_name,
        full_mean=round(mx, 6),
        full_std=round(sx, 6),
        ablated_mean=round(my, 6),
        ablated_std=round(sy, 6),
        delta_full_minus_ablated=round(delta, 6),
        mann_whitney_u=round(mw_u_f, 4) if mw_u_f is not None else None,
        mann_whitney_p=round(mw_p_f, 6) if mw_p_f is not None else None,
        wilcoxon_stat=round(w_stat_f, 4) if w_stat_f is not None else None,
        wilcoxon_p=round(w_p_f, 6) if w_p_f is not None else None,
        permutation_p=round(perm_p, 6),
        primary_p_value=round(primary_p, 6),
        cohens_d=round(cohens_d, 4),
        cliffs_delta=round(cdelta, 4),
        effect_magnitude=mag,
        statistically_significant=sig,
    )


def evaluate_two_stage_ablation_pillar(
    *,
    variant_key: str,
    pillar_name_vi: str,
    suite: str,
    downstream_full: list[float] | np.ndarray,
    downstream_ablated: list[float] | np.ndarray,
    downstream_metric_name: str,
    downstream_label_vi: str,
    manipulation_full: list[float] | np.ndarray | None = None,
    manipulation_ablated: list[float] | np.ndarray | None = None,
    manipulation_metric_name: str = "manipulation_check_metric",
    manipulation_label_vi: str = "",
    paired: bool = True,
    n_permutations: int = 10000,
    seed: int = 42,
    spent_usd: float = 0.0,
) -> AblationVariantResult:
    """Đánh giá cắt bỏ 2 tầng chống ngụy chứng: tách riêng kiểm chứng công tắc & hành vi đầu ra.

    Kết luận ``inv_h04_verdict`` CHỈ căn cứ vào ``downstream_outcome`` (không bao giờ đánh tráo
    bằng ``manipulation_check`` nếu hành vi đầu ra không đổi có ý nghĩa thống kê).
    """
    downstream_stat = compare_ablation_samples(
        downstream_full,
        downstream_ablated,
        metric_name=downstream_metric_name,
        paired=paired,
        n_permutations=n_permutations,
        seed=seed,
    )
    manip_stat: AblationMetricStat | None = None
    manip_passed = True
    if manipulation_full is not None and manipulation_ablated is not None:
        manip_stat = compare_ablation_samples(
            manipulation_full,
            manipulation_ablated,
            metric_name=manipulation_metric_name,
            paired=paired,
            n_permutations=n_permutations,
            seed=seed,
        )
        manip_passed = bool(
            abs(manip_stat.delta_full_minus_ablated) > 1e-6 or manip_stat.statistically_significant
        )

    verdict: Literal["PASS_SIGNIFICANT", "FLAG_DECORATIVE_REVIEW"] = (
        "PASS_SIGNIFICANT" if downstream_stat.statistically_significant else "FLAG_DECORATIVE_REVIEW"
    )
    if verdict == "PASS_SIGNIFICANT":
        s_vi = (
            f"Công tắc đạt ({'PASS' if manip_passed else 'WARN'}); "
            f"hành vi đầu ra '{downstream_label_vi or downstream_metric_name}' khác biệt có ý nghĩa thống kê "
            f"(Full={downstream_stat.full_mean:.3f} vs Tháo={downstream_stat.ablated_mean:.3f}, p={downstream_stat.primary_p_value:.4f})."
        )
    else:
        s_vi = (
            f"CẢNH BÁO CHỐNG NGỤY CHỨNG (INV-H04): Công tắc mô-đun có tác động ({'PASS' if manip_passed else 'FAIL'}), "
            f"nhưng hành vi đầu ra '{downstream_label_vi or downstream_metric_name}' chưa đạt p < 0.05 "
            f"(p={downstream_stat.primary_p_value:.4f}) — không được đánh tráo sang chỉ số đếm nội bộ."
        )

    return AblationVariantResult(
        variant_key=variant_key,
        pillar_name_vi=pillar_name_vi,
        suite=suite,
        primary_metric=downstream_metric_name,
        runs_executed=max(len(list(downstream_full)), len(list(downstream_ablated))),
        spent_usd=round(float(spent_usd), 6),
        stat=downstream_stat,
        manipulation_check=manip_stat,
        downstream_outcome=downstream_stat,
        manipulation_check_label_vi=manipulation_label_vi,
        downstream_label_vi=downstream_label_vi,
        manipulation_check_passed=manip_passed,
        tautology_guard_enforced=True,
        inv_h04_verdict=verdict,
        summary_vi=s_vi,
    )


class AblationRunner:
    """Bộ điều phối chạy ma trận biến thể cắt bỏ có trần ngân sách cứng ``max_cost_usd``."""

    def __init__(self, config: AblationConfig) -> None:
        self.config = config

    @classmethod
    def from_yaml(cls, path: Path) -> "AblationRunner":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError("Ablation YAML config must be a mapping")
        variants_in = raw.get("variants") or []
        parsed_variants: list[AblationVariantSpec] = []
        for item in variants_in:
            if not isinstance(item, dict):
                continue
            vkey = str(item.get("variant_key") or "")
            overrides = dict(STANDARD_ABLATION_OVERRIDES.get(vkey, {}))
            overrides.update(item.get("agent_config_overrides") or {})
            parsed_variants.append(
                AblationVariantSpec(
                    **{**item, "agent_config_overrides": overrides}
                )
            )
        cfg = AblationConfig(
            name=str(raw.get("name") or "Ablation Study"),
            max_cost_usd=float(raw.get("max_cost_usd") or 5.0),
            seed=int(raw.get("seed") or 42),
            n_permutations=int(raw.get("n_permutations") or 10000),
            variants=parsed_variants,
        )
        return cls(cfg)

    def run(
        self,
        execute_fn: Callable[[AblationVariantSpec, int], dict[str, Any]],
    ) -> AblationStudyReport:
        """Thực thi tuần tự theo cấu hình, cắt an toàn khi chạm trần ``max_cost_usd``.

        ``execute_fn(variant_spec, seed)`` phải trả dict có ít nhất:
        ``{"metrics": {metric_name: float, ...}, "cost_usd": float}``.
        """
        total_spent = 0.0
        budget_stopped = False
        samples_by_variant: dict[tuple[str, str], dict[int, dict[str, float]]] = {}
        cost_by_variant: dict[tuple[str, str], float] = {}

        for spec in self.config.variants:
            key = (spec.suite, spec.variant_key)
            samples_by_variant.setdefault(key, {})
            cost_by_variant.setdefault(key, 0.0)
            for s in spec.seeds:
                if total_spent >= self.config.max_cost_usd - 1e-6:
                    budget_stopped = True
                    break
                out = execute_fn(spec, int(s)) or {}
                cost = float(out.get("cost_usd") or 0.0)
                total_spent += cost
                cost_by_variant[key] += cost
                raw_metrics = out.get("metrics") or {}
                samples_by_variant[key][int(s)] = {
                    str(mk): float(mv)
                    for mk, mv in raw_metrics.items()
                    if isinstance(mv, (int, float)) and not isinstance(mv, bool)
                }
                if total_spent > self.config.max_cost_usd:
                    budget_stopped = True
                    break
            if budget_stopped:
                break

        results: list[AblationVariantResult] = []
        pillars_tested = 0
        pillars_sig = 0
        for spec in self.config.variants:
            key = (spec.suite, spec.variant_key)
            run_map = samples_by_variant.get(key, {})
            if spec.variant_key == "full":
                results.append(
                    AblationVariantResult(
                        variant_key=spec.variant_key,
                        pillar_name_vi=spec.pillar_name_vi or "Bản Đầy Đủ (G1+G2 Full)",
                        suite=spec.suite,
                        primary_metric=spec.primary_metric,
                        runs_executed=len(run_map),
                        spent_usd=round(cost_by_variant.get(key, 0.0), 6),
                        stat=None,
                        inv_h04_verdict="BASELINE_REFERENCE",
                        summary_vi=f"Nhánh đối chứng đầy đủ trên Suite {spec.suite} ({len(run_map)} lượt).",
                    )
                )
                continue

            pillars_tested += 1
            full_map = samples_by_variant.get((spec.suite, "full"), {})
            full_vals = [
                full_map[s][spec.primary_metric]
                for s in sorted(full_map.keys())
                if spec.primary_metric in full_map[s]
            ]
            abl_vals = [
                run_map[s][spec.primary_metric]
                for s in sorted(run_map.keys())
                if spec.primary_metric in run_map[s]
            ]
            if not full_vals or not abl_vals:
                results.append(
                    AblationVariantResult(
                        variant_key=spec.variant_key,
                        pillar_name_vi=spec.pillar_name_vi or spec.variant_key,
                        suite=spec.suite,
                        primary_metric=spec.primary_metric,
                        runs_executed=len(run_map),
                        spent_usd=round(cost_by_variant.get(key, 0.0), 6),
                        stat=None,
                        inv_h04_verdict="BUDGET_STOPPED" if budget_stopped else "FLAG_DECORATIVE_REVIEW",
                        summary_vi="Chưa đủ dữ liệu so sánh do dừng ngân sách hoặc thiếu chỉ số.",
                    )
                )
                continue

            stat = compare_ablation_samples(
                full_vals,
                abl_vals,
                metric_name=spec.primary_metric,
                paired=bool(spec.paired_with_full and len(full_vals) == len(abl_vals)),
                n_permutations=self.config.n_permutations,
                seed=self.config.seed,
            )
            if stat.statistically_significant:
                pillars_sig += 1
                verdict: Literal["PASS_SIGNIFICANT", "FLAG_DECORATIVE_REVIEW"] = "PASS_SIGNIFICANT"
                s_vi = (
                    f"Tháo {spec.pillar_name_vi or spec.variant_key} làm {spec.primary_metric} thay đổi có ý nghĩa thống kê "
                    f"(Full={stat.full_mean:.3f} vs Tháo={stat.ablated_mean:.3f}, p={stat.primary_p_value:.4f}, Cliff δ={stat.cliffs_delta:+.2f})."
                )
            else:
                verdict = "FLAG_DECORATIVE_REVIEW"
                s_vi = (
                    f"CẢNH BÁO INV-H04: Tháo {spec.pillar_name_vi or spec.variant_key} chưa tạo khác biệt p<0.05 "
                    f"(p={stat.primary_p_value:.4f}) — cần rà soát lại thiết kế."
                )

            results.append(
                AblationVariantResult(
                    variant_key=spec.variant_key,
                    pillar_name_vi=spec.pillar_name_vi or spec.variant_key,
                    suite=spec.suite,
                    primary_metric=spec.primary_metric,
                    runs_executed=len(run_map),
                    spent_usd=round(cost_by_variant.get(key, 0.0), 6),
                    stat=stat,
                    inv_h04_verdict=verdict,
                    summary_vi=s_vi,
                )
            )

        return AblationStudyReport(
            name=self.config.name,
            calibration_label=CALIBRATION_UNVERIFIED,
            max_cost_usd=self.config.max_cost_usd,
            total_spent_usd=round(total_spent, 6),
            budget_stopped=budget_stopped,
            pillars_tested=pillars_tested,
            pillars_significant=pillars_sig,
            all_core_pillars_passed=(pillars_tested >= 1 and pillars_sig == pillars_tested and not budget_stopped),
            results=results,
        )


def render_g3_html_report(report_payload: dict[str, Any]) -> str:
    """Kết xuất Báo cáo Kiểm toán & Cắt bỏ G3 dạng HTML tự chứa (không CDN ngoài)."""
    cal_lbl = html.escape(str(report_payload.get("calibration_label") or CALIBRATION_UNVERIFIED))
    exit_pass = bool(report_payload.get("exit_gate_passed"))
    status_badge = (
        '<span class="badge pass">ĐẠT CỔNG G3</span>'
        if exit_pass
        else '<span class="badge warn">CẦN TINH CHỈNH</span>'
    )
    budget = report_payload.get("budget_summary") or {}
    spent = float(budget.get("total_spent_usd") or 0.0)
    max_b = float(budget.get("max_cost_usd") or 5.0)

    ab_rows_html = ""
    for row in report_payload.get("ablation_rows") or []:
        verdict = str(row.get("inv_h04_verdict") or "")
        badge_cls = "pass" if verdict == "PASS_SIGNIFICANT" else "warn"
        manip = row.get("manipulation_check") or {}
        manip_str = (
            f"{html.escape(str(row.get('manipulation_check_label_vi') or manip.get('metric_name') or 'Công tắc OK'))}: "
            f"{float(manip.get('full_mean') or 0.0):.2f} vs {float(manip.get('ablated_mean') or 0.0):.2f}"
            if isinstance(manip, dict) and manip
            else html.escape(str(row.get("manipulation_check_label_vi") or "Bật/Tắt xác nhận"))
        )
        ab_rows_html += (
            "<tr>"
            f"<td><b>{html.escape(str(row.get('pillar_name_vi') or row.get('variant_key')))}</b>"
            f"<br><small>{html.escape(str(row.get('downstream_label_vi') or row.get('metric_label_vi') or row.get('primary_metric')))}</small></td>"
            f"<td><small>{manip_str}</small></td>"
            f"<td>{html.escape(str(row.get('full_label') or row.get('full_mean')))}</td>"
            f"<td>{html.escape(str(row.get('ablated_label') or row.get('ablated_mean')))}</td>"
            f"<td>d={float(row.get('cohens_d') or 0.0):+.2f} · δ={float(row.get('cliffs_delta') or 0.0):+.2f}</td>"
            f"<td>{float(row.get('primary_p_value') or 1.0):.4f}</td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(verdict)}</span></td>"
            "</tr>"
        )

    dist_cards_html = ""
    for m in (report_payload.get("say_do_demo_distortion") or {}).get("modes") or []:
        sev = str(m.get("severity") or "OK")
        cls = "pass" if sev == "OK" else ("crit" if sev == "CRITICAL" else "warn")
        dist_cards_html += (
            f"<div class='card'><div class='card-hd'><b>{html.escape(str(m.get('name_vi')))}</b>"
            f"<span class='badge {cls}'>{html.escape(sev)}</span></div>"
            f"<div class='val'>{float(m.get('value') or 0.0):.3f}</div>"
            f"<div class='sub'>{html.escape(str(m.get('interpretation_vi') or ''))}</div></div>"
        )

    rel_rows_html = ""
    for item in report_payload.get("reliability_suites") or []:
        cls_lbl = str(item.get("classification") or "CONVERGENT")
        cls = "crit" if cls_lbl == "DIVERGENT" else "pass"
        tvd_v = item.get("tvd")
        tvd_str = f"{float(tvd_v):.3f} ({html.escape(str(item.get('tvd_band') or ''))})" if tvd_v is not None else "—"
        rel_rows_html += (
            "<tr>"
            f"<td><b>{html.escape(str(item.get('suite_name_vi') or item.get('suite_id')))}</b></td>"
            f"<td>{int(item.get('runs_count') or 0)}</td>"
            f"<td>{tvd_str}</td>"
            f"<td><span class='badge {cls}'>{html.escape(cls_lbl)}</span></td>"
            f"<td>{html.escape(str(item.get('summary_vi') or ''))}</td>"
            "</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AgentSociety — Báo cáo Kiểm toán Khoa học &amp; Cắt bỏ Gate G3</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; line-height: 1.5; }}
    .wrap {{ max-width: 1180px; margin: 24px auto; padding: 0 20px 40px; }}
    .banner {{ background: #fff7ed; border: 1px solid #fdba74; border-left: 5px solid #ea580c; border-radius: 8px; padding: 12px 16px; margin-bottom: 18px; }}
    .hero {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 20px 24px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; }}
    h2 {{ margin: 24px 0 12px; font-size: 17px; color: #1e293b; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }}
    .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
    .badge.pass {{ background: #dcfce7; color: #166534; }}
    .badge.warn {{ background: #fef3c7; color: #92400e; }}
    .badge.crit {{ background: #fee2e2; color: #991b1b; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }}
    .card-hd {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; font-size: 13px; }}
    .val {{ font-size: 22px; font-weight: 700; margin: 8px 0 4px; color: #334155; }}
    .sub {{ font-size: 12px; color: #475569; }}
    table {{ width: 100%; border-collapse: collapse; background: #ffffff; border-radius: 10px; overflow: hidden; border: 1px solid #e2e8f0; }}
    th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #e2e8f0; font-size: 13px; vertical-align: top; }}
    th {{ background: #f1f5f9; font-weight: 700; color: #334155; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="banner">
      <strong>Nhãn Hiệu Chỉnh (INV-H05): {cal_lbl}</strong> — Khám phá kịch bản, chưa đối chứng bộ dữ liệu người thật thực địa (Gate G4).
    </div>
    <div class="hero">
      <div>
        <h1>AgentSociety — Hồ sơ Kiểm toán Khoa học &amp; Cắt bỏ (GATE G3)</h1>
        <div class="sub">Hiến pháp AGENTSOCIETY-HUMANITY-CHARTER-V1.1 · Chi phí thực tế: <b>${spent:.4f} / ${max_b:.2f} USD</b></div>
      </div>
      <div>{status_badge}</div>
    </div>

    <h2>1. Kết quả Cắt Bỏ 4 Trụ Cột G1+G2 (INV-H04 Ablation Study)</h2>
    <table>
      <thead>
        <tr>
          <th>Trụ cột G1/G2</th>
          <th>Kiểm chứng Công tắc (Manipulation)</th>
          <th>Bản Đầy đủ (Full)</th>
          <th>Khi Tháo rời</th>
          <th>Mức ảnh hưởng</th>
          <th>p-value</th>
          <th>Kết luận (Outcome Only)</th>
        </tr>
      </thead>
      <tbody>{ab_rows_html}</tbody>
    </table>

    <h2>2. Độ Tin Cậy Đa Lượt Chạy, TVD &amp; Hội Tụ / Phân Kỳ</h2>
    <table>
      <thead>
        <tr>
          <th>Bộ kịch bản</th>
          <th>Số lượt (K)</th>
          <th>TVD vs Tham chiếu</th>
          <th>Phân loại</th>
          <th>Nhận định</th>
        </tr>
      </thead>
      <tbody>{rel_rows_html}</tbody>
    </table>

    <h2>3. Kiểm toán 8 Dạng Méo Mó Trên Phiên Mẫu Thành Phố Mở</h2>
    <div class="grid">{dist_cards_html}</div>
  </div>
</body>
</html>"""
