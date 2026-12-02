"""Động cơ Phản tư Phân tầng Có Dẫn Chứng (Hierarchical Reflection Engine — Gate G2).

Triển khai theo Hiến pháp ``AGENTSOCIETY-HUMANITY-CHARTER-V1.1``:
- Mọi ``ReflectionNode`` lưu tại ``memory/reflections.jsonl`` đều trải qua
  kiểm tra cứng ``evidence_refs``: tuyệt đối từ chối lưu nếu không có dẫn chứng
  tồn tại trong ``episodes.jsonl`` hoặc ``reflections.jsonl`` (0% bịa bằng chứng).
- Hỗ trợ chuỗi dẫn chứng đa tầng (``depth = 1 + max(ref.depth)``), củng cố nhận định
  (``reinforcement_count``) và đổi quan điểm khi có bằng chứng mới phủ định
  (``superseded_by``).
- 3 cơ chế kích hoạt gộp batch tiết kiệm chi phí:
  (A) Focal-Point theo ngưỡng tích lũy độ quan trọng,
  (B) Post-Chat Memo sau hội thoại xã hội,
  (C) Post-Tool & Post-Support Lesson sau thao tác WebApp / hỏi CSKH.
- Chuẩn ``REPLAY_STRICT`` (`INV-H03`): không chèn wall-clock timestamp vào prompt LLM.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from agentsociety2.agent.epistemic_map import (
    PersonalEpistemicMap,
    _extract_web_routes,
)
from agentsociety2.agent.memory_retrieval import _tokenize_vi
from agentsociety2.config import extract_json
from agentsociety2.storage.workspace_state import atomic_write_text

logger = logging.getLogger(__name__)

REFLECTIONS_REL_PATH = "memory/reflections.jsonl"
REFLECTION_STATE_REL_PATH = "memory/reflection_state.json"

ReflectionKind = Literal[
    "focal_insight",
    "post_chat_planning",
    "post_chat_memo",
    "post_tool_lesson",
]

FOCAL_REFLECTION_SYSTEM_PROMPT = """Bạn là mô-đun phản tư nhận thức của một nhân vật mô phỏng con người thực tế.
Từ các ký ức gần đây (`episodes`) và bài học trước đó (`reflections`), hãy đúc kết tối đa 2 nhận định cốt lõi (`focal_insights`) phản ánh quy luật lặp lại, bài học nghiệp vụ hoặc quan điểm về con người/môi trường.

