"""Social Fabric Environment: Relationships, 3 Channels (Co-located / Contact / Building Chat), Top-5 Digest & InformationItem Diffusion (WI-G1)."""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    effective_caller_agent_id,
)
from agentsociety2.env import EnvBase, tool
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

_STATE_REL = "state/ENV_STATE.json"
_BLOCKED_LIFE_STATES = frozenset({"HOSPITALIZED", "INCAPACITATED"})

_WARM_TONE_TOKENS = (
    "cảm ơn",
    "cám ơn",
    "giúp",
    "hỗ trợ",
    "vui",
    "ổn",
    "tốt",
    "chào",
    "mời",
    "cà phê",
    "uống nước",
    "nghỉ ngơi",
    "yên tâm",
    "chu đáo",
    "nhiệt tình",
    "rõ rồi",
    "xong ngay",
)
_HARSH_OR_ANXIOUS_TOKENS = (
    "bực",
    "khó chịu",
    "tức",
    "chậm",
    "quá tải",
    "lỗi",
    "hỏng",
    "nguy",
    "khẩn",
    "vỡ",
    "kẹt",
    "phàn nàn",
    "khiếu nại",
    "mất nước",
    "mất điện",
    "cháy",
    "ngập",
    "không được",
    "thất vọng",
    "vô trách nhiệm",
)
_PROMISE_TOKENS = (
    "sẽ ",
    "hứa",
    "lát nữa",
    "chút nữa",
    "tý nữa",
    "ngày mai",
    "để tôi",
    "để em",
    "để anh",
    "để chị",
    "xử lý ngay",
    "kiểm tra ngay",
    "gửi lại sau",
)


def _derive_seed_int(*parts: Any) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _analyze_social_tone(text: str, author_stress: float = 0.25) -> tuple[float, float, bool]:
    """Ước lượng sắc thái xã hội (-1..+1), tín hiệu lo âu (0..1) và phát hiện lời hứa."""
    low = f" {' '.join(str(text or '').lower().split())} "
    warm_hits = sum(1 for tok in _WARM_TONE_TOKENS if tok in low)
    harsh_hits = sum(1 for tok in _HARSH_OR_ANXIOUS_TOKENS if tok in low)
    excl = min(3, low.count("!"))
    valence = _clamp((warm_hits * 0.28) - (harsh_hits * 0.30) - (0.08 * excl if harsh_hits else 0.0), -1.0, 1.0)
    anxiety_signal = _clamp(
        harsh_hits * 0.24 + 0.12 * excl + max(0.0, float(author_stress) - 0.50) * 0.45,
        0.0,
        1.0,
    )
    has_promise = any(tok in low for tok in _PROMISE_TOKENS) and ("?" not in low or "sẽ " in low or "hứa" in low)
    return round(valence, 3), round(anxiety_signal, 3), has_promise


def _token_jaccard(a: str, b: str) -> float:
    ta = {w.strip(".,!?:;\"'()[]{}") for w in str(a or "").lower().split() if w.strip()}
    tb = {w.strip(".,!?:;\"'()[]{}") for w in str(b or "").lower().split() if w.strip()}
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(1, len(ta | tb))


