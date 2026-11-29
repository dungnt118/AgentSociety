"""Research Lab: Batch Admission Control, Multi-Seed CI 95% Statistics & A/B Comparison (WI-E1, WI-E2)."""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimConnector,
    UrbanSimExperimentBatch,
    UrbanSimProject,
    UrbanSimRun,
)
from agentsociety2.backend.services.urban_sim.reproducibility import (
    evaluate_run_reproducibility,
)

CALIBRATION_DISCLAIMER = "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"

_T_95_TABLE: dict[int, float] = {
    1: 12.706205,
    2: 4.302653,
    3: 3.182446,
    4: 2.776445,
    5: 2.570582,
    6: 2.446912,
    7: 2.364624,
    8: 2.306004,
    9: 2.262157,
    10: 2.228139,
    11: 2.200985,
    12: 2.178813,
    13: 2.160369,
    14: 2.144787,
    15: 2.131450,
    16: 2.119905,
    17: 2.109816,
    18: 2.100922,
    19: 2.093024,
    20: 2.085963,
    21: 2.079614,
    22: 2.073873,
    23: 2.068658,
    24: 2.063899,
    25: 2.059539,
    26: 2.055529,
    27: 2.051831,
    28: 2.048407,
    29: 2.045230,
    30: 2.042272,
}


def _t_critical_95(df: int) -> float:
    if df <= 0:
        return 0.0
    if df <= 30:
        return _T_95_TABLE[df]
    return 1.959964


