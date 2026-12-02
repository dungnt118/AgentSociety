"""Personal Epistemic & Spatial Map (Bất đối xứng Tri thức — Gate G1).

Kế thừa ``SpatialMemory`` của Smallville và mở rộng cho Thành phố Mở:
- Mỗi tác tử lưu riêng tri thức về không gian (``spatial_zones``), màn hình phần mềm
  (``web_routes``), kênh hỗ trợ/API (``external_channels``), và quy trình nghiệp vụ
  (``procedures``) tại ``workspace/state/epistemic_map.json``.
- Tác tử KHÔNG được tự ý giả định biết một màn hình/quy trình ở trạng thái ``unknown``;
  chỉ khi trải nghiệm trực tiếp hoặc học từ đồng nghiệp/CSKH thì trạng thái mới chuyển
  ``unknown -> learned -> mastered``.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from agentsociety2.storage.workspace_state import atomic_write_text

EPISTEMIC_MAP_REL = "state/epistemic_map.json"

KnowledgeStatus = Literal["unknown", "learned", "mastered"]
KnowledgeSource = Literal[
    "initial_profile",
    "direct_experience",
    "colleague",
    "support_cskh",
    "rumor",
]

_FULL_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
_RAW_REL_PATH_RE = re.compile(
    r"(?<![a-zA-Z0-9À-ỹ_./:])(/[a-z][a-z0-9_-]{2,30}(?:/[a-z0-9_-]{1,30}){0,4})(?![a-zA-Z0-9À-ỹ])"
)
_STATIC_ASSET_EXTS = (
    ".js",
    ".css",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".ico",
    ".woff",
    ".woff2",
    ".map",
)


def _normalize_web_route(raw_path: str) -> str | None:
    clean = str(raw_path or "").strip().split("?", 1)[0].split("#", 1)[0].strip()
    if not clean:
        return None
    clean = "/" + clean.strip("/")
    if not clean or clean == "/" or len(clean) > 60:
        return None
    low = clean.lower()
    if (
        "login" in low
        or "error-404" in low
        or "/pages/errors/" in low
        or low.endswith(_STATIC_ASSET_EXTS)
    ):
        return None
    return clean


def _extract_web_routes(
    obs_text: str,
    parsed_obs: dict[str, Any] | None = None,
) -> list[str]:
    """Trích xuất đường dẫn màn hình Web hợp lệ, tránh rò rỉ link DOM chưa từng truy cập."""
    seen: set[str] = set()
    routes: list[str] = []
    structured_found = False

    def _add(candidate: str) -> bool:
        norm = _normalize_web_route(candidate)
        if norm and norm not in seen:
            seen.add(norm)
            routes.append(norm)
            return True
        return norm is not None

    _SKIP_DOM_KEYS = frozenset(
        {"snapshot", "elements", "links", "interactive_elements", "dom", "accessibility_tree"}
    )
    _URL_KEYS = frozenset({"url", "current_url", "path", "route", "pathname"})

    def _walk(node: Any) -> None:
        nonlocal structured_found
        if isinstance(node, dict):
            for k, v in node.items():
                k_low = str(k).lower()
                if k_low in _SKIP_DOM_KEYS:
                    continue
                if k_low in _URL_KEYS and isinstance(v, str) and ("://" in v or v.startswith("/")):
                    p = urlparse(v).path if "://" in v else v
                    if _add(p):
                        structured_found = True
                elif k_low == "screen_digest" and isinstance(v, str):
                    m_url = re.search(r"(?:^|\|\s*)URL=([^\s|]+)", v)
                    if m_url:
                        raw_u = m_url.group(1).strip()
                        p = urlparse(raw_u).path if "://" in raw_u else raw_u
                        if _add(p):
                            structured_found = True
                else:
                    _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    if parsed_obs:
        _walk(parsed_obs)
        if structured_found:
            return routes

    for full_url in _FULL_URL_RE.findall(obs_text or ""):
        _add(urlparse(full_url).path)

    cleaned_for_rel = _FULL_URL_RE.sub(" ", obs_text or "")
    for rel in _RAW_REL_PATH_RE.findall(cleaned_for_rel):
        _add(rel)

    return routes


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class KnowledgeEntry(BaseModel):
    """Một đơn vị hiểu biết cá nhân của tác tử."""

    key: str
    label: str
    status: KnowledgeStatus = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source: KnowledgeSource = "initial_profile"
    learned_at_step: int | None = None
    updated_at: str = ""
    verified_lesson_ids: list[str] = Field(default_factory=list)


class PersonalEpistemicMap(BaseModel):
    """Bản đồ tri thức 2 nhánh (Không gian vật lý + Phần mềm/Quy trình) của từng tác tử."""

    schema_version: int = 1
    spatial_zones: dict[str, KnowledgeEntry] = Field(default_factory=dict)
    web_routes: dict[str, KnowledgeEntry] = Field(default_factory=dict)
    external_channels: dict[str, KnowledgeEntry] = Field(default_factory=dict)
    procedures: dict[str, KnowledgeEntry] = Field(default_factory=dict)
    history: list[dict[str, Any]] = Field(default_factory=list)

    @classmethod
    def from_seed(
        cls,
        seed_dict: dict[str, Any] | None = None,
        *,
        home_zone: str = "",
    ) -> PersonalEpistemicMap:
        """Khởi tạo bản đồ tri thức từ cấu hình hạt giống hồ sơ."""
        now_iso = _utcnow_iso()
        seed = seed_dict if isinstance(seed_dict, dict) else {}
        emap = cls()

        if home_zone:
            emap.spatial_zones[home_zone] = KnowledgeEntry(
                key=home_zone,
                label=home_zone,
                status="mastered",
                confidence=0.95,
                source="initial_profile",
                learned_at_step=0,
                updated_at=now_iso,
            )

        def _ingest_bucket(bucket_name: str, target_map: dict[str, KnowledgeEntry]) -> None:
            raw_bucket = seed.get(bucket_name)
            if isinstance(raw_bucket, dict):
                for raw_key, val in raw_bucket.items():
                    k = str(raw_key or "").strip()
                    if not k:
                        continue
                    if isinstance(val, dict):
                        st = str(val.get("status") or "unknown").lower()
                        status: KnowledgeStatus = (
                            st if st in {"unknown", "learned", "mastered"} else "unknown"
                        )  # type: ignore[assignment]
                        conf = float(
                            val.get("confidence")
                            if val.get("confidence") is not None
                            else (0.9 if status == "mastered" else (0.65 if status == "learned" else 0.0))
                        )
                        label = str(val.get("label") or k)
                        src = str(val.get("source") or "initial_profile")
                        source: KnowledgeSource = (
                            src
                            if src in {"initial_profile", "direct_experience", "colleague", "support_cskh", "rumor"}
                            else "initial_profile"
                        )  # type: ignore[assignment]
                    else:
                        status = "mastered" if bool(val) else "unknown"
                        conf = 0.9 if status == "mastered" else 0.0
                        label = k
                        source = "initial_profile"
                    target_map[k] = KnowledgeEntry(
                        key=k,
                        label=label,
                        status=status,
                        confidence=round(max(0.0, min(1.0, conf)), 3),
                        source=source,
                        learned_at_step=0 if status != "unknown" else None,
                        updated_at=now_iso,
                    )
            elif isinstance(raw_bucket, list):
                for item in raw_bucket:
                    k = str(item or "").strip()
                    if k:
                        target_map[k] = KnowledgeEntry(
                            key=k,
                            label=k,
                            status="mastered",
                            confidence=0.9,
                            source="initial_profile",
                            learned_at_step=0,
                            updated_at=now_iso,
                        )

        _ingest_bucket("spatial_zones", emap.spatial_zones)
        _ingest_bucket("web_routes", emap.web_routes)
        _ingest_bucket("external_channels", emap.external_channels)
        _ingest_bucket("procedures", emap.procedures)
        return emap

    @classmethod
    def load(cls, workspace_root: Path) -> PersonalEpistemicMap | None:
        """Đọc ``workspace/state/epistemic_map.json``."""
        path = Path(workspace_root) / EPISTEMIC_MAP_REL
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return cls.model_validate(data)
        except Exception:
            return None
        return None

    def save(self, workspace_root: Path) -> None:
        """Lưu nguyên tử ``workspace/state/epistemic_map.json``."""
        path = Path(workspace_root) / EPISTEMIC_MAP_REL
        atomic_write_text(
            path,
            json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True),
        )

    def _upsert_entry(
        self,
        bucket: dict[str, KnowledgeEntry],
        category: str,
        *,
        key: str,
        label: str | None = None,
        status: KnowledgeStatus,
        confidence: float,
        source: KnowledgeSource,
        step_count: int,
        sim_time: str,
        summary_vi: str,
        lesson_id: str | None = None,
    ) -> dict[str, Any] | None:
        clean_key = str(key or "").strip()
        if not clean_key:
            return None
        rank = {"unknown": 0, "learned": 1, "mastered": 2}
        prev = bucket.get(clean_key)
        prev_status = prev.status if prev else "unknown"
        if prev is not None and rank[status] < rank[prev.status]:
            return None
        changed = (prev is None and status != "unknown") or (
            prev is not None and status != prev.status
        )
        now_iso = _utcnow_iso()
        prev_lessons = list(prev.verified_lesson_ids) if prev is not None else []
        clean_lid = str(lesson_id or "").strip()
        new_lesson_added = bool(clean_lid and clean_lid not in prev_lessons)
        if new_lesson_added:
            prev_lessons.append(clean_lid)
            if len(prev_lessons) > 8:
                prev_lessons = prev_lessons[-8:]
        base_conf = max(prev.confidence if prev else 0.0, min(1.0, confidence))
        if prev is not None and prev.status == "learned" and (new_lesson_added or confidence >= 0.82):
            base_conf = min(0.95, base_conf + 0.06)
        new_conf = round(base_conf, 3)
        bucket[clean_key] = KnowledgeEntry(
            key=clean_key,
            label=str(label or (prev.label if prev else clean_key)),
            status=status,
            confidence=new_conf,
            source=source if (changed or prev is None) else prev.source,
            learned_at_step=(
                prev.learned_at_step
                if prev is not None and prev.learned_at_step is not None
                else step_count
            ),
            updated_at=now_iso,
            verified_lesson_ids=prev_lessons,
        )
        if not changed:
            return {"updated_confidence": new_conf, "key": clean_key} if new_lesson_added else None
        event = {
            "step": int(step_count),
            "sim_time": sim_time,
            "category": category,
            "key": clean_key,
            "label": bucket[clean_key].label,
            "from_status": prev_status,
            "to_status": status,
            "source": source,
            "summary_vi": summary_vi[:260],
        }
        self.history.append(event)
        if len(self.history) > 120:
            self.history = self.history[-120:]
        return event

    def record_experience_from_tool_outcome(
        self,
        action: str,
        args: dict[str, Any],
        obs_text: str,
        *,
        ok: bool,
        step_count: int,
        sim_time: str = "",
    ) -> list[dict[str, Any]]:
        """Cập nhật tri thức từ kết quả gọi công cụ môi trường (không hardcode domain)."""
        if action != "ask_env":
            return []
        events: list[dict[str, Any]] = []
        instr = str(args.get("instruction") or "")
        ctx = args.get("ctx") if isinstance(args.get("ctx"), dict) else {}
        ctx_txt = json.dumps(ctx, ensure_ascii=False) if ctx else ""
        text_all = f"{instr}\n{ctx_txt}\n{obs_text}"
        text_lower = text_all.lower()

        parsed_obs: dict[str, Any] = {}
        raw_strip = str(obs_text or "").strip()
        if raw_strip.startswith("{"):
            try:
                cand = json.loads(raw_strip)
                if isinstance(cand, dict):
                    parsed_obs = cand
            except ValueError:
                pass

        # 1. Cập nhật vùng không gian đang hiện diện hoặc mới di chuyển tới
        inbox = parsed_obs.get("observe_urban_inbox")
        if isinstance(inbox, dict) and inbox.get("current_zone"):
            cur_z = str(inbox["current_zone"]).strip()
            ev = self._upsert_entry(
                self.spatial_zones,
                "spatial_zone",
                key=cur_z,
                status="mastered",
                confidence=0.9,
                source="direct_experience",
                step_count=step_count,
                sim_time=sim_time,
                summary_vi=f"Đã có mặt trực tiếp tại khu vực {cur_z}.",
            )
            if ev:
                events.append(ev)

        if "move_to_zone" in text_lower and ok:
            m_zone = re.search(r"zone_key\s*=\s*['\"]([^'\"]+)['\"]", text_all)
            if m_zone:
                ev = self._upsert_entry(
                    self.spatial_zones,
                    "spatial_zone",
                    key=m_zone.group(1).strip(),
                    status="mastered",
                    confidence=0.9,
                    source="direct_experience",
                    step_count=step_count,
                    sim_time=sim_time,
                    summary_vi=f"Đã tự di chuyển đến khu vực {m_zone.group(1).strip()}.",
                )
                if ev:
                    events.append(ev)

        # 2. Cập nhật màn hình WebApp khi thao tác thành công (trừ trang login)
        is_web_op = any(
            tok in text_lower
            for tok in (
                "navigate_web_path",
                "observe_web_app",
                "click_web_text",
                "click_web_element",
                "fill_web_input",
                "select_web_option",
            )
        )
        if is_web_op and ok and "error" not in text_lower[:120]:
            for clean_route in _extract_web_routes(obs_text, parsed_obs):
                ev = self._upsert_entry(
                    self.web_routes,
                    "web_route",
                    key=clean_route,
                    status="mastered",
                    confidence=0.88,
                    source="direct_experience",
                    step_count=step_count,
                    sim_time=sim_time,
                    summary_vi=f"Đã tự mở và thao tác thành công tại màn hình {clean_route}.",
                )
                if ev:
                    events.append(ev)

        # 3. Cập nhật kiến thức nhận được từ CSKH / Kênh bên ngoài
        is_support_op = any(
            tok in text_lower
            for tok in ("ask_atlas_support", "call_channel", "ask_support")
        )
        if is_support_op and ok:
            channel_key = str(ctx.get("channel_key") or "support_channel").strip()
            self._upsert_entry(
                self.external_channels,
                "external_channel",
                key=channel_key,
                status="learned",
                confidence=0.82,
                source="support_cskh",
                step_count=step_count,
                sim_time=sim_time,
                summary_vi=f"Đã nhận phản hồi hướng dẫn từ kênh {channel_key}.",
            )
            # Nếu câu trả lời có gợi ý đường dẫn hoặc nhắc tới quy trình đang chưa biết -> chuyển sang learned
            for clean_route in _extract_web_routes(obs_text, parsed_obs):
                ev = self._upsert_entry(
                    self.web_routes,
                    "web_route",
                    key=clean_route,
                    status="learned",
                    confidence=0.72,
                    source="support_cskh",
                    step_count=step_count,
                    sim_time=sim_time,
                    summary_vi=f"Học được đường dẫn {clean_route} qua hướng dẫn từ kênh hỗ trợ.",
                )
                if ev:
                    events.append(ev)
            for p_key, p_entry in list(self.procedures.items()):
                if p_entry.status == "unknown":
                    key_tokens = [tok for tok in re.split(r"[\s_/-]+", p_entry.label.lower()) if len(tok) >= 3]
                    if key_tokens and any(tok in text_lower for tok in key_tokens):
                        ev = self._upsert_entry(
                            self.procedures,
                            "procedure",
                            key=p_key,
                            label=p_entry.label,
                            status="learned",
                            confidence=0.75,
                            source="support_cskh",
                            step_count=step_count,
                            sim_time=sim_time,
                            summary_vi=f"Học được quy trình '{p_entry.label}' từ kênh hỗ trợ.",
                        )
                        if ev:
                            events.append(ev)

        # 4. Cập nhật kiến thức học từ tin nhắn đồng nghiệp / hàng xóm
        if isinstance(inbox, dict):
            unread = inbox.get("unread_messages")
            if isinstance(unread, list) and unread:
                joined_msg = " ".join(
                    str(m.get("content") or m.get("body") or "")
                    for m in unread
                    if isinstance(m, dict)
                ).lower()
                if joined_msg:
                    for p_key, p_entry in list(self.procedures.items()):
                        if p_entry.status == "unknown":
                            tokens = [t for t in re.split(r"[\s_/-]+", p_entry.label.lower()) if len(t) >= 3]
                            if tokens and any(tok in joined_msg for tok in tokens):
                                ev = self._upsert_entry(
                                    self.procedures,
                                    "procedure",
                                    key=p_key,
                                    label=p_entry.label,
                                    status="learned",
                                    confidence=0.68,
                                    source="colleague",
                                    step_count=step_count,
                                    sim_time=sim_time,
                                    summary_vi=f"Nghe/học được quy trình '{p_entry.label}' từ trao đổi nội bộ.",
                                )
                                if ev:
                                    events.append(ev)

        return events

    def counts_summary(self) -> dict[str, int]:
        all_entries = [
            *self.spatial_zones.values(),
            *self.web_routes.values(),
            *self.external_channels.values(),
            *self.procedures.values(),
        ]
        return {
            "mastered": sum(1 for e in all_entries if e.status == "mastered"),
            "learned": sum(1 for e in all_entries if e.status == "learned"),
            "unknown": sum(1 for e in all_entries if e.status == "unknown"),
        }

    def render_epistemic_summary(self) -> dict[str, Any]:
        """Xuất bản tóm tắt ngắn gọn để chèn vào ``<agent>`` (chống thần giao cách cảm)."""
        mastered_routes = sorted(
            f"{k} — {v.label}" for k, v in self.web_routes.items() if v.status == "mastered"
        )
        learned_routes = sorted(
            f"{k} — {v.label} (confidence={v.confidence:.2f})"
            for k, v in self.web_routes.items()
            if v.status == "learned"
        )
        # Anti-telepathy: tuyệt đối KHÔNG rò rỉ đường dẫn `k` cho các màn hình chưa biết (unknown)
        unknown_routes = sorted(
            f"{v.label} (chưa biết đường dẫn/menu)"
            for v in self.web_routes.values()
            if v.status == "unknown"
        )

        mastered_procs = sorted(v.label for v in self.procedures.values() if v.status == "mastered")
        learned_procs = sorted(
            f"{v.label} (confidence={v.confidence:.2f})"
            for v in self.procedures.values()
            if v.status == "learned"
        )
        unknown_procs = sorted(v.label for v in self.procedures.values() if v.status == "unknown")

        known_zones = sorted(k for k, v in self.spatial_zones.items() if v.status != "unknown")
        unknown_zones = sorted(k for k, v in self.spatial_zones.items() if v.status == "unknown")

        if (
            len(mastered_routes) == 0
            and len(learned_routes) == 0
            and len(learned_procs) == 0
            and (len(unknown_routes) > 0 or len(unknown_procs) > 0)
        ):
            rule_text = (
                "BẤT ĐỐI XỨNG TRI THỨC (NGƯỜI MỚI): Bạn CHƯA thuộc đường dẫn hay vị trí menu của "
                "các nghiệp vụ đang ở nhóm unknown. Trước khi tự bấm mò dễ nhầm màn hình, hãy chủ "
                "động hỏi kênh hỗ trợ CSKH hoặc đồng nghiệp để học đúng đường dẫn và quy trình, "
                "sau đó mới quay lại thao tác Web."
            )
        elif len(mastered_routes) > 0 and len(unknown_routes) == 0:
            rule_text = (
                "BẤT ĐỐI XỨNG TRI THỨC (KỲ CỰU): Bạn ĐÃ nắm chắc các đường dẫn thật trong "
                "mastered_web_routes và quy trình trong mastered_procedures — hãy gọi trực tiếp "
                "navigate_web_path tới đúng đường dẫn đã thuộc để hoàn thành công việc ngay, "
                "KHÔNG hỏi lại CSKH về đường dẫn/quy trình đã biết."
            )
        else:
            rule_text = (
                "BẤT ĐỐI XỨNG TRI THỨC: Với mục đã có trong mastered/learned hoặc đã có bài học trong "
                "recalled_actionable_lessons (confidence >= 0.65), hãy TỰ ÁP DỤNG và thao tác trực tiếp "
                "trên phần mềm trước (KHÔNG hỏi lặp lại CSKH câu hỏi tương tự). Chỉ hỏi CSKH hoặc đồng nghiệp "
                "nếu đầu việc thực sự thuộc nhóm unknown hoặc gặp lỗi mới khác bài học cũ."
            )

        return {
            "known_zones": known_zones,
            "unknown_zones": unknown_zones,
            "mastered_web_routes": mastered_routes,
            "learned_web_routes": learned_routes,
            "unknown_web_routes": unknown_routes,
            "mastered_procedures": mastered_procs,
            "learned_procedures": learned_procs,
            "unknown_procedures": unknown_procs,
            "epistemic_rule": rule_text,
        }
