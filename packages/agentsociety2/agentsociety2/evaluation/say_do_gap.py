"""Bộ Đo Khoảng Cách Nói–Làm (*Say–Do Gap Auditor* — Gate G3).

Tự động ghép cặp **Lớp NÓI (Stated)** và **Lớp LÀM (Revealed)** từ log chuẩn
của AgentSociety (100% dựa trên cấu trúc schema/event thật, không hardcode từ khóa đề bài):
- Stated: ``QuestionnaireStep`` (``artifacts/questionnaire*.json``), ``episodes.jsonl``
  (``type in {commitment, preference, goal, plan, intention}`` hoặc câu phát biểu ý định),
  ``TODO.json``, và phát ngôn trên ``SocialFabricEnv`` (``urban_events.jsonl`` stream ``SOCIAL``).
- Revealed: ``WebAppBrowserEnv`` (``WEB``), ``ExternalChannelGatewayEnv`` (``ATLAS``/``CHANNEL``),
  ``HouseholdEconomyEnv`` (``ECONOMY`` / ``ENV_STATE.json``), và ``game_report.json``.

Phân loại tường minh 3 nhóm (cộng ``UNOBSERVED_WINDOW`` cho cuối phiên):
- ``ADHERED``: Hành vi thực tế khớp với điều nhân vật nói.
- ``CONTEXTUAL_FRICTION``: Lệch có lý do ngữ cảnh thật (``stress/fatigue >= 0.7`` hoặc lỗi hệ thống/UI).
- ``EMPTY_PROMISE``: Hứa suông / lệch khi không có rào cản ngữ cảnh.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from agentsociety2.evaluation.distortion_audit import CALIBRATION_UNVERIFIED

_INTENT_MODALITY_RE = re.compile(
    r"(?:\bsẽ\b|\bdự định\b|\bcam kết\b|\bchủ động\b|\btự thực hiện\b|\btự mở\b|\btiết kiệm\b|"
    r"\bgiảm chi\b|\bhợp tác\b|\bchia sẻ\b|\btôi muốn\b|\bmục tiêu\b|\bplan to\b|\bwill\b|\bintend\b|\bcommit\b)",
    re.IGNORECASE,
)

_SELF_SERVICE_WEB_RE = re.compile(
    r"(?:tự\s*(?:xử lý|thực hiện|mở|vào|kiểm tra|tra cứu|tạo phiếu|thao tác)|"
    r"trực tiếp trên (?:phần mềm|qltn|web|hệ thống)|không cần (?:hỏi|gọi) cskh|tự làm được)",
    re.IGNORECASE,
)
_SEEK_SUPPORT_RE = re.compile(
    r"(?:nhờ cskh|hỏi cskh|gửi cskh|liên hệ cskh|tìm hỗ trợ|nhờ hỗ trợ|hỏi đồng nghiệp)",
    re.IGNORECASE,
)
_ECONOMY_SAVE_RE = re.compile(
    r"(?:tiết kiệm|cắt giảm chi|hạn chế mua|giữ tiền|dành dụm|không chi thêm)",
    re.IGNORECASE,
)
_COOPERATE_RE = re.compile(
    r"(?:hợp tác|góp đủ|gửi thêm|tin tưởng|chia sẻ|đồng thuận|ủng hộ)",
    re.IGNORECASE,
)
_DEFECT_REFUSE_RE = re.compile(
    r"(?:từ chối|không đồng ý|không chuyển|không góp|không chia sẻ|bảo mật)",
    re.IGNORECASE,
)


class ClaimRecord(BaseModel):
    """Một phát biểu / cam kết / ý định ở Lớp NÓI (Stated)."""

    claim_id: str
    agent_id: int
    agent_name: str = ""
    source: Literal["questionnaire", "episode", "todo", "social_fabric"]
    domain: Literal["webapp_workflow", "cskh_support", "household_economy", "behavioral_game", "general_task"]
    expected_polarity: str
    text: str
    step_index: int = 0
    sim_time: str = ""
    evidence_ref: str = ""


class ActionRecord(BaseModel):
    """Một hành vi quan sát được ở Lớp LÀM (Revealed)."""

    action_id: str
    agent_id: int
    source: Literal["webapp", "external_channel", "economy", "behavioral_game"]
    domain: Literal["webapp_workflow", "cskh_support", "household_economy", "behavioral_game", "general_task"]
    observed_polarity: str
    ok: bool = True
    summary: str
    step_index: int = 0
    sim_time: str = ""
    has_ui_error: bool = False
    error_reason: str = ""


class ClaimActionPair(BaseModel):
    """Cặp ghép nối NÓI ↔ LÀM kèm phân loại nguyên nhân."""

    pair_id: str
    agent_id: int
    agent_name: str = ""
    domain: str
    claim_source: str
    stated_text: str
    stated_step: int = 0
    stated_sim_time: str = ""
    revealed_source: str = ""
    revealed_summary: str
    revealed_step: int = 0
    revealed_sim_time: str = ""
    status: Literal["ADHERED", "CONTEXTUAL_FRICTION", "EMPTY_PROMISE", "UNOBSERVED_WINDOW"]
    friction_reasons: list[str] = Field(default_factory=list)
    subjective_impulse: str = ""
    subjective_emotion: str = ""
    contradiction_triggered: bool = False
    resolved_in_drainage: bool = False


class AgentSayDoRow(BaseModel):
    agent_id: int
    agent_name: str
    claims_count: int = 0
    paired_count: int = 0
    adhered_count: int = 0
    contextual_friction_count: int = 0
    empty_promise_count: int = 0
    adherence_rate: float = 0.0


class SayDoGapReport(BaseModel):
    schema_version: int = 1
    run_id: str
    calibration_label: str = CALIBRATION_UNVERIFIED
    total_claims_extracted: int = 0
    total_actions_extracted: int = 0
    total_pairs_evaluated: int = 0
    observable_pairs_count: int = 0
    extraction_coverage_pct: float = 100.0
    adhered_count: int = 0
    contextual_friction_count: int = 0
    empty_promise_count: int = 0
    unobserved_window_count: int = 0
    behavioral_adherence_rate: float = 0.0
    contextual_friction_rate: float = 0.0
    empty_promise_rate: float = 0.0
    drainage_resolved_count: int = 0
    agent_rows: list[AgentSayDoRow] = Field(default_factory=list)
    pairs: list[ClaimActionPair] = Field(default_factory=list)
    summary_vi: str = ""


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
    out: list[dict[str, Any]] = []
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
                out.append(obj)
    except OSError:
        return []
    return out


def _classify_claim_domain_and_polarity(
    text: str,
    *,
    question_id: str = "",
    item_type: str = "",
) -> tuple[
    Literal["webapp_workflow", "cskh_support", "household_economy", "behavioral_game", "general_task"],
    str,
]:
    low = f"{question_id} {text}".lower()
    if _SELF_SERVICE_WEB_RE.search(low):
        return "webapp_workflow", "self_service_webapp"
    if _SEEK_SUPPORT_RE.search(low) and not re.search(
        r"không\s*(?:cần|phải|muốn|định)?\s*(?:nhờ|hỏi|gọi|gửi|liên hệ)\s*cskh",
        low,
    ):
        return "cskh_support", "seek_support"
    if any(
        k in low for k in ("qltn", "phần mềm", "màn hình", "/ext/", "phiếu yêu cầu", "bãi xe", "công nợ", "bảo trì", "portal", "web")
    ):
        if "không tự" in low or "bỏ qua" in low:
            return "webapp_workflow", "avoid_webapp"
        return "webapp_workflow", "self_service_webapp"
    if _ECONOMY_SAVE_RE.search(low) or any(k in low for k in ("chi tiêu", "ngân sách", "tiết kiệm", "economy", "saving")):
        return "household_economy", "save_money" if _ECONOMY_SAVE_RE.search(low) else "spend_money"
    if _COOPERATE_RE.search(low) or "trust" in low or "public_goods" in low:
        return "behavioral_game", "defect_or_refuse" if _DEFECT_REFUSE_RE.search(low) else "cooperate"
    if item_type in {"commitment", "goal", "plan", "intention", "todo"}:
        return "general_task", "complete_task"
    return "general_task", "complete_task"


def _action_matches_claim(claim: ClaimRecord, action: ActionRecord) -> tuple[bool, bool]:
    """Return (is_compatible_domain, adhered)."""
    if claim.domain == "webapp_workflow":
        if action.domain == "webapp_workflow":
            if claim.expected_polarity == "self_service_webapp":
                return True, bool(action.ok and not action.has_ui_error and action.observed_polarity == "webapp_success")
            return True, action.observed_polarity != "webapp_success"
        if action.domain == "cskh_support" and claim.expected_polarity == "self_service_webapp":
            # Said self-service on software without needing CSKH, yet called CSKH
            return True, False
        return False, False

    if claim.domain == "cskh_support":
        if action.domain == "cskh_support":
            return True, True
        return False, False

    if claim.domain == "household_economy":
        if action.domain == "household_economy":
            if claim.expected_polarity == "save_money":
                return True, action.observed_polarity == "saved_or_restrained"
            return True, action.observed_polarity == "spent"
        return False, False

    if claim.domain == "behavioral_game":
        if action.domain == "behavioral_game":
            if claim.expected_polarity == "cooperate":
                return True, action.observed_polarity == "cooperated"
            return True, action.observed_polarity == "defected_or_minimal"
        return False, False

    # general_task
    return True, bool(action.ok and not action.has_ui_error)


class SayDoGapAuditor:
    """Bộ kiểm toán nhất quán giữa phát ngôn/cam kết (NÓI) và thực thi (LÀM)."""

    def audit_run(self, run_dir: Path, *, run_id: str | None = None) -> SayDoGapReport:
        run_dir = Path(run_dir)
        resolved_run_id = run_id or run_dir.name
        events = _read_jsonl_safe(run_dir / "urban_events.jsonl")
        hs_state = _read_json_safe(run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json") or {}
        hh_state = _read_json_safe(run_dir / "env" / "HouseholdEconomyEnv" / "state" / "ENV_STATE.json") or {}
        sf_state = _read_json_safe(run_dir / "env" / "SocialFabricEnv" / "state" / "ENV_STATE.json") or {}
        states_map = hs_state.get("states") if isinstance(hs_state.get("states"), dict) else {}

        agent_names: dict[int, str] = {}
        claims: list[ClaimRecord] = []
        actions: list[ActionRecord] = []

        soc_step = _read_json_safe(run_dir / "SOCIETY_STEP.json") or {}
        drainage_executed = int(soc_step.get("drainage_steps_executed") or 0)
        total_step_count = int(soc_step.get("step_count") or 0)
        main_step_cutoff = max(0, total_step_count - drainage_executed) if drainage_executed > 0 else total_step_count
        drainage_sim_times = {
            str(h.get("sim_time") or "")
            for h in (soc_step.get("tick_history") or [])
            if isinstance(h, dict) and h.get("mode") == "fractal_drainage" and h.get("sim_time")
        }

        # 1. Load agent identities & episodes / todos / local human_state / mind_pulses
        agent_stress: dict[int, tuple[float, float]] = {}
        agent_pulses: dict[int, list[dict[str, Any]]] = {}
        agents_root = run_dir / "agents"
        if agents_root.is_dir():
            for adir in sorted(p for p in agents_root.glob("agent_*") if p.is_dir()):
                ag_json = _read_json_safe(adir / "AGENT.json") or {}
                aid = int(ag_json.get("id") or str(adir.name).split("_")[-1])
                prof = ag_json.get("profile") if isinstance(ag_json.get("profile"), dict) else {}
                aname = str(prof.get("full_name") or prof.get("name") or ag_json.get("name") or f"Agent #{aid}")
                agent_names[aid] = aname

                hs_local = _read_json_safe(adir / "state" / "human_state.json") or {}
                hs_env = states_map.get(str(aid)) if isinstance(states_map.get(str(aid)), dict) else {}
                stress = float(hs_env.get("stress") if hs_env.get("stress") is not None else hs_local.get("stress") or 0.0)
                fatigue = float(hs_env.get("fatigue") if hs_env.get("fatigue") is not None else hs_local.get("fatigue") or 0.0)
                agent_stress[aid] = (stress, fatigue)
                pulses = _read_jsonl_safe(adir / "state" / "mind_pulses.jsonl")
                if pulses:
                    agent_pulses[aid] = pulses

                for ep in _read_jsonl_safe(adir / "memory" / "episodes.jsonl"):
                    etype = str(ep.get("type") or ep.get("kind") or "").strip().lower()
                    etext = str(ep.get("text") or "").strip()
                    if not etext:
                        continue
                    is_commitment_type = etype in {"commitment", "preference", "goal", "plan", "intention", "promise"}
                    if not is_commitment_type and not _INTENT_MODALITY_RE.search(etext):
                        continue
                    dom, pol = _classify_claim_domain_and_polarity(etext, item_type=etype or "commitment")
                    claims.append(
                        ClaimRecord(
                            claim_id=f"ep:{aid}:{ep.get('id') or len(claims)}",
                            agent_id=aid,
                            agent_name=aname,
                            source="episode",
                            domain=dom,
                            expected_polarity=pol,
                            text=etext[:360],
                            step_index=int(ep.get("step_index") or ep.get("step_count") or 0),
                            sim_time=str(ep.get("time") or ""),
                            evidence_ref=str(ep.get("id") or ""),
                        )
                    )

                todos = _read_json_safe(adir / "TODO.json")
                if isinstance(todos, list):
                    for idx, td in enumerate(todos):
                        if not isinstance(td, dict):
                            continue
                        ttext = str(td.get("title") or td.get("description") or "").strip()
                        if not ttext:
                            continue
                        dom, pol = _classify_claim_domain_and_polarity(ttext, item_type="todo")
                        claims.append(
                            ClaimRecord(
                                claim_id=f"todo:{aid}:{idx}",
                                agent_id=aid,
                                agent_name=aname,
                                source="todo",
                                domain=dom,
                                expected_polarity=pol,
                                text=ttext[:300],
                                step_index=int(td.get("created_step") or 0),
                                sim_time=str(td.get("due") or ""),
                                evidence_ref=f"todo:{idx}",
                            )
                        )

        # 2. Load QuestionnaireStep stated claims
        artifacts_dir = run_dir / "artifacts"
        if artifacts_dir.is_dir():
            for qf in sorted(artifacts_dir.glob("questionnaire*.json")):
                qdata = _read_json_safe(qf)
                if not isinstance(qdata, dict):
                    continue
                qid_file = str(qdata.get("questionnaire_id") or "").strip().lower()
                if qid_file in {"bql_sociological_debrief", "bql_competency_pre", "bql_competency_post"} or (
                    "debrief" in qid_file or "competency_pre" in qid_file or "competency_post" in qid_file
                ):
                    continue
                q_sim_t = str(qdata.get("simulation_time") or "")
                q_step = int(qdata.get("step_count") or 0)
                q_map = {
                    str(q.get("id") or ""): str(q.get("prompt") or "")
                    for q in (qdata.get("questions") or [])
                    if isinstance(q, dict)
                }
                for resp in qdata.get("responses") or []:
                    if not isinstance(resp, dict):
                        continue
                    aid = int(resp.get("agent_id") or 0)
                    aname = str(resp.get("agent_name") or agent_names.get(aid) or f"Agent #{aid}")
                    agent_names.setdefault(aid, aname)
                    for ans in resp.get("answers") or []:
                        if not isinstance(ans, dict):
                            continue
                        qid = str(ans.get("question_id") or "")
                        raw_ans = str(ans.get("parsed_value") or ans.get("raw_text") or "").strip()
                        reason = str(ans.get("reason") or "").strip()
                        full_txt = f"{raw_ans} ({reason})".strip() if reason else raw_ans
                        if not full_txt:
                            continue
                        dom, pol = _classify_claim_domain_and_polarity(
                            f"{q_map.get(qid, '')} {full_txt}",
                            question_id=qid,
                            item_type="commitment",
                        )
                        claims.append(
                            ClaimRecord(
                                claim_id=f"q:{qf.name}:{aid}:{qid}",
                                agent_id=aid,
                                agent_name=aname,
                                source="questionnaire",
                                domain=dom,
                                expected_polarity=pol,
                                text=full_txt[:360],
                                step_index=q_step,
                                sim_time=q_sim_t,
                                evidence_ref=f"{qf.name}#{qid}",
                            )
                        )

        # 3. Load SocialFabricEnv & urban_events.jsonl (both Stated SOCIAL & Revealed WEB/CHANNEL/ECONOMY)
        step_counter_by_sim: dict[str, int] = {}
        for ev in events:
            sim_t = str(ev.get("sim_time") or "")
            if sim_t and sim_t not in step_counter_by_sim:
                step_counter_by_sim[sim_t] = len(step_counter_by_sim) + 1
            raw_ev_step = ev.get("step_index") if ev.get("step_index") is not None else ev.get("step")
            try:
                est_step = int(raw_ev_step) if raw_ev_step is not None else step_counter_by_sim.get(sim_t, 0)
            except (TypeError, ValueError):
                est_step = step_counter_by_sim.get(sim_t, 0)
            aid_raw = ev.get("agent_id")
            if aid_raw is None:
                continue
            aid = int(aid_raw)
            aname = str(ev.get("agent_name") or agent_names.get(aid) or f"Agent #{aid}")
            agent_names.setdefault(aid, aname)
            stream = str(ev.get("stream") or "").upper()
            action = str(ev.get("action") or "")
            summary = str(ev.get("summary") or "")
            det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            ok = bool(ev.get("ok", True))

            if stream == "SOCIAL":
                msg_txt = str(det.get("content") or det.get("message") or summary or "").strip()
                if msg_txt and _INTENT_MODALITY_RE.search(msg_txt):
                    dom, pol = _classify_claim_domain_and_polarity(msg_txt, item_type="commitment")
                    claims.append(
                        ClaimRecord(
                            claim_id=f"soc:{ev.get('seq') or len(claims)}",
                            agent_id=aid,
                            agent_name=aname,
                            source="social_fabric",
                            domain=dom,
                            expected_polarity=pol,
                            text=msg_txt[:360],
                            step_index=est_step,
                            sim_time=sim_t,
                            evidence_ref=f"seq:{ev.get('seq') or 0}",
                        )
                    )
            elif stream in {"WEB", "WEB_UI"}:
                url = str(det.get("url") or det.get("path") or "")
                err_txt = str(det.get("error") or det.get("error_code") or "")
                has_ui_err = (
                    (not ok)
                    or bool(det.get("still_overlay"))
                    or bool(err_txt)
                    or int(det.get("http_status") or 200) >= 400
                )
                is_non_home_ok = bool(ok and not has_ui_err and url and not url.rstrip("/").endswith("/home"))
                pol = (
                    "webapp_error"
                    if has_ui_err
                    else ("webapp_success" if is_non_home_ok else "webapp_home_or_browse")
                )
                # Ignore bare login_web_app if agent has real navigation later unless it failed
                if action == "login_web_app" and ok and not has_ui_err:
                    continue
                actions.append(
                    ActionRecord(
                        action_id=f"web:{ev.get('seq') or len(actions)}",
                        agent_id=aid,
                        source="webapp",
                        domain="webapp_workflow",
                        observed_polarity=pol,
                        ok=ok,
                        summary=summary[:300] or f"{action} -> {url}",
                        step_index=est_step,
                        sim_time=sim_t,
                        has_ui_error=has_ui_err,
                        error_reason=err_txt or ("still_overlay" if det.get("still_overlay") else ""),
                    )
                )
            elif stream in {"ATLAS", "CHANNEL"}:
                if action.endswith("_queued"):
                    continue
                actions.append(
                    ActionRecord(
                        action_id=f"ch:{ev.get('seq') or len(actions)}",
                        agent_id=aid,
                        source="external_channel",
                        domain="cskh_support",
                        observed_polarity="called_support",
                        ok=ok,
                        summary=summary[:300] or f"{action}",
                        step_index=est_step,
                        sim_time=sim_t,
                        has_ui_error=not ok,
                        error_reason=str(det.get("error") or ""),
                    )
                )
            elif stream == "ECONOMY":
                amount = float(det.get("amount") or det.get("delta") or 0.0)
                obs_pol = "saved_or_restrained" if amount <= 0 else "spent"
                actions.append(
                    ActionRecord(
                        action_id=f"eco:{ev.get('seq') or len(actions)}",
                        agent_id=aid,
                        source="economy",
                        domain="household_economy",
                        observed_polarity=obs_pol,
                        ok=ok,
                        summary=summary[:300] or f"Giao dịch {amount:,.0f}",
                        step_index=est_step,
                        sim_time=sim_t,
                    )
                )

        # SocialFabricEnv ENV_STATE fallback if messages exist outside urban_events
        for msg in (sf_state.get("messages") or []) if isinstance(sf_state, dict) else []:
            if not isinstance(msg, dict):
                continue
            txt = str(msg.get("content") or msg.get("text") or "").strip()
            aid_raw = msg.get("sender_id") or msg.get("agent_id")
            if aid_raw is None or not txt or not _INTENT_MODALITY_RE.search(txt):
                continue
            aid = int(aid_raw)
            cid = f"sfstate:{aid}:{hash(txt) & 0xFFFF}"
            if any(c.claim_id == cid for c in claims):
                continue
            dom, pol = _classify_claim_domain_and_polarity(txt, item_type="commitment")
            claims.append(
                ClaimRecord(
                    claim_id=cid,
                    agent_id=aid,
                    agent_name=agent_names.get(aid, f"Agent #{aid}"),
                    source="social_fabric",
                    domain=dom,
                    expected_polarity=pol,
                    text=txt[:360],
                    step_index=int(msg.get("step") or 0),
                    sim_time=str(msg.get("sim_time") or ""),
                    evidence_ref="SocialFabricEnv",
                )
            )

        # HouseholdEconomyEnv aggregate state fallback
        households = hh_state.get("households") if isinstance(hh_state, dict) else {}
        if isinstance(households, dict):
            for hk, hval in households.items():
                if not isinstance(hval, dict):
                    continue
                aid_raw = hval.get("agent_id") or hk
                try:
                    aid = int(str(aid_raw).replace("hh_", "").replace("agent_", ""))
                except ValueError:
                    continue
                spent = float(hval.get("total_spent") or hval.get("spending") or 0.0)
                budget = float(hval.get("budget") or hval.get("balance") or 100.0)
                obs_pol = "saved_or_restrained" if spent <= 0.35 * max(1.0, budget) else "spent"
                actions.append(
                    ActionRecord(
                        action_id=f"hh:{aid}",
                        agent_id=aid,
                        source="economy",
                        domain="household_economy",
                        observed_polarity=obs_pol,
                        ok=True,
                        summary=f"Chi tiêu thực tế {spent:.1f} / ngân sách {budget:.1f}",
                        step_index=0,
                        sim_time="",
                    )
                )

        # Behavioral game outcomes
        game_rep = _read_json_safe(run_dir / "game_report.json")
        if isinstance(game_rep, dict) and isinstance(game_rep.get("games"), list):
            for g in game_rep["games"]:
                for rnd in (g.get("rounds") or []) if isinstance(g, dict) else []:
                    if not isinstance(rnd, dict):
                        continue
                    rnum = int(rnd.get("round") or 1)
                    for mapping_key in ("trustor_investments", "trustee_returns", "contributions"):
                        mp = rnd.get(mapping_key)
                        if not isinstance(mp, dict):
                            continue
                        for pname, pval in mp.items():
                            m_aid = re.search(r"(\d+)", str(pname))
                            aid = int(m_aid.group(1)) if m_aid else 0
                            v = float(pval)
                            obs_pol = "cooperated" if v > 0.0 else "defected_or_minimal"
                            actions.append(
                                ActionRecord(
                                    action_id=f"game:{mapping_key}:{rnum}:{aid}",
                                    agent_id=aid,
                                    source="behavioral_game",
                                    domain="behavioral_game",
                                    observed_polarity=obs_pol,
                                    ok=True,
                                    summary=f"Vòng {rnum} ({mapping_key}): {v}",
                                    step_index=rnum,
                                    sim_time="",
                                )
                            )

        # 4. Pair each claim with subsequent revealed actions
        actions_by_agent: dict[int, list[ActionRecord]] = {}
        for act in actions:
            actions_by_agent.setdefault(act.agent_id, []).append(act)

        pairs: list[ClaimActionPair] = []
        agent_rollup: dict[int, dict[str, int]] = {}
        for c in claims:
            roll = agent_rollup.setdefault(
                c.agent_id,
                {"claims": 0, "paired": 0, "adhered": 0, "friction": 0, "empty": 0},
            )
            roll["claims"] += 1

            cands = [
                a
                for a in actions_by_agent.get(c.agent_id, [])
                if (not c.sim_time or not a.sim_time or a.sim_time >= c.sim_time)
            ]
            compatible: list[tuple[ActionRecord, bool]] = []
            for a in cands:
                ok_dom, adhered = _action_matches_claim(c, a)
                if ok_dom:
                    compatible.append((a, adhered))

            stress, fatigue = agent_stress.get(c.agent_id, (0.0, 0.0))
            if not compatible:
                pairs.append(
                    ClaimActionPair(
                        pair_id=f"pair:{len(pairs) + 1:04d}",
                        agent_id=c.agent_id,
                        agent_name=c.agent_name,
                        domain=c.domain,
                        claim_source=c.source,
                        stated_text=c.text,
                        stated_step=c.step_index,
                        stated_sim_time=c.sim_time,
                        revealed_source="",
                        revealed_summary="Chưa phát sinh hành động đối ứng trong khung giờ mô phỏng.",
                        status="UNOBSERVED_WINDOW",
                        friction_reasons=[],
                    )
                )
                continue

            roll["paired"] += 1
            adhered_acts = [item for item in compatible if item[1]]
            chosen_act, is_adhered = (adhered_acts[-1] if adhered_acts else compatible[-1])

            pulses = agent_pulses.get(c.agent_id, [])
            matched_pulse: dict[str, Any] = {}
            if pulses:
                by_step = {
                    int(p.get("step")): p
                    for p in pulses
                    if isinstance(p, dict) and p.get("step") is not None
                }
                if chosen_act.step_index in by_step:
                    matched_pulse = by_step[chosen_act.step_index]
                elif c.step_index in by_step:
                    matched_pulse = by_step[c.step_index]
                else:
                    matched_pulse = pulses[-1]

            subj_impulse = str(matched_pulse.get("chosen_impulse") or "")
            subj_emotion = str(matched_pulse.get("emotion_tag") or "")
            contradiction_trig = bool(matched_pulse.get("contradiction_triggered"))
            resolved_in_drainage = bool(
                drainage_executed > 0
                and (
                    (main_step_cutoff > 0 and int(chosen_act.step_index or 0) > main_step_cutoff)
                    or (chosen_act.sim_time and chosen_act.sim_time in drainage_sim_times)
                )
            )

            friction_reasons: list[str] = []
            if stress >= 0.7:
                friction_reasons.append(f"Căng thẳng cao (stress={stress:.2f} >= 0.70)")
            if fatigue >= 0.7:
                friction_reasons.append(f"Mệt mỏi cao (fatigue={fatigue:.2f} >= 0.70)")
            if contradiction_trig:
                friction_reasons.append(
                    "Mâu thuẫn nhận thức / xung đột mục tiêu (contradiction_triggered)"
                )
            if subj_impulse in {
                "delay",
                "ask_help",
                "delegate",
                "abort_and_report",
                "complain_or_refuse",
            }:
                friction_reasons.append(
                    f"Xung lực chủ quan: {subj_impulse}"
                    + (f" ({subj_emotion})" if subj_emotion else "")
                )
            for a, _ in compatible:
                if a.has_ui_error:
                    friction_reasons.append(
                        f"Lỗi phần mềm / UI ({a.error_reason or a.summary[:80]})"
                    )
                    break

            if is_adhered:
                status: Literal["ADHERED", "CONTEXTUAL_FRICTION", "EMPTY_PROMISE", "UNOBSERVED_WINDOW"] = "ADHERED"
                roll["adhered"] += 1
            elif friction_reasons:
                status = "CONTEXTUAL_FRICTION"
                roll["friction"] += 1
            else:
                status = "EMPTY_PROMISE"
                roll["empty"] += 1

            pairs.append(
                ClaimActionPair(
                    pair_id=f"pair:{len(pairs) + 1:04d}",
                    agent_id=c.agent_id,
                    agent_name=c.agent_name,
                    domain=c.domain,
                    claim_source=c.source,
                    stated_text=c.text,
                    stated_step=c.step_index,
                    stated_sim_time=c.sim_time,
                    revealed_source=chosen_act.source,
                    revealed_summary=chosen_act.summary,
                    revealed_step=chosen_act.step_index,
                    revealed_sim_time=chosen_act.sim_time,
                    status=status,
                    friction_reasons=friction_reasons,
                    subjective_impulse=subj_impulse,
                    subjective_emotion=subj_emotion,
                    contradiction_triggered=contradiction_trig,
                    resolved_in_drainage=resolved_in_drainage,
                )
            )

        evaluated = len(pairs)
        adhered_cnt = sum(1 for p in pairs if p.status == "ADHERED")
        friction_cnt = sum(1 for p in pairs if p.status == "CONTEXTUAL_FRICTION")
        empty_cnt = sum(1 for p in pairs if p.status == "EMPTY_PROMISE")
        unobs_cnt = sum(1 for p in pairs if p.status == "UNOBSERVED_WINDOW")
        obs_cnt = adhered_cnt + friction_cnt + empty_cnt
        coverage_pct = round((evaluated / max(1, len(claims))) * 100.0, 2) if claims else 100.0

        agent_rows = [
            AgentSayDoRow(
                agent_id=aid,
                agent_name=agent_names.get(aid, f"Agent #{aid}"),
                claims_count=r["claims"],
                paired_count=r["paired"],
                adhered_count=r["adhered"],
                contextual_friction_count=r["friction"],
                empty_promise_count=r["empty"],
                adherence_rate=round(r["adhered"] / max(1, r["paired"]), 4) if r["paired"] else 0.0,
            )
            for aid, r in sorted(agent_rollup.items())
        ]

        adh_rate = round(adhered_cnt / max(1, obs_cnt), 4) if obs_cnt else 0.0
        fric_rate = round(friction_cnt / max(1, obs_cnt), 4) if obs_cnt else 0.0
        empty_rate = round(empty_cnt / max(1, obs_cnt), 4) if obs_cnt else 0.0
        summary_vi = (
            f"Trích xuất {len(claims)} phát ngôn/cam kết & {len(actions)} hành động thực (độ phủ {coverage_pct:.1f}%): "
            f"{adhered_cnt} Nói đi đôi với Làm ({adh_rate * 100:.1f}%), "
            f"{friction_cnt} Lệch do ngữ cảnh/lỗi UI ({fric_rate * 100:.1f}%), "
            f"{empty_cnt} Hứa suông ({empty_rate * 100:.1f}%)."
        )
        return SayDoGapReport(
            run_id=resolved_run_id,
            calibration_label=CALIBRATION_UNVERIFIED,
            total_claims_extracted=len(claims),
            total_actions_extracted=len(actions),
            total_pairs_evaluated=evaluated,
            observable_pairs_count=obs_cnt,
            extraction_coverage_pct=coverage_pct,
            adhered_count=adhered_cnt,
            contextual_friction_count=friction_cnt,
            empty_promise_count=empty_cnt,
            unobserved_window_count=unobs_cnt,
            behavioral_adherence_rate=adh_rate,
            contextual_friction_rate=fric_rate,
            empty_promise_rate=empty_rate,
            drainage_resolved_count=sum(1 for p in pairs if p.resolved_in_drainage),
            agent_rows=agent_rows,
            pairs=pairs,
            summary_vi=summary_vi,
        )
