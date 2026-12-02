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
from agentsociety2.evaluation.cli import render_single_run_audit_html
from agentsociety2.evaluation.distortion_audit import (
    CALIBRATION_UNVERIFIED,
    audit_run_distortions,
)
from agentsociety2.evaluation.reliability import (
    classify_convergent_divergent,
    compute_normalized_agreement,
    compute_tvd,
)
from agentsociety2.evaluation.say_do_gap import SayDoGapAuditor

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

    # Wave H4: Extract operational metrics (web errors, mood, whisper count) & H3.5 Research Dashboard summaries
    moods = [float(st["mood"]) for st in states_map.values() if isinstance(st, dict) and st.get("mood") is not None]
    web_error_count = 0
    web_success_count = 0
    support_ticket_count = 0
    if events_path.is_file():
        for raw in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            st_name = str(ev.get("stream") or "").upper()
            act_name = str(ev.get("action") or "").lower()
            if st_name == "WEB":
                if ev.get("ok") is False:
                    web_error_count += 1
                elif ev.get("ok") is True:
                    web_success_count += 1
            if "atlas" in act_name or "support" in act_name:
                support_ticket_count += 1

    whisper_count = 0
    whisper_log = run_dir / "artifacts" / "whisper_events.jsonl"
    if whisper_log.is_file():
        whisper_count = sum(1 for ln in whisper_log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())

    dashboard_metrics: dict[str, dict[str, Any]] = {}
    rd_dir = run_dir / "research_dashboards"
    if rd_dir.is_dir():
        for rd_file in sorted(rd_dir.glob("*.json")):
            rd_obj = _read_json_dict(rd_file)
            if not rd_obj or not rd_obj.get("dashboard_id"):
                continue
            did = str(rd_obj["dashboard_id"])
            kpis = rd_obj.get("overall_kpis") if isinstance(rd_obj.get("overall_kpis"), dict) else {}
            cmeta = rd_obj.get("cohort_meta") if isinstance(rd_obj.get("cohort_meta"), dict) else {}
            matrix = rd_obj.get("persona_matrix") if isinstance(rd_obj.get("persona_matrix"), list) else []
            quotes_by_id: dict[str, dict[str, Any]] = {}
            for prow in matrix:
                if isinstance(prow, dict) and prow.get("agent_id") is not None:
                    quotes_by_id[str(int(prow["agent_id"]))] = {
                        "agent_id": int(prow["agent_id"]),
                        "full_name": prow.get("full_name"),
                        "happy_pct": prow.get("overall_happy_pct"),
                        "frustration_pct": prow.get("overall_frustration_pct"),
                        "sentiment": prow.get("overall_sentiment"),
                        "quote": str(prow.get("headline_quote") or "")[:300],
                    }
            dashboard_metrics[did] = {
                "dashboard_id": did,
                "dashboard_name": rd_obj.get("dashboard_name") or did,
                "happy_pct_mean": kpis.get("happy_pct_mean"),
                "frustration_pct_mean": kpis.get("frustration_pct_mean"),
                "negative_personas_count": int(kpis.get("negative_personas_count") or 0),
                "positive_personas_count": int(kpis.get("positive_personas_count") or 0),
                "mixed_personas_count": int(kpis.get("mixed_personas_count") or 0),
                "responded_n": int(cmeta.get("responded_n") or len(matrix)),
                "fallback_count": sum(1 for r in matrix if isinstance(r, dict) and r.get("used_fallback")),
                "zero_mutation_verified_all": bool(cmeta.get("zero_mutation_verified_all", True)),
                "model_used": cmeta.get("model_used"),
                "persona_quotes_by_id": quotes_by_id,
            }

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
        "mean_mood": round(statistics.mean(moods), 4) if moods else None,
        "web_error_count": web_error_count,
        "web_success_count": web_success_count,
        "support_ticket_count": support_ticket_count,
        "whisper_count": whisper_count,
        "dashboard_metrics": dashboard_metrics,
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


