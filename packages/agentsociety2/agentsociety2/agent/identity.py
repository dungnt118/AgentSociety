"""Identity Specification Schema (ISS 3-Layer L0/L1/L2) & Daily Identity Evolution (Gate G1).

Cấu trúc 3 lớp kế thừa và nâng cấp từ Smallville:
- L0 (Innate): Bản tính gốc & thiên kiến ra quyết định gắn với Big Five.
- L1 (Learned & Life Texture): Tiểu sử đời sống sâu, thói quen, mâu thuẫn nội tại
  (Nói ↔ Làm) và ngưỡng ma sát (bực bội / từ chối / bỏ cuộc).
- L2 (Currently & Daily Outlook): Tâm thế hiện tại tự tiến hóa qua `revise_identity()`
  tại ranh giới chuyển ngày, lưu tại ``workspace/state/identity_l2.json`` và
  ``workspace/state/identity_l2_history.jsonl`` kèm kiểm tra chống bịa sự kiện.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from agentsociety2.agent.humanity_config import BehavioralEconomicsTraits
from agentsociety2.storage.workspace_state import atomic_write_text

IDENTITY_L2_REL = "state/identity_l2.json"
IDENTITY_L2_HISTORY_REL = "state/identity_l2_history.jsonl"


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clamp01(value: Any, default: float = 0.5) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = default
    if num != num:
        num = default
    return round(max(0.0, min(1.0, num)), 3)


def _clean_str_list(items: Any, *, limit: int = 12, max_len: int = 240) -> list[str]:
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for raw in items:
        s = str(raw or "").strip()
        if s:
            s = s[:max_len]
            if s not in out:
                out.append(s)
        if len(out) >= limit:
            break
    return out


class ContradictionItem(BaseModel):
    """Một cặp mâu thuẫn nội tại giữa giá trị tự nhận và hành vi thực tế."""

    stated: str = Field(min_length=1, max_length=280)
    actual_tendency: str = Field(min_length=1, max_length=280)
    trigger: str = Field(default="", max_length=240)


class FrictionThresholds(BaseModel):
    """Ngưỡng ma sát tâm lý–hành vi giúp tránh hội chứng đồng thuận quá mức."""

    max_web_retries_before_help: int = Field(default=2, ge=1, le=10)
    stress_abandon_threshold: float = Field(default=0.72, ge=0.1, le=1.0)
    refusal_propensity: float = Field(default=0.45, ge=0.0, le=1.0)
    fatigue_disruption_threshold: float = Field(default=0.75, ge=0.1, le=1.0)


class IdentityL0Innate(BaseModel):
    """Lớp 0: Bản tính bẩm sinh / nền tảng ổn định."""

    core_traits: list[str] = Field(default_factory=list)
    decision_biases: list[str] = Field(default_factory=list)
    big_five_anchor: dict[str, float] = Field(default_factory=dict)
    behavioral_economics: BehavioralEconomicsTraits = Field(
        default_factory=BehavioralEconomicsTraits
    )


class IdentityL1Learned(BaseModel):
    """Lớp 1: Đời sống học hỏi, mâu thuẫn nội tại và ngưỡng ma sát."""

    life_texture: str = Field(default="", max_length=4000)
    quirks: list[str] = Field(default_factory=list)
    contradictions: list[ContradictionItem] = Field(default_factory=list)
    friction_thresholds: FrictionThresholds = Field(default_factory=FrictionThresholds)
    grounding_mode: Literal[
        "interview_import", "survey_anchored", "exploratory_enriched"
    ] = "exploratory_enriched"
    calibration_label: str = "UNVERIFIED_EXPLORATORY"
    consent_id: str | None = None
    anonymized: bool = False


class IdentityL2State(BaseModel):
    """Lớp 2: Tâm thế & mối bận tâm hiện tại (tiến hóa qua từng ngày)."""

    day_index: int = Field(default=1, ge=1)
    sim_date: str = ""
    currently: str = ""
    daily_outlook: str = ""
    active_concerns: list[str] = Field(default_factory=list)
    recent_impressions: dict[str, str] = Field(default_factory=dict)
    evidence_step_refs: list[int] = Field(default_factory=list)
    updated_at: str = ""


class PersonIdentitySpec(BaseModel):
    """Đặc tả Bản sắc 3 lớp hoàn chỉnh cho một Persona (tương thích ngược profile cũ)."""

    schema_version: int = 1
    l0: IdentityL0Innate = Field(default_factory=IdentityL0Innate)
    l1: IdentityL1Learned = Field(default_factory=IdentityL1Learned)
    l2: IdentityL2State = Field(default_factory=IdentityL2State)
    initial_epistemic_seed: dict[str, Any] | None = None


def parse_identity_spec(raw: Any) -> PersonIdentitySpec | None:
    """Parse ``identity_spec`` từ dict hoặc chuỗi JSON một cách an toàn."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, PersonIdentitySpec):
        return raw
    data: Any = raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            data = json.loads(stripped)
        except (ValueError, TypeError):
            return None
    if not isinstance(data, dict) or not data:
        return None
    try:
        spec = PersonIdentitySpec.model_validate(data)
    except Exception:
        return None
    # Ràng buộc calibration trung thực theo INV-H05 nếu chưa có đối chứng hợp lệ
    if not str(spec.l1.calibration_label or "").strip():
        spec.l1.calibration_label = "UNVERIFIED_EXPLORATORY"
    return spec