def evaluate_batch_admission(
    *,
    connectors: list[UrbanSimConnector],
    atlas: UrbanSimAtlasConfig | None,
    software_ids: list[int],
    requested_parallel_k: int = 2,
    disable_portal_env: bool = False,
    web_app_enabled: bool = True,
    connector_cache_mode_override: str | None = None,
    portal_account_pools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Admission control per QA-V3-24 / AC-V3-17: parallelize K>1 ONLY when connectors are replay/frozen AND portal is isolated."""
    req_k = max(1, min(4, int(requested_parallel_k or 1)))
    if req_k <= 1:
        return {
            "parallel_allowed": False,
            "requested_parallel_k": req_k,
            "effective_parallel_k": 1,
            "connector_cache_ok": True,
            "portal_isolation_ok": True,
            "reason": "SINGLE_SLOT_REQUESTED (K=1)",
        }

    # Condition 1: every active connector must run in replay/frozen (no live external calls across parallel runs)
    ov_mode = str(connector_cache_mode_override or "").strip().lower()
    non_isolated_connectors: list[str] = []
    has_atlas_preset = False
    for conn in connectors:
        if not bool(getattr(conn, "enabled", True)):
            continue
        if conn.connector_type == "ATLAS_PRESET":
            has_atlas_preset = True
        eff_mode = ov_mode or str(getattr(conn, "cache_mode", "live") or "live").strip().lower()
        if eff_mode not in {"replay", "frozen"}:
            non_isolated_connectors.append(f"{conn.connector_key}({eff_mode})")

    if atlas and bool(atlas.enabled) and not has_atlas_preset:
        if ov_mode not in {"replay", "frozen"}:
            non_isolated_connectors.append("legacy_evidence_atlas(live)")

    connector_cache_ok = len(non_isolated_connectors) == 0

    # Condition 2: web app disabled (no_web_app or disable_portal_env) OR no software personas OR disjoint account pools
    portal_isolation_ok = False
    portal_reason = ""
    if disable_portal_env or (not web_app_enabled) or len(software_ids) == 0:
        portal_isolation_ok = True
    else:
        pools = list(portal_account_pools or [])
        if len(pools) < req_k:
            portal_reason = f"chỉ có {len(pools)} pool tài khoản portal cho K={req_k} luồng song song"
        else:
            seen_usernames: set[str] = set()
            overlap = False
            incomplete = False
            for pool in pools[:req_k]:
                if not isinstance(pool, dict) or not pool:
                    incomplete = True
                    break
                pool_users: set[str] = set()
                for val in pool.values():
                    uname = (
                        str(val.get("username") or "") if isinstance(val, dict) else str(val or "")
                    ).strip().lower()
                    if uname:
                        pool_users.add(uname)
                if not pool_users:
                    incomplete = True
                    break
                if seen_usernames & pool_users:
                    overlap = True
                    break
                seen_usernames |= pool_users
            if incomplete:
                portal_reason = "pool tài khoản portal thiếu username hợp lệ"
            elif overlap:
                portal_reason = "tài khoản portal bị trùng lặp giữa các pool"
            else:
                portal_isolation_ok = True

    if connector_cache_ok and portal_isolation_ok:
        return {
            "parallel_allowed": True,
            "requested_parallel_k": req_k,
            "effective_parallel_k": req_k,
            "connector_cache_ok": True,
            "portal_isolation_ok": True,
            "reason": "PARALLEL_ADMITTED (all connectors replay/frozen & portal isolated)",
        }

    reasons: list[str] = []
    if not connector_cache_ok:
        reasons.append(f"connector chưa replay/frozen: {', '.join(non_isolated_connectors)}")
    if not portal_isolation_ok:
        reasons.append(f"portal live chưa tách pool riêng: {portal_reason}")
    return {
        "parallel_allowed": False,
        "requested_parallel_k": req_k,
        "effective_parallel_k": 1,
        "connector_cache_ok": connector_cache_ok,
        "portal_isolation_ok": portal_isolation_ok,
        "reason": "SERIALIZED_FALLBACK: " + "; ".join(reasons),
    }


def compute_ci95(values: list[float]) -> dict[str, Any]:
    """Compute sample mean, median, std, SE and two-sided Student-t 95% confidence interval."""
    clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
    n = len(clean)
    if n == 0:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "std": None,
            "se": None,
            "ci95_low": None,
            "ci95_high": None,
        }
    mean_v = statistics.mean(clean)
    med_v = statistics.median(clean)
    if n == 1:
        return {
            "n": 1,
            "mean": round(mean_v, 4),
            "median": round(med_v, 4),
            "std": 0.0,
            "se": 0.0,
            "ci95_low": round(mean_v, 4),
            "ci95_high": round(mean_v, 4),
        }
    std_v = statistics.stdev(clean)
    se_v = std_v / math.sqrt(n)
    half = _t_critical_95(n - 1) * se_v
    return {
        "n": n,
        "mean": round(mean_v, 4),
        "median": round(med_v, 4),
        "std": round(std_v, 4),
        "se": round(se_v, 4),
        "ci95_low": round(mean_v - half, 4),
        "ci95_high": round(mean_v + half, 4),
    }


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (OSError, ValueError):
        return {}


def extract_run_research_metrics(
    run_dir: Path,
    run: UrbanSimRun | None = None,
) -> dict[str, Any]:
    """Extract standardized pre/during/post metrics from run artifacts and ENV_STATE files."""
    run_dir = Path(run_dir)
    events_path = run_dir / "urban_events.jsonl"
    repro = evaluate_run_reproducibility(run_dir)

    hs_state = _read_json_dict(run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json")
    hh_state = _read_json_dict(run_dir / "env" / "HouseholdEconomyEnv" / "state" / "ENV_STATE.json")
    sf_state = _read_json_dict(run_dir / "env" / "SocialFabricEnv" / "state" / "ENV_STATE.json")
    comm_state = _read_json_dict(run_dir / "env" / "UrbanCommAndIncidentEnv" / "state" / "ENV_STATE.json")

    states_map = hs_state.get("states") if isinstance(hs_state.get("states"), dict) else {}
    stresses: list[float] = []
    hospitalized_cnt = 0
    incap_cnt = 0
    for st in states_map.values():
        if not isinstance(st, dict):
            continue
        if st.get("stress") is not None:
            stresses.append(float(st["stress"]))
        ls = str(st.get("life_state") or "ACTIVE").upper()
        if ls in {"HOSPITALIZED", "DECEASED"}:
            hospitalized_cnt += 1
        elif ls == "INCAPACITATED":
            incap_cnt += 1

    active_segs = ((comm_state.get("spatial_engine") or {}).get("active_segments") or {}) if isinstance(comm_state.get("spatial_engine"), dict) else {}
    trapped_cnt = sum(1 for seg in active_segs.values() if isinstance(seg, dict) and seg.get("trapped"))

    evac_times: list[float] = []
    first_hazard_sim: str | None = None
    cue_agents: set[int] = set()
    exposed_agents: set[int] = set()
    social_msgs = 0
    channel_calls = 0
    step_failures = 0

    tick_index = 0
    hazard_start_tick: int | None = None
    first_cue_tick: int | None = None
    seen_sims: set[str] = set()
    if events_path.is_file():
        for ln in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = ln.strip()
            if not s:
                continue
            try:
                ev = json.loads(s)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            sim_t = str(ev.get("sim_time") or "")
            if sim_t and sim_t not in seen_sims:
                seen_sims.add(sim_t)
                tick_index += 1
            stream = str(ev.get("stream") or "").upper()
            action = str(ev.get("action") or "")
            aid = ev.get("agent_id")
            det = ev.get("details") if isinstance(ev.get("details"), dict) else {}

            if stream == "WORLD" and action in {"world_event_injected", "world_event_started"}:
                if hazard_start_tick is None:
                    hazard_start_tick = tick_index or 1
                if first_hazard_sim is None and sim_t:
                    first_hazard_sim = sim_t
            if stream == "HUMAN" and action == "hazard_exposure_applied" and isinstance(aid, int):
                exposed_agents.add(aid)
            if stream == "SOCIAL":
                social_msgs += 1
                if action == "padm_cue_received" and isinstance(aid, int):
                    cue_agents.add(aid)
                    if first_cue_tick is None:
                        first_cue_tick = tick_index or 1
            if stream == "CHANNEL":
                channel_calls += 1
            if stream == "SYSTEM" and action == "step_failed":
                step_failures += 1
            if stream == "COMM" and det.get("purpose") == "evacuate":
                base_t = hazard_start_tick or 1
                evac_times.append(float(max(1, (tick_index or 1) - base_t + 1)))

    households = hh_state.get("households") if isinstance(hh_state.get("households"), dict) else {}
    evac_hhs = sum(1 for h in households.values() if isinstance(h, dict) and h.get("evacuation_status") == "EVACUATING")
    evac_rate = round(evac_hhs / max(1, len(households)), 4) if households else (1.0 if evac_times else 0.0)
    evac_med = round(statistics.median(evac_times), 3) if evac_times else 0.0

    cue_rate = round(len(cue_agents) / max(1, len(exposed_agents)), 4) if exposed_agents else (1.0 if cue_agents else 0.0)
    cue_lat = float(max(0, (first_cue_tick or 0) - (hazard_start_tick or 0))) if first_cue_tick and hazard_start_tick else 0.0

    info_items = sf_state.get("info_items") if isinstance(sf_state.get("info_items"), dict) else {}
    max_reach = 0
    for it in info_items.values():
        if isinstance(it, dict):
            max_reach = max(max_reach, len(it.get("known_by") or {}))
    total_agents = max(1, len(states_map) or (int(run.active_agent_count) if run else 1))
    rumor_ratio = round(min(1.0, max_reach / float(total_agents)), 4)

    return {
        "run_id": run.id if run else run_dir.name,
        "variant_key": getattr(run, "variant_key", None) or "default",
        "run_seed": getattr(run, "run_seed", None),
        "evacuation_time_ticks": evac_med,
        "evacuation_rate": evac_rate,
        "trapped_count": trapped_cnt,
        "hospitalized_count": hospitalized_cnt,
        "incapacitated_count": incap_cnt,
        "mean_peak_stress": round(statistics.mean(stresses), 4) if stresses else 0.0,
        "cue_receipt_rate": cue_rate,
        "cue_latency_ticks": cue_lat,
        "rumor_reach_ratio": rumor_ratio,
        "social_messages_count": social_msgs,
        "channel_calls_count": channel_calls,
        "step_failures_count": step_failures,
        "total_cost_usd": float(getattr(run, "total_cost_usd", 0.0) or 0.0),
        "canonical_events_hash": repro["canonical_events_hash"],
        "reproducibility_label": repro["label"],
        "reproducible": repro["reproducible"],
        "reproducibility_reasons": repro["reasons"],
    }


def compare_variants_ab(
    baseline_rows: list[dict[str, Any]],
    treatment_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare treatment vs baseline across key metrics with mean diff, 95% CI diff & Cohen's d."""
    metrics = [
        "evacuation_time_ticks",
        "evacuation_rate",
        "mean_peak_stress",
        "cue_receipt_rate",
        "hospitalized_count",
        "rumor_reach_ratio",
    ]
    out: dict[str, Any] = {}
    for m in metrics:
        a = [float(r[m]) for r in baseline_rows if r.get(m) is not None]
        b = [float(r[m]) for r in treatment_rows if r.get(m) is not None]
        if not a or not b:
            continue
        ma, mb = statistics.mean(a), statistics.mean(b)
        delta = mb - ma
        va = statistics.variance(a) if len(a) > 1 else 0.0
        vb = statistics.variance(b) if len(b) > 1 else 0.0
        pooled_den = len(a) + len(b) - 2
        if pooled_den > 0:
            sp = math.sqrt(max(0.0, ((len(a) - 1) * va + (len(b) - 1) * vb) / pooled_den))
            se_diff = math.sqrt((va / len(a)) + (vb / len(b)))
            t_crit = _t_critical_95(pooled_den)
            half = t_crit * se_diff
            cohens_d = (delta / sp) if sp > 1e-9 else 0.0
        else:
            half = 0.0
            cohens_d = 0.0
        out[m] = {
            "baseline_mean": round(ma, 4),
            "treatment_mean": round(mb, 4),
            "delta_mean": round(delta, 4),
            "ci95_diff_low": round(delta - half, 4),
            "ci95_diff_high": round(delta + half, 4),
            "cohens_d": round(cohens_d, 4),
        }
    return out


def build_batch_statistical_report(
    session: Session,
    batch: UrbanSimExperimentBatch,
) -> dict[str, Any]:
    """Assemble multi-seed statistical summary (CI 95%), A/B deltas & reproducibility report for UI/export."""
    runs = list(
        session.exec(
            select(UrbanSimRun)
            .where(UrbanSimRun.experiment_batch_id == batch.id)
            .order_by(UrbanSimRun.run_number)
        ).all()
    )
    try:
        variants_cfg = json.loads(batch.variants_json or "[]")
    except ValueError:
        variants_cfg = []
    if not isinstance(variants_cfg, list):
        variants_cfg = []

    run_metrics: list[dict[str, Any]] = []
    by_variant: dict[str, list[dict[str, Any]]] = {}
    repro_counts = {"REPRODUCIBLE_STRICT": 0, "STATISTICAL": 0, "NON_REPRODUCIBLE": 0}
    for r in runs:
        m = extract_run_research_metrics(Path(r.run_dir), run=r)
        m["status"] = r.status
        run_metrics.append(m)
        vkey = str(m.get("variant_key") or "default")
        by_variant.setdefault(vkey, []).append(m)
        lbl = str(m.get("reproducibility_label") or "STATISTICAL")
        repro_counts[lbl] = repro_counts.get(lbl, 0) + 1

    metric_keys = [
        "evacuation_time_ticks",
        "evacuation_rate",
        "mean_peak_stress",
        "cue_receipt_rate",
        "cue_latency_ticks",
        "hospitalized_count",
        "trapped_count",
        "rumor_reach_ratio",
        "total_cost_usd",
    ]
    variant_summaries: list[dict[str, Any]] = []
    for vkey, rows in by_variant.items():
        stats_map = {k: compute_ci95([float(item[k]) for item in rows if item.get(k) is not None]) for k in metric_keys}
        meta = next((v for v in variants_cfg if isinstance(v, dict) and v.get("variant_key") == vkey), {})
        variant_summaries.append(
            {
                "variant_key": vkey,
                "label": meta.get("label") or vkey,
                "enable_emergency_skills": bool(meta.get("enable_emergency_skills", False)),
                "runs_count": len(rows),
                "completed_count": sum(1 for item in rows if item.get("status") == "COMPLETED"),
                "metrics": stats_map,
            }
        )

    comparisons: list[dict[str, Any]] = []
    if len(variant_summaries) >= 2:
        base_v = variant_summaries[0]["variant_key"]
        for treat_sum in variant_summaries[1:]:
            tkey = treat_sum["variant_key"]
            comparisons.append(
                {
                    "baseline_variant": base_v,
                    "treatment_variant": tkey,
                    "metrics": compare_variants_ab(by_variant[base_v], by_variant[tkey]),
                }
            )

    return {
        "batch_id": batch.id,
        "project_id": batch.project_id,
        "name": batch.name,
        "status": batch.status,
        "reproducibility_mode": batch.reproducibility_mode,
        "effective_parallel_k": int(batch.effective_parallel_k),
        "admission_reason": batch.admission_reason,
        "calibration_disclaimer": batch.calibration_label or CALIBRATION_DISCLAIMER,
        "is_calibrated_against_real_data": False,
        "reproducibility_summary": repro_counts,
        "variants": variant_summaries,
        "comparisons": comparisons,
        "runs": run_metrics,
    }