QUY TẮC BẮT BUỘC:
1. Chỉ trả về đúng 1 đối tượng JSON hợp lệ theo cấu trúc:
{
  "insights": [
    {
      "text": "1-2 câu Tiếng Việt tự nhiên nêu đúc kết rõ ràng, thực tế.",
      "importance": 0.85,
      "evidence_refs": ["m_00000060_000001", "ref_00001"],
      "target_entity": "route:/ext/ticket hoặc agent:3 hoặc topic:van_hanh",
      "supersedes_ref_id": null
    }
  ]
}
2. Mọi phần tử trong `evidence_refs` BẮT BUỘC phải lấy nguyên văn ID có trong danh sách đầu vào (`m_...` hoặc `ref_...`). Tuyệt đối không tự bịa ID.
3. Nếu thấy nhiều bài học `ref_...` trước đó tạo thành một xu hướng/quy luật chung sâu hơn, hãy trích dẫn các `ref_...` đó trong `evidence_refs` để nâng cấp thành suy ngẫm bậc cao hơn.
4. Nếu có bằng chứng mới phủ định hoàn toàn một `ref_...` cũ đang hoạt động, đặt ID của node cũ vào `supersedes_ref_id`."""


class ReflectionNode(BaseModel):
    """Một nút suy ngẫm / bài học trong cây phản tư phân tầng."""

    id: str
    kind: ReflectionKind = "focal_insight"
    depth: int = Field(default=1, ge=1)
    text: str = Field(min_length=1, max_length=1000)
    importance: float = Field(default=0.75, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    evidence_steps: list[int] = Field(default_factory=list)
    target_entity: str = ""
    sim_time: str = ""
    step_index: int = 0
    last_accessed: str = ""
    reinforcement_count: int = Field(default=1, ge=1)
    superseded_by: str | None = None
    hallucination_guard_passed: bool = True


def _token_jaccard(a: str, b: str) -> float:
    sa = set(_tokenize_vi(a))
    sb = set(_tokenize_vi(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(1, len(sa | sb))


def validate_and_resolve_evidence(
    candidate_refs: list[str],
    episodes_by_id: dict[str, dict[str, Any]],
    reflections_by_id: dict[str, ReflectionNode],
) -> tuple[list[str], int, list[int]] | None:
    """Kiểm chứng cứng dẫn chứng; trả ``None`` nếu không còn dẫn chứng hợp lệ nào."""
    valid_refs: list[str] = []
    seen: set[str] = set()
    depths: list[int] = []
    steps: set[int] = set()

    for raw in candidate_refs:
        ref = str(raw or "").strip()
        if not ref or ref in seen:
            continue
        if ref in episodes_by_id:
            ep = episodes_by_id[ref]
            seen.add(ref)
            valid_refs.append(ref)
            depths.append(0)
            st = ep.get("step_index") if ep.get("step_index") is not None else ep.get("step_count")
            if isinstance(st, int) and st > 0:
                steps.add(st)
            elif str(st or "").isdigit() and int(st) > 0:
                steps.add(int(st))
        elif ref in reflections_by_id:
            rn = reflections_by_id[ref]
            seen.add(ref)
            valid_refs.append(ref)
            depths.append(int(rn.depth))
            for st in rn.evidence_steps:
                if int(st) > 0:
                    steps.add(int(st))
            if rn.step_index > 0:
                steps.add(int(rn.step_index))

    if not valid_refs:
        return None
    computed_depth = 1 + max(depths)
    return valid_refs, computed_depth, sorted(steps)


class ReflectionStore:
    """Lưu trữ chỉ mục phản tư phân tầng tại ``memory/reflections.jsonl``."""

    def __init__(self, workspace_root: Path) -> None:
        self.root = Path(workspace_root)

    @property
    def reflections_path(self) -> Path:
        return self.root / REFLECTIONS_REL_PATH

    @property
    def state_path(self) -> Path:
        return self.root / REFLECTION_STATE_REL_PATH

    def ensure(self) -> None:
        self.reflections_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.reflections_path.exists():
            self.reflections_path.write_text("", encoding="utf-8")
        if not self.state_path.exists():
            self.write_state(self.default_state())

    @staticmethod
    def default_state() -> dict[str, Any]:
        return {
            "schema_version": 1,
            "reflection_counter": 0,
            "accumulated_importance": 0.0,
            "last_reflection_step": 0,
            "processed_episode_ids": [],
        }

    def read_state(self) -> dict[str, Any]:
        self.ensure()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8") or "{}")
        except Exception:
            raw = {}
        st = self.default_state()
        if isinstance(raw, dict):
            st.update(raw)
        return st

    def write_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self.state_path,
            json.dumps(state, ensure_ascii=False, indent=2),
        )

    def load_nodes(self) -> list[ReflectionNode]:
        if not self.reflections_path.is_file():
            return []
        nodes: list[ReflectionNode] = []
        for raw in self.reflections_path.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = raw.strip()
            if not ln:
                continue
            try:
                nodes.append(ReflectionNode.model_validate(json.loads(ln)))
            except Exception:
                continue
        return nodes

    def active_nodes(self) -> list[ReflectionNode]:
        return [n for n in self.load_nodes() if not n.superseded_by]

    def _rewrite_nodes(self, nodes: list[ReflectionNode]) -> None:
        self.reflections_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(n.model_dump(mode="json"), ensure_ascii=False) for n in nodes]
        atomic_write_text(
            self.reflections_path,
            ("\n".join(lines) + "\n") if lines else "",
        )

    def next_id(self, state: dict[str, Any]) -> str:
        cnt = int(state.get("reflection_counter") or 0) + 1
        state["reflection_counter"] = cnt
        return f"ref_{cnt:05d}"

    def append_validated_node(
        self,
        *,
        kind: ReflectionKind,
        text: str,
        importance: float,
        candidate_refs: list[str],
        episodes_by_id: dict[str, dict[str, Any]],
        reflections_by_id: dict[str, ReflectionNode],
        target_entity: str = "",
        sim_time: str = "",
        step_index: int = 0,
        supersedes_ref_id: str | None = None,
    ) -> ReflectionNode | None:
        """Kiểm chứng dẫn chứng trước khi lưu; trả ``None`` nếu không đạt chuẩn."""
        clean_text = " ".join(str(text or "").strip().split())
        if not clean_text:
            return None
        resolved = validate_and_resolve_evidence(
            candidate_refs, episodes_by_id, reflections_by_id
        )
        if resolved is None:
            logger.debug("Rejected reflection with invalid/empty evidence_refs: %s", candidate_refs)
            return None
        valid_refs, depth, ev_steps = resolved
        if step_index > 0 and step_index not in ev_steps:
            ev_steps = sorted({*ev_steps, int(step_index)})

        self.ensure()
        state = self.read_state()
        new_id = self.next_id(state)
        node = ReflectionNode(
            id=new_id,
            kind=kind,
            depth=depth,
            text=clean_text[:1000],
            importance=round(max(0.0, min(1.0, float(importance))), 3),
            evidence_refs=valid_refs,
            evidence_steps=ev_steps,
            target_entity=str(target_entity or "").strip(),
            sim_time=str(sim_time or ""),
            step_index=int(step_index or 0),
            last_accessed=str(sim_time or ""),
            reinforcement_count=1,
            superseded_by=None,
            hallucination_guard_passed=True,
        )

        all_nodes = self.load_nodes()
        if supersedes_ref_id and supersedes_ref_id != new_id:
            for existing in all_nodes:
                if existing.id == supersedes_ref_id and not existing.superseded_by:
                    existing.superseded_by = new_id
        all_nodes.append(node)
        self._rewrite_nodes(all_nodes)
        self.write_state(state)
        reflections_by_id[node.id] = node
        return node

    def reinforce_node(
        self,
        ref_id: str,
        *,
        sim_time: str = "",
        extra_step: int | None = None,
        extra_ref: str | None = None,
    ) -> ReflectionNode | None:
        nodes = self.load_nodes()
        target: ReflectionNode | None = None
        for n in nodes:
            if n.id == ref_id:
                n.reinforcement_count = int(n.reinforcement_count or 1) + 1
                if sim_time:
                    n.last_accessed = sim_time
                if extra_step and extra_step not in n.evidence_steps:
                    n.evidence_steps = sorted({*n.evidence_steps, int(extra_step)})
                if extra_ref and extra_ref not in n.evidence_refs:
                    n.evidence_refs.append(extra_ref)
                n.importance = round(min(1.0, float(n.importance) + 0.03), 3)
                target = n
                break
        if target is not None:
            self._rewrite_nodes(nodes)
        return target


class HierarchicalReflectionEngine:
    """Điều phối 3 cơ chế phản tư (Focal-Point, Post-Chat, Post-Tool/CSKH)."""

    def __init__(
        self,
        workspace_root: Path,
        *,
        agent_id: int,
        importance_threshold: float = 2.4,
        max_memory_chars: int = 4000,
        allow_supersession: bool = True,
    ) -> None:
        self.root = Path(workspace_root)
        self.agent_id = int(agent_id)
        self.importance_threshold = max(0.8, float(importance_threshold or 2.4))
        self.max_memory_chars = max(800, int(max_memory_chars or 4000))
        self.allow_supersession = bool(allow_supersession)
        self.store = ReflectionStore(self.root)

    @staticmethod
    def _parse_json_safe(text: str) -> dict[str, Any]:
        raw = str(text or "").strip()
        if raw.startswith("{"):
            try:
                obj = json.loads(raw)
                return obj if isinstance(obj, dict) else {}
            except ValueError:
                return {}
        return {}

    @staticmethod
    def _summarize_support_answer(obs_text: str, parsed: dict[str, Any], instr: str) -> str:
        answer = ""
        for container in (
            parsed,
            parsed.get("call_channel") if isinstance(parsed.get("call_channel"), dict) else {},
            parsed.get("ask_atlas_support") if isinstance(parsed.get("ask_atlas_support"), dict) else {},
        ):
            if not isinstance(container, dict):
                continue
            for key in ("answer", "reply_text", "translated_text", "summary", "message", "text"):
                val = container.get(key)
                if isinstance(val, str) and len(val.strip()) >= 12:
                    answer = val.strip()
                    break
            if answer:
                break
        if not answer and isinstance(parsed, dict):
            # Tránh chép nguyên khối JSON thô như {"status": "success", "observe_web_app": ...}
            for sub_key in ("observe_web_app", "login_web_app", "navigate_web_path", "click_web_text"):
                sub = parsed.get(sub_key)
                if isinstance(sub, dict) and sub.get("screen_digest"):
                    answer = f"Trạng thái màn hình {sub_key}: {str(sub['screen_digest'])[:220]}"
                    break
        if not answer:
            raw_clean = " ".join(str(obs_text or "").strip().split())
            if raw_clean.startswith("{") and len(raw_clean) > 40:
                answer = "Đã nhận phản hồi có cấu trúc từ kênh hỗ trợ."
            else:
                answer = raw_clean
        routes = _extract_web_routes(obs_text, parsed)
        route_hint = f" Đường dẫn liên quan: {', '.join(routes[:3])}." if routes else ""
        clean_ans = " ".join(answer.split())[:480]
        if instr and len(clean_ans) < 80:
            clean_ans = f"{instr.strip()[:120]} -> {clean_ans}"
        return f"Bài học từ CSKH/Kênh hỗ trợ: {clean_ans}{route_hint}".strip()

    @staticmethod
    def _is_meaningful_support_reply(obs_text: str, parsed: dict[str, Any]) -> bool:
        low = str(obs_text or "").lower()
        oas = parsed.get("observe_atlas_support")
        if isinstance(oas, dict) and oas.get("unread_replies"):
            return True
        if isinstance(parsed.get("unread_replies"), list) and parsed.get("unread_replies"):
            return True
        top_status = str(parsed.get("status") or "").strip().lower()
        if top_status in {"in_progress", "fail", "error"}:
            return False
        for key in ("ask_atlas_support", "call_channel"):
            sub = parsed.get(key)
            if isinstance(sub, dict):
                status = str(sub.get("status") or "").strip().upper()
                has_real_ans = any(
                    isinstance(sub.get(ak), str) and len(str(sub.get(ak)).strip()) >= 12
                    for ak in ("answer", "reply_text", "translated_text")
                )
                if status in {"QUEUED_AWAITING_REPLY", "ALREADY_PENDING"} and not has_real_ans:
                    return False
        if "queued_awaiting_reply" in low or "already_pending" in low:
            if "unread_replies" not in low:
                return False
        if '"ok": false' in low and "error" in low and "unread_replies" not in low:
            return False
        queued_phrases = (
            "đang chờ phản hồi",
            "chờ phản hồi nền",
            "chờ phản hồi chuyên sâu",
            "đã gửi câu hỏi",
        )
        has_guidance_marker = any(
            k in low
            for k in (
                "điều hướng",
                "➔",
                "/ext/",
                "/accounting/",
                "unread_replies",
                "reply_text",
                "assistant_message_id",
                "bot_session_id",
            )
        )
        if any(qp in low for qp in queued_phrases) and not has_guidance_marker:
            return False
        for key in ("answer", "reply_text", "translated_text", "assistant_message_id", "bot_session_id"):
            if key in low:
                return True
        routes = _extract_web_routes(obs_text, parsed)
        return bool(routes)

    def _extract_unread_atlas_replies(self, parsed: dict[str, Any]) -> list[dict[str, Any]]:
        replies: list[dict[str, Any]] = []
        oas = parsed.get("observe_atlas_support")
        if isinstance(oas, dict) and isinstance(oas.get("unread_replies"), list):
            for r in oas["unread_replies"]:
                if isinstance(r, dict):
                    replies.append(r)
        if isinstance(parsed.get("unread_replies"), list):
            for r in parsed["unread_replies"]:
                if isinstance(r, dict):
                    replies.append(r)
        return replies

    def _sync_lesson_to_epistemic_map(
        self,
        *,
        routes: list[str],
        lesson_text: str,
        source: Literal["support_cskh", "direct_experience"],
        step_count: int,
        sim_time: str,
        ok: bool,
        lesson_id: str | None = None,
    ) -> None:
        emap = PersonalEpistemicMap.load(self.root)
        if emap is None:
            return
        changed = False
        for rt in routes:
            ev = emap._upsert_entry(
                emap.web_routes,
                "web_route",
                key=rt,
                status="mastered" if (source == "direct_experience" and ok) else "learned",
                confidence=0.88 if (source == "direct_experience" and ok) else 0.76,
                source=source,
                step_count=step_count,
                sim_time=sim_time,
                summary_vi=lesson_text[:240],
                lesson_id=lesson_id,
            )
            if ev:
                changed = True
        low_lesson = lesson_text.lower()
        lesson_tokens = set(_tokenize_vi(lesson_text))
        if not routes and lesson_tokens:
            for r_key, r_entry in list(emap.web_routes.items()):
                if r_entry.status == "unknown":
                    r_tokens = {t for t in _tokenize_vi(r_entry.label) if len(t) >= 2}
                    overlap = r_tokens & lesson_tokens
                    if len(overlap) >= 2 or (len(r_tokens) >= 2 and len(overlap) / len(r_tokens) >= 0.5):
                        ev = emap._upsert_entry(
                            emap.web_routes,
                            "web_route",
                            key=r_key,
                            label=r_entry.label,
                            status="learned",
                            confidence=0.72,
                            source=source,
                            step_count=step_count,
                            sim_time=sim_time,
                            summary_vi=lesson_text[:240],
                            lesson_id=lesson_id,
                        )
                        if ev:
                            changed = True
        for p_key, p_entry in list(emap.procedures.items()):
            if p_entry.status == "unknown":
                tokens = [t for t in re.split(r"[\s_/-]+", p_entry.label.lower()) if len(t) >= 3]
                p_vi_tokens = {t for t in _tokenize_vi(p_entry.label) if len(t) >= 2}
                vi_overlap = p_vi_tokens & lesson_tokens
                matched = (tokens and any(tok in low_lesson for tok in tokens)) or (
                    len(vi_overlap) >= 2
                )
                if matched:
                    ev = emap._upsert_entry(
                        emap.procedures,
                        "procedure",
                        key=p_key,
                        label=p_entry.label,
                        status="learned",
                        confidence=0.78,
                        source=source,
                        step_count=step_count,
                        sim_time=sim_time,
                        summary_vi=lesson_text[:240],
                        lesson_id=lesson_id,
                    )
                    if ev:
                        changed = True
        if changed:
            emap.save(self.root)

    def _upsert_entity_lesson(
        self,
        *,
        kind: ReflectionKind,
        text: str,
        importance: float,
        candidate_refs: list[str],
        episodes_by_id: dict[str, dict[str, Any]],
        reflections_by_id: dict[str, ReflectionNode],
        target_entity: str,
        sim_time: str,
        step_index: int,
    ) -> ReflectionNode | None:
        active_same = [
            rn
            for rn in reflections_by_id.values()
            if not rn.superseded_by
            and rn.kind == kind
            and target_entity
            and rn.target_entity == target_entity
        ]
        supersede_id: str | None = None
        if active_same:
            latest = active_same[-1]
            sim = _token_jaccard(latest.text, text)
            if sim >= 0.62:
                updated = self.store.reinforce_node(
                    latest.id,
                    sim_time=sim_time,
                    extra_step=step_index,
                    extra_ref=candidate_refs[0] if candidate_refs else None,
                )
                if updated is not None:
                    reflections_by_id[updated.id] = updated
                return None
            # Different guidance/outcome on exact same target entity -> mark superseded
            if self.allow_supersession:
                supersede_id = latest.id

        return self.store.append_validated_node(
            kind=kind,
            text=text,
            importance=importance,
            candidate_refs=candidate_refs,
            episodes_by_id=episodes_by_id,
            reflections_by_id=reflections_by_id,
            target_entity=target_entity,
            sim_time=sim_time,
            step_index=step_index,
            supersedes_ref_id=supersede_id if self.allow_supersession else None,
        )

    def _extract_post_tool_lessons(
        self,
        *,
        tool_outcomes: list[dict[str, Any]],
        observe_texts: list[str],
        default_refs: list[str],
        episodes_by_id: dict[str, dict[str, Any]],
        reflections_by_id: dict[str, ReflectionNode],
        sim_time: str,
        step_index: int,
        new_episodes: list[dict[str, Any]] | None = None,
    ) -> list[ReflectionNode]:
        created: list[ReflectionNode] = []
        if not default_refs:
            return created
        seen_routes_step: set[str] = set()

        for item in tool_outcomes:
            fam = str(item.get("action_family") or "")
            args = item.get("args") if isinstance(item.get("args"), dict) else {}
            instr = str(args.get("instruction") or "")
            obs = str(item.get("observation") or "")
            ok = bool(item.get("ok", True))
            parsed = self._parse_json_safe(obs)
            obs_low = obs.lower()

            # Bắt trực tiếp unread_replies từ observe_atlas_support nếu được gọi trong ReAct loop
            for rep in self._extract_unread_atlas_replies(parsed):
                ans_txt = str(rep.get("answer") or rep.get("summary") or rep.get("reply_text") or "").strip()
                if not ans_txt:
                    continue
                routes = _extract_web_routes(ans_txt, rep)
                tid = str(rep.get("ticket_id") or "").strip()
                lesson = f"Bài học từ CSKH ({tid or 'Atlas'}): {' '.join(ans_txt.split())[:480]}"
                target = f"route:{routes[0]}" if routes else f"channel:evidence_atlas:{tid or 'general'}"
                node = self._upsert_entity_lesson(
                    kind="post_tool_lesson",
                    text=lesson,
                    importance=0.88,
                    candidate_refs=default_refs,
                    episodes_by_id=episodes_by_id,
                    reflections_by_id=reflections_by_id,
                    target_entity=target,
                    sim_time=sim_time,
                    step_index=step_index,
                )
                if node is not None:
                    created.append(node)
                self._sync_lesson_to_epistemic_map(
                    routes=routes,
                    lesson_text=lesson,
                    source="support_cskh",
                    step_count=step_index,
                    sim_time=sim_time,
                    ok=True,
                    lesson_id=node.id if node is not None else None,
                )

            is_support_call = fam == "external_channel" or any(
                k in obs_low for k in ("ask_atlas_support", "call_channel", "get_recent_support_qa")
            )
            if (
                is_support_call
                and isinstance(parsed, dict)
                and any(k in parsed for k in ("login_web_app", "observe_web_app", "click_web_text", "click_web_element", "navigate_web_path"))
                and not any(k in parsed for k in ("ask_atlas_support", "observe_atlas_support", "call_channel"))
            ):
                is_support_call = False
            pre_routes = [
                str(r) for r in (item.get("extracted_routes") or []) if isinstance(r, str) and r.strip()
            ]
            parsed_routes = _extract_web_routes(f"{instr}\n{obs}", parsed)
            extracted_web_routes = list(dict.fromkeys([*pre_routes, *parsed_routes]))
            is_web_call = (not is_support_call) and (
                fam == "web_action"
                or bool(extracted_web_routes)
                or any(
                    k in obs_low
                    for k in (
                        "navigate_web_path",
                        "click_web_text",
                        "click_web_element",
                        "fill_web_input",
                        "select_web_option",
                        "login_web_app",
                        "observe_web_app",
                        "screen_digest",
                        "text_not_found",
                        "still_overlay",
                        "error-404",
                        "không tìm thấy mục",
                    )
                )
            )

            if is_support_call:
                if not self._is_meaningful_support_reply(obs, parsed):
                    continue
                routes = _extract_web_routes(obs, parsed)
                lesson = self._summarize_support_answer(obs, parsed, instr)
                ctx = args.get("ctx") if isinstance(args.get("ctx"), dict) else {}
                ch_key = str(ctx.get("channel_key") or "evidence_atlas").strip()
                ask_sub = parsed.get("ask_atlas_support") if isinstance(parsed.get("ask_atlas_support"), dict) else {}
                tid = str(parsed.get("ticket_id") or ask_sub.get("ticket_id") or "").strip()
                target = f"route:{routes[0]}" if routes else f"channel:{ch_key}:{tid or 'general'}"
                node = self._upsert_entity_lesson(
                    kind="post_tool_lesson",
                    text=lesson,
                    importance=0.88,
                    candidate_refs=default_refs,
                    episodes_by_id=episodes_by_id,
                    reflections_by_id=reflections_by_id,
                    target_entity=target,
                    sim_time=sim_time,
                    step_index=step_index,
                )
                if node is not None:
                    created.append(node)
                self._sync_lesson_to_epistemic_map(
                    routes=routes,
                    lesson_text=lesson,
                    source="support_cskh",
                    step_count=step_index,
                    sim_time=sim_time,
                    ok=True,
                    lesson_id=node.id if node is not None else None,
                )

            elif is_web_call:
                routes = extracted_web_routes
                app_routes = [r for r in routes if r != "/home"]
                is_text_not_found = ("text_not_found" in obs_low) or ("không tìm thấy mục" in obs_low)
                is_overlay_err = "still_overlay" in obs_low
                is_404_or_403 = ("error-404" in obs_low) or ("403" in obs_low)
                is_err = (
                    (not ok)
                    or ('"ok": false' in obs_low)
                    or is_text_not_found
                    or is_overlay_err
                    or is_404_or_403
                )
                is_nav_ok = bool(app_routes) and not is_404_or_403 and (ok or not is_404_or_403)
                if not is_err and not is_nav_ok:
                    continue
                rt_str = app_routes[-1] if app_routes else (routes[0] if routes else "/webapp")
                recorded_app_route = False
                if is_nav_ok:
                    dest_rt = app_routes[-1]
                    seen_routes_step.update(app_routes)
                    nav_lesson = (
                        f"Kinh nghiệm thao tác phần mềm tại {dest_rt}: đã mở thành công màn hình {dest_rt} — "
                        f"lần sau ưu tiên đi thẳng bằng navigate_web_path('{dest_rt}') thay vì dò menu thủ công "
                        f"(bối cảnh: {instr[:120]})."
                    )
                    nav_node = self._upsert_entity_lesson(
                        kind="post_tool_lesson",
                        text=nav_lesson,
                        importance=0.84,
                        candidate_refs=default_refs,
                        episodes_by_id=episodes_by_id,
                        reflections_by_id=reflections_by_id,
                        target_entity=f"route:{dest_rt}",
                        sim_time=sim_time,
                        step_index=step_index,
                    )
                    if nav_node is not None:
                        created.append(nav_node)
                    recorded_app_route = True
                    self._sync_lesson_to_epistemic_map(
                        routes=app_routes,
                        lesson_text=nav_lesson,
                        source="direct_experience",
                        step_count=step_index,
                        sim_time=sim_time,
                        ok=True,
                        lesson_id=nav_node.id if nav_node is not None else None,
                    )
                if is_err:
                    if is_text_not_found:
                        err_lesson = (
                            f"Kinh nghiệm tránh lỗi giao diện tại {rt_str}: bấm theo chữ '{instr[:90]}' thất bại (TEXT_NOT_FOUND) "
                            "— lần sau không bấm mù theo chữ khi menu thu gọn; ưu tiên navigate_web_path tới đường dẫn đã biết, "
                            "mở rộng menu hoặc dùng ô tìm nhanh."
                        )
                    elif is_overlay_err:
                        err_lesson = (
                            f"Kinh nghiệm xử lý lớp phủ tại {rt_str}: khi bị bảng phủ che màn hình, hãy nhấn Escape "
                            "(press_web_key) hoặc bấm đúng nút đóng lớp phủ trước khi thao tác tiếp."
                        )
                    elif is_404_or_403:
                        err_lesson = (
                            f"Kinh nghiệm tránh lỗi 404/403 tại {rt_str}: không tự đoán URL '{instr[:80]}', "
                            "chỉ dùng đường dẫn đã xác minh hoặc tìm qua menu/tìm nhanh."
                        )
                    else:
                        err_txt = " ".join(obs.split())[:200]
                        err_lesson = f"Kinh nghiệm xử lý lỗi trên màn hình {rt_str}: thao tác '{instr[:90]}' gặp trục trặc ({err_txt})."
                    err_target = f"ui_pitfall:{rt_str}" if recorded_app_route else f"route:{rt_str}"
                    err_node = self._upsert_entity_lesson(
                        kind="post_tool_lesson",
                        text=err_lesson,
                        importance=0.82,
                        candidate_refs=default_refs,
                        episodes_by_id=episodes_by_id,
                        reflections_by_id=reflections_by_id,
                        target_entity=err_target,
                        sim_time=sim_time,
                        step_index=step_index,
                    )
                    if err_node is not None:
                        created.append(err_node)
                    self._sync_lesson_to_epistemic_map(
                        routes=routes,
                        lesson_text=err_lesson,
                        source="direct_experience",
                        step_count=step_index,
                        sim_time=sim_time,
                        ok=not is_err,
                        lesson_id=err_node.id if err_node is not None else None,
                    )

        # Kiểm tra thêm phản hồi CSKH bất đồng bộ đến qua observe_atlas_support hoặc observe_urban_inbox
        for raw_obs in observe_texts:
            parsed = self._parse_json_safe(raw_obs)
            for rep in self._extract_unread_atlas_replies(parsed):
                ans_txt = str(rep.get("answer") or rep.get("summary") or rep.get("reply_text") or "").strip()
                if not ans_txt:
                    continue
                routes = _extract_web_routes(ans_txt, rep)
                lesson = f"Bài học từ phản hồi CSKH ({rep.get('ticket_id') or 'Atlas'}): {' '.join(ans_txt.split())[:360]}"
                target = f"route:{routes[0]}" if routes else "channel:evidence_atlas"
                node = self._upsert_entity_lesson(
                    kind="post_tool_lesson",
                    text=lesson,
                    importance=0.88,
                    candidate_refs=default_refs,
                    episodes_by_id=episodes_by_id,
                    reflections_by_id=reflections_by_id,
                    target_entity=target,
                    sim_time=sim_time,
                    step_index=step_index,
                )
                if node is not None:
                    created.append(node)
                self._sync_lesson_to_epistemic_map(
                    routes=routes,
                    lesson_text=lesson,
                    source="support_cskh",
                    step_count=step_index,
                    sim_time=sim_time,
                    ok=True,
                    lesson_id=node.id if node is not None else None,
                )
            inbox = parsed.get("observe_urban_inbox")
            if not isinstance(inbox, dict):
                continue
            replies = inbox.get("support_replies") or inbox.get("unread_messages") or []
            if not isinstance(replies, list):
                continue
            for msg in replies[:5]:
                if not isinstance(msg, dict):
                    continue
                msg_txt = str(msg.get("content") or msg.get("answer") or msg.get("body") or "").strip()
                sender = str(msg.get("sender_name") or msg.get("sender_role") or msg.get("channel") or "").lower()
                if not msg_txt or (
                    "cskh" not in sender
                    and "atlas" not in sender
                    and "hỗ trợ" not in sender
                    and "atl-" not in msg_txt.lower()
                ):
                    continue
                routes = _extract_web_routes(msg_txt, msg)
                target = f"route:{routes[0]}" if routes else "channel:evidence_atlas"
                lesson = f"Bài học từ phản hồi CSKH: {' '.join(msg_txt.split())[:340]}"
                node = self._upsert_entity_lesson(
                    kind="post_tool_lesson",
                    text=lesson,
                    importance=0.88,
                    candidate_refs=default_refs,
                    episodes_by_id=episodes_by_id,
                    reflections_by_id=reflections_by_id,
                    target_entity=target,
                    sim_time=sim_time,
                    step_index=step_index,
                )
                if node is not None:
                    created.append(node)
                self._sync_lesson_to_epistemic_map(
                    routes=routes,
                    lesson_text=lesson,
                    source="support_cskh",
                    step_count=step_index,
                    sim_time=sim_time,
                    ok=True,
                    lesson_id=node.id if node is not None else None,
                )

        # Bắt thêm các app_route thực tế được ghi lại trong new_episodes nếu bước có thao tác công cụ hoặc chứa URL web đầy đủ
        has_tool_activity = bool(tool_outcomes)
        for ep in (new_episodes or []):
            if not isinstance(ep, dict):
                continue
            eid = str(ep.get("id") or "").strip()
            ep_txt = str(ep.get("text") or "").strip()
            if not eid or not ep_txt:
                continue
            if not has_tool_activity and "http://" not in ep_txt and "https://" not in ep_txt:
                continue
            ep_routes = [r for r in _extract_web_routes(ep_txt, None) if r != "/home"]
            for rt in ep_routes:
                if rt in seen_routes_step:
                    continue
                seen_routes_step.add(rt)
                lesson = (
                    f"Kinh nghiệm thao tác phần mềm tại {rt}: đã xác minh màn hình {rt} qua thực hành — "
                    f"lần sau ưu tiên gọi trực tiếp navigate_web_path('{rt}') ({' '.join(ep_txt.split())[:140]})."
                )
                node = self._upsert_entity_lesson(
                    kind="post_tool_lesson",
                    text=lesson,
                    importance=0.84,
                    candidate_refs=[eid],
                    episodes_by_id=episodes_by_id,
                    reflections_by_id=reflections_by_id,
                    target_entity=f"route:{rt}",
                    sim_time=sim_time,
                    step_index=step_index,
                )
                if node is not None:
                    created.append(node)
                self._sync_lesson_to_epistemic_map(
                    routes=[rt],
                    lesson_text=lesson,
                    source="direct_experience",
                    step_count=step_index,
                    sim_time=sim_time,
                    ok=True,
                    lesson_id=node.id if node is not None else None,
                )

        return created

    def _extract_post_chat_reflections(
        self,
        *,
        tool_outcomes: list[dict[str, Any]],
        default_refs: list[str],
        episodes_by_id: dict[str, dict[str, Any]],
        reflections_by_id: dict[str, ReflectionNode],
        sim_time: str,
        step_index: int,
    ) -> list[ReflectionNode]:
        created: list[ReflectionNode] = []
        if not default_refs:
            return created
        for item in tool_outcomes:
            if str(item.get("action_family") or "") != "social_chat" or not bool(item.get("ok", True)):
                continue
            args = item.get("args") if isinstance(item.get("args"), dict) else {}
            instr = str(args.get("instruction") or "")
            obs = str(item.get("observation") or "")
            obs_low = obs.lower()
            is_active_chat = any(
                k in f"{instr.lower()} {obs_low}"
                for k in ("talk_to_nearby", "message_contact", "post_building_chat", "send_urban_message")
            )
            if not is_active_chat or "social_cooldown_active" in obs_low:
                continue
            parsed = self._parse_json_safe(obs)
            peer_id = None
            for container in (
                parsed,
                parsed.get("message_contact") if isinstance(parsed.get("message_contact"), dict) else {},
                parsed.get("talk_to_nearby") if isinstance(parsed.get("talk_to_nearby"), dict) else {},
            ):
                if isinstance(container, dict):
                    if container.get("recipient_id") is not None:
                        peer_id = container.get("recipient_id")
                        break
                    recips = container.get("recipients")
                    if isinstance(recips, list) and recips:
                        peer_id = recips[0]
                        break
            target = f"agent:{peer_id}" if peer_id is not None else "social:group"
            memo = f"Ghi nhận sau trao đổi với {target}: {' '.join(instr.split())[:220]}"
            node = self._upsert_entity_lesson(
                kind="post_chat_memo",
                text=memo,
                importance=0.72,
                candidate_refs=default_refs,
                episodes_by_id=episodes_by_id,
                reflections_by_id=reflections_by_id,
                target_entity=target,
                sim_time=sim_time,
                step_index=step_index,
            )
            if node is not None:
                created.append(node)
        return created

    @staticmethod
    def _strip_duplicate_focal_prefix(text: str) -> str:
        prefix = "Tổng hợp kinh nghiệm vận hành từ các bài học trước:"
        s = " ".join(str(text or "").split())
        while s.startswith(prefix):
            s = s[len(prefix) :].strip()
        return s

    def _deterministic_focal_fallback(
        self,
        *,
        episodes: list[dict[str, Any]],
        active_reflections: list[ReflectionNode],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        depth1_active = [rn for rn in active_reflections if rn.depth >= 1]
        if len(depth1_active) >= 2:
            top_two = depth1_active[-2:]
            t0 = self._strip_duplicate_focal_prefix(top_two[0].text)[:120]
            t1 = self._strip_duplicate_focal_prefix(top_two[1].text)[:120]
            out.append(
                {
                    "text": f"Tổng hợp kinh nghiệm vận hành từ các bài học trước: {t0} Kết hợp cùng: {t1}",
                    "importance": 0.86,
                    "evidence_refs": [top_two[0].id, top_two[1].id],
                    "target_entity": top_two[-1].target_entity or "topic:tong_hop",
                    "supersedes_ref_id": None,
                }
            )
        elif episodes:
            important = sorted(
                episodes,
                key=lambda e: (-float(e.get("importance") or 0.0), -int(e.get("step_index") or 0)),
            )[:2]
            refs = [str(e.get("id")) for e in important if e.get("id")]
            texts = " · ".join(str(e.get("text") or "")[:110] for e in important)
            if refs and texts:
                out.append(
                    {
                        "text": f"Điểm nhấn cần lưu ý trong công việc và sinh hoạt gần đây: {texts}.",
                        "importance": 0.80,
                        "evidence_refs": refs,
                        "target_entity": "topic:trong_tam",
                        "supersedes_ref_id": None,
                    }
                )
        return out

    async def _run_focal_reflection(
        self,
        *,
        episodes_by_id: dict[str, dict[str, Any]],
        all_episodes: list[dict[str, Any]],
        reflections_by_id: dict[str, ReflectionNode],
        sim_time: str,
        step_index: int,
        dispatch_llm: Callable[..., Awaitable[Any]] | None,
        model_name: str | None,
    ) -> list[ReflectionNode]:
        active_refs = [rn for rn in reflections_by_id.values() if not rn.superseded_by]
        recent_eps = all_episodes[-15:]
        raw_insights: list[dict[str, Any]] = []

        if dispatch_llm is not None and model_name:
            ep_lines = [
                {
                    "id": str(ep.get("id") or ""),
                    "step": int(ep.get("step_index") or ep.get("step_count") or 0),
                    "sim_time": str(ep.get("time") or ""),
                    "type": str(ep.get("type") or "observation"),
                    "importance": float(ep.get("importance") or 0.5),
                    "text": str(ep.get("text") or "")[:240],
                }
                for ep in recent_eps
                if ep.get("id")
            ]
            ref_lines = [
                {
                    "id": rn.id,
                    "kind": rn.kind,
                    "depth": rn.depth,
                    "sim_time": rn.sim_time,
                    "target_entity": rn.target_entity,
                    "text": rn.text[:240],
                }
                for rn in active_refs[-10:]
            ]
            # INV-H03 REPLAY_STRICT: chỉ đưa sim_time, tuyệt đối không chèn wall-clock timestamp!
            user_payload = json.dumps(
                {
                    "current_sim_time": sim_time,
                    "current_step": int(step_index),
                    "episodes": ep_lines,
                    "active_reflections": ref_lines,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            try:
                resp = await dispatch_llm(
                    model=model_name,
                    messages=[
                        {"role": "system", "content": FOCAL_REFLECTION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_payload},
                    ],
                    stream=False,
                )
                content = ""
                if getattr(resp, "choices", None):
                    msg = getattr(resp.choices[0], "message", None)
                    content = str(getattr(msg, "content", "") or "").strip()
                parsed_json = extract_json(content) if content else None
                if isinstance(parsed_json, dict) and isinstance(parsed_json.get("insights"), list):
                    raw_insights = [
                        it for it in parsed_json["insights"] if isinstance(it, dict)
                    ][:2]
            except Exception as exc:
                logger.warning("Agent %s: focal reflection LLM failed, using structured fallback: %s", self.agent_id, exc)

        if not raw_insights:
            raw_insights = self._deterministic_focal_fallback(
                episodes=recent_eps,
                active_reflections=active_refs,
            )

        created: list[ReflectionNode] = []
        for ins in raw_insights[:2]:
            c_refs = ins.get("evidence_refs")
            cand_refs = [str(r) for r in c_refs] if isinstance(c_refs, list) else []
            sup_id = str(ins.get("supersedes_ref_id") or "").strip() or None
            if (not self.allow_supersession) or (sup_id and sup_id not in reflections_by_id):
                sup_id = None
            node = self.store.append_validated_node(
                kind="focal_insight",
                text=str(ins.get("text") or ""),
                importance=float(ins.get("importance") or 0.82),
                candidate_refs=cand_refs,
                episodes_by_id=episodes_by_id,
                reflections_by_id=reflections_by_id,
                target_entity=str(ins.get("target_entity") or "topic:focal"),
                sim_time=sim_time,
                step_index=step_index,
                supersedes_ref_id=sup_id,
            )
            if node is not None:
                created.append(node)
        return created

    def _append_shift_notes(self, created_nodes: list[ReflectionNode]) -> None:
        """Ghi nhận ngắn gọn các bài học vận hành/CSKH mới tạo vào `notes/shift_notes.md`."""
        worthy = [
            rn
            for rn in created_nodes
            if rn.kind in {"post_tool_lesson", "focal_insight"} and str(rn.text or "").strip()
        ]
        if not worthy:
            return
        notes_path = self.root / "notes" / "shift_notes.md"
        notes_path.parent.mkdir(parents=True, exist_ok=True)
        existing = notes_path.read_text(encoding="utf-8", errors="replace") if notes_path.is_file() else ""
        if not existing.strip():
            existing = "# Sổ tay Tự học & Kinh nghiệm Trong ca\n\n"
        existing_lines = {ln.strip() for ln in existing.splitlines() if ln.strip()}
        new_lines: list[str] = []
        for rn in worthy:
            clean = self._strip_duplicate_focal_prefix(rn.text)[:260]
            if not clean or clean.startswith("{"):
                continue
            bullet = f"- [Bước #{rn.step_index} · {rn.target_entity}] {clean}"
            if bullet not in existing_lines and clean[:80] not in existing:
                new_lines.append(bullet)
                existing_lines.add(bullet)
        if new_lines:
            updated = existing.rstrip() + "\n" + "\n".join(new_lines) + "\n"
            atomic_write_text(notes_path, updated)

    def project_reflections_to_memory_md(self) -> None:
        """Chiếu tối đa 5 bài học/đúc kết quan trọng nhất vào ``MEMORY.md`` trong giới hạn ký tự."""
        memory_md_path = self.root / "MEMORY.md"
        if not memory_md_path.is_file():
            return
        active = [
            rn
            for rn in self.store.active_nodes()
            if rn.depth >= 1 and float(rn.importance) >= 0.70
        ]
        if not active:
            return
        active.sort(
            key=lambda n: (-int(n.depth >= 2), -float(n.importance), -int(n.step_index), n.id)
        )
        top_refs = active[:5]
        section_header = "## Key Lessons And Reflections"
        lines = [section_header]
        for rn in top_refs:
            clean_txt = self._strip_duplicate_focal_prefix(rn.text)
            if not clean_txt or clean_txt.startswith("{"):
                continue
            steps_label = (
                f" [bước #{','.join(str(s) for s in rn.evidence_steps[:3])}]"
                if rn.evidence_steps
                else ""
            )
            lines.append(f"- [Tầng {rn.depth}{steps_label}] {clean_txt[:260]}")
        if len(lines) == 1:
            return
        new_block = "\n".join(lines).strip()

        raw_md = memory_md_path.read_text(encoding="utf-8")
        if section_header in raw_md:
            head = raw_md.split(section_header, 1)[0].rstrip()
        else:
            head = raw_md.rstrip()
        budget_head = max(400, self.max_memory_chars - len(new_block) - 40)
        if len(head) > budget_head:
            head = head[:budget_head].rstrip()
        combined = f"{head}\n\n{new_block}\n"
        if len(combined) > self.max_memory_chars:
            combined = combined[: self.max_memory_chars].rstrip() + "\n"
        atomic_write_text(memory_md_path, combined)

    async def after_step_reflect(
        self,
        *,
        all_episodes: list[dict[str, Any]],
        new_episodes: list[dict[str, Any]],
        tool_outcomes: list[dict[str, Any]],
        observe_texts: list[str] | None = None,
        sim_time: str = "",
        step_index: int = 0,
        dispatch_llm: Callable[..., Awaitable[Any]] | None = None,
        model_name: str | None = None,
    ) -> list[ReflectionNode]:
        """Chạy 3 bộ kích hoạt phản tư sau mỗi step và chiếu kết quả vào ``MEMORY.md``."""
        self.store.ensure()
        episodes_by_id = {
            str(ep["id"]): ep
            for ep in all_episodes
            if isinstance(ep, dict) and ep.get("id")
        }
        reflections_by_id = {rn.id: rn for rn in self.store.load_nodes()}

        default_refs = [
            str(ep["id"]) for ep in new_episodes if isinstance(ep, dict) and ep.get("id")
        ]
        if not default_refs and all_episodes:
            last_id = str(all_episodes[-1].get("id") or "")
            if last_id:
                default_refs = [last_id]

        created: list[ReflectionNode] = []
        created.extend(
            self._extract_post_tool_lessons(
                tool_outcomes=tool_outcomes,
                observe_texts=observe_texts or [],
                default_refs=default_refs,
                episodes_by_id=episodes_by_id,
                reflections_by_id=reflections_by_id,
                sim_time=sim_time,
                step_index=step_index,
                new_episodes=new_episodes,
            )
        )
        created.extend(
            self._extract_post_chat_reflections(
                tool_outcomes=tool_outcomes,
                default_refs=default_refs,
                episodes_by_id=episodes_by_id,
                reflections_by_id=reflections_by_id,
                sim_time=sim_time,
                step_index=step_index,
            )
        )

        state = self.store.read_state()
        seen_ep_ids = set(state.get("processed_episode_ids") or [])
        added_imp = 0.0
        for ep in new_episodes:
            eid = str(ep.get("id") or "")
            if eid and eid not in seen_ep_ids:
                seen_ep_ids.add(eid)
                try:
                    added_imp += max(0.0, min(1.0, float(ep.get("importance") or 0.5)))
                except (TypeError, ValueError):
                    added_imp += 0.5
        acc_imp = float(state.get("accumulated_importance") or 0.0) + added_imp
        state["processed_episode_ids"] = sorted(seen_ep_ids)[-500:]
        state["accumulated_importance"] = round(acc_imp, 4)

        should_focal = acc_imp >= self.importance_threshold and bool(all_episodes)
        if should_focal:
            state["accumulated_importance"] = 0.0
            state["last_reflection_step"] = int(step_index or 0)
            self.store.write_state(state)
            created.extend(
                await self._run_focal_reflection(
                    episodes_by_id=episodes_by_id,
                    all_episodes=all_episodes,
                    reflections_by_id=reflections_by_id,
                    sim_time=sim_time,
                    step_index=step_index,
                    dispatch_llm=dispatch_llm,
                    model_name=model_name,
                )
            )
        else:
            self.store.write_state(state)

        if created:
            self.project_reflections_to_memory_md()
            self._append_shift_notes(created)
        return created