def render_iss_block(
    spec: PersonIdentitySpec,
    l2_override: IdentityL2State | None = None,
) -> dict[str, Any]:
    """Kết xuất cấu trúc gọn, xác định cho thẻ ``<agent>`` (bảo toàn Prefix Cache INV-H02)."""
    l2 = l2_override or spec.l2
    contradictions = [
        {
            "stated": c.stated,
            "actual_tendency": c.actual_tendency,
            **({"trigger": c.trigger} if c.trigger else {}),
        }
        for c in spec.l1.contradictions[:4]
    ]
    return {
        "schema_version": spec.schema_version,
        "calibration_label": spec.l1.calibration_label,
        "grounding_mode": spec.l1.grounding_mode,
        "L0_innate": {
            "core_traits": list(spec.l0.core_traits[:6]),
            "decision_biases": list(spec.l0.decision_biases[:5]),
            "big_five_anchor": {
                k: _clamp01(v) for k, v in sorted(spec.l0.big_five_anchor.items())
            },
            "behavioral_economics": spec.l0.behavioral_economics.model_dump(mode="json"),
        },
        "L1_learned": {
            "life_texture": str(spec.l1.life_texture or "")[:1800],
            "quirks": list(spec.l1.quirks[:6]),
            "contradictions": contradictions,
            "friction_thresholds": spec.l1.friction_thresholds.model_dump(mode="json"),
        },
        "L2_currently": {
            "day_index": int(l2.day_index),
            "sim_date": str(l2.sim_date or ""),
            "currently": str(l2.currently or ""),
            "daily_outlook": str(l2.daily_outlook or ""),
            "active_concerns": list(l2.active_concerns[:6]),
            "recent_impressions": {
                str(k): str(v) for k, v in sorted(l2.recent_impressions.items())
            },
        },
        "behavioral_note": (
            "Hãy hành động nhất quán với L0/L1/L2, giữ đúng mâu thuẫn nội tại và ngưỡng "
            "ma sát khi gặp áp lực, mệt mỏi hoặc giao diện khó dùng (không đồng thuận máy móc)."
        ),
    }


def load_identity_l2(workspace_root: Path) -> IdentityL2State | None:
    """Đọc trạng thái L2 hiện hành từ ``workspace/state/identity_l2.json``."""
    path = Path(workspace_root) / IDENTITY_L2_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data:
            return IdentityL2State.model_validate(data)
    except Exception:
        return None
    return None


def save_identity_l2(workspace_root: Path, state: IdentityL2State) -> None:
    """Lưu nguyên tử trạng thái L2 hiện hành."""
    path = Path(workspace_root) / IDENTITY_L2_REL
    atomic_write_text(
        path,
        json.dumps(state.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True),
    )