class SocialFabricEnv(EnvBase):
    """Đồ thị quan hệ, 3 kênh giao tiếp xã hội và lan truyền InformationItem có truy vết nguồn (DEC-V3-09=OPT-09-A)."""

    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {
            "observe_social_feed",
            "talk_to_nearby",
            "message_contact",
            "post_building_chat",
            "read_building_chat",
            "share_information_item",
            "socialize_mundane",
        }
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("known_items_count", "INTEGER"),
        ColumnDef("unread_group_posts", "INTEGER"),
        ColumnDef("relationships_count", "INTEGER"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_information_items", "INTEGER"),
        ColumnDef("total_group_posts", "INTEGER"),
        ColumnDef("total_direct_social_messages", "INTEGER"),
    ]
    STEP_PHASE_ORDER = 40

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Môi trường mạng xã hội khu đô thị gồm đồ thị quan hệ (hộ, hàng xóm, đồng nghiệp), "
            "3 kênh giao tiếp (gặp trực tiếp đồng vị trí, nhắn/gọi danh bạ, nhóm chat tòa nhà với digest top-5) "
            "và lan truyền InformationItem truy vết được nguồn gốc."
        )

    def __init__(
        self,
        personas: list[dict[str, Any]] | None = None,
        zones: list[dict[str, Any]] | None = None,
        psych_map: dict[str, dict[str, Any]] | dict[int, dict[str, Any]] | None = None,
        social_household_map: dict[str, dict[str, Any]] | dict[int, dict[str, Any]] | None = None,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        run_seed: int = 42,
        social_cooldown_minutes: int = 30,
        broken_promise_expiry_ticks: int = 3,
        broken_promise_trust_penalty: float = 0.14,
        rumor_drift_min_hop: int = 2,
        rumor_drift_intensity: float = 1.0,
        emotional_contagion_scale: float = 1.0,
        mundane_chat_affinity: float = 1.0,
        **_: Any,
    ) -> None:
        super().__init__()
        self._social_cooldown_minutes = max(0, int(social_cooldown_minutes or 0))
        self._broken_promise_expiry_ticks = max(1, min(12, int(broken_promise_expiry_ticks if broken_promise_expiry_ticks is not None else 3)))
        self._broken_promise_trust_penalty = max(0.0, min(0.5, float(broken_promise_trust_penalty if broken_promise_trust_penalty is not None else 0.14)))
        self._rumor_drift_min_hop = max(1, min(5, int(rumor_drift_min_hop if rumor_drift_min_hop is not None else 2)))
        self._rumor_drift_intensity = max(0.0, min(2.0, float(rumor_drift_intensity if rumor_drift_intensity is not None else 1.0)))
        self._emotional_contagion_scale = max(0.0, min(2.5, float(emotional_contagion_scale if emotional_contagion_scale is not None else 1.0)))
        self._mundane_chat_affinity = max(0.0, min(2.0, float(mundane_chat_affinity if mundane_chat_affinity is not None else 1.0)))
        self._personas: dict[int, dict[str, Any]] = {
            int(p["agent_id"]): dict(p)
            for p in (personas or [])
            if p.get("agent_id") is not None
        }
        self._zones: dict[str, dict[str, Any]] = {
            str(z["zone_key"]): dict(z)
            for z in (zones or [])
            if z.get("zone_key")
        }
        self._psych: dict[int, dict[str, Any]] = {
            int(k): dict(v)
            for k, v in (psych_map or {}).items()
            if isinstance(v, dict)
        }
        self._social_cfg: dict[int, dict[str, Any]] = {
            int(k): dict(v)
            for k, v in (social_household_map or {}).items()
            if isinstance(v, dict)
        }
        self._events_log_path = Path(events_log_path) if events_log_path else None
        self._run_dir: Path | None = (
            Path(run_dir)
            if run_dir
            else (self._events_log_path.parent if self._events_log_path else None)
        )
        self._run_seed = int(run_seed or 42)
        self._step_idx = 0
        self._next_item_seq = 1
        self._next_post_seq = 1
        self._next_dm_seq = 1

        self._relationships: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._groups: dict[str, dict[str, Any]] = {}
        self._group_posts: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._group_read_cursor: dict[int, dict[str, int]] = defaultdict(dict)
        self._direct_messages: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._info_items: dict[str, dict[str, Any]] = {}
        self._agent_locations_override: dict[int, dict[str, Any]] = {}
        self._pair_last_contact: dict[str, dict[str, Any]] = {}
        self._pending_social_commitments: list[dict[str, Any]] = []
        self._step_contagion_buffer: dict[int, dict[str, Any]] = {}
        self._emotional_contagion_count: int = 0
        self._rumor_drift_count: int = 0
        self._mundane_chats_count: int = 0

        self._build_initial_graph_and_groups()

    def _pair_key(self, sender_id: int, recipient_id: int) -> str:
        return f"{int(sender_id)}->{int(recipient_id)}"

    def _check_social_cooldown(self, sender_id: int, recipient_id: int) -> dict[str, Any] | None:
        if self._social_cooldown_minutes <= 0:
            return None
        key = self._pair_key(sender_id, recipient_id)
        rec = self._pair_last_contact.get(key)
        if not rec:
            return None
        # Nếu người nhận vừa nhắn lại sau lần gửi trước -> mở khóa tự nhiên cho hội thoại 2 chiều
        rev = self._pair_last_contact.get(self._pair_key(recipient_id, sender_id))
        if rev and int(rev.get("dm_seq") or 0) > int(rec.get("dm_seq") or 0):
            return None

        cur_t = getattr(self, "t", None)
        last_iso = str(rec.get("sim_time") or "").strip()
        if isinstance(cur_t, datetime) and last_iso:
            try:
                prev_t = datetime.fromisoformat(last_iso)
                cur_cmp = cur_t if cur_t.tzinfo else cur_t.replace(tzinfo=prev_t.tzinfo)
                prev_cmp = prev_t if prev_t.tzinfo else prev_t.replace(tzinfo=cur_cmp.tzinfo)
                elapsed_min = (cur_cmp - prev_cmp).total_seconds() / 60.0
                if elapsed_min < float(self._social_cooldown_minutes):
                    wait_left = max(1, int(round(self._social_cooldown_minutes - elapsed_min)))
                    return {
                        "ok": False,
                        "code": "SOCIAL_COOLDOWN_ACTIVE",
                        "cooldown_minutes": self._social_cooldown_minutes,
                        "retry_after_minutes": wait_left,
                        "recipient_id": int(recipient_id),
                        "error": (
                            f"Bạn vừa nhắn cho người này cách đây {int(max(0, elapsed_min))} phút. "
                            f"Chờ thêm khoảng {wait_left} phút hoặc đợi phản hồi để tránh làm phiền lặp lại."
                        ),
                    }
            except ValueError:
                pass
        elif int(rec.get("step_idx") or -1) == int(self._step_idx):
            return {
                "ok": False,
                "code": "SOCIAL_COOLDOWN_ACTIVE",
                "cooldown_minutes": self._social_cooldown_minutes,
                "recipient_id": int(recipient_id),
                "error": "Bạn vừa trao đổi với người này trong chính bước hiện tại, tránh gửi lặp.",
            }
        return None

    def _record_pair_contact(self, sender_id: int, recipient_id: int, dm_seq: int) -> None:
        cur_t = getattr(self, "t", None)
        self._pair_last_contact[self._pair_key(sender_id, recipient_id)] = {
            "step_idx": int(self._step_idx),
            "sim_time": cur_t.isoformat() if isinstance(cur_t, datetime) else "",
            "dm_seq": int(dm_seq),
        }

    def _default_edge_trust(self, src: int, relation: str, strength: float) -> float:
        base_map = {
            "household": 0.88,
            "friend": 0.72,
            "colleague": 0.68,
            "neighbor": 0.56,
            "acquaintance": 0.45,
        }
        base = base_map.get(str(relation or "").lower(), max(0.35, min(0.85, float(strength))))
        psych = self._psych.get(int(src)) or {}
        agree = float((psych.get("big_five") or {}).get("agreeableness", 0.55) or 0.55)
        trust_base = psych.get("trust_baseline")
        adj = ((float(trust_base) - 0.5) * 0.16) if trust_base is not None else ((agree - 0.5) * 0.12)
        return round(_clamp(base + adj, 0.10, 0.98), 3)

    def _ensure_edge_fields(self, src: int, rel: dict[str, Any]) -> dict[str, Any]:
        relation = str(rel.get("relation") or "acquaintance")
        strength = float(rel.get("strength") or 0.5)
        if rel.get("trust_score") is None:
            rel["trust_score"] = self._default_edge_trust(src, relation, strength)
        if rel.get("emotional_warmth") is None:
            rel["emotional_warmth"] = round(_clamp((float(rel["trust_score"]) - 0.45) * 0.9, -0.6, 0.85), 3)
        rel.setdefault("interaction_count", 0)
        rel.setdefault("broken_promise_count", 0)
        rel.setdefault("last_interaction_tick", 0)
        rel.setdefault("last_sentiment", "neutral")
        return rel

    def _find_or_create_edge(self, src: int, dst: int, relation: str = "acquaintance") -> dict[str, Any] | None:
        if src == dst or int(dst) not in self._personas:
            return None
        cur = self._relationships[int(src)]
        for existing in cur:
            if int(existing["target_agent_id"]) == int(dst):
                return self._ensure_edge_fields(int(src), existing)
        edge = {
            "target_agent_id": int(dst),
            "relation": relation,
            "strength": 0.45,
        }
        self._ensure_edge_fields(int(src), edge)
        cur.append(edge)
        return edge

    def _update_relationship_edge(
        self,
        observer_id: int,
        peer_id: int,
        *,
        trust_delta: float,
        warmth_delta: float,
        sentiment: str | None = None,
        broken_promise_inc: int = 0,
        reason: str = "",
    ) -> dict[str, Any] | None:
        edge = self._find_or_create_edge(observer_id, peer_id)
        if edge is None:
            return None
        old_trust = float(edge["trust_score"])
        edge["trust_score"] = round(_clamp(old_trust + trust_delta, 0.05, 1.0), 3)
        edge["emotional_warmth"] = round(
            _clamp(float(edge["emotional_warmth"]) + warmth_delta, -1.0, 1.0), 3
        )
        edge["interaction_count"] = int(edge.get("interaction_count") or 0) + 1
        edge["last_interaction_tick"] = int(self._step_idx)
        edge["broken_promise_count"] = int(edge.get("broken_promise_count") or 0) + int(broken_promise_inc)
        if sentiment:
            edge["last_sentiment"] = sentiment
        # Đồng bộ strength để các phần đọc strength cũ cũng phản ánh sự ấm/lạnh thật
        edge["strength"] = round(_clamp(0.4 * float(edge["strength"]) + 0.6 * float(edge["trust_score"]), 0.08, 1.0), 2)
        if abs(edge["trust_score"] - old_trust) >= 0.025:
            pname, _ = self._persona_label(peer_id)
            self._emit_social_event(
                aid=observer_id,
                action="broken_promise_trust_decay" if broken_promise_inc > 0 else "relationship_trust_shift",
                summary=(
                    f"Niềm tin với {pname} (#{peer_id}) đổi {old_trust:.2f} -> {edge['trust_score']:.2f}"
                    + (f" ({reason})" if reason else "")
                ),
                details={
                    "peer_agent_id": int(peer_id),
                    "trust_before": old_trust,
                    "trust_after": edge["trust_score"],
                    "emotional_warmth": edge["emotional_warmth"],
                    "broken_promise_count": edge["broken_promise_count"],
                    "last_sentiment": edge["last_sentiment"],
                    "reason": reason,
                },
            )
        return edge

    def _buffer_contagion(
        self,
        aid: int,
        *,
        stress_delta: float,
        mood_delta: float,
        reason: str,
        source_agent_id: int | None = None,
    ) -> None:
        if self._emotional_contagion_scale <= 0.0:
            return
        stress_delta = round(float(stress_delta) * self._emotional_contagion_scale, 4)
        mood_delta = round(float(mood_delta) * self._emotional_contagion_scale, 4)
        if abs(stress_delta) < 0.005 and abs(mood_delta) < 0.005:
            return
        buf = self._step_contagion_buffer.setdefault(
            int(aid), {"stress_delta": 0.0, "mood_delta": 0.0, "reasons": [], "sources": []}
        )
        buf["stress_delta"] = round(_clamp(float(buf["stress_delta"]) + stress_delta, -0.18, 0.25), 4)
        buf["mood_delta"] = round(_clamp(float(buf["mood_delta"]) + mood_delta, -0.22, 0.20), 4)
        if reason and reason not in buf["reasons"] and len(buf["reasons"]) < 3:
            buf["reasons"].append(reason)
        if source_agent_id is not None and int(source_agent_id) not in buf["sources"]:
            buf["sources"].append(int(source_agent_id))
        self._emotional_contagion_count += 1
        self._emit_social_event(
            aid=int(aid),
            action="emotional_contagion",
            summary=f"Lây lan cảm xúc ({reason}): stress {stress_delta:+.2f}, mood {mood_delta:+.2f}",
            details={
                "source_agent_id": source_agent_id,
                "stress_delta": round(stress_delta, 4),
                "mood_delta": round(mood_delta, 4),
                "reason": reason,
            },
        )

    def _apply_perspective_rumor_drift(
        self,
        *,
        actor_id: int,
        parent_item: dict[str, Any],
        source_channel: str,
    ) -> tuple[str, list[str], float]:
        """Biến tấu tin đồn tự nhiên khi truyền qua >= 2 bước (hop >= 2) theo tính cách & căng thẳng."""
        orig_text = str(parent_item.get("original_content") or parent_item.get("content") or "").strip()
        cur_text = str(parent_item.get("content") or orig_text).strip()
        hop = int(parent_item.get("hop_count") or 0) + 1
        if hop < self._rumor_drift_min_hop or self._rumor_drift_intensity <= 0.0 or not cur_text:
            return cur_text, [], round(1.0 - _token_jaccard(orig_text, cur_text), 3)

        psych = self._psych.get(int(actor_id)) or {}
        bf = psych.get("big_five") if isinstance(psych.get("big_five"), dict) else {}
        neuro = float(bf.get("neuroticism", 0.5) or 0.5)
        consc = float(bf.get("conscientiousness", 0.55) or 0.55)
        agree = float(bf.get("agreeableness", 0.55) or 0.55)
        _, stress = self._read_agent_life_and_stress(int(actor_id))

        root_id = str(parent_item.get("root_item_id") or parent_item.get("item_id") or "")
        rng = random.Random(_derive_seed_int(self._run_seed, "rumor_drift", root_id, hop, int(actor_id)))
        markers: list[str] = list(parent_item.get("drift_markers") or [])
        drifted = cur_text
        inten = self._rumor_drift_intensity

        # Căng thẳng hoặc nhạy cảm cao -> phóng đại mức độ lo âu khi kể lại
        if (neuro >= 0.62 or stress >= 0.60) and rng.random() < min(1.0, 0.78 * inten):
            markers.append("alarmist_amplification")
            drifted = f"Nghe đâu tình hình hơi căng: {drifted.rstrip('.')} — thấy mọi người bảo nên để ý gấp kẻo kéo dài."
        # Thiếu tỉ mỉ -> rơi bớt chi tiết cuối câu / số liệu chính xác
        elif consc < 0.52 and len(drifted) > 45 and rng.random() < min(1.0, 0.72 * inten):
            markers.append("detail_erosion")
            clauses = [c.strip() for c in drifted.split(",") if c.strip()]
            if len(clauses) >= 2:
                drifted = ", ".join(clauses[:-1]) + " (chi tiết cụ thể hình như đang cập nhật thêm)."
            else:
                drifted = drifted[: max(32, int(len(drifted) * 0.72))].rstrip() + "... (nghe kể lại sơ qua vậy)."
        # Dễ mến & bình tĩnh -> làm dịu giọng đồn đoán
        elif agree >= 0.60 and stress < 0.55 and rng.random() < min(1.0, 0.65 * inten):
            markers.append("reassuring_softening")
            drifted = f"Mình mới nghe truyền tai lại rằng {drifted[0].lower() + drifted[1:] if len(drifted) > 1 else drifted} Nhưng chắc cũng chưa nghiêm trọng quá đâu."
        elif inten >= 0.4 or rng.random() < inten:
            markers.append("relay_paraphrase")
            drifted = f"Theo tin mới chuyền lại qua {source_channel}: {drifted}"
        else:
            return cur_text, markers, round(1.0 - _token_jaccard(orig_text, cur_text), 3)

        drift_score = round(1.0 - _token_jaccard(orig_text, drifted), 3)
        self._rumor_drift_count += 1
        self._emit_social_event(
            aid=int(actor_id),
            action="rumor_perspective_drift",
            summary=f"[{root_id} · Hop {hop}] Tin truyền miệng biến đổi (drift={drift_score:.2f}, {', '.join(markers[-2:])})",
            details={
                "root_item_id": root_id,
                "parent_item_id": parent_item.get("item_id"),
                "hop_count": hop,
                "drift_score": drift_score,
                "drift_markers": markers,
                "original_content": orig_text[:180],
                "drifted_content": drifted[:220],
            },
        )
        return drifted, markers, drift_score

    def _mundane_social_opportunities(self, aid: int) -> list[dict[str, Any]]:
        """Đề xuất cơ hội trò chuyện đời thường dựa trên vị trí đồng khu vực & mức độ thân quen."""
        if self._mundane_chat_affinity <= 0.0:
            return []
        cur_t = getattr(self, "t", None)
        hour = cur_t.hour if isinstance(cur_t, datetime) else 10
        if hour >= 22 or hour < 6:
            return []
        locs = self._get_agent_locations()
        my_zone = str((locs.get(aid) or {}).get("zone_key") or "")
        rels = [self._ensure_edge_fields(aid, r) for r in self._relationships.get(aid, [])]
        rel_by_id = {int(r["target_agent_id"]): r for r in rels}
        min_trust = 0.60 if self._mundane_chat_affinity < 0.6 else (0.35 if self._mundane_chat_affinity >= 1.3 else 0.45)
        opps: list[dict[str, Any]] = []
        for pid, ploc in sorted(locs.items()):
            if pid == aid:
                continue
            pls, _ = self._read_agent_life_and_stress(pid)
            if pls in _BLOCKED_LIFE_STATES:
                continue
            if str(ploc.get("zone_key") or "") != my_zone:
                continue
            r = rel_by_id.get(pid)
            trust = float(r["trust_score"]) if r else 0.5
            if trust >= min_trust:
                pname, prole = self._persona_label(pid)
                cue = (
                    "nghỉ giải lao trưa"
                    if 11 <= hour <= 13
                    else ("hỏi thăm đầu ca / cà phê sáng" if hour < 10 else "trao đổi ngắn giữa ca")
                )
                opps.append(
                    {
                        "peer_agent_id": pid,
                        "peer_name": pname,
                        "peer_role": prole,
                        "zone_key": my_zone,
                        "trust_score": trust,
                        "suggested_moment": cue,
                    }
                )
        opps.sort(key=lambda x: -float(x["trust_score"]))
        return opps[:3]

    def _build_pre_chat_recall(self, aid: int, peer_ids: list[int]) -> list[dict[str, Any]]:
        rel_map = {
            int(r["target_agent_id"]): self._ensure_edge_fields(aid, r)
            for r in self._relationships.get(aid, [])
            if r.get("target_agent_id") is not None
        }
        ordered_peers = sorted(
            peer_ids,
            key=lambda pid: -float((rel_map.get(int(pid)) or {}).get("trust_score", 0.45)),
        )
        recalls: list[dict[str, Any]] = []
        for pid in ordered_peers[:5]:
            pname, prole = self._persona_label(pid)
            rel = rel_map.get(int(pid))
            history_msgs: list[dict[str, Any]] = []
            for m in self._direct_messages.get(aid, []):
                if int(m.get("sender_id") or -1) == pid:
                    history_msgs.append(
                        {"dir": "inbound", "content": str(m.get("content") or "")[:140], "tick": m.get("tick")}
                    )
            for m in self._direct_messages.get(pid, []):
                if int(m.get("sender_id") or -1) == aid:
                    history_msgs.append(
                        {"dir": "outbound", "content": str(m.get("content") or "")[:140], "tick": m.get("tick")}
                    )
            history_msgs.sort(key=lambda x: int(x.get("tick") or 0))
            recalls.append(
                {
                    "peer_agent_id": int(pid),
                    "peer_name": pname,
                    "peer_role": prole,
                    "relation": str(rel.get("relation")) if rel else "acquaintance",
                    "strength": float(rel.get("strength")) if rel else 0.5,
                    "trust_score": float(rel.get("trust_score")) if rel else 0.45,
                    "emotional_warmth": float(rel.get("emotional_warmth")) if rel else 0.0,
                    "broken_promise_count": int(rel.get("broken_promise_count") or 0) if rel else 0,
                    "last_sentiment": str(rel.get("last_sentiment") or "neutral") if rel else "neutral",
                    "recent_exchanges": history_msgs[-2:],
                }
            )
        return recalls

    def _zone_center(self, zone_key: str) -> tuple[float, float]:
        z = self._zones.get(zone_key) or {}
        if z.get("center_x_pct") is not None and z.get("center_y_pct") is not None:
            return round(float(z["center_x_pct"]), 2), round(float(z["center_y_pct"]), 2)
        return 50.0, 50.0

    def _add_rel(self, src: int, dst: int, relation: str, strength: float) -> None:
        if src == dst or dst not in self._personas:
            return
        cur = self._relationships[src]
        for existing in cur:
            if int(existing["target_agent_id"]) == dst and existing["relation"] == relation:
                self._ensure_edge_fields(src, existing)
                return
        edge = {
            "target_agent_id": int(dst),
            "relation": relation,
            "strength": round(max(0.1, min(1.0, float(strength))), 2),
        }
        self._ensure_edge_fields(src, edge)
        cur.append(edge)

    def _build_initial_graph_and_groups(self) -> None:
        by_zone: dict[str, list[int]] = defaultdict(list)
        by_hh: dict[str, list[int]] = defaultdict(list)
        bql_ids: list[int] = []

        for aid in sorted(self._personas):
            meta = self._personas[aid]
            # Exclude standby emergency reserve responders from resident neighbor graph & community chat (FND-R3-01)
            if (
                str(meta.get("group_type") or "").upper() == "EMERGENCY_STANDBY"
                or str(meta.get("activation_mode") or "").lower() == "standby_reserve"
            ):
                continue
            zkey = str(meta.get("home_zone") or "LOBBY_MAIN").strip()
            by_zone[zkey].append(aid)
            if str(meta.get("group_type") or "").upper() == "BQL":
                bql_ids.append(aid)

            scfg = self._social_cfg.get(aid) or {}
            hh_id = str(scfg.get("household_id") or "").strip()
            if hh_id:
                by_hh[hh_id].append(aid)

            for rel in scfg.get("relationships") or []:
                if not isinstance(rel, dict) or rel.get("target_agent_id") is None:
                    continue
                self._add_rel(
                    aid,
                    int(rel["target_agent_id"]),
                    str(rel.get("relation") or "friend"),
                    float(rel.get("strength") or 0.7),
                )

        # Household ties
        for members in by_hh.values():
            for a in members:
                for b in members:
                    self._add_rel(a, b, "household", 0.95)

        # Same-zone neighbors (bounded up to 8 contacts per resident for scale)
        for zkey, aids in by_zone.items():
            for a in aids:
                others = [b for b in aids if b != a]
                rng = random.Random(_derive_seed_int(self._run_seed, "neighbors", zkey, a))
                if len(others) > 8:
                    others = rng.sample(others, 8)
                for b in others:
                    self._add_rel(a, b, "neighbor", 0.65)

        # BQL colleagues
        for a in bql_ids:
            for b in bql_ids:
                if a != b:
                    self._add_rel(a, b, "colleague", 0.75)

        # Building & community chat groups
        for zkey, aids in by_zone.items():
            gid = f"CHAT_{zkey}"
            zname = str((self._zones.get(zkey) or {}).get("name") or zkey)
            members = sorted(set(aids + bql_ids[:1]))
            self._groups[gid] = {
                "group_id": gid,
                "name": f"Nhóm cư dân {zname}",
                "zone_key": zkey,
                "member_ids": members,
            }
        self._groups["CHAT_COMMUNITY"] = {
            "group_id": "CHAT_COMMUNITY",
            "name": "Cộng đồng Khu đô thị",
            "zone_key": None,
            "member_ids": sorted(self._personas.keys()),
        }

    def _resolve_run_dir(self) -> Path | None:
        if self._run_dir is not None:
            return self._run_dir
        if self._workspace_root is not None:
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _read_agent_life_and_stress(self, aid: int) -> tuple[str, float]:
        rdir = self._resolve_run_dir()
        if rdir is None:
            return ("ACTIVE", 0.2)
        st_dir = rdir / "agents" / f"agent_{int(aid):04d}" / "state"
        ls = "ACTIVE"
        stress = 0.2
        life_p = st_dir / "life.json"
        if life_p.is_file():
            try:
                ld = json.loads(life_p.read_text(encoding="utf-8"))
                raw_ls = str(ld.get("life_state") or "ACTIVE").strip().upper()
                ls = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
            except Exception:
                pass
        hs_p = st_dir / "human_state.json"
        if hs_p.is_file():
            try:
                hd = json.loads(hs_p.read_text(encoding="utf-8"))
                if hd.get("life_state"):
                    raw_ls = str(hd["life_state"]).strip().upper()
                    ls = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
                if hd.get("stress") is not None:
                    stress = float(hd["stress"])
            except Exception:
                pass
        return ls, max(0.0, min(1.0, stress))

    def _check_life_gate_error(self, aid: int, action: str) -> dict[str, Any] | None:
        ls, _ = self._read_agent_life_and_stress(aid)
        if ls in _BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể thực hiện '{action}'.",
            }
        return None

    def _get_agent_locations(self) -> dict[int, dict[str, Any]]:
        locs: dict[int, dict[str, Any]] = {}
        for aid, meta in self._personas.items():
            zkey = str(meta.get("home_zone") or "LOBBY_MAIN")
            zx, zy = self._zone_center(zkey)
            locs[aid] = {"zone_key": zkey, "x_pct": zx, "y_pct": zy}

        rdir = self._resolve_run_dir()
        if rdir is not None:
            comm_state_path = rdir / "env" / "UrbanCommAndIncidentEnv" / "state" / "ENV_STATE.json"
            if comm_state_path.is_file():
                try:
                    data = json.loads(comm_state_path.read_text(encoding="utf-8"))
                    pos_map = data.get("agent_positions") or {}
                    for k, v in pos_map.items():
                        if not isinstance(v, dict):
                            continue
                        aid = int(k)
                        if aid in locs:
                            locs[aid] = {
                                "zone_key": str(v.get("zone_key") or locs[aid]["zone_key"]),
                                "x_pct": float(v.get("x_pct") if v.get("x_pct") is not None else locs[aid]["x_pct"]),
                                "y_pct": float(v.get("y_pct") if v.get("y_pct") is not None else locs[aid]["y_pct"]),
                            }
                except Exception:
                    pass

        for aid, ov in self._agent_locations_override.items():
            locs[int(aid)] = dict(ov)
        return locs

    def _persona_label(self, aid: int) -> tuple[str, str]:
        meta = self._personas.get(int(aid), {})
        return str(meta.get("full_name") or f"Agent-{aid}"), str(meta.get("role_title") or "")

    def _emit_social_event(
        self,
        *,
        aid: int,
        action: str,
        summary: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        if self._events_log_path is None:
            return
        name, role = self._persona_label(aid)
        append_urban_event(
            self._events_log_path,
            stream="SOCIAL",
            agent_id=aid,
            agent_name=name,
            role_title=role,
            action=action,
            summary=summary,
            sim_time=getattr(self, "t", None),
            details=details or {},
        )

    def _register_or_forward_item(
        self,
        *,
        actor_id: int,
        topic: str,
        content: str,
        source_channel: str,
        parent_item_id: str | None = None,
        credibility: float = 0.8,
        urgency: float = 0.65,
    ) -> dict[str, Any]:
        clean_parent = str(parent_item_id or "").strip()
        if clean_parent and clean_parent in self._info_items:
            parent = self._info_items[clean_parent]
            root_id = str(parent.get("root_item_id") or clean_parent)
            orig_content = str(parent.get("original_content") or parent.get("content") or "")
            origin_id = int(parent["origin_agent_id"])
            hop = int(parent["hop_count"]) + 1
            cred = round(max(0.20, float(parent["credibility"]) * (0.91 if source_channel != "building_chat" else 0.94)), 3)
            fresh = float(parent["freshness"])
            chain = list(parent.get("provenance_chain") or []) + [
                {"agent_id": int(actor_id), "channel": source_channel, "tick": self._step_idx}
            ]
            resolved_topic = topic.strip() or str(parent.get("topic") or "Thông tin khu đô thị")
            explicit_new = content.strip()
            parent_text = str(parent.get("content") or "")
            if hop >= 2 and (not explicit_new or explicit_new == parent_text):
                resolved_content, drift_markers, drift_score = self._apply_perspective_rumor_drift(
                    actor_id=int(actor_id),
                    parent_item=parent,
                    source_channel=source_channel,
                )
            else:
                resolved_content = explicit_new or parent_text
                drift_markers = list(parent.get("drift_markers") or [])
                drift_score = round(1.0 - _token_jaccard(orig_content, resolved_content), 3)
                if drift_score > 0.12 and "paraphrased_by_actor" not in drift_markers:
                    drift_markers.append("paraphrased_by_actor")
            resolved_urgency = float(parent.get("urgency") or urgency)
        else:
            origin_id = int(actor_id)
            root_id = ""
            hop = 0
            cred = round(max(0.1, min(1.0, float(credibility))), 3)
            fresh = 1.0
            chain = [{"agent_id": int(actor_id), "channel": source_channel, "tick": self._step_idx}]
            resolved_topic = topic.strip() or "Tin tức nội khu"
            resolved_content = content.strip()
            orig_content = resolved_content
            drift_markers = []
            drift_score = 0.0
            resolved_urgency = float(urgency)

        item_id = f"INFO-{self._next_item_seq:04d}"
        self._next_item_seq += 1
        if not root_id:
            root_id = item_id
        now_iso = self.t.isoformat() if isinstance(getattr(self, "t", None), datetime) else ""
        item = {
            "item_id": item_id,
            "root_item_id": root_id,
            "origin_agent_id": origin_id,
            "parent_item_id": clean_parent or None,
            "source_channel": source_channel,
            "topic": resolved_topic,
            "original_content": orig_content,
            "content": resolved_content,
            "drift_score": drift_score,
            "drift_markers": drift_markers,
            "credibility": cred,
            "freshness": round(fresh, 3),
            "urgency": round(resolved_urgency, 3),
            "hop_count": hop,
            "created_tick": int(self._step_idx),
            "created_at": now_iso,
            "provenance_chain": chain,
            "known_by": {
                str(actor_id): {
                    "first_tick": int(self._step_idx),
                    "channels": [source_channel],
                    "from_agent_id": origin_id if not clean_parent else int(chain[-2]["agent_id"]) if len(chain) >= 2 else origin_id,
                }
            },
        }
        self._info_items[item_id] = item
        return item

    def _mark_agent_informed(self, item: dict[str, Any], recipient_id: int, channel: str, from_agent_id: int) -> None:
        kb = item.setdefault("known_by", {})
        rk = str(recipient_id)
        if rk not in kb:
            kb[rk] = {
                "first_tick": int(self._step_idx),
                "channels": [channel],
                "from_agent_id": int(from_agent_id),
            }
        elif channel not in kb[rk]["channels"]:
            kb[rk]["channels"].append(channel)

        root_id = str(item.get("root_item_id") or "")
        if root_id and root_id != item["item_id"] and root_id in self._info_items:
            root = self._info_items[root_id]
            rkb = root.setdefault("known_by", {})
            if rk not in rkb:
                rkb[rk] = {
                    "first_tick": int(self._step_idx),
                    "channels": [channel],
                    "from_agent_id": int(from_agent_id),
                }
            elif channel not in rkb[rk]["channels"]:
                rkb[rk]["channels"].append(channel)

    def seed_information_item(
        self,
        agent_id: int,
        topic: str,
        content: str,
        *,
        source_channel: str = "direct_contact",
        credibility: float = 0.85,
        urgency: float = 0.85,
    ) -> dict[str, Any]:
        """Seed an initial InformationItem directly onto a persona for diffusion/PADM tests."""
        aid = int(agent_id)
        item = self._register_or_forward_item(
            actor_id=aid,
            topic=topic,
            content=content,
            source_channel=source_channel,
            credibility=credibility,
            urgency=urgency,
        )
        self._emit_social_event(
            aid=aid,
            action="seed_information_item",
            summary=f"[{item['item_id']}] {item['topic']}: {item['content'][:120]}",
            details={"item": item},
        )
        return item

    def _compute_post_digest_score(
        self,
        post: dict[str, Any],
        *,
        agent_home_zone: str,
        stress: float,
    ) -> float:
        item = self._info_items.get(str(post.get("item_id") or "")) or {}
        freshness = float(item.get("freshness", post.get("freshness", 1.0)))
        urgency = float(item.get("urgency", post.get("urgency", 0.55)))
        cred = float(item.get("credibility", post.get("credibility", 0.75)))
        same_zone = str(post.get("zone_key") or "") == agent_home_zone
        relevance = (
            0.65
            + 0.35 * urgency
            + 0.25 * cred
            + (0.20 if same_zone else 0.0)
            + (0.25 * stress if urgency >= 0.70 else -0.10 * stress)
        )
        attention = max(0.35, 1.0 - 0.45 * stress)
        return round(max(0.01, freshness * max(0.2, relevance) * attention), 4)

    def _build_unread_digest(
        self,
        aid: int,
        *,
        group_id: str | None = None,
        mark_read: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        meta = self._personas.get(aid) or {}
        home_zone = str(meta.get("home_zone") or "")
        _, stress = self._read_agent_life_and_stress(aid)
        cursors = self._group_read_cursor[aid]

        target_groups = (
            [group_id]
            if group_id and group_id in self._groups
            else [
                gid
                for gid, g in self._groups.items()
                if aid in (g.get("member_ids") or []) or g.get("zone_key") == home_zone
            ]
        )

        unread_scored: list[tuple[float, dict[str, Any]]] = []
        max_seq_by_gid: dict[str, int] = {}
        for gid in target_groups:
            last_seen = int(cursors.get(gid, 0))
            for post in self._group_posts.get(gid, []):
                pseq = int(post["post_seq"])
                max_seq_by_gid[gid] = max(max_seq_by_gid.get(gid, last_seen), pseq)
                if pseq <= last_seen:
                    continue
                if int(post["author_id"]) == aid:
                    continue
                sc = self._compute_post_digest_score(
                    post, agent_home_zone=home_zone, stress=stress
                )
                unread_scored.append((sc, {**post, "digest_score": sc}))

        unread_scored.sort(key=lambda pair: (-pair[0], -int(pair[1]["post_seq"])))
        top5 = [row for _, row in unread_scored[:5]]
        remaining_cnt = max(0, len(unread_scored) - len(top5))

        if mark_read:
            for row in top5:
                it_id = str(row.get("item_id") or "")
                author_id = int(row.get("author_id") or 0)
                if it_id in self._info_items:
                    self._mark_agent_informed(
                        self._info_items[it_id], aid, "building_chat", author_id
                    )
                if author_id and author_id != aid:
                    _, author_stress = self._read_agent_life_and_stress(author_id)
                    val, anx, _ = _analyze_social_tone(str(row.get("content") or ""), author_stress)
                    if anx >= 0.35 or val <= -0.20:
                        self._buffer_contagion(
                            aid,
                            stress_delta=round(min(0.08, 0.04 + 0.05 * anx), 4),
                            mood_delta=round(-min(0.08, 0.04 + 0.04 * anx), 4),
                            reason="căng thẳng từ nhóm chat tòa nhà",
                            source_agent_id=author_id,
                        )
                    elif val >= 0.28:
                        self._buffer_contagion(
                            aid,
                            stress_delta=-0.03,
                            mood_delta=0.04,
                            reason="không khí tích cực trên nhóm chat",
                            source_agent_id=author_id,
                        )
            for gid, mx in max_seq_by_gid.items():
                cursors[gid] = max(cursors.get(gid, 0), mx)

        return top5, remaining_cnt

    @tool(readonly=True, kind="observe")
    async def observe_social_feed(self, agent_id: int) -> dict[str, Any]:
        """Quan sát mạng xã hội cá nhân: top-5 digest nhóm chat tòa nhà, tin nhắn trực tiếp và các mối quan hệ."""
        aid = effective_caller_agent_id(agent_id)
        meta = self._personas.get(aid) or {}
        home_zone = str(meta.get("home_zone") or "")
        digest_top5, remaining = self._build_unread_digest(aid, mark_read=False)

        my_groups = [
            {"group_id": gid, "name": g["name"], "zone_key": g.get("zone_key")}
            for gid, g in self._groups.items()
            if aid in (g.get("member_ids") or []) or g.get("zone_key") == home_zone
        ]
        recent_dms = self._direct_messages.get(aid, [])[-5:]
        known_items = [
            {
                "item_id": it["item_id"],
                "topic": it["topic"],
                "origin_agent_id": it["origin_agent_id"],
                "credibility": it["credibility"],
                "freshness": it["freshness"],
            }
            for it in self._info_items.values()
            if str(aid) in (it.get("known_by") or {})
        ][-8:]
        sorted_rels = sorted(
            [self._ensure_edge_fields(aid, r) for r in self._relationships.get(aid, [])],
            key=lambda r: -float(r.get("trust_score") or 0.5),
        )
        return {
            "ok": True,
            "agent_id": aid,
            "groups": my_groups,
            "digest_top_5": digest_top5,
            "remaining_unread_count": remaining,
            "direct_messages_recent": recent_dms,
            "relationships_count": len(sorted_rels),
            "relationships_preview": self._build_pre_chat_recall(
                aid,
                [int(r["target_agent_id"]) for r in sorted_rels[:5]],
            ),
            "mundane_social_opportunities": self._mundane_social_opportunities(aid),
            "known_items_count": len(known_items),
            "known_items_recent": known_items,
        }

    def _record_social_interaction_effects(
        self,
        sender_id: int,
        recipient_ids: list[int],
        content: str,
        channel: str,
    ) -> None:
        """Cập nhật niềm tin/ấm áp, lời hứa đang mở và lây lan cảm xúc cho người nhận."""
        _, sender_stress = self._read_agent_life_and_stress(sender_id)
        valence, anxiety, has_promise = _analyze_social_tone(content, sender_stress)
        sname, _ = self._persona_label(sender_id)

        # Kiểm tra xem tin nhắn này có hoàn tất lời hứa trước đó từ sender_id tới recipient nào không
        if self._pending_social_commitments:
            still_pending: list[dict[str, Any]] = []
            for cm in self._pending_social_commitments:
                if (
                    cm.get("status") == "open"
                    and int(cm.get("promiser_id") or -1) == int(sender_id)
                    and int(cm.get("recipient_id") or -1) in recipient_ids
                ):
                    rid_match = int(cm["recipient_id"])
                    self._update_relationship_edge(
                        rid_match,
                        sender_id,
                        trust_delta=0.07,
                        warmth_delta=0.10,
                        sentiment="warm",
                        reason="giữ lời hứa trao đổi lại",
                    )
                    self._emit_social_event(
                        aid=sender_id,
                        action="social_promise_fulfilled",
                        summary=f"{sname} phản hồi lại theo đúng lời hứa với #{rid_match}",
                        details={"recipient_id": rid_match, "promised_tick": cm.get("promised_tick")},
                    )
                else:
                    still_pending.append(cm)
            self._pending_social_commitments = still_pending

        for rid in recipient_ids:
            # Phát hiện hội thoại 2 chiều
            rev_rec = self._pair_last_contact.get(self._pair_key(rid, sender_id))
            is_reciprocal = bool(
                rev_rec and int(self._step_idx) - int(rev_rec.get("step_idx") or 0) <= 3
            )
            if valence <= -0.18:
                trust_d = -0.08
                warmth_d = -0.14
                sent = "tense"
                rsn = "trao đổi căng thẳng"
            elif valence >= 0.15 or is_reciprocal:
                trust_d = 0.05 if is_reciprocal else 0.035
                warmth_d = 0.09 if is_reciprocal else 0.06
                sent = "warm"
                rsn = "tương tác 2 chiều hợp tác" if is_reciprocal else "trao đổi thiện chí"
            else:
                trust_d = 0.015
                warmth_d = 0.02
                sent = "neutral"
                rsn = f"tương tác qua {channel}"

            self._update_relationship_edge(
                rid,
                sender_id,
                trust_delta=trust_d,
                warmth_delta=warmth_d,
                sentiment=sent,
                reason=rsn,
            )
            self._update_relationship_edge(
                sender_id,
                rid,
                trust_delta=round(trust_d * 0.7, 3),
                warmth_delta=round(warmth_d * 0.7, 3),
                sentiment=sent,
                reason=rsn,
            )

            # Lây lan cảm xúc cho người nhận
            if anxiety >= 0.35 or valence <= -0.20:
                self._buffer_contagion(
                    rid,
                    stress_delta=round(min(0.11, 0.04 + 0.07 * anxiety), 4),
                    mood_delta=round(-min(0.10, 0.04 + 0.06 * anxiety), 4),
                    reason=f"nhận tin lo âu/gay gắt từ {sname}",
                    source_agent_id=sender_id,
                )
            elif valence >= 0.25:
                self._buffer_contagion(
                    rid,
                    stress_delta=-0.035,
                    mood_delta=0.05,
                    reason=f"nhận tin nhắn thân thiện từ {sname}",
                    source_agent_id=sender_id,
                )

            if has_promise:
                self._pending_social_commitments.append(
                    {
                        "promiser_id": int(sender_id),
                        "recipient_id": int(rid),
                        "promised_tick": int(self._step_idx),
                        "due_tick": int(self._step_idx) + self._broken_promise_expiry_ticks,
                        "snippet": str(content or "")[:120],
                        "status": "open",
                    }
                )

    @tool(readonly=False)
    async def talk_to_nearby(
        self,
        agent_id: int,
        content: str,
        topic: str = "",
        parent_item_id: str = "",
    ) -> dict[str, Any]:
        """Nói chuyện trực tiếp với cư dân/nhân sự đang ở gần cùng khu vực (kênh co_located)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "talk_to_nearby")
        if blocked is not None:
            return blocked

        locs = self._get_agent_locations()
        my_loc = locs.get(aid) or {"zone_key": "", "x_pct": 50.0, "y_pct": 50.0}
        nearby_ids: list[int] = []
        for other_id, oloc in sorted(locs.items()):
            if other_id == aid:
                continue
            ols, _ = self._read_agent_life_and_stress(other_id)
            if ols in _BLOCKED_LIFE_STATES:
                continue
            same_z = bool(my_loc["zone_key"] and oloc["zone_key"] == my_loc["zone_key"])
            dist = math.hypot(
                float(oloc["x_pct"]) - float(my_loc["x_pct"]),
                float(oloc["y_pct"]) - float(my_loc["y_pct"]),
            )
            if same_z or dist <= 12.0:
                nearby_ids.append(other_id)

        if not nearby_ids:
            return {
                "ok": False,
                "code": "NO_NEARBY_AGENTS",
                "error": "Không có ai ở gần trong cùng khu vực để nói chuyện trực tiếp.",
            }

        eligible_ids = [
            rid for rid in nearby_ids if self._check_social_cooldown(aid, rid) is None
        ]
        if not eligible_ids:
            return {
                "ok": False,
                "code": "SOCIAL_COOLDOWN_ACTIVE",
                "error": "Những người ở gần đều vừa trao đổi với bạn gần đây; hãy chờ phản hồi hoặc chuyển sang việc khác.",
            }

        pre_chat_recall = self._build_pre_chat_recall(aid, eligible_ids)
        item = self._register_or_forward_item(
            actor_id=aid,
            topic=topic,
            content=content,
            source_channel="co_located",
            parent_item_id=parent_item_id,
        )
        for rid in eligible_ids:
            self._mark_agent_informed(item, rid, "co_located", aid)
            dm_seq = self._next_dm_seq
            self._direct_messages[rid].append(
                {
                    "dm_id": dm_seq,
                    "channel": "co_located",
                    "sender_id": aid,
                    "recipient_id": rid,
                    "item_id": item["item_id"],
                    "content": item["content"],
                    "tick": self._step_idx,
                }
            )
            self._next_dm_seq += 1
            self._record_pair_contact(aid, rid, dm_seq)

        self._record_social_interaction_effects(aid, eligible_ids, item["content"], "co_located")
        self._emit_social_event(
            aid=aid,
            action="talk_to_nearby",
            summary=f"Trao đổi trực tiếp tại {my_loc['zone_key']} với {len(eligible_ids)} người",
            details={"item_id": item["item_id"], "recipients": eligible_ids, "channel": "co_located"},
        )
        return {
            "ok": True,
            "channel": "co_located",
            "item_id": item["item_id"],
            "recipients": eligible_ids,
            "pre_chat_recall": pre_chat_recall,
        }

    @tool(readonly=False)
    async def message_contact(
        self,
        agent_id: int,
        recipient_agent_id: int,
        content: str,
        topic: str = "",
        parent_item_id: str = "",
    ) -> dict[str, Any]:
        """Nhắn tin hoặc gọi điện trực tiếp qua danh bạ tới một persona bất kỳ (kênh direct_contact)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "message_contact")
        if blocked is not None:
            return blocked

        rid = int(recipient_agent_id)
        if rid not in self._personas:
            return {"ok": False, "code": "RECIPIENT_NOT_FOUND", "error": f"Không tìm thấy agent_id={rid}."}
        rls, _ = self._read_agent_life_and_stress(rid)
        if rls in _BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "RECIPIENT_UNAVAILABLE",
                "life_state": rls,
                "error": f"Người nhận agent_id={rid} đang ở trạng thái {rls}, không thể liên lạc.",
            }
        cooldown_err = self._check_social_cooldown(aid, rid)
        if cooldown_err is not None:
            return cooldown_err

        pre_chat_recall = self._build_pre_chat_recall(aid, [rid])
        item = self._register_or_forward_item(
            actor_id=aid,
            topic=topic,
            content=content,
            source_channel="direct_contact",
            parent_item_id=parent_item_id,
        )
        self._mark_agent_informed(item, rid, "direct_contact", aid)
        dm_id = self._next_dm_seq
        self._next_dm_seq += 1
        self._direct_messages[rid].append(
            {
                "dm_id": dm_id,
                "channel": "direct_contact",
                "sender_id": aid,
                "recipient_id": rid,
                "item_id": item["item_id"],
                "content": item["content"],
                "tick": self._step_idx,
            }
        )
        self._record_pair_contact(aid, rid, dm_id)
        self._record_social_interaction_effects(aid, [rid], item["content"], "direct_contact")
        self._emit_social_event(
            aid=aid,
            action="message_contact",
            summary=f"Nhắn danh bạ -> #{rid}: {item['content'][:120]}",
            details={"item_id": item["item_id"], "recipient_id": rid, "channel": "direct_contact"},
        )
        return {
            "ok": True,
            "channel": "direct_contact",
            "dm_id": dm_id,
            "item_id": item["item_id"],
            "recipient_id": rid,
            "pre_chat_recall": pre_chat_recall,
        }

    @tool(readonly=False)
    async def post_building_chat(
        self,
        agent_id: int,
        group_id: str,
        content: str,
        topic: str = "",
        parent_item_id: str = "",
    ) -> dict[str, Any]:
        """Đăng bài lên nhóm chat tòa nhà/cộng đồng (kênh building_chat)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "post_building_chat")
        if blocked is not None:
            return blocked

        gid = group_id.strip()
        grp = self._groups.get(gid)
        if grp is None:
            return {
                "ok": False,
                "code": "GROUP_NOT_FOUND",
                "error": f"Nhóm chat '{group_id}' không tồn tại. Khả dụng: {list(self._groups.keys())}",
            }

        item = self._register_or_forward_item(
            actor_id=aid,
            topic=topic,
            content=content,
            source_channel="building_chat",
            parent_item_id=parent_item_id,
        )
        pseq = self._next_post_seq
        self._next_post_seq += 1
        author_name, _ = self._persona_label(aid)
        post = {
            "post_seq": pseq,
            "group_id": gid,
            "zone_key": grp.get("zone_key"),
            "author_id": aid,
            "author_name": author_name,
            "item_id": item["item_id"],
            "root_item_id": item["root_item_id"],
            "topic": item["topic"],
            "content": item["content"],
            "credibility": item["credibility"],
            "freshness": item["freshness"],
            "urgency": item["urgency"],
            "created_tick": self._step_idx,
        }
        self._group_posts[gid].append(post)
        self._emit_social_event(
            aid=aid,
            action="post_building_chat",
            summary=f"[{gid}] {author_name}: {item['content'][:120]}",
            details={"group_id": gid, "post_seq": pseq, "item_id": item["item_id"], "channel": "building_chat"},
        )
        return {
            "ok": True,
            "channel": "building_chat",
            "group_id": gid,
            "post_seq": pseq,
            "item_id": item["item_id"],
        }

    @tool(readonly=True)
    async def read_building_chat(
        self,
        agent_id: int,
        group_id: str = "",
    ) -> dict[str, Any]:
        """Đọc nhóm chat tòa nhà: chỉ trả top-5 digest theo độ mới × liên quan × chú ý và đếm phần còn lại."""
        aid = effective_caller_agent_id(agent_id)
        top5, remaining = self._build_unread_digest(
            aid, group_id=group_id.strip() or None, mark_read=True
        )
        return {
            "ok": True,
            "agent_id": aid,
            "digest_top_5": top5,
            "remaining_unread_count": remaining,
        }

    @tool(readonly=False)
    async def share_information_item(
        self,
        agent_id: int,
        item_id: str,
        channel: str,
        target_id: str = "",
    ) -> dict[str, Any]:
        """Chuyển tiếp một InformationItem đã biết qua kênh chỉ định (co_located | direct_contact | building_chat)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "share_information_item")
        if blocked is not None:
            return blocked

        item = self._info_items.get(item_id.strip())
        if item is None or str(aid) not in (item.get("known_by") or {}):
            return {
                "ok": False,
                "code": "ITEM_NOT_KNOWN",
                "error": f"Nhân vật chưa biết InformationItem '{item_id}'.",
            }
        ch = channel.strip().lower()
        if ch == "co_located":
            return await self.talk_to_nearby(
                agent_id=aid,
                content=item["content"],
                topic=item["topic"],
                parent_item_id=item["item_id"],
            )
        if ch == "direct_contact":
            if not target_id.strip().isdigit():
                return {"ok": False, "code": "INVALID_TARGET", "error": "target_id phải là agent_id số."}
            return await self.message_contact(
                agent_id=aid,
                recipient_agent_id=int(target_id.strip()),
                content=item["content"],
                topic=item["topic"],
                parent_item_id=item["item_id"],
            )
        if ch == "building_chat":
            gid = target_id.strip() or f"CHAT_{str((self._personas.get(aid) or {}).get('home_zone') or 'COMMUNITY')}"
            if gid not in self._groups:
                gid = "CHAT_COMMUNITY"
            return await self.post_building_chat(
                agent_id=aid,
                group_id=gid,
                content=item["content"],
                topic=item["topic"],
                parent_item_id=item["item_id"],
            )
        return {"ok": False, "code": "INVALID_CHANNEL", "error": f"Kênh '{channel}' không hợp lệ."}

    @tool(readonly=False)
    async def socialize_mundane(
        self,
        agent_id: int,
        content: str,
        target_agent_id: int = 0,
        group_id: str = "",
    ) -> dict[str, Any]:
        """Trò chuyện đời thường (hỏi thăm, rủ cà phê, nghỉ ngơi ngắn) để làm ấm quan hệ và giải tỏa stress."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "socialize_mundane")
        if blocked is not None:
            return blocked
        clean_content = str(content or "").strip() or "Hỏi thăm ngắn giữa ca làm việc, mọi người ổn chứ?"
        self._mundane_chats_count += 1
        recipients: list[int] = []

        if int(target_agent_id or 0) > 0 and int(target_agent_id) in self._personas and int(target_agent_id) != aid:
            rid = int(target_agent_id)
            recipients.append(rid)
            dm_id = self._next_dm_seq
            self._next_dm_seq += 1
            self._direct_messages[rid].append(
                {
                    "dm_id": dm_id,
                    "channel": "mundane_social",
                    "sender_id": aid,
                    "recipient_id": rid,
                    "content": clean_content,
                    "tick": self._step_idx,
                }
            )
            self._record_pair_contact(aid, rid, dm_id)
        elif str(group_id or "").strip() and str(group_id).strip() in self._groups:
            gid = str(group_id).strip()
            pseq = self._next_post_seq
            self._next_post_seq += 1
            aname, _ = self._persona_label(aid)
            self._group_posts[gid].append(
                {
                    "post_seq": pseq,
                    "group_id": gid,
                    "zone_key": self._groups[gid].get("zone_key"),
                    "author_id": aid,
                    "author_name": aname,
                    "topic": "Chuyện đời thường",
                    "content": clean_content,
                    "credibility": 0.9,
                    "freshness": 1.0,
                    "urgency": 0.15,
                    "created_tick": self._step_idx,
                }
            )
        else:
            opps = self._mundane_social_opportunities(aid)
            for op in opps[:2]:
                rid = int(op["peer_agent_id"])
                recipients.append(rid)
                dm_id = self._next_dm_seq
                self._next_dm_seq += 1
                self._direct_messages[rid].append(
                    {
                        "dm_id": dm_id,
                        "channel": "mundane_social",
                        "sender_id": aid,
                        "recipient_id": rid,
                        "content": clean_content,
                        "tick": self._step_idx,
                    }
                )
                self._record_pair_contact(aid, rid, dm_id)

        for rid in recipients:
            self._update_relationship_edge(
                rid, aid, trust_delta=0.03, warmth_delta=0.08, sentiment="warm", reason="trò chuyện đời thường"
            )
            self._update_relationship_edge(
                aid, rid, trust_delta=0.03, warmth_delta=0.08, sentiment="warm", reason="trò chuyện đời thường"
            )
            self._buffer_contagion(
                rid, stress_delta=-0.04, mood_delta=0.05, reason="chuyện trò giải tỏa cùng đồng nghiệp", source_agent_id=aid
            )
        self._buffer_contagion(
            aid, stress_delta=-0.05, mood_delta=0.06, reason="giải tỏa stress nhờ giao lưu đời thường", source_agent_id=aid
        )
        self._emit_social_event(
            aid=aid,
            action="socialize_mundane",
            summary=f"Trò chuyện đời thường với {len(recipients) or 'nhóm'} người: {clean_content[:110]}",
            details={"recipients": recipients, "group_id": group_id, "channel": "mundane_social"},
        )
        return {
            "ok": True,
            "channel": "mundane_social",
            "recipients": recipients,
            "warmed_relationships": len(recipients),
        }

    async def step(self, tick: int, t: datetime) -> None:
        self.t = t
        self._step_idx += 1

        # 1. Decay freshness of active InformationItems
        for item in self._info_items.values():
            item["freshness"] = round(max(0.05, float(item.get("freshness", 1.0)) - 0.04), 3)

        is_night_quiet = isinstance(t, datetime) and (t.hour >= 22 or t.hour < 6)
        locs = self._get_agent_locations()
        rdir = self._resolve_run_dir()
        if rdir is not None:
            pos_path = rdir / "state" / "agent_positions.json"
            if pos_path.is_file():
                try:
                    pdata = json.loads(pos_path.read_text(encoding="utf-8"))
                    if isinstance(pdata, dict):
                        for k, v in pdata.items():
                            if isinstance(v, dict) and int(k) in locs:
                                locs[int(k)]["zone_key"] = str(v.get("zone_key") or locs[int(k)]["zone_key"])
                except (OSError, ValueError, TypeError):
                    pass

            # Phase 40: PADM sensory cues & official warning delivery from WorldEventEnv (Phase 10)
            haz_path = rdir / "state" / "world_hazards.json"
            if haz_path.is_file():
                try:
                    hdata = json.loads(haz_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    hdata = None
                if isinstance(hdata, dict):
                    delivered_cues = getattr(self, "_delivered_hazard_cues", None)
                    if delivered_cues is None:
                        delivered_cues = set()
                        self._delivered_hazard_cues = delivered_cues
                    delivered_warns = getattr(self, "_delivered_warning_ids", None)
                    if delivered_warns is None:
                        delivered_warns = set()
                        self._delivered_warning_ids = delivered_warns

                    zone_hazards = hdata.get("zone_hazards") if isinstance(hdata.get("zone_hazards"), dict) else {}
                    sensory_exposures = (
                        hdata.get("agent_sensory_exposures")
                        if isinstance(hdata.get("agent_sensory_exposures"), dict)
                        else {}
                    )
                    if sensory_exposures:
                        for aid in sorted(self._personas):
                            exp_list = sensory_exposures.get(str(aid))
                            if not isinstance(exp_list, list) or not exp_list:
                                continue
                            als, _ = self._read_agent_life_and_stress(aid)
                            if als in _BLOCKED_LIFE_STATES:
                                continue
                            for exp in exp_list:
                                if not isinstance(exp, dict):
                                    continue
                                eid = str(exp.get("event_id") or "")
                                ch_sense = str(exp.get("channel") or "sight")
                                ev_zones = [str(z) for z in (exp.get("target_zones") or []) if str(z)]
                                zkey_eff = ev_zones[0] if ev_zones else str((locs.get(aid) or {}).get("zone_key") or "")
                                ckey = f"{aid}|{eid}|{ch_sense}"
                                if ckey in delivered_cues:
                                    continue
                                delivered_cues.add(ckey)
                                sev_val = max(0.5, min(1.0, float(exp.get("severity") or 0.75)))
                                cue_msg = str(exp.get("sensory_cue") or "").strip() or (
                                    f"Cảm nhận ({ch_sense}) sự cố {exp.get('event_name') or eid} tại {zkey_eff}."
                                )
                                cue_item = self._register_or_forward_item(
                                    actor_id=aid,
                                    topic=f"Dấu hiệu hiện trường ({zkey_eff})",
                                    content=cue_msg,
                                    source_channel=f"sensory_{ch_sense}",
                                    credibility=0.95,
                                    urgency=max(0.72, sev_val),
                                )
                                self._direct_messages[aid].append(
                                    {
                                        "dm_id": self._next_dm_seq,
                                        "channel": f"sensory_{ch_sense}",
                                        "sender_id": aid,
                                        "recipient_id": aid,
                                        "item_id": cue_item["item_id"],
                                        "content": cue_msg,
                                        "tick": self._step_idx,
                                    }
                                )
                                self._next_dm_seq += 1
                                self._emit_social_event(
                                    aid=aid,
                                    action="padm_cue_received",
                                    summary=f"Nhận dấu hiệu PADM ({ch_sense}, cách {exp.get('distance_pct', 0)}%) tại {zkey_eff}: {cue_msg[:100]}",
                                    details={
                                        "phase_order": self.STEP_PHASE_ORDER,
                                        "event_id": eid,
                                        "zone_key": zkey_eff,
                                        "channel": ch_sense,
                                        "distance_pct": exp.get("distance_pct"),
                                        "item_id": cue_item["item_id"],
                                        "hazard_level": sev_val,
                                    },
                                )
                    else:
                        for zkey, hz in zone_hazards.items():
                            if not isinstance(hz, dict) or float(hz.get("hazard_level") or 0.0) <= 0.0:
                                continue
                            cues_list = [str(c) for c in (hz.get("sensory_cues") or []) if str(c).strip()]
                            ev_tag = "+".join(sorted(str(x) for x in (hz.get("active_event_ids") or [])))
                            cue_msg = "; ".join(cues_list) or f"Dấu hiệu nguy hiểm mức {hz.get('hazard_level')} tại {zkey}."
                            for aid in sorted(self._personas):
                                if str((locs.get(aid) or {}).get("zone_key") or "") != str(zkey):
                                    continue
                                als, _ = self._read_agent_life_and_stress(aid)
                                if als in _BLOCKED_LIFE_STATES:
                                    continue
                                ckey = f"{aid}|{zkey}|{ev_tag}"
                                if ckey in delivered_cues:
                                    continue
                                delivered_cues.add(ckey)
                                cue_item = self._register_or_forward_item(
                                    actor_id=aid,
                                    topic=f"Dấu hiệu hiện trường ({zkey})",
                                    content=cue_msg,
                                    source_channel="sensory_cue",
                                    credibility=0.95,
                                    urgency=max(0.7, min(1.0, float(hz.get("hazard_level") or 0.7))),
                                )
                                self._direct_messages[aid].append(
                                    {
                                        "dm_id": self._next_dm_seq,
                                        "channel": "sensory_cue",
                                        "sender_id": aid,
                                        "recipient_id": aid,
                                        "item_id": cue_item["item_id"],
                                        "content": cue_msg,
                                        "tick": self._step_idx,
                                    }
                                )
                                self._next_dm_seq += 1
                                self._emit_social_event(
                                    aid=aid,
                                    action="padm_cue_received",
                                    summary=f"Nhận dấu hiệu PADM trực tiếp tại {zkey}: {cue_msg[:100]}",
                                    details={
                                        "phase_order": self.STEP_PHASE_ORDER,
                                        "zone_key": zkey,
                                        "channel": "sight",
                                        "item_id": cue_item["item_id"],
                                        "hazard_level": hz.get("hazard_level"),
                                    },
                                )

                    for warn in hdata.get("official_warnings") or []:
                        if not isinstance(warn, dict):
                            continue
                        wid = str(warn.get("warning_id") or "")
                        if not wid or wid in delivered_warns:
                            continue
                        delivered_warns.add(wid)
                        issuer_id = int(warn.get("issuer_agent_id") or next(iter(self._personas), 1))
                        target_zones = [str(z) for z in (warn.get("target_zones") or []) if str(z)]
                        wmsg = str(warn.get("message") or "").strip()
                        if not wmsg:
                            continue
                        w_item = self._register_or_forward_item(
                            actor_id=issuer_id,
                            topic="Cảnh báo chính thức từ BQL",
                            content=wmsg,
                            source_channel="official_warning",
                            credibility=0.92,
                            urgency=0.92,
                        )
                        gids = [f"CHAT_{z}" for z in target_zones if f"CHAT_{z}" in self._groups] or ["CHAT_COMMUNITY"]
                        iname, _ = self._persona_label(issuer_id)
                        for gid in gids:
                            pseq = self._next_post_seq
                            self._next_post_seq += 1
                            self._group_posts[gid].append(
                                {
                                    "post_seq": pseq,
                                    "group_id": gid,
                                    "zone_key": self._groups[gid].get("zone_key"),
                                    "author_id": issuer_id,
                                    "author_name": iname,
                                    "item_id": w_item["item_id"],
                                    "root_item_id": w_item["root_item_id"],
                                    "topic": w_item["topic"],
                                    "content": wmsg,
                                    "credibility": w_item["credibility"],
                                    "freshness": 1.0,
                                    "urgency": 0.92,
                                    "created_tick": self._step_idx,
                                }
                            )
                        for aid in sorted(self._personas):
                            hz_person = str((self._personas[aid] or {}).get("home_zone") or "")
                            cz_person = str((locs.get(aid) or {}).get("zone_key") or "")
                            if target_zones and hz_person not in target_zones and cz_person not in target_zones:
                                continue
                            self._mark_agent_informed(w_item, aid, "official_warning", issuer_id)
                        self._emit_social_event(
                            aid=issuer_id,
                            action="official_warning_delivered",
                            summary=f"Phát cảnh báo BQL tới nhóm chat & cư dân {target_zones}",
                            details={"phase_order": self.STEP_PHASE_ORDER, "warning_id": wid, "target_zones": target_zones},
                        )

        # 2. Deterministic seeded rumor/information diffusion across channels
        if not is_night_quiet:
            active_items = [
                it
                for it in self._info_items.values()
                if float(it.get("freshness", 0.0)) >= 0.40
                and int(it.get("hop_count", 0)) < 4
                and float(it.get("urgency", 0.5)) >= 0.50
                and int(it.get("created_tick", 0)) < self._step_idx
            ]
            # Limit per-tick broadcast loop on root items so it remains O(items) and fast
            seen_roots_shared_to_chat = {
                str(p.get("root_item_id") or "")
                for posts in self._group_posts.values()
                for p in posts
            }
            for item in active_items[:20]:
                root_id = str(item.get("root_item_id") or item["item_id"])
                root_obj = self._info_items.get(root_id) or item
                known_map = dict(item.get("known_by") or {})
                for aid_str in sorted(known_map):
                    aid = int(aid_str)
                    als, _ = self._read_agent_life_and_stress(aid)
                    if als in _BLOCKED_LIFE_STATES:
                        continue
                    psych = self._psych.get(aid) or {}
                    extrav = float((psych.get("big_five") or {}).get("extraversion", 0.5))
                    rng = random.Random(_derive_seed_int(self._run_seed, self._step_idx, aid, item["item_id"]))

                    # Share via direct contact or co-located with up to 2 peers
                    if rng.random() <= 0.45 + 0.35 * extrav:
                        candidates = [
                            int(rel["target_agent_id"])
                            for rel in self._relationships.get(aid, [])
                            if str(rel["target_agent_id"]) not in (root_obj.get("known_by") or {})
                            and self._read_agent_life_and_stress(int(rel["target_agent_id"]))[0] not in _BLOCKED_LIFE_STATES
                        ]
                        if candidates:
                            pick = candidates[rng.randrange(len(candidates))]
                            same_z = (locs.get(aid) or {}).get("zone_key") == (locs.get(pick) or {}).get("zone_key")
                            ch = "co_located" if (same_z and rng.random() < 0.4) else "direct_contact"
                            fwd = self._register_or_forward_item(
                                actor_id=aid,
                                topic=item["topic"],
                                content=item["content"],
                                source_channel=ch,
                                parent_item_id=item["item_id"],
                            )
                            self._mark_agent_informed(fwd, pick, ch, aid)
                            self._direct_messages[pick].append(
                                {
                                    "dm_id": self._next_dm_seq,
                                    "channel": ch,
                                    "sender_id": aid,
                                    "recipient_id": pick,
                                    "item_id": fwd["item_id"],
                                    "content": fwd["content"],
                                    "tick": self._step_idx,
                                }
                            )
                            self._next_dm_seq += 1

                    # Post once to building group chat if active user of nhom_chat_toa
                    zkey = str((self._personas.get(aid) or {}).get("home_zone") or "")
                    gid = f"CHAT_{zkey}"
                    channels_pref = set(psych.get("info_channels") or ["nhom_chat_toa"])
                    if (
                        gid in self._groups
                        and root_id not in seen_roots_shared_to_chat
                        and ("nhom_chat_toa" in channels_pref or extrav >= 0.40)
                        and rng.random() <= 0.65
                    ):
                        seen_roots_shared_to_chat.add(root_id)
                        fwd_g = self._register_or_forward_item(
                            actor_id=aid,
                            topic=item["topic"],
                            content=item["content"],
                            source_channel="building_chat",
                            parent_item_id=item["item_id"],
                        )
                        pseq = self._next_post_seq
                        self._next_post_seq += 1
                        aname, _ = self._persona_label(aid)
                        self._group_posts[gid].append(
                            {
                                "post_seq": pseq,
                                "group_id": gid,
                                "zone_key": zkey,
                                "author_id": aid,
                                "author_name": aname,
                                "item_id": fwd_g["item_id"],
                                "root_item_id": root_id,
                                "topic": fwd_g["topic"],
                                "content": fwd_g["content"],
                                "credibility": fwd_g["credibility"],
                                "freshness": fwd_g["freshness"],
                                "urgency": fwd_g["urgency"],
                                "created_tick": self._step_idx,
                            }
                        )

            # Group members read top-5 digest naturally according to info_channels/reading habit
            for aid in sorted(self._personas):
                als, stress = self._read_agent_life_and_stress(aid)
                if als in _BLOCKED_LIFE_STATES:
                    continue
                psych = self._psych.get(aid) or {}
                channels_pref = set(psych.get("info_channels") or ["nhom_chat_toa"])
                rng = random.Random(_derive_seed_int(self._run_seed, "read_chat", self._step_idx, aid))
                read_prob = 0.72 if "nhom_chat_toa" in channels_pref else 0.45
                if rng.random() <= read_prob * max(0.5, 1.0 - 0.3 * stress):
                    self._build_unread_digest(aid, mark_read=True)

        # 2b. Đánh giá lời hứa xã hội quá hạn (>= broken_promise_expiry_ticks chưa hồi âm) -> suy giảm niềm tin (broken_promise_trust_decay)
        if self._pending_social_commitments:
            updated_cms: list[dict[str, Any]] = []
            for cm in self._pending_social_commitments:
                if cm.get("status") == "open" and int(self._step_idx) >= int(cm.get("due_tick") or (self._step_idx + self._broken_promise_expiry_ticks)):
                    promiser_id = int(cm.get("promiser_id") or 0)
                    recipient_id = int(cm.get("recipient_id") or 0)
                    if promiser_id and recipient_id:
                        self._update_relationship_edge(
                            recipient_id,
                            promiser_id,
                            trust_delta=-float(self._broken_promise_trust_penalty),
                            warmth_delta=-round(min(0.4, float(self._broken_promise_trust_penalty) * 1.25), 3),
                            sentiment="resentful",
                            broken_promise_inc=1,
                            reason="không phản hồi sau khi đã hứa",
                        )
                    cm = {**cm, "status": "broken", "broken_tick": int(self._step_idx)}
                updated_cms.append(cm)
            self._pending_social_commitments = updated_cms[-60:]

        # 2c. Ghi social_contagion_feedback.json cho HumanStateEnv tiêu thụ ở bước tiếp theo
        if rdir is not None and self._step_contagion_buffer:
            for cid, cpayload in list(self._step_contagion_buffer.items()):
                ag_state_dir = rdir / "agents" / f"agent_{int(cid):04d}" / "state"
                if (rdir / "agents" / f"agent_{int(cid):04d}").is_dir():
                    ag_state_dir.mkdir(parents=True, exist_ok=True)
                    fb_out = {
                        "step_count": int(self._step_idx),
                        "sim_time": t.isoformat() if isinstance(t, datetime) else str(t),
                        "stress_delta": float(cpayload.get("stress_delta") or 0.0),
                        "mood_delta": float(cpayload.get("mood_delta") or 0.0),
                        "reasons": list(cpayload.get("reasons") or []),
                        "sources": list(cpayload.get("sources") or []),
                    }
                    atomic_write_text(
                        ag_state_dir / "social_contagion_feedback.json",
                        json.dumps(fb_out, ensure_ascii=False, indent=2),
                    )
            self._step_contagion_buffer.clear()

        # 3. Record agent & env state telemetry
        records: list[dict[str, Any]] = []
        for aid in sorted(self._personas):
            known_cnt = sum(
                1 for it in self._info_items.values() if str(aid) in (it.get("known_by") or {})
            )
            top5, rem = self._build_unread_digest(aid, mark_read=False)
            records.append(
                {
                    "agent_id": aid,
                    "known_items_count": known_cnt,
                    "unread_group_posts": len(top5) + rem,
                    "relationships_count": len(self._relationships.get(aid, [])),
                }
            )
        await self._write_agent_state_batch(self._step_idx, t, records)
        total_posts = sum(len(v) for v in self._group_posts.values())
        total_dms = sum(len(v) for v in self._direct_messages.values())
        await self._write_env_state(
            self._step_idx,
            t,
            total_information_items=len(self._info_items),
            total_group_posts=total_posts,
            total_direct_social_messages=total_dms,
        )
        if self._workspace_root is not None:
            await self.to_workspace()

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        payload = {
            "step_idx": int(self._step_idx),
            "run_seed": int(self._run_seed),
            "broken_promise_expiry_ticks": int(self._broken_promise_expiry_ticks),
            "broken_promise_trust_penalty": float(self._broken_promise_trust_penalty),
            "rumor_drift_min_hop": int(self._rumor_drift_min_hop),
            "rumor_drift_intensity": float(self._rumor_drift_intensity),
            "emotional_contagion_scale": float(self._emotional_contagion_scale),
            "mundane_chat_affinity": float(self._mundane_chat_affinity),
            "next_item_seq": int(self._next_item_seq),
            "next_post_seq": int(self._next_post_seq),
            "next_dm_seq": int(self._next_dm_seq),
            "relationships": {str(k): v for k, v in self._relationships.items()},
            "groups": self._groups,
            "group_posts": {k: v for k, v in self._group_posts.items()},
            "group_read_cursor": {str(k): v for k, v in self._group_read_cursor.items()},
            "direct_messages": {str(k): v for k, v in self._direct_messages.items()},
            "info_items": self._info_items,
            "delivered_hazard_cues": sorted(getattr(self, "_delivered_hazard_cues", set())),
            "delivered_warning_ids": sorted(getattr(self, "_delivered_warning_ids", set())),
            "pair_last_contact": self._pair_last_contact,
            "pending_social_commitments": self._pending_social_commitments,
            "emotional_contagion_count": int(self._emotional_contagion_count),
            "rumor_drift_count": int(self._rumor_drift_count),
            "mundane_chats_count": int(self._mundane_chats_count),
        }
        atomic_write_text(
            self._workspace_root / _STATE_REL,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    async def restore(self, workspace_path) -> bool:
        self._bind_workspace(workspace_path)
        state_path = self._workspace_root / _STATE_REL
        if not state_path.is_file():
            return False
        data = json.loads(state_path.read_text(encoding="utf-8"))
        self._step_idx = int(data.get("step_idx") or 0)
        if data.get("run_seed") is not None:
            self._run_seed = int(data["run_seed"])
        if data.get("broken_promise_expiry_ticks") is not None:
            self._broken_promise_expiry_ticks = int(data["broken_promise_expiry_ticks"])
        if data.get("broken_promise_trust_penalty") is not None:
            self._broken_promise_trust_penalty = float(data["broken_promise_trust_penalty"])
        if data.get("rumor_drift_min_hop") is not None:
            self._rumor_drift_min_hop = int(data["rumor_drift_min_hop"])
        if data.get("rumor_drift_intensity") is not None:
            self._rumor_drift_intensity = float(data["rumor_drift_intensity"])
        if data.get("emotional_contagion_scale") is not None:
            self._emotional_contagion_scale = float(data["emotional_contagion_scale"])
        if data.get("mundane_chat_affinity") is not None:
            self._mundane_chat_affinity = float(data["mundane_chat_affinity"])
        self._next_item_seq = int(data.get("next_item_seq") or 1)
        self._next_post_seq = int(data.get("next_post_seq") or 1)
        self._next_dm_seq = int(data.get("next_dm_seq") or 1)
        self._relationships = defaultdict(
            list,
            {
                int(k): [self._ensure_edge_fields(int(k), dict(edge)) for edge in list(v)]
                for k, v in (data.get("relationships") or {}).items()
            },
        )
        self._groups = dict(data.get("groups") or self._groups)
        self._group_posts = defaultdict(
            list, {str(k): list(v) for k, v in (data.get("group_posts") or {}).items()}
        )
        self._group_read_cursor = defaultdict(
            dict, {int(k): dict(v) for k, v in (data.get("group_read_cursor") or {}).items()}
        )
        self._direct_messages = defaultdict(
            list, {int(k): list(v) for k, v in (data.get("direct_messages") or {}).items()}
        )
        self._info_items = dict(data.get("info_items") or {})
        self._delivered_hazard_cues = {str(x) for x in (data.get("delivered_hazard_cues") or [])}
        self._delivered_warning_ids = {str(x) for x in (data.get("delivered_warning_ids") or [])}
        self._pair_last_contact = dict(data.get("pair_last_contact") or {})
        self._pending_social_commitments = list(data.get("pending_social_commitments") or [])
        self._emotional_contagion_count = int(data.get("emotional_contagion_count") or 0)
        self._rumor_drift_count = int(data.get("rumor_drift_count") or 0)
        self._mundane_chats_count = int(data.get("mundane_chats_count") or 0)
        return True