def _extract_run_dual_model_and_whispers(
    run_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Trích xuất thống kê tách tuyến CPU ↔ GPU (Gate G4) từ trace/*.jsonl và lịch sử Whisper."""
    default_spans = 0
    behavior_spans = 0
    react_spans_total = 0
    react_spans_on_default = 0
    dual_flag_seen = False
    models_by_role: dict[str, dict[str, int]] = {"default": {}, "behavior": {}}
    task_types_by_role: dict[str, dict[str, int]] = {"default": {}, "behavior": {}}

    trace_dir = Path(run_dir) / "trace"
    if trace_dir.is_dir():
        for trace_file in sorted(trace_dir.glob("*.jsonl")):
            try:
                lines = trace_file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for ln in lines:
                raw = ln.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                attrs = obj.get("attributes") if isinstance(obj.get("attributes"), dict) else {}
                raw_role = attrs.get("llm.role") or attrs.get("llm_role") or obj.get("llm_role")
                is_llm = obj.get("name") == "llm.completion" or raw_role is not None
                if not is_llm:
                    continue
                role = str(raw_role or "default").strip().lower()
                if role not in {"default", "behavior"}:
                    role = "default"
                model = str(attrs.get("llm.model") or attrs.get("model") or obj.get("model") or "").strip()
                task_type = str(attrs.get("llm.task_type") or "unknown").strip() or "unknown"
                if bool(attrs.get("llm.dual_model_active")):
                    dual_flag_seen = True

                if role == "behavior":
                    behavior_spans += 1
                else:
                    default_spans += 1

                if task_type == "react_tool_execution":
                    react_spans_total += 1
                    if role == "default":
                        react_spans_on_default += 1

                if model:
                    models_by_role[role][model] = models_by_role[role].get(model, 0) + 1
                task_types_by_role[role][task_type] = task_types_by_role[role].get(task_type, 0) + 1

    if react_spans_total > 0:
        cpu_react_default_pct = round(100.0 * react_spans_on_default / react_spans_total, 2)
    elif default_spans > 0:
        cpu_react_default_pct = 100.0
    else:
        cpu_react_default_pct = 0.0

    whispers_list: list[dict[str, Any]] = []
    try:
        from agentsociety2.society.whisper import list_whisper_events

        whispers_list = list_whisper_events(Path(run_dir))
    except Exception:
        whispers_list = []

    dual_model_routing: dict[str, Any] = {
        "dual_model_active": bool(dual_flag_seen or behavior_spans > 0),
        "default_spans": default_spans,
        "behavior_spans": behavior_spans,
        "react_spans_total": react_spans_total,
        "react_spans_on_default": react_spans_on_default,
        "cpu_react_default_pct": cpu_react_default_pct,
        "models_by_role": models_by_role,
        "task_types_by_role": task_types_by_role,
    }
    whispers_summary: dict[str, Any] = {
        "count": len(whispers_list),
        "items": whispers_list[-20:],
    }
    return dual_model_routing, whispers_summary


def build_run_scientific_audit(
    run_dir: Path,
    *,
    run: UrbanSimRun | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Chạy & cache bộ kiểm toán Gate G3/G4 (8 dạng méo mó + Say–Do Gap + Dual-Model/Whisper) cho 1 phiên chạy."""
    run_dir = Path(run_dir)
    v3_manifest = _read_json_dict(run_dir / "init" / "v3_manifest.json")
    manifest_humanity = (
        v3_manifest.get("humanity_mechanics_config")
        if isinstance(v3_manifest.get("humanity_mechanics_config"), dict)
        else None
    )
    cache_path = run_dir / "scientific_audit_g3.json"
    if cache_path.is_file() and not force_refresh:
        cached = _read_json_dict(cache_path)
        if (
            cached
            and isinstance(cached.get("distortion_audit"), dict)
            and isinstance(cached.get("say_do_gap"), dict)
            and isinstance(cached.get("dual_model_routing"), dict)
        ):
            if "humanity_mechanics_config" not in cached and manifest_humanity is not None:
                cached["humanity_mechanics_config"] = manifest_humanity
            return cached

    rid = run.id if run is not None else run_dir.name
    dist = audit_run_distortions(run_dir, run_id=rid)
    say_do = SayDoGapAuditor().audit_run(run_dir, run_id=rid)
    dual_model_routing, whispers_summary = _extract_run_dual_model_and_whispers(run_dir)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "charter_id": "AGENTSOCIETY-HUMANITY-CHARTER-V1.1",
        "run_id": rid,
        "calibration_label": CALIBRATION_UNVERIFIED,
        "calibration_disclaimer": CALIBRATION_DISCLAIMER,
        "humanity_mechanics_config": manifest_humanity,
        "distortion_audit": dist.model_dump(mode="json"),
        "say_do_gap": say_do.model_dump(mode="json"),
        "dual_model_routing": dual_model_routing,
        "whispers_summary": whispers_summary,
    }
    try:
        if run_dir.is_dir():
            cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return payload


def render_run_scientific_audit_html(audit_payload: dict[str, Any]) -> str:
    """Kết xuất HTML tự chứa cho 1 phiên chạy (tái dùng renderer chuẩn CLI G3)."""
    return render_single_run_audit_html(audit_payload)


def _build_dashboard_ab_comparisons(
    baseline_rows: list[dict[str, Any]],
    treatment_rows: list[dict[str, Any]],
    baseline_label: str,
    treatment_label: str,
) -> list[dict[str, Any]]:
    """Đối chiếu Multi-Dashboard H3.5 giữa Nhánh A (Control) và Nhánh B (Counterfactual)."""
    from scipy import stats as _scipy_stats

    all_dids: dict[str, str] = {}
    for row in list(baseline_rows) + list(treatment_rows):
        dm = row.get("dashboard_metrics") or {}
        for did, meta in dm.items():
            if did not in all_dids:
                all_dids[did] = str(meta.get("dashboard_name") or did)

    out: list[dict[str, Any]] = []
    for did, dname in sorted(all_dids.items()):
        a_happy = [
            float(r["dashboard_metrics"][did]["happy_pct_mean"])
            for r in baseline_rows
            if did in (r.get("dashboard_metrics") or {}) and r["dashboard_metrics"][did].get("happy_pct_mean") is not None
        ]
        b_happy = [
            float(r["dashboard_metrics"][did]["happy_pct_mean"])
            for r in treatment_rows
            if did in (r.get("dashboard_metrics") or {}) and r["dashboard_metrics"][did].get("happy_pct_mean") is not None
        ]
        a_frust = [
            float(r["dashboard_metrics"][did]["frustration_pct_mean"])
            for r in baseline_rows
            if did in (r.get("dashboard_metrics") or {}) and r["dashboard_metrics"][did].get("frustration_pct_mean") is not None
        ]
        b_frust = [
            float(r["dashboard_metrics"][did]["frustration_pct_mean"])
            for r in treatment_rows
            if did in (r.get("dashboard_metrics") or {}) and r["dashboard_metrics"][did].get("frustration_pct_mean") is not None
        ]
        a_neg = [
            float(r["dashboard_metrics"][did].get("negative_personas_count") or 0)
            for r in baseline_rows
            if did in (r.get("dashboard_metrics") or {})
        ]
        b_neg = [
            float(r["dashboard_metrics"][did].get("negative_personas_count") or 0)
            for r in treatment_rows
            if did in (r.get("dashboard_metrics") or {})
        ]
        if not a_happy and not b_happy:
            continue

        a_h_ci = compute_ci95(a_happy)
        b_h_ci = compute_ci95(b_happy)
        a_f_ci = compute_ci95(a_frust)
        b_f_ci = compute_ci95(b_frust)

        delta_happy = (
            round(float(b_h_ci["mean"]) - float(a_h_ci["mean"]), 2)
            if a_h_ci["mean"] is not None and b_h_ci["mean"] is not None
            else None
        )
        delta_frust = (
            round(float(b_f_ci["mean"]) - float(a_f_ci["mean"]), 2)
            if a_f_ci["mean"] is not None and b_f_ci["mean"] is not None
            else None
        )

        p_value: float | None = None
        cohens_d: float | None = None
        if len(a_frust) >= 2 and len(b_frust) >= 2:
            try:
                _, p_val = _scipy_stats.mannwhitneyu(a_frust, b_frust, alternative="two-sided")
                p_value = round(float(p_val), 4)
            except Exception:
                p_value = None
            va = statistics.variance(a_frust)
            vb = statistics.variance(b_frust)
            sp = math.sqrt(max(0.0, ((len(a_frust) - 1) * va + (len(b_frust) - 1) * vb) / max(1, len(a_frust) + len(b_frust) - 2)))
            cohens_d = round((statistics.mean(b_frust) - statistics.mean(a_frust)) / sp, 3) if sp > 1e-9 else 0.0

        # Paired verbatim quotes for the same persona between latest A & latest B
        quote_diffs: list[dict[str, Any]] = []
        last_a = next((r["dashboard_metrics"][did] for r in reversed(baseline_rows) if did in (r.get("dashboard_metrics") or {})), None)
        last_b = next((r["dashboard_metrics"][did] for r in reversed(treatment_rows) if did in (r.get("dashboard_metrics") or {})), None)
        if last_a and last_b:
            qa_map = last_a.get("persona_quotes_by_id") or {}
            qb_map = last_b.get("persona_quotes_by_id") or {}
            common_ids = sorted(set(qa_map.keys()) & set(qb_map.keys()), key=lambda x: int(x))
            for pid in common_ids[:6]:
                qa = qa_map[pid]
                qb = qb_map[pid]
                quote_diffs.append(
                    {
                        "agent_id": int(pid),
                        "full_name": qb.get("full_name") or qa.get("full_name"),
                        "control_happy_pct": qa.get("happy_pct"),
                        "treatment_happy_pct": qb.get("happy_pct"),
                        "control_frustration_pct": qa.get("frustration_pct"),
                        "treatment_frustration_pct": qb.get("frustration_pct"),
                        "control_quote": qa.get("quote") or "",
                        "treatment_quote": qb.get("quote") or "",
                    }
                )

        out.append(
            {
                "dashboard_id": did,
                "dashboard_name": dname,
                "baseline_label": baseline_label,
                "treatment_label": treatment_label,
                "control_happy_ci95": a_h_ci,
                "treatment_happy_ci95": b_h_ci,
                "control_frustration_ci95": a_f_ci,
                "treatment_frustration_ci95": b_f_ci,
                "control_negative_mean": round(statistics.mean(a_neg), 2) if a_neg else None,
                "treatment_negative_mean": round(statistics.mean(b_neg), 2) if b_neg else None,
                "delta_happy_pct": delta_happy,
                "delta_frustration_pct": delta_frust,
                "cohens_d_frustration": cohens_d,
                "p_value_frustration": p_value,
                "quote_diffs": quote_diffs,
            }
        )
    return out


def compute_pre_release_verdict_and_quality_rubric(
    *,
    run_metrics: list[dict[str, Any]],
    dashboard_ab_comparisons: list[dict[str, Any]],
    mean_distortion_score: float,
    total_critical_flags: int,
    mean_adherence_rate: float | None,
    reliability_classification: str | None = None,
    is_calibrated: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Chấm điểm Quyết định Phát hành (GO / CAUTION / NO_GO) và Thang điểm Chất lượng Đầu ra (0..100)."""
    n_runs = len(run_metrics)
    total_dash_runs = 0
    total_fallbacks = 0
    zero_mut_all = True
    for r in run_metrics:
        for dm in (r.get("dashboard_metrics") or {}).values():
            total_dash_runs += 1
            total_fallbacks += int(dm.get("fallback_count") or 0)
            if not dm.get("zero_mutation_verified_all", True):
                zero_mut_all = False

    repro_hashes_present = all(bool(r.get("canonical_events_hash")) for r in run_metrics) if run_metrics else False

    # 5-check Output Quality Rubric (0..100)
    checks: list[dict[str, Any]] = []
    score = 0

    # 1. Sample power
    if n_runs >= 6:
        score += 20
        checks.append({"key": "sample_power", "label_vi": "Cỡ mẫu & Năng lực Thống kê", "status": "PASS", "detail_vi": f"{n_runs} phiên chạy (đủ tính CI 95% vững)."})
    elif n_runs >= 2:
        score += 12
        checks.append({"key": "sample_power", "label_vi": "Cỡ mẫu & Năng lực Thống kê", "status": "WARN", "detail_vi": f"{n_runs} phiên chạy (khuyến nghị >= 5 seed/nhánh cho kết luận chính thức)."})
    else:
        checks.append({"key": "sample_power", "label_vi": "Cỡ mẫu & Năng lực Thống kê", "status": "FAIL", "detail_vi": f"Chỉ có {n_runs} phiên chạy."})

    # 2. 0-Byte & Reproducibility SHA-256
    if repro_hashes_present and zero_mut_all:
        score += 25
        checks.append({"key": "integrity_0byte", "label_vi": "Tái lập SHA-256 & Toàn vẹn 0-Byte (INV-H07)", "status": "PASS", "detail_vi": "100% phiên có canonical hash và phỏng vấn 0-byte biến đổi."})
    else:
        score += 10
        checks.append({"key": "integrity_0byte", "label_vi": "Tái lập SHA-256 & Toàn vẹn 0-Byte (INV-H07)", "status": "WARN", "detail_vi": "Một số phiên chưa có đủ hash hoặc chưa xác nhận 0-byte."})

    # 3. Dashboard LLM Honesty
    if total_dash_runs > 0 and total_fallbacks == 0:
        score += 25
        checks.append({"key": "dashboard_llm_honesty", "label_vi": "Trung thực Phỏng vấn Multi-Dashboard (0 Fallback)", "status": "PASS", "detail_vi": f"0 fallback trên {total_dash_runs} lượt chạy Dashboard (100% LLM thật)."})
    elif total_dash_runs > 0:
        score += 10
        checks.append({"key": "dashboard_llm_honesty", "label_vi": "Trung thực Phỏng vấn Multi-Dashboard (0 Fallback)", "status": "WARN", "detail_vi": f"Phát hiện {total_fallbacks} lượt phải dùng heuristic fallback."})
    else:
        checks.append({"key": "dashboard_llm_honesty", "label_vi": "Trung thực Phỏng vấn Multi-Dashboard (0 Fallback)", "status": "WARN", "detail_vi": "Chưa có kết quả Research Dashboard gắn vào các phiên chạy."})

    # 4. Distortion & Say-Do Health
    if total_critical_flags == 0 and (mean_adherence_rate is None or mean_adherence_rate >= 0.5):
        score += 20
        checks.append({"key": "scientific_health", "label_vi": "Sức khỏe 8 Dạng Méo Mó & Say–Do Gap", "status": "PASS", "detail_vi": f"Điểm méo mó TB {mean_distortion_score:.1f}/100 · 0 cờ Đỏ."})
    elif mean_distortion_score <= 35.0:
        score += 12
        checks.append({"key": "scientific_health", "label_vi": "Sức khỏe 8 Dạng Méo Mó & Say–Do Gap", "status": "WARN", "detail_vi": f"Điểm méo mó TB {mean_distortion_score:.1f}/100 ({total_critical_flags} cờ Đỏ)."})
    else:
        checks.append({"key": "scientific_health", "label_vi": "Sức khỏe 8 Dạng Méo Mó & Say–Do Gap", "status": "FAIL", "detail_vi": f"Điểm méo mó cao ({mean_distortion_score:.1f}/100, {total_critical_flags} cờ Đỏ)."})

    # 5. Empirical Calibration
    if is_calibrated:
        score += 10
        checks.append({"key": "empirical_calibration", "label_vi": "Hiệu chỉnh Người Thật (INV-H05)", "status": "PASS", "detail_vi": "Đã chứng nhận CALIBRATED_EMPIRICAL."})
    else:
        score += 4
        checks.append({"key": "empirical_calibration", "label_vi": "Hiệu chỉnh Người Thật (INV-H05)", "status": "WARN", "detail_vi": "Đang ở mức UNVERIFIED_EXPLORATORY (chỉ dùng so sánh tương đối A vs B)."})

    grade = "A" if score >= 85 else ("B" if score >= 70 else ("C" if score >= 55 else "D"))
    rubric = {"score_0_100": min(100, score), "grade": grade, "checks": checks}

    # Pre-Release Verdict (GO / CAUTION / NO_GO)
    reasons: list[str] = []
    frust_deltas = [float(c["delta_frustration_pct"]) for c in dashboard_ab_comparisons if c.get("delta_frustration_pct") is not None]
    happy_deltas = [float(c["delta_happy_pct"]) for c in dashboard_ab_comparisons if c.get("delta_happy_pct") is not None]
    avg_frust_delta = statistics.mean(frust_deltas) if frust_deltas else None
    avg_happy_delta = statistics.mean(happy_deltas) if happy_deltas else None

    if avg_frust_delta is not None and avg_frust_delta >= 12.0:
        verdict = "NO_GO"
        headline = f"KHÔNG KHUYẾN NGHỊ PHÁT HÀNH (NO-GO): Bực bội tăng mạnh +{avg_frust_delta:.1f}% trên nhánh can thiệp."
        reasons.append(f"Mức bực bội trung bình trên Multi-Dashboard tăng +{avg_frust_delta:.1f}% ở nhánh B.")
    elif avg_happy_delta is not None and avg_happy_delta <= -12.0:
        verdict = "NO_GO"
        headline = f"KHÔNG KHUYẾN NGHỊ PHÁT HÀNH (NO-GO): Hài lòng giảm sâu {avg_happy_delta:.1f}%."
        reasons.append(f"Mức hài lòng trung bình giảm {avg_happy_delta:.1f}% trên nhánh can thiệp.")
    elif (
        avg_frust_delta is not None
        and avg_frust_delta <= -5.0
        and (avg_happy_delta is None or avg_happy_delta >= 3.0)
        and reliability_classification != "DIVERGENT"
        and n_runs >= 4
    ):
        verdict = "GO"
        headline = f"ĐẠT CHUẨN KHUYẾN NGHỊ (GO): Bực bội giảm {avg_frust_delta:.1f}%, Hài lòng thay đổi {avg_happy_delta or 0:+.1f}%."
        reasons.append("Can thiệp cải thiện rõ rệt trải nghiệm trên Multi-Dashboard mà không gây phân kỳ.")
    else:
        verdict = "CAUTION"
        if avg_frust_delta is not None or avg_happy_delta is not None:
            headline = (
                f"THẬN TRỌNG (CAUTION): Δ Hài lòng = {avg_happy_delta or 0:+.1f}% · "
                f"Δ Bực bội = {avg_frust_delta or 0:+.1f}% — cần kiểm tra kỹ theo từng nhóm đối tượng."
            )
        else:
            headline = "THẬN TRỌNG (CAUTION): Chưa đủ dữ liệu Multi-Dashboard A/B để kết luận GO."
        if n_runs < 4:
            reasons.append(f"Cỡ mẫu còn nhỏ ({n_runs} phiên chạy); nên tăng >= 5 seed/nhánh để khép CI 95%.")
        if reliability_classification == "DIVERGENT":
            reasons.append("Hệ thống phát hiện nhánh tương lai PHÂN KỲ (Divergent) — không dựa vào 1 run đơn lẻ.")
        if not is_calibrated:
            reasons.append("Nhãn hiện tại là UNVERIFIED_EXPLORATORY (chỉ dùng so sánh tương đối A vs B).")

    verdict_obj = {
        "verdict": verdict,
        "headline_vi": headline,
        "avg_delta_happy_pct": round(avg_happy_delta, 2) if avg_happy_delta is not None else None,
        "avg_delta_frustration_pct": round(avg_frust_delta, 2) if avg_frust_delta is not None else None,
        "reasons_vi": reasons,
    }
    return verdict_obj, rubric


def compare_two_runs_counterfactual(
    *,
    control_run_dir: Path,
    treatment_run_dir: Path,
    control_run: UrbanSimRun,
    treatment_run: UrbanSimRun,
) -> dict[str, Any]:
    """Đối chiếu nhanh phản thực tế giữa 2 phiên chạy bất kỳ (Control Run A vs Counterfactual Run B)."""
    m_a = extract_run_research_metrics(control_run_dir, run=control_run)
    m_b = extract_run_research_metrics(treatment_run_dir, run=treatment_run)
    m_a["status"] = control_run.status
    m_b["status"] = treatment_run.status

    audit_a = build_run_scientific_audit(control_run_dir, run=control_run) if control_run_dir.is_dir() else {}
    audit_b = build_run_scientific_audit(treatment_run_dir, run=treatment_run) if treatment_run_dir.is_dir() else {}

    da_a = audit_a.get("distortion_audit") or {}
    da_b = audit_b.get("distortion_audit") or {}
    sd_a = audit_a.get("say_do_gap") or {}
    sd_b = audit_b.get("say_do_gap") or {}

    m_a["distortion_score"] = da_a.get("overall_distortion_score")
    m_b["distortion_score"] = da_b.get("overall_distortion_score")
    m_a["say_do_adherence_rate"] = sd_a.get("behavioral_adherence_rate")
    m_b["say_do_adherence_rate"] = sd_b.get("behavioral_adherence_rate")

    dash_cmp = _build_dashboard_ab_comparisons(
        [m_a],
        [m_b],
        baseline_label=f"Run #{control_run.run_number} ({control_run.id})",
        treatment_label=f"Run #{treatment_run.run_number} ({treatment_run.id})",
    )
    dist_scores = [float(x) for x in (m_a.get("distortion_score"), m_b.get("distortion_score")) if x is not None]
    crit_total = int(da_a.get("critical_count") or 0) + int(da_b.get("critical_count") or 0)
    adh_rates = [float(x) for x in (m_a.get("say_do_adherence_rate"), m_b.get("say_do_adherence_rate")) if x is not None]

    verdict, rubric = compute_pre_release_verdict_and_quality_rubric(
        run_metrics=[m_a, m_b],
        dashboard_ab_comparisons=dash_cmp,
        mean_distortion_score=statistics.mean(dist_scores) if dist_scores else 0.0,
        total_critical_flags=crit_total,
        mean_adherence_rate=statistics.mean(adh_rates) if adh_rates else None,
        reliability_classification="PAIRWISE_COMPARISON",
        is_calibrated=False,
    )
    return {
        "control_run": {
            "id": control_run.id,
            "run_number": control_run.run_number,
            "status": control_run.status,
            "variant_key": control_run.variant_key,
            "total_cost_usd": control_run.total_cost_usd,
            "metrics": m_a,
        },
        "treatment_run": {
            "id": treatment_run.id,
            "run_number": treatment_run.run_number,
            "status": treatment_run.status,
            "variant_key": treatment_run.variant_key,
            "total_cost_usd": treatment_run.total_cost_usd,
            "metrics": m_b,
        },
        "operational_deltas": {
            "delta_stress": round(float(m_b["mean_peak_stress"]) - float(m_a["mean_peak_stress"]), 4),
            "delta_web_errors": int(m_b["web_error_count"]) - int(m_a["web_error_count"]),
            "delta_support_tickets": int(m_b["support_ticket_count"]) - int(m_a["support_ticket_count"]),
            "delta_whispers": int(m_b["whisper_count"]) - int(m_a["whisper_count"]),
            "delta_distortion_score": (
                round(float(m_b["distortion_score"]) - float(m_a["distortion_score"]), 2)
                if m_a.get("distortion_score") is not None and m_b.get("distortion_score") is not None
                else None
            ),
        },
        "dashboard_ab_comparisons": dash_cmp,
        "pre_release_verdict": verdict,
        "output_quality_rubric": rubric,
    }


def build_batch_statistical_report(
    session: Session,
    batch: UrbanSimExperimentBatch,
) -> dict[str, Any]:
    """Assemble multi-seed statistical summary (CI 95%), A/B deltas, G3 reliability & audit summary."""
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
    dist_scores: list[float] = []
    dist_crit_total = 0
    say_do_adh_rates: list[float] = []
    say_do_pairs_total = 0

    for r in runs:
        rdir = Path(r.run_dir)
        m = extract_run_research_metrics(rdir, run=r)
        m["status"] = r.status
        audit = build_run_scientific_audit(rdir, run=r) if rdir.is_dir() else {}
        da = audit.get("distortion_audit") if isinstance(audit.get("distortion_audit"), dict) else {}
        sd = audit.get("say_do_gap") if isinstance(audit.get("say_do_gap"), dict) else {}
        if da:
            dist_scores.append(float(da.get("overall_distortion_score") or 0.0))
            dist_crit_total += int(da.get("critical_count") or 0)
            m["distortion_score"] = da.get("overall_distortion_score")
            m["distortion_critical_count"] = da.get("critical_count")
        if sd:
            say_do_pairs_total += int(sd.get("total_pairs_evaluated") or 0)
            if int(sd.get("observable_pairs_count") or 0) > 0:
                say_do_adh_rates.append(float(sd.get("behavioral_adherence_rate") or 0.0))
            m["say_do_adherence_rate"] = sd.get("behavioral_adherence_rate")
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
    tvd_result: dict[str, Any] = {"tvd": None, "band": None, "mode": "single_variant"}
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
        base_vec = [
            float(r.get("mean_peak_stress") or r.get("channel_calls_count") or 0.0)
            for r in by_variant[base_v]
        ]
        treat_vec = [
            float(r.get("mean_peak_stress") or r.get("channel_calls_count") or 0.0)
            for r in by_variant[variant_summaries[1]["variant_key"]]
        ]
        tvd_result = compute_tvd(treat_vec, base_vec, num_bins=5)

    # Gate G3 Reliability: Convergent vs Divergent Classifier
    rel_vectors = [
        {
            "mean_peak_stress": float(m.get("mean_peak_stress") or 0.0),
            "social_messages_count": float(m.get("social_messages_count") or 0.0),
            "channel_calls_count": float(m.get("channel_calls_count") or 0.0),
            "distortion_score": float(m.get("distortion_score") or 0.0),
        }
        for m in run_metrics
    ]
    rel_cls = classify_convergent_divergent(
        rel_vectors,
        run_ids=[str(m.get("run_id") or "") for m in run_metrics],
        seed=42,
    )
    if tvd_result.get("tvd") is None and len(run_metrics) >= 2:
        # Internal split-half TVD consistency across runs
        half = max(1, len(run_metrics) // 2)
        first_vals = [float(m.get("distortion_score") or m.get("mean_peak_stress") or 0.0) for m in run_metrics[:half]]
        second_vals = [float(m.get("distortion_score") or m.get("mean_peak_stress") or 0.0) for m in run_metrics[half:]]
        tvd_result = compute_tvd(first_vals, second_vals, num_bins=4)

    norm_agr = compute_normalized_agreement(
        sim_accuracy=float(statistics.fmean(say_do_adh_rates)) if say_do_adh_rates else 0.0,
        human_test_retest_ceiling=None,
    )

    reliability_payload = {
        **rel_cls,
        "tvd": tvd_result.get("tvd"),
        "tvd_band": tvd_result.get("band"),
        "tvd_mode": tvd_result.get("mode"),
        "normalized_agreement": norm_agr,
        "calibration_label": CALIBRATION_UNVERIFIED,
    }

    dashboard_ab_comparisons: list[dict[str, Any]] = []
    if len(variant_summaries) >= 2:
        base_v = variant_summaries[0]["variant_key"]
        base_lbl = variant_summaries[0]["label"]
        for treat_sum in variant_summaries[1:]:
            tkey = treat_sum["variant_key"]
            dashboard_ab_comparisons.extend(
                _build_dashboard_ab_comparisons(
                    by_variant[base_v],
                    by_variant[tkey],
                    baseline_label=base_lbl,
                    treatment_label=treat_sum["label"],
                )
            )

    mean_dist_val = round(statistics.fmean(dist_scores), 2) if dist_scores else 0.0
    mean_adh_val = round(statistics.fmean(say_do_adh_rates), 4) if say_do_adh_rates else None
    pre_release_verdict, output_quality_rubric = compute_pre_release_verdict_and_quality_rubric(
        run_metrics=run_metrics,
        dashboard_ab_comparisons=dashboard_ab_comparisons,
        mean_distortion_score=mean_dist_val,
        total_critical_flags=dist_crit_total,
        mean_adherence_rate=mean_adh_val,
        reliability_classification=str(rel_cls.get("classification") or ""),
        is_calibrated=False,
    )

    return {
        "batch_id": batch.id,
        "project_id": batch.project_id,
        "name": batch.name,
        "status": batch.status,
        "reproducibility_mode": batch.reproducibility_mode,
        "effective_parallel_k": int(batch.effective_parallel_k),
        "admission_reason": batch.admission_reason,
        "calibration_label": CALIBRATION_UNVERIFIED,
        "calibration_disclaimer": batch.calibration_label or CALIBRATION_DISCLAIMER,
        "is_calibrated_against_real_data": False,
        "reproducibility_summary": repro_counts,
        "reliability": reliability_payload,
        "distortion_summary": {
            "runs_audited": len(dist_scores),
            "mean_distortion_score": mean_dist_val,
            "total_critical_flags": dist_crit_total,
        },
        "say_do_summary": {
            "total_pairs": say_do_pairs_total,
            "mean_adherence_rate": mean_adh_val,
        },
        "variants": variant_summaries,
        "comparisons": comparisons,
        "dashboard_ab_comparisons": dashboard_ab_comparisons,
        "pre_release_verdict": pre_release_verdict,
        "output_quality_rubric": output_quality_rubric,
        "runs": run_metrics,
    }