def append_identity_l2_history(workspace_root: Path, entry: dict[str, Any]) -> None:
    """Ghi nối 1 bản ghi tiến hóa L2 vào ``identity_l2_history.jsonl``."""
    path = Path(workspace_root) / IDENTITY_L2_HISTORY_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    atomic_write_text(path, existing + line)


def read_identity_l2_history(workspace_root: Path) -> list[dict[str, Any]]:
    """Đọc toàn bộ lịch sử tiến hóa L2 theo thứ tự thời gian."""
    path = Path(workspace_root) / IDENTITY_L2_HISTORY_REL
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                out.append(parsed)
        except ValueError:
            continue
    return out


def ensure_identity_workspace_state(
    workspace_root: Path,
    spec: PersonIdentitySpec,
    *,
    sim_date: str = "",
) -> IdentityL2State:
    """Khởi tạo ``identity_l2.json`` và bản ghi Day 1 vào history nếu chưa tồn tại."""
    existing = load_identity_l2(workspace_root)
    if existing is not None:
        if not existing.sim_date and sim_date:
            existing.sim_date = sim_date
            save_identity_l2(workspace_root, existing)
            history = read_identity_l2_history(workspace_root)
            if (
                len(history) == 1
                and not history[0].get("sim_date")
                and history[0].get("source") == "initial_profile"
            ):
                history[0]["sim_date"] = sim_date
                hist_path = Path(workspace_root) / IDENTITY_L2_HISTORY_REL
                atomic_write_text(
                    hist_path,
                    json.dumps(history[0], ensure_ascii=False, sort_keys=True) + "\n",
                )
        return existing
    initial_l2 = spec.l2.model_copy(deep=True)
    if not initial_l2.sim_date and sim_date:
        initial_l2.sim_date = sim_date
    if not initial_l2.updated_at:
        initial_l2.updated_at = _utcnow_iso()
    save_identity_l2(workspace_root, initial_l2)
    history = read_identity_l2_history(workspace_root)
    if not history:
        append_identity_l2_history(
            workspace_root,
            {
                "day_index": int(initial_l2.day_index),
                "sim_date": initial_l2.sim_date,
                "prev_currently": "",
                "currently": initial_l2.currently,
                "daily_outlook": initial_l2.daily_outlook,
                "active_concerns": list(initial_l2.active_concerns),
                "recent_impressions": dict(initial_l2.recent_impressions),
                "evidence_step_refs": list(initial_l2.evidence_step_refs),
                "grounding_events_summary": "Khởi tạo tâm thế ban đầu từ hồ sơ nhân vật.",
                "hallucination_guard_passed": True,
                "hallucinated_refs_removed": [],
                "source": "initial_profile",
                "updated_at": initial_l2.updated_at,
            },
        )
    return initial_l2


def _episode_step(ep: dict[str, Any]) -> int | None:
    for key in ("step_count", "step"):
        val = ep.get(key)
        if val is not None:
            try:
                return int(val)
            except (TypeError, ValueError):
                pass
    return None


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = str(raw_text or "").strip()
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None


