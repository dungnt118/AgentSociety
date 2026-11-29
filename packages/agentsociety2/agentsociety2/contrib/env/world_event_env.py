"""Deterministic World Event & Hazard Engine Env (WI-D1, STEP_PHASE_ORDER = 10)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from agentsociety2.backend.services.urban_sim.world_events import (
    DEFAULT_EVENT_TEMPLATES,
    _phase_at_offset,
    aggregate_zone_hazards,
    expand_schedules_deterministic,
)
from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    effective_caller_agent_id,
)
from agentsociety2.env import EnvBase, tool
from agentsociety2.storage.workspace_state import atomic_write_text

_BLOCKED_LIFE_STATES: frozenset[str] = frozenset({"HOSPITALIZED", "INCAPACITATED", "DECEASED"})


class WorldEventEnv(EnvBase):
    """World Event Engine (phase 10): scheduled/Poisson/injected events, hazard aggregation & PADM warnings."""

    STEP_PHASE_ORDER = 10
    FASTPATH_ALLOWED_TOOLS: frozenset[str] = frozenset({"observe_world_events"})

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Thế giới sự kiện và thiên tai/sự cố tất định (WorldEventEnv): cung cấp "
            "cảm nhận hiện trường cục bộ theo vị trí (observe_world_events), phát cảnh báo "
            "chính thức (issue_official_warning) và báo cáo sự cố khu vực (report_hazard_observation)."
        )

    def __init__(
        self,
        *,
        templates: list[dict[str, Any]] | None = None,
        schedules: list[dict[str, Any]] | None = None,
        zones: list[dict[str, Any]] | None = None,
        checkpoints: list[dict[str, Any]] | None = None,
        personas: list[dict[str, Any]] | None = None,
        bql_agent_ids: list[int] | None = None,
        run_seed: int = 42,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        start_sim_time: str | None = None,
        total_sim_minutes: int = 1440,
    ) -> None:
        super().__init__()
        self._lock = asyncio.Lock()
        self._zones = {str(z.get("zone_key") or ""): dict(z) for z in (zones or []) if z.get("zone_key")}
        self._checkpoints = {
            str(cp.get("checkpoint_key") or "").upper(): dict(cp)
            for cp in (checkpoints or [])
            if cp.get("checkpoint_key")
        }
        self._personas = {int(p["agent_id"]): dict(p) for p in (personas or []) if "agent_id" in p}
        self._bql_ids = {int(x) for x in (bql_agent_ids or [])}
        self._run_seed = int(run_seed or 42)
        self._events_log_path = Path(events_log_path) if events_log_path else None
        self._run_dir = Path(run_dir) if run_dir else None
        self._total_sim_minutes = max(60, int(total_sim_minutes or 1440))
        self._start_sim_time_str = str(start_sim_time or "").strip()
        self._start_dt: datetime | None = None
        if self._start_sim_time_str:
            try:
                self._start_dt = datetime.fromisoformat(self._start_sim_time_str)
            except ValueError:
                self._start_dt = None

        src_templates = templates if templates is not None else DEFAULT_EVENT_TEMPLATES
        self._templates_by_key: dict[str, dict[str, Any]] = {
            str(t.get("template_key") or ""): dict(t)
            for t in src_templates
            if t.get("template_key")
        }
        for dtpl in DEFAULT_EVENT_TEMPLATES:
            self._templates_by_key.setdefault(dtpl["template_key"], dict(dtpl))

        self._schedules = [dict(s) for s in (schedules or []) if isinstance(s, dict)]
        self._step_idx = 0
        self._elapsed_minutes = 0.0
        self._preplanned_events: list[dict[str, Any]] | None = None
        self._triggered_occurrence_ids: set[str] = set()
        self._applied_command_ids: set[str] = set()
        self._active_events: dict[str, dict[str, Any]] = {}
        self._zone_hazards: dict[str, dict[str, Any]] = {}
        self._blocked_zones: list[str] = []
        self._closed_checkpoints: list[str] = []
        self._official_warnings: list[dict[str, Any]] = []

    def _resolve_run_dir(self) -> Path | None:
        if self._run_dir is not None:
            return self._run_dir
        if self._workspace_root is not None:
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _default_zone_key(self) -> str:
        return next(iter(self._zones), "LOBBY_MAIN")

    def _ensure_preplanned(self) -> None:
        if self._preplanned_events is None:
            self._preplanned_events = expand_schedules_deterministic(
                templates_by_key=self._templates_by_key,
                schedules=self._schedules,
                default_zone_key=self._default_zone_key(),
                run_seed=self._run_seed,
                total_sim_minutes=self._total_sim_minutes,
            )

    def _read_life_state(self, aid: int) -> str:
        rdir = self._resolve_run_dir()
        if rdir is None:
            return "ACTIVE"
        life_p = rdir / "agents" / f"agent_{int(aid):04d}" / "state" / "life.json"
        if life_p.is_file():
            try:
                data = json.loads(life_p.read_text(encoding="utf-8"))
                raw = str(data.get("life_state") or "ACTIVE").strip().upper()
                return "HOSPITALIZED" if raw == "DECEASED" else raw
            except (OSError, ValueError):
                pass
        return "ACTIVE"

    def _get_agent_zone(self, aid: int) -> str:
        rdir = self._resolve_run_dir()
        if rdir is not None:
            pos_path = rdir / "state" / "agent_positions.json"
            if pos_path.is_file():
                try:
                    pos_map = json.loads(pos_path.read_text(encoding="utf-8"))
                    ent = pos_map.get(str(aid)) if isinstance(pos_map, dict) else None
                    if isinstance(ent, dict) and ent.get("zone_key"):
                        return str(ent["zone_key"])
                except (OSError, ValueError):
                    pass
        meta = self._personas.get(int(aid)) or {}
        return str(meta.get("home_zone") or self._default_zone_key())

    def _emit_world_event(
        self,
        *,
        aid: int | None,
        action: str,
        summary: str,
        details: dict[str, Any] | None = None,
        ok: bool = True,
    ) -> None:
        if self._events_log_path is None:
            return
        meta = self._personas.get(aid, {}) if aid is not None else {}
        det = {"phase_order": self.STEP_PHASE_ORDER, **(details or {})}
        append_urban_event(
            self._events_log_path,
            stream="WORLD",
            agent_id=aid,
            agent_name=str(meta.get("full_name") or ("BQL/World" if aid is None else f"Agent-{aid}")),
            role_title=str(meta.get("role_title") or ""),
            action=action,
            summary=summary,
            sim_time=getattr(self, "t", None),
            details=det,
            ok=ok,
        )

    def _recompute_hazards_and_persist_files(self, tick: int) -> None:
        entries_by_zone: dict[str, list[dict[str, Any]]] = {}
        blocked_zones: set[str] = set()
        closed_cps: set[str] = set()
        expired_ids: list[str] = []

        for eid, ev in self._active_events.items():
            start_min = float(ev.get("start_offset_minutes") or 0.0)
            rel_min = self._elapsed_minutes - start_min
            ph = _phase_at_offset(ev, rel_min)
            if ph is None:
                if rel_min >= float(ev.get("duration_minutes") or 60.0):
                    expired_ids.append(eid)
                continue
            ev["current_phase"] = ph["phase_name"]
            for z in ev.get("target_zones") or []:
                entries_by_zone.setdefault(z, []).append(ph)
                if ph["block_zone"]:
                    blocked_zones.add(z)
                if ph["close_checkpoints"]:
                    for ckey, cp in self._checkpoints.items():
                        if str(cp.get("zone_key") or "") == z:
                            closed_cps.add(ckey)
            if ph["close_checkpoints"]:
                for ckey in ev.get("target_checkpoints") or []:
                    closed_cps.add(str(ckey).upper())

        for eid in expired_ids:
            ended = self._active_events.pop(eid, None)
            if ended:
                self._emit_world_event(
                    aid=None,
                    action="world_event_ended",
                    summary=f"Sự kiện '{ended.get('name')}' đã kết thúc.",
                    details={"event_id": eid, "template_key": ended.get("template_key")},
                )

        self._zone_hazards = aggregate_zone_hazards(entries_by_zone)
        for z, hz in self._zone_hazards.items():
            if hz.get("block_zone"):
                blocked_zones.add(z)
        self._blocked_zones = sorted(blocked_zones)
        self._closed_checkpoints = sorted(closed_cps)

        rdir = self._resolve_run_dir()
        if rdir is not None:
            hazards_path = rdir / "state" / "world_hazards.json"
            hazards_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "step_idx": int(self._step_idx),
                "tick_seconds": int(tick or 300),
                "sim_time": self.t.isoformat() if isinstance(getattr(self, "t", None), datetime) else "",
                "elapsed_minutes": round(self._elapsed_minutes, 2),
                "active_events": list(self._active_events.values()),
                "zone_hazards": self._zone_hazards,
                "blocked_zones": self._blocked_zones,
                "closed_checkpoints": self._closed_checkpoints,
                "official_warnings": self._official_warnings[-30:],
                "overlap_capped_zones": [
                    z for z, hz in self._zone_hazards.items() if hz.get("overlap_capped")
                ],
                "applied_command_ids": sorted(self._applied_command_ids),
            }
            atomic_write_text(hazards_path, json.dumps(payload, ensure_ascii=False, indent=2))

            flag_path = rdir / "ACTIVE_EVENT_TICK"
            if self._active_events:
                atomic_write_text(
                    flag_path,
                    json.dumps(
                        {
                            "active_event_ids": sorted(self._active_events.keys()),
                            "step_idx": self._step_idx,
                        },
                        ensure_ascii=False,
                    ),
                )
            elif flag_path.exists():
                flag_path.unlink(missing_ok=True)

    def _activate_event_instance(
        self,
        *,
        event_id: str,
        template_key: str,
        name: str,
        target_zones: list[str],
        target_checkpoints: list[str],
        severity: float | None,
        phases: list[dict[str, Any]],
        source: str,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        dur = sum(max(5, int(p.get("duration_minutes") or 30)) for p in phases) if phases else 45
        eff_phases = list(phases) if phases else [
            {
                "phase_name": "peak",
                "duration_minutes": dur,
                "hazard_level": 0.65,
                "health_loss_per_hour": 0.1,
                "stress_gain_per_hour": 0.25,
                "fatigue_gain_per_hour": 0.12,
                "block_zone": False,
                "close_checkpoints": True,
                "sensory_cue": f"Sự kiện {name}",
            }
        ]
        inst = {
            "event_id": event_id,
            "template_key": template_key,
            "name": name,
            "source": source,
            "command_id": command_id,
            "start_offset_minutes": round(self._elapsed_minutes, 2),
            "duration_minutes": dur,
            "severity": float(severity if severity is not None else 0.7),
            "target_zones": target_zones or ([self._default_zone_key()] if self._zones else []),
            "target_checkpoints": [c.upper() for c in target_checkpoints],
            "phases": eff_phases,
            "current_phase": eff_phases[0].get("phase_name", "onset"),
        }
        self._active_events[event_id] = inst
        return inst

    async def init(self, start_datetime: datetime) -> None:
        self.t = start_datetime
        if self._start_dt is None:
            self._start_dt = start_datetime
        self._ensure_preplanned()

    async def step(self, tick: int, t: datetime) -> None:
        async with self._lock:
            self.t = t
            self._ensure_preplanned()
            if self._start_dt is None:
                self._start_dt = t
            self._step_idx += 1
            try:
                if self._start_dt.tzinfo is not None and t.tzinfo is None:
                    delta_min = (t.replace(tzinfo=self._start_dt.tzinfo) - self._start_dt).total_seconds() / 60.0
                elif self._start_dt.tzinfo is None and t.tzinfo is not None:
                    delta_min = (t.replace(tzinfo=None) - self._start_dt).total_seconds() / 60.0
                else:
                    delta_min = (t - self._start_dt).total_seconds() / 60.0
            except Exception:
                delta_min = self._elapsed_minutes + (float(tick or 300) / 60.0)
            self._elapsed_minutes = max(self._elapsed_minutes, float(delta_min))

            # 1. Drain idempotent inject commands from state/event_commands.json
            rdir = self._resolve_run_dir()
            if rdir is not None:
                cmd_path = rdir / "state" / "event_commands.json"
                if cmd_path.is_file():
                    try:
                        raw_cmds = json.loads(cmd_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        raw_cmds = []
                    if isinstance(raw_cmds, list):
                        cmd_modified = False
                        for cmd in raw_cmds:
                            if not isinstance(cmd, dict):
                                continue
                            cid = str(cmd.get("command_id") or "").strip()
                            status = str(cmd.get("status") or "PENDING").upper()
                            if status != "PENDING":
                                if cid:
                                    self._applied_command_ids.add(cid)
                                continue
                            if cid and cid in self._applied_command_ids:
                                cmd["status"] = "APPLIED"
                                cmd["applied_tick"] = cmd.get("applied_tick") or self._step_idx
                                cmd["applied_sim_time"] = cmd.get("applied_sim_time") or t.isoformat()
                                cmd_modified = True
                                continue
                            tkey = str(cmd.get("template_key") or "").strip()
                            tpl = self._templates_by_key.get(tkey, {})
                            phases = [p for p in (tpl.get("phases") or []) if isinstance(p, dict)]
                            tzones = [str(z).strip() for z in (cmd.get("target_zones") or []) if str(z).strip()]
                            tcps = [str(c).strip().upper() for c in (cmd.get("target_checkpoints") or []) if str(c).strip()]
                            sev = cmd.get("severity")
                            if sev is None:
                                sev = tpl.get("severity_default", 0.75)
                            eid = f"inj_{cid or uuid.uuid4().hex[:8]}"
                            inst = self._activate_event_instance(
                                event_id=eid,
                                template_key=tkey,
                                name=str(tpl.get("name") or tkey),
                                target_zones=tzones,
                                target_checkpoints=tcps,
                                severity=float(sev),
                                phases=phases,
                                source="runtime_inject",
                                command_id=cid,
                            )
                            if cid:
                                self._applied_command_ids.add(cid)
                            cmd["status"] = "APPLIED"
                            cmd["applied_tick"] = self._step_idx
                            cmd["applied_sim_time"] = t.isoformat()
                            cmd["event_id"] = eid
                            cmd_modified = True
                            self._emit_world_event(
                                aid=None,
                                action="world_event_injected",
                                summary=f"Kích hoạt sự kiện bơm runtime '{inst['name']}' tại {inst['target_zones']}",
                                details={
                                    "event_id": eid,
                                    "command_id": cid,
                                    "template_key": tkey,
                                    "target_zones": inst["target_zones"],
                                    "target_checkpoints": inst["target_checkpoints"],
                                    "applied_tick": self._step_idx,
                                },
                            )
                        if cmd_modified:
                            atomic_write_text(
                                cmd_path, json.dumps(raw_cmds, ensure_ascii=False, indent=2)
                            )

            # 2. Trigger scheduled & seeded Poisson events whose start_offset_minutes has arrived
            for occ in self._preplanned_events or []:
                occ_id = str(occ.get("occurrence_id") or "")
                if not occ_id or occ_id in self._triggered_occurrence_ids:
                    continue
                if self._elapsed_minutes >= float(occ.get("start_offset_minutes") or 0):
                    self._triggered_occurrence_ids.add(occ_id)
                    inst = self._activate_event_instance(
                        event_id=occ_id,
                        template_key=str(occ.get("template_key") or ""),
                        name=str(occ.get("name") or occ.get("template_key") or ""),
                        target_zones=list(occ.get("target_zones") or []),
                        target_checkpoints=list(occ.get("target_checkpoints") or []),
                        severity=float(occ.get("severity") or 0.7),
                        phases=list(occ.get("phases") or []),
                        source=str(occ.get("trigger_mode") or "SCHEDULED").lower(),
                    )
                    self._emit_world_event(
                        aid=None,
                        action="world_event_started",
                        summary=f"Sự kiện '{inst['name']}' ({occ.get('trigger_mode')}) bùng phát tại {inst['target_zones']}",
                        details={
                            "event_id": occ_id,
                            "template_key": inst["template_key"],
                            "trigger_mode": occ.get("trigger_mode"),
                            "target_zones": inst["target_zones"],
                        },
                    )

            # 3. Aggregate zone hazards + write world_hazards.json + update ACTIVE_EVENT_TICK
            self._recompute_hazards_and_persist_files(tick)

    @tool(readonly=True)
    async def observe_world_events(self, agent_id: int) -> dict[str, Any]:
        """Quan sát dấu hiệu sự cố/thiên tai tại khu vực đang đứng và cảnh báo chính thức áp cho khu vực đó (PADM)."""
        aid = effective_caller_agent_id(agent_id)
        async with self._lock:
            cur_zone = self._get_agent_zone(aid)
            local_hazard = self._zone_hazards.get(cur_zone)
            adjacent_high = {
                z: {
                    "zone_key": z,
                    "hazard_level": hz["hazard_level"],
                    "block_zone": hz["block_zone"],
                }
                for z, hz in self._zone_hazards.items()
                if z != cur_zone and float(hz.get("hazard_level") or 0.0) >= 0.6
            }
            warnings_for_me = [
                w
                for w in self._official_warnings[-10:]
                if not w.get("target_zones") or cur_zone in w.get("target_zones", [])
            ]
            return {
                "ok": True,
                "agent_id": aid,
                "current_zone": cur_zone,
                "local_hazard": local_hazard,
                "nearby_severe_hazards": list(adjacent_high.values()),
                "blocked_zones": list(self._blocked_zones),
                "closed_checkpoints": list(self._closed_checkpoints),
                "official_warnings": warnings_for_me,
            }

    @tool(readonly=False)
    async def issue_official_warning(
        self,
        agent_id: int,
        target_zones: list[str],
        message: str,
        event_id: str = "",
    ) -> dict[str, Any]:
        """[BQL] Phát thông báo/cảnh báo chính thức tới các khu vực chỉ định khi xảy ra sự cố thế giới."""
        aid = effective_caller_agent_id(agent_id)
        ls = self._read_life_state(aid)
        if ls in _BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể phát cảnh báo.",
            }
        if self._bql_ids and aid not in self._bql_ids:
            return {
                "ok": False,
                "code": "ACL_DENIED",
                "error": "Chỉ nhân sự Ban Quản Lý mới có thẩm quyền phát cảnh báo chính thức.",
            }
        clean_msg = str(message or "").strip()[:400]
        if not clean_msg:
            return {"ok": False, "error": "Nội dung cảnh báo không được để trống."}
        zones = [str(z).strip() for z in (target_zones or []) if str(z).strip()] or list(self._zones.keys())
        async with self._lock:
            warn_rec = {
                "warning_id": f"warn_{uuid.uuid4().hex[:10]}",
                "issuer_agent_id": aid,
                "event_id": str(event_id or "").strip() or None,
                "target_zones": zones,
                "message": clean_msg,
                "issued_tick": int(self._step_idx),
                "issued_at": self.t.isoformat() if isinstance(getattr(self, "t", None), datetime) else "",
            }
            self._official_warnings.append(warn_rec)
            self._recompute_hazards_and_persist_files(300)
            self._emit_world_event(
                aid=aid,
                action="official_warning_issued",
                summary=f"Phát cảnh báo BQL tới {zones}: {clean_msg[:120]}",
                details={"warning_id": warn_rec["warning_id"], "target_zones": zones, "event_id": warn_rec["event_id"]},
            )
            return {"ok": True, **warn_rec}

    @tool(readonly=False)
    async def report_hazard_observation(
        self,
        agent_id: int,
        zone_key: str,
        description: str,
    ) -> dict[str, Any]:
        """Báo cáo phát hiện dấu hiệu sự cố/nguy hiểm tại một khu vực lên hệ thống thế giới."""
        aid = effective_caller_agent_id(agent_id)
        ls = self._read_life_state(aid)
        if ls in _BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể gửi báo cáo.",
            }
        z = str(zone_key or "").strip() or self._get_agent_zone(aid)
        desc = str(description or "").strip()[:300]
        async with self._lock:
            self._emit_world_event(
                aid=aid,
                action="hazard_reported",
                summary=f"Báo cáo nguy hiểm tại {z}: {desc[:120]}",
                details={"zone_key": z, "description": desc},
            )
            return {"ok": True, "agent_id": aid, "zone_key": z, "reported": True}

    async def to_workspace(self, workspace_path: Path | None = None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        async with self._lock:
            self._ensure_preplanned()
            state_dir = self._workspace_root / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            snap = {
                "step_idx": int(self._step_idx),
                "elapsed_minutes": float(self._elapsed_minutes),
                "start_dt": self._start_dt.isoformat() if self._start_dt else None,
                "preplanned_events": self._preplanned_events,
                "triggered_occurrence_ids": sorted(self._triggered_occurrence_ids),
                "applied_command_ids": sorted(self._applied_command_ids),
                "active_events": self._active_events,
                "zone_hazards": self._zone_hazards,
                "blocked_zones": self._blocked_zones,
                "closed_checkpoints": self._closed_checkpoints,
                "official_warnings": self._official_warnings,
            }
            atomic_write_text(
                state_dir / "ENV_STATE.json",
                json.dumps(snap, ensure_ascii=False, indent=2),
            )

    async def restore(self, workspace_path: Path) -> bool:
        if workspace_path is None:
            return False
        self._bind_workspace(workspace_path)
        state_path = Path(workspace_path) / "state" / "ENV_STATE.json"
        if not state_path.is_file():
            return False
        try:
            snap = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(snap, dict):
            return False
        async with self._lock:
            self._step_idx = int(snap.get("step_idx") or 0)
            self._elapsed_minutes = float(snap.get("elapsed_minutes") or 0.0)
            raw_start = snap.get("start_dt")
            if isinstance(raw_start, str) and raw_start:
                try:
                    self._start_dt = datetime.fromisoformat(raw_start)
                except ValueError:
                    pass
            if isinstance(snap.get("preplanned_events"), list):
                self._preplanned_events = list(snap["preplanned_events"])
            self._triggered_occurrence_ids = {str(x) for x in (snap.get("triggered_occurrence_ids") or [])}
            self._applied_command_ids = {str(x) for x in (snap.get("applied_command_ids") or [])}
            if isinstance(snap.get("active_events"), dict):
                self._active_events = dict(snap["active_events"])
            if isinstance(snap.get("zone_hazards"), dict):
                self._zone_hazards = dict(snap["zone_hazards"])
            self._blocked_zones = [str(x) for x in (snap.get("blocked_zones") or [])]
            self._closed_checkpoints = [str(x) for x in (snap.get("closed_checkpoints") or [])]
            self._official_warnings = list(snap.get("official_warnings") or [])
            self._recompute_hazards_and_persist_files(300)
        return True
