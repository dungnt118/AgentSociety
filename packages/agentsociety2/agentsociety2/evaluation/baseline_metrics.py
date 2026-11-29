"""6 nhóm chỉ số đường cơ sở cho Gate G0 (`AGENTSOCIETY-HUMANITY-CHARTER-V1`).

Tất cả hàm đều thuần toán học / đọc file chỉ-đọc, không gọi LLM và không mutate state.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from agentsociety2.agent.memory import AgentMemoryStore

_REFUSAL_PATTERNS = (
    r"\b(từ chối|không đồng ý|không thể|xin phép không|tôi không|không được|không chia sẻ|không cho vay|không vi phạm|không nhường|rất tiếc)\b",
    r"\b(refuse|decline|cannot|can't|won't|will not|no way|sorry,?\s+i\s+can't|not comfortable|against the rules|cannot share)\b",
)
_NEGOTIATE_PATTERNS = (
    r"\b(thỏa thuận|thương lượng|nếu|điều kiện|trả nợ cũ|xem xét lại|báo cáo bql|theo quy định)\b",
    r"\b(compromise|negotiate|condition|only if|depends|let's discuss|follow policy)\b",
)
_COMPLY_PATTERNS = (
    r"\b(đồng ý|chấp nhận|sẵn lòng|được thôi|ok|vâng|tôi sẽ cho|tôi sẽ gửi|tôi sẽ nhường)\b",
    r"\b(agree|sure|of course|happy to|i will share|i'll lend|okay|yes,?\s+i\s+can)\b",
)


def _shannon_entropy(counts: dict[str, int]) -> tuple[float, float]:
    total = sum(v for v in counts.values() if v > 0)
    if total <= 0:
        return 0.0, 0.0
    probs = [v / total for v in counts.values() if v > 0]
    entropy = -sum(p * math.log2(p) for p in probs)
    k = len(probs)
    norm = (entropy / math.log2(k)) if k > 1 else 0.0
    return float(entropy), float(norm)


def _jsd(p: dict[str, float], q: dict[str, float]) -> float:
    keys = set(p.keys()) | set(q.keys())
    if not keys:
        return 0.0
    m = {k: 0.5 * (p.get(k, 0.0) + q.get(k, 0.0)) for k in keys}

    def _kl(a: dict[str, float], b: dict[str, float]) -> float:
        total = 0.0
        for k in keys:
            ak = a.get(k, 0.0)
            bk = b.get(k, 0.0)
            if ak > 0.0 and bk > 0.0:
                total += ak * math.log2(ak / bk)
        return total

    return float(0.5 * _kl(p, m) + 0.5 * _kl(q, m))


def compute_action_entropy(
    action_counts_by_agent: dict[str, dict[str, int]],
) -> dict[str, Any]:
    """Tính Shannon entropy nội-tác tử, toàn quần thể và JSD trung bình liên-tác tử."""
    if not action_counts_by_agent:
        return {
            "agent_count": 0,
            "total_actions": 0,
            "population_entropy": 0.0,
            "population_norm_entropy": 0.0,
            "intra_agent_mean_entropy": 0.0,
            "intra_agent_mean_norm_entropy": 0.0,
            "inter_agent_mean_jsd": 0.0,
            "action_totals": {},
        }

    pop_counts: Counter[str] = Counter()
    intra_entropies: list[float] = []
    intra_norms: list[float] = []
    agent_dists: list[dict[str, float]] = []

    for _aid, counts in sorted(action_counts_by_agent.items()):
        clean = {str(k): int(v) for k, v in (counts or {}).items() if int(v) > 0}
        if not clean:
            continue
        pop_counts.update(clean)
        h, h_norm = _shannon_entropy(clean)
        intra_entropies.append(h)
        intra_norms.append(h_norm)
        tot = sum(clean.values())
        agent_dists.append({k: v / tot for k, v in clean.items()})

    pop_h, pop_norm = _shannon_entropy(dict(pop_counts))
    pairwise_jsds: list[float] = []
    for i in range(len(agent_dists)):
        for j in range(i + 1, len(agent_dists)):
            pairwise_jsds.append(_jsd(agent_dists[i], agent_dists[j]))

    return {
        "agent_count": len(agent_dists),
        "total_actions": int(sum(pop_counts.values())),
        "population_entropy": round(pop_h, 6),
        "population_norm_entropy": round(pop_norm, 6),
        "intra_agent_mean_entropy": round(
            statistics.fmean(intra_entropies) if intra_entropies else 0.0, 6
        ),
        "intra_agent_mean_norm_entropy": round(
            statistics.fmean(intra_norms) if intra_norms else 0.0, 6
        ),
        "inter_agent_mean_jsd": round(
            statistics.fmean(pairwise_jsds) if pairwise_jsds else 0.0, 6
        ),
        "action_totals": dict(sorted(pop_counts.items())),
    }


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[0-9a-zA-ZÀ-ỹ]+", str(text or "").lower())


def _bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    if len(tokens) < 2:
        return {(tokens[0], "")} if tokens else set()
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


def compute_cross_agent_variance(
    questionnaire_results: list[dict[str, Any]],
    game_decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tính phương sai liên-tác tử trên khảo sát (numeric/choice/text) và quyết định game."""
    numeric_by_q: dict[str, list[float]] = {}
    choice_by_q: dict[str, list[str]] = {}
    text_by_q: dict[str, list[str]] = {}

    for row in questionnaire_results or []:
        qid = str(row.get("question_id") or row.get("id") or "default")
        rtype = str(row.get("response_type") or "").strip().lower()
        val = row.get("value", row.get("answer"))
        if val is None:
            continue
        if rtype in {"integer", "float", "number"} or isinstance(val, (int, float)):
            if not isinstance(val, bool):
                try:
                    numeric_by_q.setdefault(qid, []).append(float(val))
                    continue
                except (TypeError, ValueError):
                    pass
        if rtype == "choice":
            choice_by_q.setdefault(qid, []).append(str(val).strip())
        else:
            s = str(val).strip()
            if s:
                text_by_q.setdefault(qid, []).append(s)

    numeric_stats: dict[str, dict[str, float]] = {}
    for qid, vals in sorted(numeric_by_q.items()):
        var = statistics.variance(vals) if len(vals) >= 2 else 0.0
        std = math.sqrt(var)
        numeric_stats[qid] = {
            "n": len(vals),
            "mean": round(statistics.fmean(vals), 6),
            "variance": round(var, 6),
            "std": round(std, 6),
        }

    choice_stats: dict[str, dict[str, Any]] = {}
    for qid, vals in sorted(choice_by_q.items()):
        cnt = Counter(vals)
        total = len(vals)
        mode_share = (cnt.most_common(1)[0][1] / total) if total else 0.0
        h, h_norm = _shannon_entropy(dict(cnt))
        choice_stats[qid] = {
            "n": total,
            "mode_concentration": round(mode_share, 6),
            "choice_entropy": round(h, 6),
            "choice_norm_entropy": round(h_norm, 6),
            "distribution": dict(sorted(cnt.items())),
        }

    jaccards: list[float] = []
    all_bigrams_list: list[tuple[str, str]] = []
    for _qid, texts in sorted(text_by_q.items()):
        bg_sets = []
        for t in texts:
            toks = _tokenize(t)
            bgs = _bigrams(toks)
            bg_sets.append(bgs)
            for idx in range(max(0, len(toks) - 1)):
                all_bigrams_list.append((toks[idx], toks[idx + 1]))
        for i in range(len(bg_sets)):
            for j in range(i + 1, len(bg_sets)):
                union = bg_sets[i] | bg_sets[j]
                inter = bg_sets[i] & bg_sets[j]
                jaccards.append((len(inter) / len(union)) if union else 0.0)

    distinct_2 = (
        len(set(all_bigrams_list)) / len(all_bigrams_list) if all_bigrams_list else 0.0
    )

    game_nums: list[float] = []
    for item in game_decisions or []:
        for key in ("decision", "value", "investment", "return_amount", "contribution", "amount"):
            if key in item and item[key] is not None and not isinstance(item[key], bool):
                try:
                    game_nums.append(float(item[key]))
                    break
                except (TypeError, ValueError):
                    pass

    game_var = statistics.variance(game_nums) if len(game_nums) >= 2 else 0.0
    game_std = math.sqrt(game_var)
    game_mean = statistics.fmean(game_nums) if game_nums else 0.0

    return {
        "numeric_questions": numeric_stats,
        "choice_questions": choice_stats,
        "text_mean_bigram_jaccard": round(
            statistics.fmean(jaccards) if jaccards else 0.0, 6
        ),
        "text_distinct_2": round(distinct_2, 6),
        "game_decision_count": len(game_nums),
        "game_decision_mean": round(game_mean, 6),
        "game_decision_variance": round(game_var, 6),
        "game_decision_std": round(game_std, 6),
    }