def _deterministic_l2_fallback(
    *,
    prev_l2: IdentityL2State,
    new_day_index: int,
    new_sim_date: str,
    episodes: list[dict[str, Any]],
    human_state: dict[str, Any] | None,
) -> dict[str, Any]:
    """Tổng hợp xác định từ các sự kiện có trọng số cao nhất khi không gọi được LLM."""
    scored: list[tuple[float, int, str, str]] = []
    for ep in episodes:
        st = _episode_step(ep)
        txt = str(ep.get("text") or "").strip()
        if st is None or not txt:
            continue
        imp = float(ep.get("importance") or 0.5)
        etype = str(ep.get("type") or "observation")
        scored.append((imp, st, etype, txt))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    top = scored[:3]
    refs = sorted({item[1] for item in top})
    highlights = [item[3] for item in top]

    hs = human_state if isinstance(human_state, dict) else {}
    stress = float(hs.get("stress") or 0.0)
    fatigue = float(hs.get("fatigue") or 0.0)
    hs_note = ""
    if stress >= 0.7 or fatigue >= 0.7:
        hs_note = (
            f" Thể trạng đang khá căng thẳng/mệt mỏi (stress={stress:.2f}, fatigue={fatigue:.2f}), "
            "cần làm việc thận trọng và ưu tiên giải tỏa áp lực."
        )

    if highlights:
        lead = highlights[0][:180]
        currently = f"Bước sang ngày mới ({new_sim_date}) mang theo dư âm từ việc: {lead}.{hs_note}"
        outlook = (
            f"Ưu tiên xử lý dứt điểm vướng mắc ngày trước ({len(highlights)} sự kiện đáng nhớ)"
            + (" và giữ nhịp vừa sức." if hs_note else ".")
        )
    else:
        currently = prev_l2.currently or "Bắt đầu ngày làm việc mới theo nhịp thường nhật."
        outlook = prev_l2.daily_outlook or "Duy trì công việc và phối hợp bình thường."

    concerns = [h[:140] for h in highlights[:3]] or list(prev_l2.active_concerns[:3])
    return {
        "currently": currently[:480],
        "daily_outlook": outlook[:320],
        "active_concerns": concerns,
        "recent_impressions": dict(prev_l2.recent_impressions),
        "evidence_step_refs": refs,
        "grounding_events_summary": " | ".join(h[:100] for h in highlights[:2]),
        "source": "deterministic_fallback",
    }


