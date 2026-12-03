"""Urban Communication & Incident Environment (100% Dynamic Zone Topology — Zero Beijing Map)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel

from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    effective_caller_agent_id,
)
from agentsociety2.contrib.env.urban_spatial_engine import (
    SpatialMovementEngine,
    map_purpose_to_movement_status,
)
from agentsociety2.backend.services.urban_sim.routine_compiler import (
    resolve_active_routine_slot,
)
from agentsociety2.env import EnvBase, tool
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

_STATE_REL = "state/ENV_STATE.json"


class UrbanIncident(BaseModel):
    incident_id: str
    reporter_id: int
    reporter_name: str
    zone_key: str
    title: str
    description: str
    priority: str = "NORMAL"
    status: str = "OPEN"  # OPEN | ASSIGNED | IN_PROGRESS | RESOLVED
    assigned_to_id: int | None = None
    resolution_note: str = ""
    created_at: str
    updated_at: str


class UrbanCommAndIncidentEnv(EnvBase):
    """Môi trường giao tiếp nội bộ khu đô thị (Cư dân ↔ Lễ tân ↔ BQL) & quản lý sự vụ/vị trí Zone cấu hình động (không phụ thuộc bản đồ Bắc Kinh)."""

    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {"move_to_zone", "move_to_checkpoint", "explore_curious_location"}
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("current_zone", "TEXT"),
        ColumnDef("current_x_pct", "REAL"),
        ColumnDef("current_y_pct", "REAL"),
        ColumnDef("current_checkpoint_key", "TEXT"),
        ColumnDef("current_activity", "TEXT"),
        ColumnDef("unread_messages", "INTEGER"),
        ColumnDef("open_incidents_owned", "INTEGER"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_messages", "INTEGER"),
        ColumnDef("total_incidents", "INTEGER"),
        ColumnDef("open_incidents", "INTEGER"),
        ColumnDef("resolved_incidents", "INTEGER"),
    ]
    STEP_PHASE_ORDER = 20

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return "Môi trường giao tiếp cư dân <-> Lễ tân <-> BQL, báo cáo sự vụ thực tế và di chuyển trực quan giữa các Khu vực (Zone) & Chốt/Pin (Checkpoint) trong khu đô thị."

    @classmethod
    def skill_dirs(cls) -> list:
        base = Path(__file__).resolve().parent / "urban_sim_skills"
        return [base / "resident", base / "common"]

    def __init__(
        self,
        project_name: str = "Khu đô thị",
        scenario_brief: str = "",
        personas: list[dict[str, Any]] | None = None,
        zones: list[dict[str, Any]] | None = None,
        checkpoints: list[dict[str, Any]] | None = None,
        bql_agent_ids: list[int] | None = None,
        resident_agent_ids: list[int] | None = None,
        events_log_path: str | None = None,
        map_width_m: float = 300.0,
        map_aspect_ratio: float = 1.6,
        tick_seconds: int = 300,
        compiled_routines: dict[str, list[dict[str, Any]]] | dict[int, list[dict[str, Any]]] | None = None,
        run_seed: int = 42,
    ):
        super().__init__()
        self._project_name = project_name
        self._scenario_brief = str(scenario_brief or "").strip()[:4000]
        self._personas: dict[int, dict[str, Any]] = {
            int(p["agent_id"]): dict(p) for p in (personas or [])
        }
        self._zones: dict[str, dict[str, Any]] = {}
        raw_zones = list(zones or [])
        cols = max(1, math.ceil(math.sqrt(max(1, len(raw_zones)))))
        for idx, z in enumerate(raw_zones):
            zkey = str(z["zone_key"])
            raw_sig = z.get("ambient_signals")
            if isinstance(raw_sig, list):
                sig_lines = [str(x).strip()[:350] for x in raw_sig if str(x).strip()][:6]
            else:
                sig_lines = [
                    ln.strip()[:350]
                    for ln in str(raw_sig or "").splitlines()
                    if ln.strip()
                ][:6]
            cx = z.get("center_x_pct")
            cy = z.get("center_y_pct")
            poly = z.get("polygon_points")
            if (cx is None or cy is None) and isinstance(poly, list) and len(poly) >= 3:
                try:
                    pts = [(float(pt[0]), float(pt[1])) for pt in poly]
                    cx = sum(p[0] for p in pts) / len(pts)
                    cy = sum(p[1] for p in pts) / len(pts)
                except (TypeError, ValueError, IndexError):
                    cx, cy = None, None
            if cx is None or cy is None:
                row_i, col_i = divmod(idx, cols)
                cx = round(14.0 + (col_i + 0.5) * (72.0 / cols), 2)
                cy = round(16.0 + (row_i + 0.5) * (68.0 / max(1, math.ceil(len(raw_zones) / cols))), 2)
            self._zones[zkey] = {
                **dict(z),
                "center_x_pct": round(float(cx), 2),
                "center_y_pct": round(float(cy), 2),
                "description": str(z.get("description") or "").strip()[:240],
                "ambient_signals_list": sig_lines,
            }

        self._checkpoints: dict[str, dict[str, Any]] = {}
        for cp in checkpoints or []:
            if not isinstance(cp, dict):
                continue
            ckey = str(cp.get("checkpoint_key") or "").strip().upper()
            if not ckey:
                continue
            self._checkpoints[ckey] = {
                **dict(cp),
                "checkpoint_key": ckey,
                "name": str(cp.get("name") or ckey).strip(),
                "x_pct": round(float(cp.get("x_pct") or 50.0), 2),
                "y_pct": round(float(cp.get("y_pct") or 50.0), 2),
                "icon_emoji": str(cp.get("icon_emoji") or "📍").strip() or "📍",
                "description_md": str(cp.get("description_md") or "").strip(),
                "zone_key": cp.get("zone_key"),
                "category": str(cp.get("category") or "general").strip().lower(),
            }

        self._bql_ids: set[int] = {int(x) for x in (bql_agent_ids or [])}
        self._resident_ids: set[int] = {int(x) for x in (resident_agent_ids or [])}
        self._events_log_path = events_log_path

        self._lock = asyncio.Lock()
        self._mailboxes: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._incidents: dict[str, UrbanIncident] = {}
        default_z = self._default_zone_key()
        self._agent_zones: dict[int, str] = {
            aid: str(meta.get("home_zone") or default_z)
            for aid, meta in self._personas.items()
        }
        self._agent_positions: dict[int, dict[str, Any]] = {}
        for aid, zkey in self._agent_zones.items():
            zx, zy = self._zone_center(zkey)
            self._agent_positions[aid] = {
                "x_pct": zx,
                "y_pct": zy,
                "zone_key": zkey,
                "checkpoint_key": None,
                "checkpoint_name": None,
                "activity": "",
                "movement_status": "idle",
                "updated_at": None,
            }
        self._last_move_event_seq: int = 0
        self._next_msg_id = 1
        self._next_inc_id = 1
        self._tick_seconds_hint: int = max(30, int(tick_seconds or 300))
        self._compiled_routines: dict[int, list[dict[str, Any]]] = {
            int(k): list(v)
            for k, v in (compiled_routines or {}).items()
            if isinstance(v, list)
        }
        self._manual_moved_in_tick: set[int] = set()
        self._curiosity_seed: int = int(run_seed or 42)
        self._step_idx: int = 0
        self._visited_checkpoints: dict[int, list[str]] = {}
        self._spatial_engine = SpatialMovementEngine(
            zones=self._zones,
            checkpoints=self._checkpoints,
            personas=self._personas,
            map_width_m=float(map_width_m or 300.0),
            map_aspect_ratio=float(map_aspect_ratio or 1.6),
        )

    def _zone_center(self, zone_key: str) -> tuple[float, float]:
        zmeta = self._zones.get(zone_key)
        if zmeta and zmeta.get("center_x_pct") is not None and zmeta.get("center_y_pct") is not None:
            return round(float(zmeta["center_x_pct"]), 2), round(float(zmeta["center_y_pct"]), 2)
        return 50.0, 50.0

    def _default_zone_key(self) -> str:
        for zk, zv in self._zones.items():
            if str(zv.get("zone_type") or "").upper() == "LOBBY":
                return zk
        if self._zones:
            return next(iter(self._zones.keys()))
        return "LOBBY_MAIN"

    def _persona_label(self, agent_id: int) -> tuple[str, str]:
        meta = self._personas.get(int(agent_id), {})
        return str(meta.get("full_name") or f"Agent-{agent_id}"), str(
            meta.get("role_title") or ""
        )

    @staticmethod
    def resolve_contention_tiebreak(
        contender_agent_ids: list[int],
        *,
        run_seed: int,
        step_idx: int,
        resource_key: str,
    ) -> int:
        """Deterministic seeded tiebreak when multiple agents contend for the same resource in a tick (QA-V3-25)."""
        unique_sorted = sorted({int(x) for x in contender_agent_ids})
        if not unique_sorted:
            raise ValueError("contender_agent_ids must not be empty")
        if len(unique_sorted) == 1:
            return unique_sorted[0]
        from agentsociety2.backend.services.urban_sim.reproducibility import (
            derive_subsystem_seed,
        )

        s = derive_subsystem_seed(int(run_seed), "tiebreak", int(step_idx), str(resource_key))
        return unique_sorted[s % len(unique_sorted)]

    def _default_receptionist_id(self) -> int:
        for aid, meta in self._personas.items():
            if meta.get("role_code") == "BQL_RECEPTIONIST":
                return int(aid)
        return next(iter(sorted(self._bql_ids)), 1)

    def _resolve_agents_run_dir(self) -> Path | None:
        if self._events_log_path:
            return Path(self._events_log_path).parent
        if self._workspace_root is not None:
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _read_agent_life_and_human_state(self, aid: int) -> tuple[str, float, float, float]:
        """Read (life_state, health, fatigue, stress) from agent workspace SSOT files."""
        rdir = self._resolve_agents_run_dir()
        if rdir is None:
            return ("ACTIVE", 1.0, 0.0, 0.2)
        st_dir = rdir / "agents" / f"agent_{int(aid):04d}" / "state"
        life_state = "ACTIVE"
        health = 1.0
        fatigue = 0.0
        stress = 0.2
        life_path = st_dir / "life.json"
        if life_path.is_file():
            try:
                ld = json.loads(life_path.read_text(encoding="utf-8"))
                if isinstance(ld, dict):
                    raw_ls = str(ld.get("life_state") or "ACTIVE").strip().upper()
                    life_state = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
            except Exception:
                pass
        hs_path = st_dir / "human_state.json"
        if hs_path.is_file():
            try:
                hd = json.loads(hs_path.read_text(encoding="utf-8"))
                if isinstance(hd, dict):
                    if hd.get("life_state"):
                        raw_ls = str(hd.get("life_state")).strip().upper()
                        life_state = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
                    health = float(hd.get("health", health))
                    fatigue = float(hd.get("fatigue", fatigue))
                    stress = float(hd.get("stress", stress))
            except Exception:
                pass
        return (life_state, health, fatigue, stress)

    def _check_life_gate_error(self, aid: int, action: str) -> dict[str, Any] | None:
        ls, _, _, _ = self._read_agent_life_and_human_state(aid)
        if ls in {"HOSPITALIZED", "INCAPACITATED"}:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể thực hiện '{action}'.",
            }
        return None

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        payload = {
            "mailboxes": {str(k): v for k, v in self._mailboxes.items()},
            "incidents": {
                k: v.model_dump(mode="json") for k, v in self._incidents.items()
            },
            "agent_zones": {str(k): v for k, v in self._agent_zones.items()},
            "agent_positions": {str(k): v for k, v in self._agent_positions.items()},
            "last_move_event_seq": int(self._last_move_event_seq),
            "step_idx": int(self._step_idx),
            "spatial_engine": self._spatial_engine.to_dict(),
            "curiosity_seed": int(self._curiosity_seed),
            "visited_checkpoints": {str(k): list(v) for k, v in self._visited_checkpoints.items()},
            "next_msg_id": self._next_msg_id,
            "next_inc_id": self._next_inc_id,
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
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self._mailboxes = defaultdict(
            list,
            {int(k): list(v) for k, v in (state.get("mailboxes") or {}).items()},
        )
        self._incidents = {
            k: UrbanIncident.model_validate(v)
            for k, v in (state.get("incidents") or {}).items()
        }
        for k, v in (state.get("agent_zones") or {}).items():
            self._agent_zones[int(k)] = str(v)

        saved_positions = state.get("agent_positions") or {}
        if isinstance(saved_positions, dict):
            for k, pos in saved_positions.items():
                if not isinstance(pos, dict):
                    continue
                aid = int(k)
                zkey = str(pos.get("zone_key") or self._agent_zones.get(aid, self._default_zone_key()))
                zx, zy = self._zone_center(zkey)
                self._agent_positions[aid] = {
                    "x_pct": round(float(pos.get("x_pct") if pos.get("x_pct") is not None else zx), 2),
                    "y_pct": round(float(pos.get("y_pct") if pos.get("y_pct") is not None else zy), 2),
                    "zone_key": zkey,
                    "checkpoint_key": pos.get("checkpoint_key"),
                    "checkpoint_name": pos.get("checkpoint_name"),
                    "activity": str(pos.get("activity") or ""),
                    "movement_status": str(pos.get("movement_status") or "idle"),
                    "updated_at": pos.get("updated_at"),
                }
        for aid, zkey in self._agent_zones.items():
            if aid not in self._agent_positions:
                zx, zy = self._zone_center(zkey)
                self._agent_positions[aid] = {
                    "x_pct": zx,
                    "y_pct": zy,
                    "zone_key": zkey,
                    "checkpoint_key": None,
                    "checkpoint_name": None,
                    "activity": "",
                    "movement_status": "idle",
                    "updated_at": None,
                }
        self._last_move_event_seq = int(state.get("last_move_event_seq") or 0)
        self._step_idx = int(state.get("step_idx") or 0)
        self._spatial_engine.load_dict(state.get("spatial_engine"))
        if state.get("curiosity_seed") is not None:
            self._curiosity_seed = int(state["curiosity_seed"])
        raw_visited = state.get("visited_checkpoints") or {}
        if isinstance(raw_visited, dict):
            self._visited_checkpoints = {int(k): list(v) for k, v in raw_visited.items() if isinstance(v, list)}
        self._next_msg_id = int(state.get("next_msg_id") or 1)
        self._next_inc_id = int(state.get("next_inc_id") or 1)
        return True

    def _build_ambient_context(
        self,
        agent_id: int,
        current_zone: str,
        nearby_cps: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Tạo tín hiệu bối cảnh vận hành khu đô thị 100% động theo cấu hình Zone trong DB & khung giờ."""
        sim_dt = getattr(self, "t", None)
        sim_time_iso = sim_dt.isoformat() if isinstance(sim_dt, datetime) else ""
        h = sim_dt.hour if isinstance(sim_dt, datetime) else 9
        m = sim_dt.minute if isinstance(sim_dt, datetime) else 0

        zone_meta = self._zones.get(current_zone, {})
        zone_name = str(zone_meta.get("name") or current_zone)
        zone_desc = str(zone_meta.get("description") or "").strip()
        configured_signals = list(zone_meta.get("ambient_signals_list") or [])
        routine_slot = resolve_active_routine_slot(
            self._compiled_routines.get(agent_id),
            sim_dt if isinstance(sim_dt, datetime) else None,
        )

        if 6 <= h < 9:
            time_band = "MORNING_RUSH"
            rhythm_note = (
                f"Ca sáng cao điểm tại {zone_name} ({self._project_name}): khung giờ cư dân đi làm/đi học "
                "và các bộ phận BQL (Lễ tân, Kỹ thuật, An ninh, Kế toán Công nợ) khởi động rà soát vận hành."
            )
        elif 9 <= h < 12:
            time_band = "MORNING_WORK"
            rhythm_note = (
                f"Khung giờ hành chính buổi sáng tại {zone_name} ({self._project_name}): tiếp nhận và giải quyết "
                "phản ánh cư dân, phiếu yêu cầu, công việc bảo trì, bãi đỗ xe và công nợ/phí dịch vụ."
            )
        elif 12 <= h < 14:
            time_band = "NOON_REST"
            rhythm_note = (
                f"Giờ nghỉ trưa tại {zone_name} ({self._project_name}): hạn chế tiếng ồn/thi công, "
                "trực sảnh và giao nhận bưu kiện nhẹ."
            )
        elif 14 <= h < 17:
            time_band = "AFTERNOON_OPS"
            rhythm_note = (
                f"Khung giờ hành chính buổi chiều tại {zone_name} ({self._project_name}): xử lý nốt công việc trong ngày, "
                "giao nhận bưu phẩm và đối chiếu thông báo/phí dịch vụ."
            )
        elif 17 <= h < 21:
            time_band = "EVENING_RUSH"
            rhythm_note = (
                f"Giờ cao điểm buổi tối tại {zone_name} ({self._project_name}): mật độ đi lại và gửi xe tăng cao, "
                "tải điện nước sinh hoạt và chiếu sáng hành lang tăng."
            )
        else:
            time_band = "QUIET_NIGHT"
            rhythm_note = (
                f"Khung giờ yên tĩnh ban đêm tại {zone_name} ({self._project_name}): siết chặt kiểm soát ra vào, "
                "thẻ từ, an ninh và tiếng ồn khu căn hộ."
            )

        building_signals: list[str] = list(configured_signals)
        if not building_signals and zone_desc:
            building_signals.append(f"Ngữ cảnh khu vực {zone_name}: {zone_desc}")
        if routine_slot:
            building_signals.append(
                f"Nhịp sinh hoạt cá nhân hiện tại: {routine_slot.get('activity')} "
                f"(mục tiêu: {routine_slot.get('target_checkpoint') or routine_slot.get('target_zone')}, "
                f"mục đích: {routine_slot.get('purpose')})."
            )
        else:
            building_signals.append(rhythm_note)

        open_in_zone = sum(
            1
            for inc in self._incidents.values()
            if inc.status != "RESOLVED" and inc.zone_key == current_zone
        )
        open_total = sum(1 for inc in self._incidents.values() if inc.status != "RESOLVED")
        has_own_open = any(
            inc.reporter_id == agent_id and inc.status != "RESOLVED"
            for inc in self._incidents.values()
        )
        receptionist_id = self._default_receptionist_id()
        cp_list_txt = ", ".join(
            f"{c.get('icon_emoji', '📍')} {c.get('checkpoint_key')} ({c.get('name')})"
            for c in (nearby_cps or [])[:5]
        )
        cp_hint = ""
        if cp_list_txt:
            cp_hint = (
                f" Các Chốt thực địa gần đây trên Bản đồ Số: {cp_list_txt}. "
                "Hãy chủ động gọi ask_env(..., readonly=False) với move_to_checkpoint hoặc move_to_zone để di chuyển trực quan trên bản đồ."
            )
        elif self._checkpoints:
            cp_hint = (
                f" Trên Bản đồ Số hiện có {len(self._checkpoints)} Chốt/Pin địa điểm trong map_context.nearby_checkpoints: "
                "hãy chủ động gọi ask_env(..., readonly=False) với move_to_checkpoint hoặc move_to_zone để di chuyển trực quan trên bản đồ."
            )

        if agent_id in self._bql_ids:
            guidance = (
                f"Bạn là nhân sự Ban Quản lý (BQL) đang công tác tại {zone_name} ({current_zone}) lúc {h:02d}:{m:02d} "
                f"(toàn dự án đang có {open_total} sự vụ mở). Hãy kiểm tra hộp thư/sự vụ được giao, tác nghiệp QLTN đúng vai trò "
                "và chủ động tuần tra / kiểm tra hiện trường thực tế (đặc biệt trong lúc chờ CSKH phản hồi)."
                + (
                    cp_hint
                    or " Khi di chuyển giữa các khu vực làm việc, hãy gọi move_to_zone (readonly=False)."
                )
            )
        else:
            guidance = (
                (
                    "Bạn đang có sự vụ mở chưa đóng: ưu tiên kiểm tra tin nhắn mới từ Lễ tân/BQL để phối hợp, chỉ nhắn thêm nếu cần hỏi tiến độ hoặc phản hồi mới (gọi ask_env với readonly=False)."
                    + cp_hint
                )
                if has_own_open
                else (
                    "Bạn là cư dân thật tại căn hộ của mình. Hãy đối chiếu ĐÚNG thông tin căn hộ, số nhân khẩu và phương tiện/thẻ trong hồ sơ <agent> với building_signals tại "
                    f"{zone_name} ({current_zone}) lúc {h:02d}:{m:02d}: nếu phát sinh nhu cầu hoặc bất tiện thực tế, "
                    f"hãy chủ động gọi ask_env(..., readonly=False) dùng report_resident_incident hoặc send_urban_message tới Lễ tân (agent_id={receptionist_id})."
                    + cp_hint
                )
            )
        return {
            "project_name": self._project_name,
            "scenario_brief": self._scenario_brief,
            "sim_time": sim_time_iso,
            "time_band": time_band,
            "zone_key": current_zone,
            "current_zone_detail": {
                "zone_key": current_zone,
                "name": zone_name,
                "zone_type": str(zone_meta.get("zone_type") or ""),
                "description": zone_desc,
                "ambient_signals": configured_signals,
            },
            "building_signals": building_signals,
            "routine_slot": routine_slot,
            "open_incidents_in_zone": open_in_zone,
            "open_incidents_total": open_total,
            "has_own_open_incident": has_own_open,
            "autonomy_guidance": guidance,
        }

    @tool(readonly=True, kind="observe")
    async def observe_urban_inbox(self, agent_id: int) -> dict[str, Any]:
        """Quan sát hộp thư đến, các sự vụ liên quan và danh bạ khu vực/nhân sự của agent."""
        aid = effective_caller_agent_id(agent_id)
        async with self._lock:
            inbox = self._mailboxes.get(aid, [])
            unread = [m for m in inbox if not m.get("read")]
            for m in unread:
                m["read"] = True
            recent_inbox = inbox[-8:]

            if aid in self._bql_ids:
                visible_incidents = [
                    inc.model_dump(mode="json")
                    for inc in self._incidents.values()
                    if inc.status != "RESOLVED"
                ][-15:]
            else:
                visible_incidents = [
                    inc.model_dump(mode="json")
                    for inc in self._incidents.values()
                    if inc.reporter_id == aid
                ][-10:]

            bql_contacts = [
                {
                    "agent_id": m["agent_id"],
                    "full_name": m["full_name"],
                    "role_title": m["role_title"],
                    "zone": m.get("home_zone"),
                }
                for m in self._personas.values()
                if m.get("group_type") == "BQL"
                and self._read_agent_life_and_human_state(int(m["agent_id"]))[0]
                not in {"HOSPITALIZED", "INCAPACITATED"}
            ]
            current_zone = self._agent_zones.get(aid, self._default_zone_key())
            cur_pos = self._agent_positions.get(aid) or {}
            cur_cp = cur_pos.get("checkpoint_key")
            cur_x = float(cur_pos.get("x_pct") if cur_pos.get("x_pct") is not None else self._zone_center(current_zone)[0])
            cur_y = float(cur_pos.get("y_pct") if cur_pos.get("y_pct") is not None else self._zone_center(current_zone)[1])
            nearby_cps: list[dict[str, Any]] = []
            if self._checkpoints:
                # Filter out the agent's current checkpoint so observe never nudges a self-loop
                candidate_cps = [
                    cp
                    for cp in self._checkpoints.values()
                    if cp.get("checkpoint_key") != cur_cp
                ]
                ranked = sorted(
                    candidate_cps,
                    key=lambda cp: (
                        0 if cp.get("zone_key") == current_zone else 1,
                        math.hypot(float(cp["x_pct"]) - cur_x, float(cp["y_pct"]) - cur_y),
                    ),
                )[:12]
                for cp in ranked:
                    raw_md = str(cp.get("description_md") or "").replace("#", "").strip()
                    first_line = next((ln.strip(" -*") for ln in raw_md.splitlines() if ln.strip()), "")
                    nearby_cps.append(
                        {
                            "checkpoint_key": cp["checkpoint_key"],
                            "name": cp["name"],
                            "icon_emoji": cp.get("icon_emoji") or "📍",
                            "zone_key": cp.get("zone_key"),
                            "category": cp.get("category") or "general",
                            "summary": first_line[:120],
                        }
                    )

            ambient = self._build_ambient_context(aid, current_zone, nearby_cps=nearby_cps)
            return {
                "agent_id": aid,
                "current_zone": current_zone,
                "current_checkpoint_key": cur_pos.get("checkpoint_key"),
                "current_x_pct": round(cur_x, 2),
                "current_y_pct": round(cur_y, 2),
                "current_activity": cur_pos.get("activity") or "",
                "map_context": {
                    "current_zone": current_zone,
                    "current_checkpoint_key": cur_pos.get("checkpoint_key"),
                    "current_x_pct": round(cur_x, 2),
                    "current_y_pct": round(cur_y, 2),
                    "current_activity": cur_pos.get("activity") or "",
                    "movement_status": cur_pos.get("movement_status") or "idle",
                    "active_segment": self._spatial_engine.active_segments.get(aid),
                    "nearby_checkpoints": nearby_cps,
                },
                "sim_time": ambient["sim_time"],
                "building_context": ambient,
                "unread_count": len(unread),
                "recent_messages": recent_inbox,
                "visible_incidents": visible_incidents,
                "bql_contacts": bql_contacts if aid in self._bql_ids else [
                    c for c in bql_contacts if c["agent_id"] == self._default_receptionist_id()
                ],
                "zones": list(self._zones.keys()),
                "zone_details": [
                    {
                        "zone_key": zk,
                        "name": zv.get("name", zk),
                        "zone_type": zv.get("zone_type", ""),
                        "description": zv.get("description", ""),
                        "ambient_signals": zv.get("ambient_signals_list", []),
                    }
                    for zk, zv in self._zones.items()
                ],
            }

    @tool(readonly=False)
    async def report_resident_incident(
        self,
        agent_id: int,
        title: str,
        description: str,
        zone_key: str = "",
        recipient_agent_id: int | None = None,
        priority: str = "NORMAL",
    ) -> dict[str, Any]:
        """Gửi báo cáo sự vụ/yêu cầu dịch vụ từ cư dân (hoặc nhân sự) tới Lễ tân."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "report_resident_incident")
        if blocked is not None:
            return blocked
        target_id = int(recipient_agent_id or self._default_receptionist_id())
        async with self._lock:
            inc_id = f"INC-{self._next_inc_id:04d}"
            self._next_inc_id += 1
            r_name, r_role = self._persona_label(aid)
            zone = zone_key.strip() or self._agent_zones.get(aid, self._default_zone_key())
            now_str = self.t.isoformat()
            inc = UrbanIncident(
                incident_id=inc_id,
                reporter_id=aid,
                reporter_name=r_name,
                zone_key=zone,
                title=title.strip() or "Phản ánh cư dân",
                description=description.strip(),
                priority=priority.upper() if priority.upper() in {"LOW", "NORMAL", "HIGH", "URGENT"} else "NORMAL",
                status="OPEN",
                created_at=now_str,
                updated_at=now_str,
            )
            self._incidents[inc_id] = inc

            msg_id = self._next_msg_id
            self._next_msg_id += 1
            msg = {
                "message_id": msg_id,
                "sender_id": aid,
                "sender_name": r_name,
                "recipient_id": target_id,
                "incident_id": inc_id,
                "content": f"[{inc_id} - {inc.title}] {inc.description}",
                "timestamp": now_str,
                "read": False,
            }
            self._mailboxes[target_id].append(msg)

        t_name, _ = self._persona_label(target_id)
        append_urban_event(
            self._events_log_path,
            stream="COMM",
            agent_id=aid,
            agent_name=r_name,
            role_title=r_role,
            action="report_resident_incident",
            summary=f"{r_name} -> {t_name}: [{inc_id}] {inc.title}",
            sim_time=self.t,
            details={"incident": inc.model_dump(mode="json"), "recipient_id": target_id},
        )
        return {"ok": True, "incident": inc.model_dump(mode="json"), "sent_to_agent_id": target_id}

    @tool(readonly=False)
    async def send_urban_message(
        self,
        agent_id: int,
        recipient_agent_id: int,
        content: str,
        related_incident_id: str = "",
    ) -> dict[str, Any]:
        """Gửi tin nhắn trao đổi trực tiếp giữa Cư dân ↔ Lễ tân hoặc điều phối giữa các nhân sự BQL."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "send_urban_message")
        if blocked is not None:
            return blocked
        target_id = int(recipient_agent_id)
        if target_id not in self._personas:
            return {"ok": False, "error": f"Không tìm thấy người nhận agent_id={target_id}"}

        async with self._lock:
            msg_id = self._next_msg_id
            self._next_msg_id += 1
            s_name, s_role = self._persona_label(aid)
            t_name, _ = self._persona_label(target_id)
            now_str = self.t.isoformat()
            msg = {
                "message_id": msg_id,
                "sender_id": aid,
                "sender_name": s_name,
                "recipient_id": target_id,
                "incident_id": related_incident_id.strip() or None,
                "content": content.strip(),
                "timestamp": now_str,
                "read": False,
            }
            self._mailboxes[target_id].append(msg)

        append_urban_event(
            self._events_log_path,
            stream="COMM",
            agent_id=aid,
            agent_name=s_name,
            role_title=s_role,
            action="send_urban_message",
            summary=f"{s_name} -> {t_name}: {content.strip()[:140]}",
            sim_time=self.t,
            details={"recipient_id": target_id, "recipient_name": t_name, "incident_id": related_incident_id, "content": content.strip()},
        )
        return {"ok": True, "message_id": msg_id, "recipient_id": target_id}

    @tool(readonly=False)
    async def manage_incident(
        self,
        agent_id: int,
        incident_id: str,
        new_status: str = "IN_PROGRESS",
        assign_to_agent_id: int | None = None,
        resolution_note: str = "",
    ) -> dict[str, Any]:
        """Điều phối/cập nhật trạng thái sự vụ nội bộ (Chỉ dành cho Ban Quản Lý)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "manage_incident")
        if blocked is not None:
            return blocked
        if aid not in self._bql_ids:
            return {
                "ok": False,
                "error": "ACCESS_DENIED: Cư dân không có quyền điều phối sự vụ nội bộ BQL.",
            }
        allowed_status = {"OPEN", "ASSIGNED", "IN_PROGRESS", "RESOLVED"}
        st = new_status.strip().upper()
        if st not in allowed_status:
            return {"ok": False, "error": f"Trạng thái '{new_status}' không hợp lệ."}

        async with self._lock:
            inc = self._incidents.get(incident_id.strip())
            if inc is None:
                return {"ok": False, "error": f"Không tìm thấy sự vụ {incident_id}"}

            # Physical tool constraint check (INV-P01 / Phase 1 WI-02)
            if st == "RESOLVED":
                tool_block = self._check_incident_required_tool_locked(aid, inc)
                if tool_block is not None:
                    actor_name, actor_role = self._persona_label(aid)
                    append_urban_event(
                        self._events_log_path,
                        stream="INCIDENT",
                        agent_id=aid,
                        agent_name=actor_name,
                        role_title=actor_role,
                        action="manage_incident",
                        summary=f"[{inc.incident_id}] Bị chặn hoàn tất: thiếu dụng cụ chuyên dụng ({', '.join(tool_block.get('required_tags', []))})",
                        sim_time=self.t,
                        ok=False,
                        details={"incident_id": inc.incident_id, **tool_block},
                    )
                    return tool_block

            inc.status = st
            if assign_to_agent_id is not None:
                inc.assigned_to_id = int(assign_to_agent_id)
            if resolution_note.strip():
                inc.resolution_note = resolution_note.strip()
            inc.updated_at = self.t.isoformat()

            actor_name, actor_role = self._persona_label(aid)
            if assign_to_agent_id is not None and int(assign_to_agent_id) in self._personas:
                msg_id = self._next_msg_id
                self._next_msg_id += 1
                self._mailboxes[int(assign_to_agent_id)].append(
                    {
                        "message_id": msg_id,
                        "sender_id": aid,
                        "sender_name": actor_name,
                        "recipient_id": int(assign_to_agent_id),
                        "incident_id": inc.incident_id,
                        "content": f"[Phân công {inc.incident_id}] {inc.title} — Trạng thái: {st}. {resolution_note.strip()}",
                        "timestamp": inc.updated_at,
                        "read": False,
                    }
                )
            inc_dump = inc.model_dump(mode="json")

        append_urban_event(
            self._events_log_path,
            stream="INCIDENT",
            agent_id=aid,
            agent_name=actor_name,
            role_title=actor_role,
            action="manage_incident",
            summary=f"[{inc.incident_id}] -> {st} ({resolution_note.strip()[:100] or 'Cập nhật xử lý'})",
            sim_time=self.t,
            details=inc_dump,
        )
        return {"ok": True, "incident": inc_dump}

    def _read_physical_assets_state(self) -> dict[str, Any] | None:
        rdir = self._resolve_agents_run_dir()
        if rdir is None:
            return None
        p = rdir / "state" / "physical_assets_state.json"
        if not p.is_file():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _check_incident_required_tool_locked(self, aid: int, inc: UrbanIncident) -> dict[str, Any] | None:
        """Enforce physical tool possession/deployment before resolving technical/safety incidents (INV-P01)."""
        phys = self._read_physical_assets_state()
        if not phys:
            return None
        assets_map = phys.get("assets")
        if not isinstance(assets_map, dict) or not assets_map:
            return None

        text_blob = f"{inc.title} {inc.description}".lower()
        tag_rules: list[tuple[tuple[str, ...], str]] = [
            (("chập điện", "mất điện", "tủ điện", "bóng đèn", "điện hành lang", "electrical"), "electrical"),
            (("rò rỉ nước", "vỡ ống", "áp lực nước", "tụt áp", "bơm nước", "ngập nước", "plumbing"), "plumbing"),
            (("cháy", "khói", "pccc", "hỏa hoạn", "báo cháy", "fire"), "fire"),
            (("thang máy", "kẹt thang", "rung lắc", "cabin", "elevator"), "elevator"),
        ]
        required_tags: list[str] = []
        for keywords, tag in tag_rules:
            if any(kw in text_blob for kw in keywords):
                required_tags.append(tag)
        if not required_tags:
            return None

        # Only enforce if at least one portable tool with those tags exists in the project's physical assets
        eligible_assets = [
            a
            for a in assets_map.values()
            if isinstance(a, dict)
            and a.get("portable")
            and set(required_tags).intersection({str(t).lower() for t in (a.get("tags") or [])})
        ]
        if not eligible_assets:
            return None

        inv_codes = set((phys.get("agent_inventory") or {}).get(str(aid)) or [])
        for code in inv_codes:
            ast = assets_map.get(code)
            if isinstance(ast, dict) and ast.get("status") != "BROKEN":
                if set(required_tags).intersection({str(t).lower() for t in (ast.get("tags") or [])}):
                    return None

        # Also allow if an eligible tool is already DEPLOYED in the incident's zone or for this incident
        for ast in eligible_assets:
            if ast.get("status") == "DEPLOYED" and (
                ast.get("deployed_zone") == inc.zone_key
                or ast.get("deployed_incident_id") == inc.incident_id
            ):
                return None

        suggested = [f"{a.get('asset_code')} ({a.get('name')})" for a in eligible_assets[:3]]
        return {
            "ok": False,
            "code": "MISSING_REQUIRED_TOOL",
            "required_tags": required_tags,
            "suggested_assets": suggested,
            "error": (
                f"Không thể đánh dấu RESOLVED cho sự vụ '{inc.title}' vì bạn chưa mang theo hoặc triển khai "
                f"dụng cụ chuyên dụng phù hợp ({', '.join(suggested)}). Hãy gọi checkout_asset_tool / deploy_asset_tool trước."
            ),
        }

    def _sync_world_hazards_locked(self) -> dict[str, Any] | None:
        rdir = self._resolve_agents_run_dir()
        if rdir is None:
            return None
        haz_path = rdir / "state" / "world_hazards.json"
        if not haz_path.is_file():
            return None
        try:
            data = json.loads(haz_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        blocked_z = [str(z) for z in (data.get("blocked_zones") or []) if str(z)]
        closed_cp = [str(c) for c in (data.get("closed_checkpoints") or []) if str(c)]
        self._spatial_engine.set_blocked_locations(
            blocked_zones=blocked_z,
            blocked_checkpoints=closed_cp,
        )
        return data

    def _apply_planned_move_locked(
        self,
        *,
        aid: int,
        action: str,
        target_zone: str,
        target_xy: tuple[float, float],
        target_checkpoint_key: str | None = None,
        target_checkpoint_name: str | None = None,
        icon_emoji: str = "📍",
        purpose: str = "moving",
        activity: str = "",
        note: str = "",
        source: str = "agent",
        allow_blocked_destination: bool = False,
        travel_mode_override: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Execute ``SpatialMovementEngine.start_move`` and update state under ``self._lock``."""
        prev_zone = self._agent_zones.get(aid, self._default_zone_key())
        prev_pos = self._agent_positions.get(aid) or {
            "x_pct": self._zone_center(prev_zone)[0],
            "y_pct": self._zone_center(prev_zone)[1],
            "zone_key": prev_zone,
            "checkpoint_key": None,
            "checkpoint_name": None,
            "activity": "",
            "movement_status": "idle",
        }
        from_x = float(prev_pos.get("x_pct") if prev_pos.get("x_pct") is not None else self._zone_center(prev_zone)[0])
        from_y = float(prev_pos.get("y_pct") if prev_pos.get("y_pct") is not None else self._zone_center(prev_zone)[1])
        from_cp = prev_pos.get("checkpoint_key")
        now_dt = getattr(self, "t", None)
        now_str = now_dt.isoformat() if isinstance(now_dt, datetime) else ""

        self._sync_world_hazards_locked()
        _, health_val, fatigue_val, _ = self._read_agent_life_and_human_state(aid)
        sp_meta = self._spatial_engine.personas.setdefault(aid, {"agent_id": aid})
        sp_meta["health"] = health_val
        sp_meta["fatigue"] = fatigue_val

        # Read active vehicle travel mode from PhysicalAssetEnv IPC SSOT (WI-02)
        travel_mode = "walk"
        speed_override: float | None = None
        phys_state = self._read_physical_assets_state()
        if isinstance(phys_state, dict):
            veh_info = (phys_state.get("agent_vehicles") or {}).get(str(aid))
            if isinstance(veh_info, dict):
                travel_mode = str(veh_info.get("travel_mode") or "walk")
                if veh_info.get("speed_mps"):
                    speed_override = float(veh_info["speed_mps"])

        if travel_mode_override:
            travel_mode = str(travel_mode_override)

        plan = self._spatial_engine.start_move(
            agent_id=aid,
            current_pos=prev_pos,
            target_zone=target_zone,
            target_checkpoint_key=target_checkpoint_key,
            target_checkpoint_name=target_checkpoint_name,
            target_xy=target_xy,
            purpose=purpose,
            activity=activity,
            now=now_dt if isinstance(now_dt, datetime) else None,
            tick_budget_seconds=self._tick_seconds_hint,
            travel_mode=travel_mode,
            speed_override_mps=speed_override,
            allow_blocked_destination=allow_blocked_destination,
        )
        if plan.get("already_here"):
            return plan, None
        if plan.get("trapped"):
            self._agent_positions[aid] = {
                **prev_pos,
                "movement_status": "trapped",
                "activity": activity or prev_pos.get("activity") or "",
                "updated_at": now_str,
            }
            return plan, None

        seg = plan["segment"]
        end_zone = str(plan["tick_end_zone"])
        end_x = float(plan["tick_end_x_pct"])
        end_y = float(plan["tick_end_y_pct"])
        end_cp = plan["tick_end_checkpoint_key"]
        end_cp_name = plan["tick_end_checkpoint_name"]
        mv_status = str(plan["movement_status"])

        self._agent_zones[aid] = end_zone
        self._agent_positions[aid] = {
            "x_pct": end_x,
            "y_pct": end_y,
            "zone_key": end_zone,
            "floor": int(plan.get("tick_end_floor", prev_pos.get("floor", 0))),
            "checkpoint_key": end_cp,
            "checkpoint_name": end_cp_name,
            "activity": activity or (target_checkpoint_name or ""),
            "movement_status": mv_status,
            "updated_at": now_str,
        }
        if source == "agent":
            self._manual_moved_in_tick.add(aid)
        if target_checkpoint_key:
            hist = self._visited_checkpoints.setdefault(aid, [])
            if target_checkpoint_key not in hist:
                hist.append(target_checkpoint_key)

        name, role = self._persona_label(aid)
        summary = (
            f"{name} -> {icon_emoji} {target_checkpoint_name}"
            if target_checkpoint_key and target_checkpoint_name
            else f"{name} di chuyển {prev_zone} -> {target_zone}"
        )
        if activity:
            summary += f" ({activity})"
        event_spec = {
            "stream": "COMM",
            "agent_id": aid,
            "agent_name": name,
            "role_title": role,
            "action": action,
            "summary": summary,
            "sim_time": now_dt,
            "details": {
                "from_zone": prev_zone,
                "to_zone": target_zone,
                "from_checkpoint_key": from_cp,
                "checkpoint_key": target_checkpoint_key,
                "checkpoint_name": target_checkpoint_name,
                "icon_emoji": icon_emoji,
                "from_x_pct": round(from_x, 2),
                "from_y_pct": round(from_y, 2),
                "to_x_pct": end_x,
                "to_y_pct": end_y,
                "dest_x_pct": round(float(target_xy[0]), 2),
                "dest_y_pct": round(float(target_xy[1]), 2),
                "activity": activity or (target_checkpoint_name or ""),
                "movement_status": mv_status,
                "purpose": seg["purpose"],
                "polyline": seg["polyline"],
                "distance_m": seg["distance_m"],
                "speed_mps": seg["speed_mps"],
                "eta_seconds": seg["eta_seconds"],
                "depart_sim": seg["depart_sim"],
                "arrive_sim": seg["arrive_sim"],
                "in_transit": bool(plan["in_transit"]),
                "source": source,
                "note": note.strip()[:200],
            },
        }
        return {
            "ok": True,
            "already_here": False,
            "agent_id": aid,
            "zone_key": end_zone,
            "destination_zone": target_zone,
            "checkpoint_key": target_checkpoint_key,
            "checkpoint_name": target_checkpoint_name,
            "icon_emoji": icon_emoji,
            "x_pct": end_x,
            "y_pct": end_y,
            "activity": activity or (target_checkpoint_name or ""),
            "movement_status": mv_status,
            "purpose": seg["purpose"],
            "eta_seconds": seg["eta_seconds"],
            "distance_m": seg["distance_m"],
            "in_transit": bool(plan["in_transit"]),
            "polyline": seg["polyline"],
        }, event_spec

    @tool(readonly=False)
    async def move_to_zone(
        self,
        agent_id: int,
        zone_key: str,
        activity: str = "",
        reason: str = "",
        purpose: str = "moving",
    ) -> dict[str, Any]:
        """Di chuyển sang khu vực (Zone) khác trong khu đô thị dọc theo đồ thị lối đi với tốc độ & ETA thực tế."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "move_to_zone")
        if blocked is not None:
            return blocked
        z = zone_key.strip()
        if self._zones and z not in self._zones:
            return {"ok": False, "error": f"Khu vực '{z}' không tồn tại. Khả dụng: {list(self._zones.keys())}"}
        to_x, to_y = self._zone_center(z)
        act_text = (activity or reason or "").strip()[:140]
        purp = purpose.strip() or "moving"
        async with self._lock:
            res, ev_spec = self._apply_planned_move_locked(
                aid=aid,
                action="move_to_zone",
                target_zone=z,
                target_xy=(to_x, to_y),
                purpose=purp,
                activity=act_text,
                note=reason,
                source="agent",
            )
        if ev_spec is not None:
            ev_rec = append_urban_event(self._events_log_path, **ev_spec)
            if isinstance(ev_rec, dict) and ev_rec.get("seq"):
                self._last_move_event_seq = max(self._last_move_event_seq, int(ev_rec["seq"]))
        return res

    @tool(readonly=False)
    async def move_to_checkpoint(
        self,
        agent_id: int,
        checkpoint_key: str,
        activity: str = "",
        note: str = "",
        purpose: str = "",
    ) -> dict[str, Any]:
        """Di chuyển tới một Chốt/Pin địa điểm cụ thể trên Bản đồ Số dọc đồ thị lối đi với ETA & trạng thái mục đích."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "move_to_checkpoint")
        if blocked is not None:
            return blocked
        ckey = checkpoint_key.strip().upper()
        cp = self._checkpoints.get(ckey)
        if cp is None:
            for item in self._checkpoints.values():
                if item.get("name", "").strip().lower() == checkpoint_key.strip().lower():
                    cp = item
                    ckey = item["checkpoint_key"]
                    break
        if cp is None:
            return {
                "ok": False,
                "error": f"Chốt '{checkpoint_key}' không tồn tại trên Bản đồ Số. Khả dụng: {list(self._checkpoints.keys())[:15]}",
            }
        to_x = round(float(cp["x_pct"]), 2)
        to_y = round(float(cp["y_pct"]), 2)
        cp_zone = cp.get("zone_key")
        act_text = (activity or note or "").strip()[:140]
        cat = str(cp.get("category") or "general").lower()
        default_purpose = {
            "security": "patrol",
            "facility": "work",
            "service": "work",
            "amenity": "leisure",
        }.get(cat, "moving")
        resolved_purpose = (purpose or default_purpose).strip().lower()
        async with self._lock:
            prev_zone = self._agent_zones.get(aid, self._default_zone_key())
            next_zone = str(cp_zone) if cp_zone and (not self._zones or cp_zone in self._zones) else prev_zone
            res, ev_spec = self._apply_planned_move_locked(
                aid=aid,
                action="move_to_checkpoint",
                target_zone=next_zone,
                target_xy=(to_x, to_y),
                target_checkpoint_key=ckey,
                target_checkpoint_name=cp["name"],
                icon_emoji=str(cp.get("icon_emoji") or "📍"),
                purpose=resolved_purpose,
                activity=act_text or cp["name"],
                note=note,
                source="agent",
            )
        if ev_spec is not None:
            ev_rec = append_urban_event(self._events_log_path, **ev_spec)
            if isinstance(ev_rec, dict) and ev_rec.get("seq"):
                self._last_move_event_seq = max(self._last_move_event_seq, int(ev_rec["seq"]))
        if res.get("ok") and not res.get("already_here"):
            res["description_md"] = cp.get("description_md") or ""
        return res

    @tool(readonly=False)
    async def explore_curious_location(
        self,
        agent_id: int,
        reason: str = "",
    ) -> dict[str, Any]:
        """Khám phá một chốt/điểm mới chưa từng ghé thăm trên Bản đồ Số qua SpatialMovementEngine (chống teleport)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "explore_curious_location")
        if blocked is not None:
            return blocked

        _, _, _, stress_val = self._read_agent_life_and_human_state(aid)
        if stress_val > 0.85:
            return {
                "ok": False,
                "code": "TOO_STRESSED_TO_EXPLORE",
                "stress": round(stress_val, 3),
                "error": "Mức độ căng thẳng hiện tại quá cao (>0.85), chưa phù hợp để tự đi khám phá.",
            }
        if not self._checkpoints:
            return {"ok": False, "code": "NO_CHECKPOINTS", "error": "Bản đồ hiện chưa có chốt/địa điểm nào để khám phá."}

        async with self._lock:
            cur_z = self._agent_zones.get(aid, self._default_zone_key())
            zx, zy = self._zone_center(cur_z)
            cur_pos = self._agent_positions.get(aid) or {}
            cur_cp = cur_pos.get("checkpoint_key")
            cur_x = float(cur_pos.get("x_pct") if cur_pos.get("x_pct") is not None else zx)
            cur_y = float(cur_pos.get("y_pct") if cur_pos.get("y_pct") is not None else zy)
            visited = list(self._visited_checkpoints.get(aid, []))
            if cur_cp and cur_cp not in visited:
                visited.append(str(cur_cp))

            def _is_distinct_target(cp: dict[str, Any]) -> bool:
                ck = str(cp.get("checkpoint_key") or "")
                if ck == cur_cp:
                    return False
                return math.hypot(float(cp.get("x_pct") or 0.0) - cur_x, float(cp.get("y_pct") or 0.0) - cur_y) >= 3.0

            unvisited_cps = [
                cp for ckey, cp in self._checkpoints.items()
                if ckey not in visited and _is_distinct_target(cp)
            ]
            candidates = unvisited_cps or [
                cp for _, cp in self._checkpoints.items() if _is_distinct_target(cp)
            ]
            if not candidates:
                return {"ok": True, "already_here": True, "code": "NO_OTHER_CHECKPOINT", "visited_count": len(visited)}

            seed_bytes = hashlib.sha256(
                f"{self._curiosity_seed}|{aid}|{len(visited)}".encode("utf-8")
            ).digest()
            rng = random.Random(int.from_bytes(seed_bytes[:8], "big", signed=False))
            chosen = candidates[rng.randrange(len(candidates))]
            ckey = chosen["checkpoint_key"]
            dest_zone = str(chosen.get("zone_key") or self._agent_zones.get(aid, self._default_zone_key()))
            res, ev_spec = self._apply_planned_move_locked(
                aid=aid,
                action="explore_curious_location",
                target_zone=dest_zone,
                target_xy=(round(float(chosen["x_pct"]), 2), round(float(chosen["y_pct"]), 2)),
                target_checkpoint_key=ckey,
                target_checkpoint_name=chosen["name"],
                icon_emoji=str(chosen.get("icon_emoji") or "🧭"),
                purpose="leisure",
                activity=reason.strip() or f"Khám phá {chosen['name']}",
                note=reason,
                source="curiosity_skill",
            )
        if ev_spec is not None:
            ev_rec = append_urban_event(self._events_log_path, **ev_spec)
            if isinstance(ev_rec, dict) and ev_rec.get("seq"):
                self._last_move_event_seq = max(self._last_move_event_seq, int(ev_rec["seq"]))
        if res.get("ok"):
            res["curiosity_target"] = ckey
            res["unvisited_before"] = len(unvisited_cps)
        return res

    async def step(self, tick: int, t: datetime):
        self.t = t
        self._tick_seconds_hint = max(30, int(tick or 300))
        autopilot_events: list[dict[str, Any]] = []
        async with self._lock:
            step_idx = int(getattr(self, "_step_idx", 0)) + 1
            self._step_idx = step_idx

            # 0. Sync latest WorldEventEngine hazards/closures (Phase 10) before Phase 20 movement
            self._sync_world_hazards_locked()

            # 1. Advance active multi-tick spatial segments & trigger reroute/settlement
            self._spatial_engine.advance_all(
                self._tick_seconds_hint,
                t,
                self._agent_positions,
                self._agent_zones,
            )

            # 1b. Apply pending household evacuation moves synchronously (WI-H1)
            rdir = self._resolve_agents_run_dir()
            evac_path = (rdir / "state" / "household_evacuations.json") if rdir is not None else None
            if evac_path is not None and evac_path.is_file():
                try:
                    raw_evacs = json.loads(evac_path.read_text(encoding="utf-8"))
                    if isinstance(raw_evacs, list) and raw_evacs:
                        remaining_evacs: list[dict[str, Any]] = []
                        for cmd in raw_evacs:
                            if not isinstance(cmd, dict) or cmd.get("applied"):
                                continue
                            tgt_zone = str(cmd.get("target_zone") or "").strip()
                            tgt_cp = str(cmd.get("target_checkpoint_key") or "").strip().upper() or None
                            reason_txt = str(cmd.get("reason") or "Sơ tán theo hộ gia đình").strip()
                            member_ids = [int(x) for x in (cmd.get("member_agent_ids") or []) if int(x) in self._personas]
                            cp_obj = self._checkpoints.get(tgt_cp) if tgt_cp else None
                            if cp_obj is not None:
                                tx = round(float(cp_obj["x_pct"]), 2)
                                ty = round(float(cp_obj["y_pct"]), 2)
                                dest_z = str(cp_obj.get("zone_key") or tgt_zone or self._default_zone_key())
                                action_name = "move_to_checkpoint"
                                cp_name = cp_obj["name"]
                                cp_icon = str(cp_obj.get("icon_emoji") or "🚨")
                            elif tgt_zone and (not self._zones or tgt_zone in self._zones):
                                tx, ty = self._zone_center(tgt_zone)
                                dest_z = tgt_zone
                                action_name = "move_to_zone"
                                cp_name = None
                                cp_icon = "🚨"
                            else:
                                continue
                            for maid in member_ids:
                                if self._check_life_gate_error(maid, "household_evacuation") is not None:
                                    continue
                                res_ev, ev_spec = self._apply_planned_move_locked(
                                    aid=maid,
                                    action=action_name,
                                    target_zone=dest_z,
                                    target_xy=(tx, ty),
                                    target_checkpoint_key=tgt_cp if cp_obj is not None else None,
                                    target_checkpoint_name=cp_name,
                                    icon_emoji=cp_icon,
                                    purpose="evacuate",
                                    activity=reason_txt,
                                    source="household_evacuation",
                                )
                                self._manual_moved_in_tick.add(maid)
                                if ev_spec is not None and res_ev.get("ok"):
                                    autopilot_events.append(ev_spec)
                        atomic_write_text(evac_path, json.dumps(remaining_evacs, ensure_ascii=False))
                except Exception:
                    pass

            # 1b. Rev-3: Standby Reserve isolation (skip DORMANT) & auto-dispatch movement into blocked_zones (FND-R3-01/03, OBS-R2-02)
            dormant_standby_ids: set[int] = set()
            standby_agents_map: dict[str, dict[str, Any]] = {}
            rdir_sb = self._resolve_agents_run_dir()
            if rdir_sb is not None:
                sb_path = rdir_sb / "state" / "standby_activations.json"
                if sb_path.is_file():
                    try:
                        sb_raw = json.loads(sb_path.read_text(encoding="utf-8"))
                        if isinstance(sb_raw, dict) and isinstance(sb_raw.get("agents"), dict):
                            standby_agents_map = sb_raw["agents"]
                    except (OSError, ValueError):
                        standby_agents_map = {}
            for aid_s, srec in standby_agents_map.items():
                if not isinstance(srec, dict):
                    continue
                try:
                    s_aid = int(aid_s)
                except (TypeError, ValueError):
                    continue
                st_u = str(srec.get("status") or "DORMANT_STANDBY").upper()
                entry_z = str(srec.get("entry_zone") or self._default_zone_key())
                if st_u == "DORMANT_STANDBY":
                    dormant_standby_ids.add(s_aid)
                    # Keep anchored at entry_zone off-map (OBS-R2-02)
                    ex, ey = self._zone_center(entry_z)
                    self._agent_zones[s_aid] = entry_z
                    self._agent_positions[s_aid] = {
                        "x_pct": ex,
                        "y_pct": ey,
                        "zone_key": entry_z,
                        "checkpoint_key": None,
                        "checkpoint_name": None,
                        "activity": "standby_dormant",
                        "movement_status": "idle",
                    }
                elif st_u in {"DISPATCHED", "ON_SCENE"}:
                    tz = str(srec.get("target_zone") or "").strip()
                    if tz and self._agent_zones.get(s_aid) != tz and s_aid not in self._manual_moved_in_tick:
                        # Anchor at entry_zone on first dispatch tick if still dormant-marked (OBS-R2-02)
                        if (self._agent_positions.get(s_aid) or {}).get("activity") == "standby_dormant":
                            ex, ey = self._zone_center(entry_z)
                            self._agent_zones[s_aid] = entry_z
                            self._agent_positions[s_aid] = {
                                "x_pct": ex,
                                "y_pct": ey,
                                "zone_key": entry_z,
                                "checkpoint_key": None,
                                "checkpoint_name": None,
                                "activity": "emergency_dispatch_start",
                                "movement_status": "idle",
                            }
                        tx, ty = self._zone_center(tz)
                        res_sb, ev_sb = self._apply_planned_move_locked(
                            aid=s_aid,
                            action="move_to_zone",
                            target_zone=tz,
                            target_xy=(tx, ty),
                            purpose="emergency_response",
                            activity=f"Ứng cứu khẩn cấp tại {tz}",
                            source="standby_dispatch",
                            allow_blocked_destination=True,
                            travel_mode_override="emergency",
                        )
                        self._manual_moved_in_tick.add(s_aid)
                        if ev_sb is not None and res_sb.get("ok"):
                            autopilot_events.append(ev_sb)
                elif st_u == "STANDING_DOWN":
                    if self._agent_zones.get(s_aid) != entry_z and s_aid not in self._manual_moved_in_tick:
                        ex, ey = self._zone_center(entry_z)
                        res_sd, ev_sd = self._apply_planned_move_locked(
                            aid=s_aid,
                            action="move_to_zone",
                            target_zone=entry_z,
                            target_xy=(ex, ey),
                            purpose="stand_down",
                            activity=f"Thu quân về {entry_z}",
                            source="standby_stand_down",
                            travel_mode_override="emergency",
                        )
                        self._manual_moved_in_tick.add(s_aid)
                        if ev_sd is not None and res_sd.get("ok"):
                            autopilot_events.append(ev_sd)

            # 2. Routine Autopilot (WI-B3): move idle non-transit agents toward their active routine slot
            for aid in sorted(self._personas):
                if aid in dormant_standby_ids:
                    continue
                if aid in self._manual_moved_in_tick:
                    continue
                cur_seg = self._spatial_engine.active_segments.get(aid)
                if cur_seg and (cur_seg.get("in_transit") or cur_seg.get("trapped")):
                    continue
                routine = self._compiled_routines.get(aid)
                slot = resolve_active_routine_slot(routine, t if isinstance(t, datetime) else None)
                if not slot or slot.get("idle_skip"):
                    continue
                tgt_cp_key = str(slot.get("target_checkpoint") or "").strip().upper() or None
                tgt_zone = str(slot.get("target_zone") or "").strip()
                if tgt_cp_key and tgt_cp_key in self._checkpoints:
                    cp_obj = self._checkpoints[tgt_cp_key]
                    dest_zone = str(cp_obj.get("zone_key") or tgt_zone or self._agent_zones.get(aid, self._default_zone_key()))
                    res, ev_spec = self._apply_planned_move_locked(
                        aid=aid,
                        action="move_to_checkpoint",
                        target_zone=dest_zone,
                        target_xy=(round(float(cp_obj["x_pct"]), 2), round(float(cp_obj["y_pct"]), 2)),
                        target_checkpoint_key=tgt_cp_key,
                        target_checkpoint_name=cp_obj["name"],
                        icon_emoji=str(cp_obj.get("icon_emoji") or "📍"),
                        purpose=str(slot.get("purpose") or "routine"),
                        activity=str(slot.get("activity") or cp_obj["name"]),
                        source="routine_autopilot",
                    )
                    if ev_spec is not None and res.get("ok"):
                        autopilot_events.append(ev_spec)
                elif tgt_zone and (not self._zones or tgt_zone in self._zones):
                    zx, zy = self._zone_center(tgt_zone)
                    res, ev_spec = self._apply_planned_move_locked(
                        aid=aid,
                        action="move_to_zone",
                        target_zone=tgt_zone,
                        target_xy=(zx, zy),
                        purpose=str(slot.get("purpose") or "routine"),
                        activity=str(slot.get("activity") or ""),
                        source="routine_autopilot",
                    )
                    if ev_spec is not None and res.get("ok"):
                        autopilot_events.append(ev_spec)

            self._manual_moved_in_tick.clear()

            records = []
            for aid in sorted(self._personas):
                unread_cnt = sum(1 for m in self._mailboxes.get(aid, []) if not m.get("read"))
                owned_open = sum(
                    1
                    for inc in self._incidents.values()
                    if inc.status != "RESOLVED" and (inc.assigned_to_id == aid or inc.reporter_id == aid)
                )
                cur_z = self._agent_zones.get(aid, self._default_zone_key())
                pos = self._agent_positions.get(aid) or {}
                zx, zy = self._zone_center(cur_z)
                records.append(
                    {
                        "agent_id": aid,
                        "current_zone": cur_z,
                        "current_x_pct": float(pos.get("x_pct") if pos.get("x_pct") is not None else zx),
                        "current_y_pct": float(pos.get("y_pct") if pos.get("y_pct") is not None else zy),
                        "current_checkpoint_key": pos.get("checkpoint_key") or "",
                        "current_activity": pos.get("activity") or "",
                        "unread_messages": unread_cnt,
                        "open_incidents_owned": owned_open,
                    }
                )
            total_msgs = sum(len(v) for v in self._mailboxes.values())
            total_inc = len(self._incidents)
            open_inc = sum(1 for inc in self._incidents.values() if inc.status != "RESOLVED")
            res_inc = sum(1 for inc in self._incidents.values() if inc.status == "RESOLVED")

        rdir = self._resolve_agents_run_dir()
        if rdir is not None:
            pos_out = {
                str(aid): {
                    "zone_key": self._agent_zones.get(aid, self._default_zone_key()),
                    "x_pct": (self._agent_positions.get(aid) or {}).get("x_pct"),
                    "y_pct": (self._agent_positions.get(aid) or {}).get("y_pct"),
                    "floor": int((self._agent_positions.get(aid) or {}).get("floor", 0)),
                    "checkpoint_key": (self._agent_positions.get(aid) or {}).get("checkpoint_key"),
                    "movement_status": (self._agent_positions.get(aid) or {}).get("movement_status", "idle"),
                    "trapped": bool((self._spatial_engine.active_segments.get(aid) or {}).get("trapped", False)),
                }
                for aid in sorted(self._personas)
            }
            pos_path = rdir / "state" / "agent_positions.json"
            pos_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(pos_path, json.dumps(pos_out, ensure_ascii=False))

        for ev_spec in autopilot_events:
            ev_rec = append_urban_event(self._events_log_path, **ev_spec)
            if isinstance(ev_rec, dict) and ev_rec.get("seq"):
                self._last_move_event_seq = max(self._last_move_event_seq, int(ev_rec["seq"]))

        await self._write_agent_state_batch(step_idx, t, records)
        await self._write_env_state(
            step_idx,
            t,
            total_messages=total_msgs,
            total_incidents=total_inc,
            open_incidents=open_inc,
            resolved_incidents=res_inc,
        )
