"""Deterministic World Event & Hazard Engine Env (WI-D1, STEP_PHASE_ORDER = 10)."""

from __future__ import annotations

import asyncio
import json
import math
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
        self._triggered_domino_keys: set[str] = set()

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

    def _infer_zone_floor(self, zone_key: str) -> int:
        zmeta = self._zones.get(zone_key) or {}
        if zmeta.get("floor") is not None:
            try:
                return int(zmeta["floor"])
            except (TypeError, ValueError):
                pass
        zk = str(zone_key or "").strip().upper()
        if zk in {"SEC_CONTROL", "PARKING_B1", "BASEMENT_B1"} or "BASEMENT" in zk or zk.endswith("_B1"):
            return -1
        return 0

    def _zone_center_xy(self, zone_key: str) -> tuple[float, float]:
        zmeta = self._zones.get(zone_key) or {}
        cx = zmeta.get("center_x_pct")
        cy = zmeta.get("center_y_pct")
        if cx is not None and cy is not None:
            return float(cx), float(cy)
        return 50.0, 50.0

    def _read_all_agent_positions(self) -> dict[str, dict[str, Any]]:
        rdir = self._resolve_run_dir()
        if rdir is not None:
            pos_path = rdir / "state" / "agent_positions.json"
            if pos_path.is_file():
                try:
                    pos_map = json.loads(pos_path.read_text(encoding="utf-8"))
                    if isinstance(pos_map, dict):
                        return pos_map
                except (OSError, ValueError):
                    pass
        return {}

    def _get_agent_position(self, aid: int) -> dict[str, Any]:
        pos_map = self._read_all_agent_positions()
        ent = pos_map.get(str(aid)) if isinstance(pos_map, dict) else None
        meta = self._personas.get(int(aid)) or {}
        zkey = str(
            (ent.get("zone_key") if isinstance(ent, dict) and ent.get("zone_key") else None)
            or meta.get("home_zone")
            or self._default_zone_key()
        )
        zx, zy = self._zone_center_xy(zkey)
        x_pct = float(ent["x_pct"]) if isinstance(ent, dict) and ent.get("x_pct") is not None else zx
        y_pct = float(ent["y_pct"]) if isinstance(ent, dict) and ent.get("y_pct") is not None else zy
        floor = (
            int(ent["floor"])
            if isinstance(ent, dict) and ent.get("floor") is not None
            else self._infer_zone_floor(zkey)
        )
        return {"zone_key": zkey, "x_pct": round(x_pct, 2), "y_pct": round(y_pct, 2), "floor": floor}

    def _get_agent_zone(self, aid: int) -> str:
        return str(self._get_agent_position(aid)["zone_key"])

    def _event_epicenter(self, ev: dict[str, Any]) -> tuple[float, float, int]:
        tx = ev.get("target_x_pct")
        ty = ev.get("target_y_pct")
        tf = ev.get("target_floor")
        tzones = ev.get("target_zones") or []
        primary_z = str(tzones[0]) if tzones else self._default_zone_key()
        zx, zy = self._zone_center_xy(primary_z)
        ex = float(tx) if tx is not None else zx
        ey = float(ty) if ty is not None else zy
        ef = int(tf) if tf is not None else self._infer_zone_floor(primary_z)
        return ex, ey, ef

    def _sense_event_for_agent(
        self,
        agent_pos: dict[str, Any],
        aid: int,
        ev: dict[str, Any],
        official_warning_zones: set[str],
    ) -> dict[str, Any] | None:
        """Multi-modal sensory propagation check (sight/hearing/smell/digital/direct, FND-01 / INV-P02)."""
        target_aids = [int(x) for x in (ev.get("target_agent_ids") or [])]
        if aid in target_aids:
            return {"channel": "direct", "distance_pct": 0.0, "floor_diff": 0}

        sp = ev.get("sensory_profile") if isinstance(ev.get("sensory_profile"), dict) else {}
        ex, ey, ef = self._event_epicenter(ev)
        ax = float(agent_pos["x_pct"])
        ay = float(agent_pos["y_pct"])
        af = int(agent_pos["floor"])
        dist = round(math.hypot(ax - ex, ay - ey), 2)
        fdiff = abs(af - ef)

        if bool(sp.get("digital_broadcast", False)):
            return {"channel": "digital", "distance_pct": dist, "floor_diff": fdiff}

        cur_zone = str(agent_pos["zone_key"])
        if cur_zone in official_warning_zones:
            return {"channel": "official_warning", "distance_pct": dist, "floor_diff": fdiff}

        sight_r = float(sp.get("sight_radius_pct", 18.0))
        hear_r = float(sp.get("hearing_radius_pct", 28.0))
        smell_r = float(sp.get("smell_radius_pct", 22.0))
        same_floor_sight = bool(sp.get("same_floor_only_sight", True))

        if (not same_floor_sight or fdiff == 0) and dist <= sight_r:
            return {"channel": "sight", "distance_pct": dist, "floor_diff": fdiff}
        if fdiff <= 1 and dist <= hear_r * (0.55 ** fdiff):
            return {"channel": "hearing", "distance_pct": dist, "floor_diff": fdiff}
        if fdiff <= 1 and dist <= smell_r * (0.70 ** fdiff):
            return {"channel": "smell", "distance_pct": dist, "floor_diff": fdiff}
        return None

    def _enqueue_asset_damage_command_sync(
        self,
        *,
        asset_code: str | None = None,
        vehicle_code: str | None = None,
        damage_delta: float | None = None,
        force_status: str | None = None,
        reason: str = "",
    ) -> None:
        """Atomically append damage command to state/asset_damage_commands.json for PhysicalAssetEnv (FND-02)."""
        if not asset_code and not vehicle_code:
            return
        rdir = self._resolve_run_dir()
        if rdir is None:
            return
        cmd_path = rdir / "state" / "asset_damage_commands.json"
        cmd_path.parent.mkdir(parents=True, exist_ok=True)
        existing: list[dict[str, Any]] = []
        if cmd_path.is_file():
            try:
                raw = json.loads(cmd_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    existing = [x for x in raw if isinstance(x, dict)]
            except (OSError, ValueError):
                existing = []
        existing.append(
            {
                "asset_code": asset_code,
                "vehicle_code": vehicle_code,
                "damage_delta": float(damage_delta) if damage_delta is not None else 100.0,
                "force_status": (force_status or "BROKEN").upper(),
                "reason": reason or "Sự kiện thế giới gây hỏng hóc vật lý",
                "applied": False,
            }
        )
        atomic_write_text(cmd_path, json.dumps(existing, ensure_ascii=False))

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
        injection_tier: str = "zone",
        target_x_pct: float | None = None,
        target_y_pct: float | None = None,
        target_floor: int | None = None,
        target_asset_code: str | None = None,
        target_vehicle_code: str | None = None,
        asset_damage_delta: float | None = None,
        asset_force_status: str | None = None,
        target_agent_ids: list[int] | None = None,
        target_predicate: dict[str, Any] | None = None,
        whisper_thought: str | None = None,
        sensory_profile: dict[str, Any] | None = None,
        domino_rules: list[dict[str, Any]] | None = None,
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

        # Resolve Layer 3 target_agent_ids + target_predicate deterministically
        resolved_aids: set[int] = {int(x) for x in (target_agent_ids or [])}
        if target_predicate:
            from agentsociety2.society.whisper import select_agents_by_predicate

            resolved_aids.update(
                select_agents_by_predicate(
                    self._personas,
                    self._read_all_agent_positions(),
                    target_predicate,
                )
            )
        ordered_aids = sorted(resolved_aids)

        inst = {
            "event_id": event_id,
            "injection_tier": injection_tier,
            "template_key": template_key,
            "name": name,
            "source": source,
            "command_id": command_id,
            "start_offset_minutes": round(self._elapsed_minutes, 2),
            "duration_minutes": dur,
            "severity": float(severity if severity is not None else 0.7),
            "target_zones": target_zones or ([self._default_zone_key()] if self._zones else []),
            "target_checkpoints": [c.upper() for c in target_checkpoints],
            "target_x_pct": target_x_pct,
            "target_y_pct": target_y_pct,
            "target_floor": target_floor,
            "target_asset_code": target_asset_code,
            "target_vehicle_code": target_vehicle_code,
            "target_agent_ids": ordered_aids,
            "sensory_profile": dict(sensory_profile) if isinstance(sensory_profile, dict) else {},
            "domino_rules": list(domino_rules or []),
            "phases": eff_phases,
            "current_phase": eff_phases[0].get("phase_name", "onset"),
        }
        self._active_events[event_id] = inst

        # Layer 2 / Domino: atomic asset damage command for PhysicalAssetEnv (FND-02)
        if target_asset_code or target_vehicle_code:
            self._enqueue_asset_damage_command_sync(
                asset_code=target_asset_code,
                vehicle_code=target_vehicle_code,
                damage_delta=asset_damage_delta,
                force_status=asset_force_status,
                reason=f"[{event_id}] {name}",
            )

        # Layer 3: targeted whisper dispatch to matched agents
        rdir = self._resolve_run_dir()
        if ordered_aids and rdir is not None and (whisper_thought or injection_tier == "agent_group"):
            from agentsociety2.society.whisper import dispatch_targeted_whisper

            eff_thought = whisper_thought or f"Bạn vừa trực tiếp gặp sự cố '{name}' ngay tại vị trí của mình."
            dispatch_targeted_whisper(
                rdir,
                thought=eff_thought,
                target_agent_ids=ordered_aids,
                poignancy=0.9,
                sim_time=getattr(self, "t", None),
                step_count=self._step_idx,
                branch_label=f"tier3_{event_id}",
            )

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
                                injection_tier=str(cmd.get("injection_tier") or "zone"),
                                target_x_pct=cmd.get("target_x_pct"),
                                target_y_pct=cmd.get("target_y_pct"),
                                target_floor=cmd.get("target_floor"),
                                target_asset_code=cmd.get("target_asset_code"),
                                target_vehicle_code=cmd.get("target_vehicle_code"),
                                asset_damage_delta=cmd.get("asset_damage_delta"),
                                asset_force_status=cmd.get("asset_force_status"),
                                target_agent_ids=cmd.get("target_agent_ids"),
                                target_predicate=cmd.get("target_predicate"),
                                whisper_thought=cmd.get("whisper_thought"),
                                sensory_profile=cmd.get("sensory_profile"),
                                domino_rules=cmd.get("domino_rules"),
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
                                summary=f"Kích hoạt sự kiện bơm runtime ({inst['injection_tier']}) '{inst['name']}' tại {inst['target_zones']}",
                                details={
                                    "event_id": eid,
                                    "command_id": cid,
                                    "injection_tier": inst["injection_tier"],
                                    "template_key": tkey,
                                    "target_zones": inst["target_zones"],
                                    "target_checkpoints": inst["target_checkpoints"],
                                    "target_x_pct": inst.get("target_x_pct"),
                                    "target_y_pct": inst.get("target_y_pct"),
                                    "target_floor": inst.get("target_floor"),
                                    "target_asset_code": inst.get("target_asset_code"),
                                    "matched_agent_ids": inst.get("target_agent_ids") or [],
                                    "sensory_profile": inst.get("sensory_profile") or {},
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

            # 2b. Evaluate Layer-4 conditional Domino cascade rules deterministically
            phys_snap: dict[str, Any] = {}
            if rdir is not None:
                phys_p = rdir / "state" / "physical_assets_state.json"
                if phys_p.is_file():
                    try:
                        raw_ps = json.loads(phys_p.read_text(encoding="utf-8"))
                        if isinstance(raw_ps, dict):
                            phys_snap = raw_ps
                    except (OSError, ValueError):
                        phys_snap = {}

            domino_spawns: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
            for parent_eid, pev in list(self._active_events.items()):
                rules = pev.get("domino_rules") or []
                if not rules:
                    continue
                rel_min = self._elapsed_minutes - float(pev.get("start_offset_minutes") or 0.0)
                for r_idx, rule in enumerate(rules):
                    if not isinstance(rule, dict):
                        continue
                    dkey = f"{parent_eid}::domino::{r_idx}"
                    if dkey in self._triggered_domino_keys:
                        continue
                    delay_min = float(rule.get("delay_minutes") or 0.0)
                    if rel_min < delay_min:
                        continue
                    cond_status = str(rule.get("condition_asset_status") or "").strip().upper()
                    cond_asset = str(rule.get("condition_asset_code") or pev.get("target_asset_code") or "").strip()
                    if cond_status and cond_asset:
                        ast_state = (phys_snap.get("assets") or {}).get(cond_asset) or {}
                        if str(ast_state.get("status") or "").upper() != cond_status:
                            continue
                    domino_spawns.append((dkey, pev, rule))

            for dkey, pev, rule in domino_spawns:
                self._triggered_domino_keys.add(dkey)
                sp_tkey = str(rule.get("spawn_template_key") or pev.get("template_key") or "domino_cascade").strip()
                sp_tpl = self._templates_by_key.get(sp_tkey, {})
                sp_eid = f"dom_{dkey.replace(':', '_')}"
                sp_zones = [str(z).strip() for z in (rule.get("target_zones") or pev.get("target_zones") or []) if str(z).strip()]
                sp_inst = self._activate_event_instance(
                    event_id=sp_eid,
                    template_key=sp_tkey,
                    name=str(rule.get("name") or sp_tpl.get("name") or f"Domino: {sp_tkey}"),
                    target_zones=sp_zones,
                    target_checkpoints=[str(c).upper() for c in (rule.get("target_checkpoints") or [])],
                    severity=float(rule.get("severity") or sp_tpl.get("severity_default", 0.75)),
                    phases=[p for p in (sp_tpl.get("phases") or []) if isinstance(p, dict)],
                    source="domino_cascade",
                    injection_tier="domino",
                    target_x_pct=rule.get("target_x_pct", pev.get("target_x_pct")),
                    target_y_pct=rule.get("target_y_pct", pev.get("target_y_pct")),
                    target_floor=rule.get("target_floor", pev.get("target_floor")),
                    target_asset_code=rule.get("target_asset_code"),
                    asset_damage_delta=rule.get("asset_damage_delta"),
                    asset_force_status=rule.get("asset_force_status"),
                    sensory_profile=rule.get("sensory_profile") or pev.get("sensory_profile"),
                )
                self._emit_world_event(
                    aid=None,
                    action="world_event_domino_triggered",
                    summary=f"Chuỗi Domino từ '{pev['name']}' kích hoạt '{sp_inst['name']}' tại {sp_inst['target_zones']}",
                    details={
                        "parent_event_id": pev["event_id"],
                        "event_id": sp_eid,
                        "template_key": sp_tkey,
                        "target_zones": sp_inst["target_zones"],
                        "target_asset_code": sp_inst.get("target_asset_code"),
                    },
                )

            # 3. Aggregate zone hazards + write world_hazards.json + update ACTIVE_EVENT_TICK
            self._recompute_hazards_and_persist_files(tick)

    @tool(readonly=True)
    async def observe_world_events(self, agent_id: int) -> dict[str, Any]:
        """Quan sát dấu hiệu sự cố/thiên tai theo bán kính cảm nhận đa giác quan & tầng (FND-01 / INV-P02 Zero-Telepathy)."""
        aid = effective_caller_agent_id(agent_id)
        async with self._lock:
            agent_pos = self._get_agent_position(aid)
            cur_zone = str(agent_pos["zone_key"])
            warnings_for_me = [
                w
                for w in self._official_warnings[-10:]
                if not w.get("target_zones") or cur_zone in w.get("target_zones", [])
            ]
            warned_zones: set[str] = set()
            for w in warnings_for_me:
                for wz in w.get("target_zones") or []:
                    warned_zones.add(str(wz))

            sensed_events: list[dict[str, Any]] = []
            sensed_zones: set[str] = set(warned_zones)
            sensed_cps: set[str] = set()
            for eid, ev in self._active_events.items():
                sense = self._sense_event_for_agent(agent_pos, aid, ev, warned_zones)
                if sense is None:
                    continue
                ev_zones = [str(z) for z in (ev.get("target_zones") or [])]
                sensed_zones.update(ev_zones)
                sensed_cps.update(str(c).upper() for c in (ev.get("target_checkpoints") or []))
                sensed_events.append(
                    {
                        "event_id": eid,
                        "name": ev.get("name"),
                        "template_key": ev.get("template_key"),
                        "channel": sense["channel"],
                        "distance_pct": sense["distance_pct"],
                        "floor_diff": sense["floor_diff"],
                        "target_zones": ev_zones,
                    }
                )

            local_hazard = self._zone_hazards.get(cur_zone) if cur_zone in sensed_zones else None
            adjacent_high = {
                z: {
                    "zone_key": z,
                    "hazard_level": hz["hazard_level"],
                    "block_zone": hz["block_zone"],
                }
                for z, hz in self._zone_hazards.items()
                if z != cur_zone and z in sensed_zones and float(hz.get("hazard_level") or 0.0) >= 0.6
            }
            visible_blocked_zones = [z for z in self._blocked_zones if z in sensed_zones]
            visible_closed_cps = [
                c
                for c in self._closed_checkpoints
                if c in sensed_cps or str((self._checkpoints.get(c) or {}).get("zone_key") or "") in sensed_zones
            ]
            return {
                "ok": True,
                "agent_id": aid,
                "current_zone": cur_zone,
                "agent_position": agent_pos,
                "local_hazard": local_hazard,
                "nearby_severe_hazards": list(adjacent_high.values()),
                "blocked_zones": visible_blocked_zones,
                "closed_checkpoints": visible_closed_cps,
                "official_warnings": warnings_for_me,
                "sensed_events": sensed_events,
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