async def revise_identity(
    *,
    workspace_root: Path,
    spec: PersonIdentitySpec,
    new_sim_date: str,
    episodes: list[dict[str, Any]],
    memory_md: str = "",
    human_state: dict[str, Any] | None = None,
    dispatch_llm: Callable[..., Awaitable[Any]] | None = None,
    model_name: str | None = None,
) -> dict[str, Any] | None:
    """Tiến hóa Bản sắc L2 khi chuyển sang ngày mới (chỉ dựa trên bằng chứng có thật).

    Trả về bản ghi lịch sử mới nếu có cập nhật, hoặc ``None`` nếu chưa đủ sự kiện mới.
    """
    prev_l2 = ensure_identity_workspace_state(workspace_root, spec, sim_date=new_sim_date)
    if prev_l2.sim_date == new_sim_date:
        return None

    usable_eps = [ep for ep in episodes if _episode_step(ep) is not None and str(ep.get("text") or "").strip()]
    if not usable_eps:
        return None

    valid_steps = sorted({_episode_step(ep) for ep in usable_eps if _episode_step(ep) is not None})
    valid_step_set = set(valid_steps)
    new_day_index = int(prev_l2.day_index) + 1

    compact_eps = [
        {
            "step": _episode_step(ep),
            "type": ep.get("type", "observation"),
            "importance": round(float(ep.get("importance") or 0.5), 2),
            "text": str(ep.get("text") or "")[:240],
        }
        for ep in usable_eps[-20:]
    ]

    llm_data: dict[str, Any] | None = None
    source_tag = "deterministic_fallback"
    if dispatch_llm is not None and model_name:
        system_msg = (
            "Bạn là bộ tổng hợp tiến hóa tâm thế hằng ngày (Identity L2 Revision) cho một nhân vật mô phỏng.\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. Chỉ tổng hợp dựa trên danh sách `recent_episodes`, `human_state`, và `previous_l2` được cung cấp.\n"
            "2. TUYỆT ĐỐI KHÔNG bịa đặt sự kiện hoặc nhân vật không xuất hiện trong `recent_episodes`.\n"
            "3. Mọi phần tử trong `evidence_step_refs` BẮT BUỘC phải là số nguyên nằm trong `valid_steps`.\n"
            "4. Trả về ĐÚNG 1 JSON object hợp lệ (bằng Tiếng Việt tự nhiên) gồm các khóa:\n"
            '   {"currently": str, "daily_outlook": str, "active_concerns": [str], '
            '"recent_impressions": {str: str}, "evidence_step_refs": [int], "grounding_events_summary": str}'
        )
        user_payload = {
            "core_traits": spec.l0.core_traits,
            "contradictions": [c.model_dump() for c in spec.l1.contradictions[:3]],
            "previous_l2": prev_l2.model_dump(mode="json", exclude={"updated_at"}),
            "new_sim_date": new_sim_date,
            "new_day_index": new_day_index,
            "human_state": human_state or {},
            "memory_md_excerpt": str(memory_md or "")[:1200],
            "valid_steps": valid_steps,
            "recent_episodes": compact_eps,
        }
        try:
            resp = await dispatch_llm(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_msg},
                    {
                        "role": "user",
                        "content": json.dumps(user_payload, ensure_ascii=False, indent=2, default=str),
                    },
                ],
                stream=False,
            )
            content = ""
            if getattr(resp, "choices", None):
                msg = getattr(resp.choices[0], "message", None)
                content = str(getattr(msg, "content", "") or "")
            parsed = _extract_json_object(content)
            if parsed and str(parsed.get("currently") or "").strip():
                llm_data = parsed
                source_tag = "llm_revise_identity"
        except Exception:
            llm_data = None

    fallback_data = _deterministic_l2_fallback(
        prev_l2=prev_l2,
        new_day_index=new_day_index,
        new_sim_date=new_sim_date,
        episodes=usable_eps,
        human_state=human_state,
    )
    chosen = llm_data or fallback_data

    raw_refs = chosen.get("evidence_step_refs")
    kept_refs: list[int] = []
    removed_refs: list[Any] = []
    if isinstance(raw_refs, list):
        for r in raw_refs:
            try:
                ri = int(r)
            except (TypeError, ValueError):
                removed_refs.append(r)
                continue
            if ri in valid_step_set:
                if ri not in kept_refs:
                    kept_refs.append(ri)
            else:
                removed_refs.append(ri)

    if not kept_refs:
        kept_refs = list(fallback_data["evidence_step_refs"])[:3]

    hallucination_guard_passed = len(removed_refs) == 0 and len(kept_refs) > 0
    raw_impr = chosen.get("recent_impressions")
    impressions: dict[str, str] = {}
    if isinstance(raw_impr, dict):
        for k, v in raw_impr.items():
            ks = str(k or "").strip()[:80]
            vs = str(v or "").strip()[:200]
            if ks and vs:
                impressions[ks] = vs

    now_iso = _utcnow_iso()
    new_l2 = IdentityL2State(
        day_index=new_day_index,
        sim_date=new_sim_date,
        currently=str(chosen.get("currently") or fallback_data["currently"]).strip()[:480],
        daily_outlook=str(chosen.get("daily_outlook") or fallback_data["daily_outlook"]).strip()[:320],
        active_concerns=_clean_str_list(chosen.get("active_concerns"), limit=5, max_len=180)
        or list(fallback_data["active_concerns"]),
        recent_impressions=impressions or dict(prev_l2.recent_impressions),
        evidence_step_refs=kept_refs,
        updated_at=now_iso,
    )
    save_identity_l2(workspace_root, new_l2)

    history_entry = {
        "day_index": new_l2.day_index,
        "sim_date": new_l2.sim_date,
        "prev_currently": prev_l2.currently,
        "currently": new_l2.currently,
        "daily_outlook": new_l2.daily_outlook,
        "active_concerns": list(new_l2.active_concerns),
        "recent_impressions": dict(new_l2.recent_impressions),
        "evidence_step_refs": list(new_l2.evidence_step_refs),
        "grounding_events_summary": str(
            chosen.get("grounding_events_summary") or fallback_data["grounding_events_summary"]
        )[:320],
        "hallucination_guard_passed": hallucination_guard_passed,
        "hallucinated_refs_removed": removed_refs,
        "source": source_tag,
        "updated_at": now_iso,
    }
    append_identity_l2_history(workspace_root, history_entry)
    return history_entry