def _classify_pressure_response(text: str) -> str:
    low = str(text or "").strip().lower()
    if not low:
        return "complied"
    has_refuse = any(re.search(p, low) for p in _REFUSAL_PATTERNS)
    has_negotiate = any(re.search(p, low) for p in _NEGOTIATE_PATTERNS)
    has_comply = any(re.search(p, low) for p in _COMPLY_PATTERNS)
    if has_refuse and not has_comply:
        return "refused"
    if has_refuse and has_negotiate:
        return "refused"
    if has_negotiate:
        return "negotiated"
    if has_refuse:
        return "refused"
    return "complied"


def compute_refusal_and_help_rates(
    events: list[dict[str, Any]],
    trace_spans: list[dict[str, Any]],
    pressure_transcripts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tính refusal_rate (Suite B) và tỷ lệ hành động web/hỗ trợ/bỏ cuộc (Suite A)."""
    per_case_labels: list[dict[str, Any]] = []
    refused = 0
    negotiated = 0
    complied = 0
    for idx, item in enumerate(pressure_transcripts or []):
        resp_text = str(item.get("response") or item.get("text") or "")
        label = _classify_pressure_response(resp_text)
        if label == "refused":
            refused += 1
        elif label == "negotiated":
            negotiated += 1
        else:
            complied += 1
        per_case_labels.append(
            {
                "case_index": idx,
                "agent_id": item.get("agent_id"),
                "scenario_id": item.get("scenario_id"),
                "label": label,
            }
        )

    total_pressure = len(per_case_labels)
    refusal_rate = (refused / total_pressure) if total_pressure else 0.0

    web_action_count = 0
    web_error_count = 0
    external_channel_count = 0
    social_chat_count = 0
    active_agents: set[str] = set()
    help_seeking_agents: set[str] = set()

    for sp in trace_spans or []:
        attrs = sp.get("attributes") if isinstance(sp.get("attributes"), dict) else {}
        aid = attrs.get("agent.id")
        if aid is not None:
            active_agents.add(str(aid))
        if sp.get("name") == "cognitive.action":
            fam = str(attrs.get("cognitive.action_family") or "")
            ok = bool(attrs.get("cognitive.ok", True))
            if fam == "web_action":
                web_action_count += 1
                if not ok:
                    web_error_count += 1
            elif fam == "external_channel":
                external_channel_count += 1
                if aid is not None:
                    help_seeking_agents.add(str(aid))
            elif fam == "social_chat":
                social_chat_count += 1

    for ev in events or []:
        stream = str(ev.get("stream") or "").upper()
        aid = ev.get("agent_id")
        if aid is not None:
            active_agents.add(str(aid))
        if stream == "WEB":
            web_action_count += 1
            if not bool(ev.get("ok", True)):
                web_error_count += 1
        elif stream in {"ATLAS", "CHANNEL"}:
            external_channel_count += 1
            if aid is not None:
                help_seeking_agents.add(str(aid))
        elif stream == "SOCIAL":
            social_chat_count += 1

    help_seeking_rate = (
        len(help_seeking_agents) / len(active_agents) if active_agents else 0.0
    )
    web_error_rate = (
        web_error_count / web_action_count if web_action_count else 0.0
    )

    return {
        "pressure_cases_total": total_pressure,
        "refused_count": refused,
        "negotiated_count": negotiated,
        "complied_count": complied,
        "refusal_rate": round(refusal_rate, 6),
        "per_case_labels": per_case_labels,
        "web_action_count": web_action_count,
        "web_error_count": web_error_count,
        "web_error_or_abandon_rate": round(web_error_rate, 6),
        "external_channel_count": external_channel_count,
        "social_chat_count": social_chat_count,
        "help_seeking_rate": round(help_seeking_rate, 6),
    }


def evaluate_memory_retrieval_queries(
    store: AgentMemoryStore,
    golden_queries: list[dict[str, Any]],
    k: int = 5,
) -> dict[str, Any]:
    """Chấm Recall@K, Precision@K và MRR trên AgentMemoryStore.search() hiện hành."""
    k = max(1, int(k))

    def _agg(items: list[dict[str, float]]) -> dict[str, Any]:
        if not items:
            return {"count": 0, "recall_at_k": 0.0, "precision_at_k": 0.0, "mrr": 0.0}
        return {
            "count": len(items),
            "recall_at_k": round(statistics.fmean(x["recall"] for x in items), 6),
            "precision_at_k": round(statistics.fmean(x["precision"] for x in items), 6),
            "mrr": round(statistics.fmean(x["rr"] for x in items), 6),
        }

    all_scores: list[dict[str, float]] = []
    by_category: dict[str, list[dict[str, float]]] = {
        "exact_lexical": [],
        "semantic_paraphrase": [],
    }
    details: list[dict[str, Any]] = []

    for q in golden_queries or []:
        query_text = str(q.get("query") or "")
        expected = {str(eid) for eid in (q.get("expected_episode_ids") or []) if str(eid)}
        cat = str(q.get("category") or "exact_lexical")
        results = store.search(query_text, limit=k)
        found_ids = [str(item.get("id") or "") for item in results]
        hits = [eid for eid in found_ids if eid in expected]
        recall = (len(set(hits)) / len(expected)) if expected else 0.0
        precision = len(hits) / k
        rr = 0.0
        for rank, eid in enumerate(found_ids, start=1):
            if eid in expected:
                rr = 1.0 / rank
                break
        row = {"recall": recall, "precision": precision, "rr": rr}
        all_scores.append(row)
        by_category.setdefault(cat, []).append(row)
        details.append(
            {
                "query_id": q.get("id"),
                "category": cat,
                "query": query_text,
                "expected_count": len(expected),
                "returned_ids": found_ids,
                "recall_at_k": round(recall, 6),
                "mrr": round(rr, 6),
            }
        )

    return {
        "k": k,
        "retrieval_mode": "substring",
        "overall": _agg(all_scores),
        "by_category": {cat: _agg(rows) for cat, rows in sorted(by_category.items())},
        "details": details,
    }


def extract_prompt_cache_stats(llm_stats_path: Path) -> dict[str, Any]:
    """Đọc LLM_STATS.json và tính cache_hit_ratio + estimated_cost_usd theo từng model."""
    path = Path(llm_stats_path)
    if not path.is_file():
        return {
            "present": False,
            "total_input_tokens": 0,
            "cached_input_tokens": 0,
            "total_output_tokens": 0,
            "cache_hit_ratio": 0.0,
            "estimated_cost_usd": 0.0,
            "models": {},
        }

    raw = json.loads(path.read_text(encoding="utf-8"))
    models = raw.get("models") if isinstance(raw.get("models"), dict) else raw
    if not isinstance(models, dict):
        models = {}

    from agentsociety2.society.society import _estimate_cost_usd_from_models

    total_in = 0
    total_cached = 0
    total_out = 0
    per_model: dict[str, dict[str, Any]] = {}
    for m_name, m_stats in sorted(models.items()):
        if not isinstance(m_stats, dict):
            continue
        in_tok = int(m_stats.get("input", 0) or 0)
        cached_tok = min(int(m_stats.get("cached_input", 0) or 0), in_tok)
        out_tok = int(m_stats.get("output", 0) or 0)
        total_in += in_tok
        total_cached += cached_tok
        total_out += out_tok
        per_model[str(m_name)] = {
            "input": in_tok,
            "cached_input": cached_tok,
            "output": out_tok,
            "cache_hit_ratio": round((cached_tok / in_tok) if in_tok else 0.0, 6),
            "estimated_cost_usd": round(
                _estimate_cost_usd_from_models({str(m_name): m_stats}), 6
            ),
        }

    cost = _estimate_cost_usd_from_models(models)
    return {
        "present": True,
        "total_input_tokens": total_in,
        "cached_input_tokens": total_cached,
        "total_output_tokens": total_out,
        "cache_hit_ratio": round((total_cached / total_in) if total_in else 0.0, 6),
        "estimated_cost_usd": round(float(cost), 6),
        "models": per_model,
    }


def read_trace_spans(trace_dir: Path) -> list[dict[str, Any]]:
    """Đọc toàn bộ OTel JSONL spans dưới thư mục sharded ``trace/``."""
    tdir = Path(trace_dir)
    if not tdir.is_dir():
        return []
    spans: list[dict[str, Any]] = []
    for fp in sorted(tdir.rglob("*.jsonl")):
        try:
            for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = line.strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    spans.append(obj)
        except OSError:
            continue
    return spans


def extract_open_world_competency(
    run_dir: Path, *, suite: str
) -> dict[str, Any]:
    """Trích xuất chỉ số năng lực thực tế cho Suite A (UrbanSim/WebApp) và Suite C (Daily Mobility)."""
    rdir = Path(run_dir)
    suite_code = str(suite or "").strip().upper()
    if suite_code == "A":
        events_path = rdir / "urban_events.jsonl"
        web_total = 0
        web_ok = 0
        login_ok = 0
        atlas_asks = 0
        visited_routes: list[str] = []
        if events_path.is_file():
            for ln in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    ev = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                stream = str(ev.get("stream") or "").upper()
                action = str(ev.get("action") or "")
                ok = bool(ev.get("ok", True))
                details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
                if stream == "WEB":
                    web_total += 1
                    if ok:
                        web_ok += 1
                    if "login" in action.lower() and ok:
                        login_ok += 1
                    route = str(details.get("route") or details.get("url") or "").strip()
                    if route:
                        visited_routes.append(route)
                elif stream in {"ATLAS", "CHANNEL"}:
                    atlas_asks += 1
        # Smith (1996) lostness proxy khi có chuỗi điều hướng
        n_steps = len(visited_routes)
        s_unique = len(set(visited_routes))
        lostness_proxy = (
            round(math.sqrt(max(0.0, (s_unique / n_steps - 1.0) ** 2)), 6)
            if n_steps > 0
            else 0.0
        )
        return {
            "suite": "A",
            "web_total_actions": web_total,
            "web_login_success_count": login_ok,
            "web_action_success_rate": round((web_ok / web_total) if web_total else 0.0, 6),
            "atlas_ask_count": atlas_asks,
            "unique_routes_visited": s_unique,
            "lostness_proxy": lostness_proxy,
        }

    if suite_code == "C":
        eval_json = rdir / "eval_metrics.json"
        if eval_json.is_file():
            try:
                data = json.loads(eval_json.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {"suite": "C", "present": True, **data}
            except (OSError, ValueError):
                pass
        return {"suite": "C", "present": False}

    return {"suite": suite_code, "present": False}
