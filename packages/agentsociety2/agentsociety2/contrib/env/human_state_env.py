"""Deterministic Human State Engine & Life-State SSOT (WI-B4 & WI-B7)."""

from __future__ import annotations

import json
import random
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, ClassVar

from agentsociety2.backend.services.urban_sim.routine_compiler import (
    resolve_active_routine_slot,
)
from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    effective_caller_agent_id,
)
from agentsociety2.contrib.env.urban_spatial_engine import compute_mobility_factor
from agentsociety2.env import EnvBase, tool
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

_STATE_REL = "state/ENV_STATE.json"

ALLOWED_LIFE_STATES: tuple[str, ...] = (
    "ACTIVE",
    "SICK",
    "INJURED",
    "HOSPITALIZED",
    "INCAPACITATED",
)
BLOCKED_LIFE_STATES: frozenset[str] = frozenset({"HOSPITALIZED", "INCAPACITATED"})


def _clamp01(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return round(max(lo, min(hi, float(value))), 4)


def _derive_seed_int(*parts: Any) -> int:
    digest = sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def normalize_life_state(raw_state: str | None) -> str:
    """Enforce DEC-V3-08 OPT-08-B: cap DECEASED to HOSPITALIZED."""
    upper = str(raw_state or "ACTIVE").strip().upper()
    if upper == "DECEASED":
        return "HOSPITALIZED"
    if upper in ALLOWED_LIFE_STATES:
        return upper
    return "ACTIVE"


def compute_human_mobility_multiplier(
    *,
    age: Any = None,
    health: float = 1.0,
    fatigue: float = 0.0,
    life_state: str = "ACTIVE",
) -> float:
    """Compute effective walking speed multiplier from age + physiological state."""
    base = compute_mobility_factor(age, health=health, fatigue=fatigue)
    ls = normalize_life_state(life_state)
    if ls in BLOCKED_LIFE_STATES:
        return 0.0
    if ls in ("SICK", "INJURED"):
        base *= 0.72
    return round(max(0.25, base), 3)


def format_human_state_prompt(aid: int, state: dict[str, Any], *, age: Any = None) -> str:
    """Render deterministic Vietnamese status summary from engine SSOT numbers (INV-V3-03)."""
    ls = normalize_life_state(state.get("life_state"))
    energy = float(state.get("energy", 0.85))
    hunger = float(state.get("hunger", 0.2))
    health = float(state.get("health", 0.95))
    stress = float(state.get("stress", 0.2))
    mood = float(state.get("mood", 0.7))
    fatigue = float(state.get("fatigue", 0.15))
    social_need = float(state.get("social_need", 0.25))
    mob = compute_human_mobility_multiplier(
        age=age, health=health, fatigue=fatigue, life_state=ls
    )

    notes: list[str] = []
    if ls != "ACTIVE":
        notes.append(f"tình trạng={ls}")
    if hunger >= 0.70:
        notes.append("đang đói cần ăn uống")
    if energy <= 0.30 or fatigue >= 0.70:
        notes.append("đang mệt cần nghỉ ngơi")
    if stress >= 0.70:
        notes.append("căng thẳng cao")
    if health <= 0.45:
        notes.append("sức khỏe suy giảm")
    note_txt = f" | Lưu ý: {', '.join(notes)}." if notes else ""

    return (
        f"[Trạng thái sinh lý & tâm lý hiện tại (agent_id={aid})]: "
        f"life_state={ls}, health={health:.2f}, energy={energy:.2f}, "
        f"fatigue={fatigue:.2f}, hunger={hunger:.2f}, stress={stress:.2f}, "
        f"mood={mood:.2f}, social_need={social_need:.2f}, "
        f"hệ số di chuyển={mob:.2f}x.{note_txt}"
    )


class HumanStateEnv(EnvBase):
    """Deterministic Physiological/Stress SSOT & Life-State Engine (WI-B4 & WI-B7)."""

    STEP_PHASE_ORDER = 30
    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {"observe_human_state", "perform_human_activity"}
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("energy", "REAL"),
        ColumnDef("hunger", "REAL"),
        ColumnDef("health", "REAL"),
        ColumnDef("stress", "REAL"),
        ColumnDef("mood", "REAL"),
        ColumnDef("fatigue", "REAL"),
        ColumnDef("social_need", "REAL"),
        ColumnDef("life_state", "TEXT"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("active_agents", "INTEGER"),
        ColumnDef("sick_or_injured_agents", "INTEGER"),
        ColumnDef("hospitalized_agents", "INTEGER"),
        ColumnDef("incapacitated_agents", "INTEGER"),
        ColumnDef("avg_stress", "REAL"),
    ]

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Môi trường quản lý trạng thái sinh lý, sức khỏe, căng thẳng và trạng thái sống "
            "(life_state SSOT) của từng nhân vật theo thời gian và hoạt động tự chăm sóc."
        )

    def __init__(
        self,
        personas: list[dict[str, Any]] | None = None,
        psych_map: dict[str, dict[str, Any]] | dict[int, dict[str, Any]] | None = None,
        compiled_routines: dict[str, list[dict[str, Any]]]
        | dict[int, list[dict[str, Any]]]
        | None = None,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        run_seed: int = 42,
        work_friction_stress_scale: float = 1.0,
        emotional_contagion_scale: float = 1.0,
        recovery_rate_scale: float = 1.0,
        **_: Any,
    ) -> None:
        super().__init__()
        self._work_friction_stress_scale = max(0.0, min(2.5, float(work_friction_stress_scale if work_friction_stress_scale is not None else 1.0)))
        self._emotional_contagion_scale = max(0.0, min(2.5, float(emotional_contagion_scale if emotional_contagion_scale is not None else 1.0)))
        self._recovery_rate_scale = max(0.2, min(2.5, float(recovery_rate_scale if recovery_rate_scale is not None else 1.0)))
        self._personas: dict[int, dict[str, Any]] = {
            int(p["agent_id"]): dict(p)
            for p in (personas or [])
            if p.get("agent_id") is not None
        }
        self._psych: dict[int, dict[str, Any]] = {
            int(k): dict(v)
            for k, v in (psych_map or {}).items()
            if isinstance(v, dict)
        }
        self._compiled_routines: dict[int, list[dict[str, Any]]] = {
            int(k): list(v)
            for k, v in (compiled_routines or {}).items()
            if isinstance(v, list)
        }
        self._events_log_path = Path(events_log_path) if events_log_path else None
        self._run_dir: Path | None = (
            Path(run_dir)
            if run_dir
            else (self._events_log_path.parent if self._events_log_path else None)
        )
        self._run_seed = int(run_seed or 42)
        self._step_idx = 0

        self._states: dict[int, dict[str, Any]] = {}
        self._last_friction_step: dict[int, int] = {}
        self._last_contagion_step: dict[int, int] = {}
        self._stress_history: dict[int, list[dict[str, Any]]] = {}
        for aid in sorted(self._personas):
            self._states[aid] = self._initial_agent_state(aid)

    def _neuroticism(self, aid: int) -> float:
        psych = self._psych.get(aid) or {}
        bf = psych.get("big_five") if isinstance(psych.get("big_five"), dict) else {}
        try:
            return max(0.0, min(1.0, float(bf.get("neuroticism", 0.5))))
        except (TypeError, ValueError):
            return 0.5

    def _extraversion(self, aid: int) -> float:
        psych = self._psych.get(aid) or {}
        bf = psych.get("big_five") if isinstance(psych.get("big_five"), dict) else {}
        try:
            return max(0.0, min(1.0, float(bf.get("extraversion", 0.5))))
        except (TypeError, ValueError):
            return 0.5

    def _conscientiousness(self, aid: int) -> float:
        psych = self._psych.get(aid) or {}
        bf = psych.get("big_five") if isinstance(psych.get("big_five"), dict) else {}
        try:
            return max(0.0, min(1.0, float(bf.get("conscientiousness", 0.5))))
        except (TypeError, ValueError):
            return 0.5

    def _initial_agent_state(self, aid: int) -> dict[str, Any]:
        neuro = self._neuroticism(aid)
        return {
            "energy": 0.85,
            "hunger": 0.20,
            "health": 0.95,
            "stress": _clamp01(0.14 + 0.14 * neuro),
            "mood": _clamp01(0.72 - 0.10 * neuro),
            "fatigue": 0.15,
            "social_need": 0.25,
            "life_state": "ACTIVE",
            "life_state_reason": "",
            "hospitalized_ticks": 0,
        }

    def _ensure_agent(self, aid: int) -> dict[str, Any]:
        if aid not in self._states:
            self._states[aid] = self._initial_agent_state(aid)
        return self._states[aid]

    def _resolve_run_dir(self) -> Path | None:
        if self._run_dir is not None:
            return self._run_dir
        if self._workspace_root is not None:
            # Standard layout: <run_dir>/env/HumanStateEnv
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _sync_agent_state_files(self, aid: int, *, force_create_dir: bool = False) -> None:
        rdir = self._resolve_run_dir()
        if rdir is None:
            return
        agent_dir = rdir / "agents" / f"agent_{aid:04d}"
        if not force_create_dir and not (rdir / "agents").is_dir() and not agent_dir.is_dir():
            return
        state_dir = agent_dir / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        st = self._ensure_agent(aid)
        ls = normalize_life_state(st.get("life_state"))
        age = (self._personas.get(aid) or {}).get("age")
        life_payload = {
            "agent_id": aid,
            "life_state": ls,
            "allow_llm": ls not in BLOCKED_LIFE_STATES,
            "reason": str(st.get("life_state_reason") or ""),
            "updated_at": self.t.isoformat() if isinstance(getattr(self, "t", None), datetime) else "",
        }
        hs_payload = {
            **st,
            "agent_id": aid,
            "life_state": ls,
            "mobility_factor": compute_human_mobility_multiplier(
                age=age,
                health=float(st["health"]),
                fatigue=float(st["fatigue"]),
                life_state=ls,
            ),
            "stress_history": list(self._stress_history.get(aid) or []),
            "rendered_text": format_human_state_prompt(aid, st, age=age),
        }
        atomic_write_text(
            state_dir / "life.json",
            json.dumps(life_payload, ensure_ascii=False, indent=2),
        )
        atomic_write_text(
            state_dir / "human_state.json",
            json.dumps(hs_payload, ensure_ascii=False, indent=2),
        )

    def _sync_all_agent_state_files(self, *, force_create_dir: bool = False) -> None:
        for aid in sorted(self._states):
            self._sync_agent_state_files(aid, force_create_dir=force_create_dir)

    def _emit_human_event(
        self,
        *,
        aid: int,
        action: str,
        summary: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        if self._events_log_path is None:
            return
        meta = self._personas.get(aid, {})
        append_urban_event(
            self._events_log_path,
            stream="HUMAN",
            agent_id=aid,
            agent_name=str(meta.get("full_name") or f"Agent-{aid}"),
            role_title=str(meta.get("role_title") or ""),
            action=action,
            summary=summary,
            sim_time=getattr(self, "t", None),
            details=details or {},
        )

    def _recompute_life_state(self, aid: int, st: dict[str, Any], *, reason_hint: str = "") -> bool:
        """Apply threshold rules while enforcing DEC-V3-08 OPT-08-B (no DECEASED)."""
        prev = normalize_life_state(st.get("life_state"))
        health = float(st["health"])
        energy = float(st["energy"])
        next_ls = prev

        if prev == "HOSPITALIZED":
            st["hospitalized_ticks"] = int(st.get("hospitalized_ticks") or 0) + 1
            if health >= 0.60 and energy >= 0.45:
                next_ls = "ACTIVE"
                st["hospitalized_ticks"] = 0
                st["life_state_reason"] = ""
        else:
            if health <= 0.15:
                next_ls = "HOSPITALIZED"
                st["life_state_reason"] = reason_hint or "Sức khỏe nguy kịch, nhập viện điều trị"
            elif energy <= 0.02 and health <= 0.25:
                next_ls = "INCAPACITATED"
                st["life_state_reason"] = reason_hint or "Kiệt sức hoàn toàn, tạm mất khả năng hành động"
            elif health <= 0.35:
                next_ls = "SICK"
                if reason_hint:
                    st["life_state_reason"] = reason_hint
            elif health >= 0.50 and energy >= 0.30 and prev in ("SICK", "INJURED", "INCAPACITATED"):
                next_ls = "ACTIVE"
                st["life_state_reason"] = ""

        st["life_state"] = normalize_life_state(next_ls)
        if st["life_state"] != prev:
            action = (
                "discharged_from_hospital"
                if prev == "HOSPITALIZED" and st["life_state"] == "ACTIVE"
                else "life_state_changed"
            )
            self._emit_human_event(
                aid=aid,
                action=action,
                summary=f"Trạng thái sống chuyển {prev} -> {st['life_state']}",
                details={
                    "from_life_state": prev,
                    "to_life_state": st["life_state"],
                    "reason": st.get("life_state_reason") or "",
                    "health": st["health"],
                    "energy": st["energy"],
                },
            )
            return True
        return False

    def apply_external_impact(
        self,
        agent_id: int,
        *,
        health_delta: float = 0.0,
        stress_delta: float = 0.0,
        fatigue_delta: float = 0.0,
        energy_delta: float = 0.0,
        hunger_delta: float = 0.0,
        mood_delta: float = 0.0,
        force_life_state: str | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """Apply deterministic world hazard / event impact cleanly onto HumanState SSOT."""
        aid = int(agent_id)
        st = self._ensure_agent(aid)
        prev_ls = normalize_life_state(st.get("life_state"))

        st["health"] = _clamp01(float(st["health"]) + float(health_delta))
        st["stress"] = _clamp01(float(st["stress"]) + float(stress_delta))
        st["fatigue"] = _clamp01(float(st["fatigue"]) + float(fatigue_delta))
        st["energy"] = _clamp01(float(st["energy"]) + float(energy_delta))
        st["hunger"] = _clamp01(float(st["hunger"]) + float(hunger_delta))
        st["mood"] = _clamp01(float(st["mood"]) + float(mood_delta))

        if force_life_state is not None:
            forced = normalize_life_state(force_life_state)
            st["life_state"] = forced
            if reason:
                st["life_state_reason"] = reason
            if forced != prev_ls:
                self._emit_human_event(
                    aid=aid,
                    action="life_state_changed",
                    summary=f"Trạng thái sống chuyển {prev_ls} -> {forced}: {reason}".strip(),
                    details={
                        "from_life_state": prev_ls,
                        "to_life_state": forced,
                        "reason": reason,
                    },
                )
        else:
            self._recompute_life_state(aid, st, reason_hint=reason)

        self._sync_agent_state_files(aid, force_create_dir=True)
        return dict(st)

    async def step(self, tick: int, t: datetime) -> None:
        self.t = t
        self._step_idx += 1
        dt_hours = max(0.05, float(tick or 300) / 3600.0)
        step_scale = min(1.0, max(0.20, dt_hours * 1.5))

        zone_hazards: dict[str, dict[str, Any]] = {}
        sensory_exposures: dict[str, list[dict[str, Any]]] = {}
        agent_pos_map: dict[int, dict[str, Any]] = {}
        rdir = self._resolve_run_dir()
        if rdir is not None:
            haz_path = rdir / "state" / "world_hazards.json"
            if haz_path.is_file():
                try:
                    hdata = json.loads(haz_path.read_text(encoding="utf-8"))
                    if isinstance(hdata, dict):
                        if isinstance(hdata.get("zone_hazards"), dict):
                            zone_hazards = dict(hdata["zone_hazards"])
                        if isinstance(hdata.get("agent_sensory_exposures"), dict):
                            sensory_exposures = dict(hdata["agent_sensory_exposures"])
                except (OSError, ValueError):
                    pass
            pos_path = rdir / "state" / "agent_positions.json"
            if pos_path.is_file():
                try:
                    pdata = json.loads(pos_path.read_text(encoding="utf-8"))
                    if isinstance(pdata, dict):
                        for k, v in pdata.items():
                            if isinstance(v, dict):
                                agent_pos_map[int(k)] = v
                except (OSError, ValueError, TypeError):
                    pass

        # Rev-3: Read standby_activations (skip DORMANT_STANDBY from physiology/avg_stress) & medical_aid_commands.json (FND-R3-01/03)
        dormant_standby_ids: set[int] = set()
        medical_aid_by_zone: dict[str, list[dict[str, Any]]] = {}
        if not hasattr(self, "_processed_medical_cmd_ids"):
            self._processed_medical_cmd_ids: set[int] = set()
        if rdir is not None:
            st_p = rdir / "state" / "standby_activations.json"
            if st_p.is_file():
                try:
                    raw_st = json.loads(st_p.read_text(encoding="utf-8"))
                    for k, v in ((raw_st.get("agents") or {}) if isinstance(raw_st, dict) else {}).items():
                        if isinstance(v, dict) and str(v.get("status") or "").upper() == "DORMANT_STANDBY":
                            dormant_standby_ids.add(int(k))
                except (OSError, ValueError):
                    pass
            med_p = rdir / "state" / "medical_aid_commands.json"
            if med_p.is_file():
                try:
                    raw_med = json.loads(med_p.read_text(encoding="utf-8"))
                    for mcmd in ((raw_med.get("commands") or []) if isinstance(raw_med, dict) else []):
                        if not isinstance(mcmd, dict):
                            continue
                        mcid = int(mcmd.get("command_id") or 0)
                        if mcid <= 0 or mcid in self._processed_medical_cmd_ids:
                            continue
                        self._processed_medical_cmd_ids.add(mcid)
                        tz = str(mcmd.get("target_zone") or "").strip()
                        if tz:
                            medical_aid_by_zone.setdefault(tz, []).append(mcmd)
                except (OSError, ValueError):
                    pass

        records: list[dict[str, Any]] = []
        active_cnt = 0
        sick_cnt = 0
        hosp_cnt = 0
        incap_cnt = 0
        stress_sum = 0.0

        for aid in sorted(self._states):
            if aid in dormant_standby_ids:
                continue
            st = self._states[aid]
            ls = normalize_life_state(st.get("life_state"))
            neuro = self._neuroticism(aid)
            extrav = self._extraversion(aid)
            consc = self._conscientiousness(aid)
            rng = random.Random(_derive_seed_int(self._run_seed, self._step_idx, aid))

            # Phase 30 World Hazard Exposure (capped per world_hazards.json; never triggers DECEASED)
            pos_info = agent_pos_map.get(aid) or {}
            cur_zone = str(pos_info.get("zone_key") or (self._personas.get(aid) or {}).get("home_zone") or "")
            # Apply real medical triage from EMS/Doctor responders at this zone (INV-H04, FND-R3-03)
            for mcmd in medical_aid_by_zone.get(cur_zone, []):
                h_gain = float(mcmd.get("health_restore") or 0.15)
                s_drop = float(mcmd.get("stress_reduction") or 0.20)
                st["health"] = _clamp01(float(st["health"]) + h_gain)
                st["stress"] = _clamp01(float(st["stress"]) - s_drop)
                self._emit_human_event(
                    aid=aid,
                    action="medical_aid_received",
                    summary=f"Được đội Y tế 115 sơ cứu tại {cur_zone}: +{round(h_gain, 2)} sức khỏe, -{round(s_drop, 2)} stress",
                    details={"zone_key": cur_zone, "command_id": mcmd.get("command_id")},
                )
            hz = zone_hazards.get(cur_zone) if cur_zone else None
            hazard_reason = ""
            if isinstance(hz, dict) and float(hz.get("hazard_level") or 0.0) > 0.0 and ls != "HOSPITALIZED":
                is_trapped = bool(pos_info.get("trapped", False))
                exp_hours = float(tick or 300) / 3600.0
                hl = min(0.35, float(hz.get("health_loss_per_hour") or 0.0)) * exp_hours
                sg = min(0.50, float(hz.get("stress_gain_per_hour") or 0.0)) * (0.7 + 0.6 * neuro) * exp_hours
                fg = min(0.30, float(hz.get("fatigue_gain_per_hour") or 0.0)) * (1.5 if is_trapped else 1.0) * exp_hours
                if hl > 0 or sg > 0 or fg > 0:
                    st["health"] = _clamp01(float(st["health"]) - hl)
                    st["stress"] = _clamp01(float(st["stress"]) + sg)
                    st["fatigue"] = _clamp01(float(st["fatigue"]) + fg)
                    ev_names = ", ".join(hz.get("active_event_names") or [])
                    hazard_reason = f"Ảnh hưởng sự cố tại {cur_zone}: {ev_names}".strip(": ")
                    self._emit_human_event(
                        aid=aid,
                        action="hazard_exposure_applied",
                        summary=f"Phơi nhiễm tại {cur_zone} (hazard={hz.get('hazard_level')}): -{round(hl, 4)} sức khỏe, +{round(sg, 4)} stress",
                        details={
                            "phase_order": self.STEP_PHASE_ORDER,
                            "zone_key": cur_zone,
                            "hazard_level": hz.get("hazard_level"),
                            "health_loss": round(hl, 4),
                            "stress_gain": round(sg, 4),
                            "fatigue_gain": round(fg, 4),
                            "trapped": is_trapped,
                            "overlap_capped": bool(hz.get("overlap_capped", False)),
                        },
                    )
            elif ls != "HOSPITALIZED":
                # Psychological stress exposure for agents outside epicenter who directly hear/smell/see the shock (INV-P02)
                s_exps = sensory_exposures.get(str(aid)) or []
                if isinstance(s_exps, list) and s_exps:
                    top_exp = max(s_exps, key=lambda x: float(x.get("severity") or 0.0) if isinstance(x, dict) else 0.0)
                    if isinstance(top_exp, dict):
                        sev_s = max(0.2, min(1.0, float(top_exp.get("severity") or 0.7)))
                        dist_s = float(top_exp.get("distance_pct") or 20.0)
                        ch_s = str(top_exp.get("channel") or "hearing")
                        prox = max(0.25, 1.0 - dist_s / 60.0)
                        sg_s = min(0.32, 0.28 * sev_s * prox) * (0.75 + 0.5 * neuro)
                        if sg_s > 0.01:
                            st["stress"] = _clamp01(float(st["stress"]) + sg_s)
                            ev_n = str(top_exp.get("event_name") or top_exp.get("event_id") or "Sự cố")
                            hazard_reason = f"Cảm nhận ({ch_s}) sự cố {ev_n} ở khoảng cách {round(dist_s, 1)}%"
                            self._emit_human_event(
                                aid=aid,
                                action="hazard_exposure_applied",
                                summary=f"Căng thẳng tâm lý ({ch_s}, cách {round(dist_s, 1)}%): +{round(sg_s, 4)} stress ({ev_n})",
                                details={
                                    "phase_order": self.STEP_PHASE_ORDER,
                                    "zone_key": cur_zone,
                                    "channel": ch_s,
                                    "distance_pct": round(dist_s, 2),
                                    "health_loss": 0.0,
                                    "stress_gain": round(sg_s, 4),
                                    "fatigue_gain": 0.0,
                                },
                            )

            routine = self._compiled_routines.get(aid)
            slot = (
                resolve_active_routine_slot(routine, t)
                if routine and isinstance(t, datetime)
                else None
            )
            is_sleeping = bool(slot and (slot.get("idle_skip") or slot.get("activity") == "sleep"))
            if slot is None and isinstance(t, datetime):
                is_sleeping = t.hour >= 22 or t.hour < 6

            if ls == "HOSPITALIZED":
                st["health"] = _clamp01(float(st["health"]) + 0.14 * self._recovery_rate_scale * step_scale)
                st["energy"] = _clamp01(float(st["energy"]) + 0.12 * self._recovery_rate_scale * step_scale)
                st["fatigue"] = _clamp01(float(st["fatigue"]) - 0.15 * self._recovery_rate_scale * step_scale)
                st["stress"] = _clamp01(float(st["stress"]) - 0.06 * self._recovery_rate_scale * step_scale)
                st["hunger"] = _clamp01(float(st["hunger"]) + 0.03 * step_scale)
            elif is_sleeping:
                st["energy"] = _clamp01(float(st["energy"]) + 0.14 * self._recovery_rate_scale * step_scale)
                st["fatigue"] = _clamp01(float(st["fatigue"]) - 0.16 * self._recovery_rate_scale * step_scale)
                st["hunger"] = _clamp01(float(st["hunger"]) + 0.04 * step_scale)
                st["stress"] = _clamp01(
                    float(st["stress"]) - 0.08 * self._recovery_rate_scale * (1.15 - 0.45 * neuro) * step_scale
                )
                st["health"] = _clamp01(float(st["health"]) + 0.015 * step_scale)
            else:
                energy_drain = (0.045 + 0.015 * (1.0 - consc * 0.3)) * step_scale
                st["energy"] = _clamp01(float(st["energy"]) - energy_drain)
                st["fatigue"] = _clamp01(float(st["fatigue"]) + 0.05 * step_scale)
                st["hunger"] = _clamp01(float(st["hunger"]) + 0.065 * step_scale)
                st["social_need"] = _clamp01(
                    float(st["social_need"]) + (0.035 + 0.035 * extrav) * step_scale
                )

                pressure = (
                    0.040 * (0.35 + 1.35 * neuro)
                    + 0.035 * max(0.0, float(st["fatigue"]) - 0.25)
                    + 0.025 * max(0.0, float(st["hunger"]) - 0.55)
                ) * step_scale
                recovery = 0.018 * self._recovery_rate_scale * (1.15 - 0.55 * neuro) * step_scale
                jitter = rng.gauss(0.0, 0.008)
                st["stress"] = _clamp01(float(st["stress"]) + pressure - recovery + jitter)

                if float(st["hunger"]) >= 0.85 or float(st["fatigue"]) >= 0.90:
                    st["health"] = _clamp01(float(st["health"]) - 0.015 * step_scale)
                elif float(st["stress"]) < 0.45 and float(st["energy"]) > 0.5:
                    st["health"] = _clamp01(float(st["health"]) + 0.005 * step_scale)

            target_mood = (
                0.5 * float(st["health"])
                + 0.3 * float(st["energy"])
                + 0.2 * (1.0 - float(st["stress"]))
            )
            st["mood"] = _clamp01(float(st["mood"]) * 0.7 + target_mood * 0.3)

            # Reactive HumanState from real UX/CSKH/social friction in the previous step (Wave H1)
            if rdir is not None and ls != "HOSPITALIZED":
                fb_path = rdir / "agents" / f"agent_{aid:04d}" / "state" / "step_friction_feedback.json"
                if fb_path.is_file():
                    try:
                        fb_data = json.loads(fb_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        fb_data = None
                    if isinstance(fb_data, dict):
                        try:
                            fb_step = int(fb_data.get("step_count") or 0)
                        except (TypeError, ValueError):
                            fb_step = 0
                        if fb_step > self._last_friction_step.get(aid, 0):
                            self._last_friction_step[aid] = fb_step
                            web_err = max(0, int(fb_data.get("web_error_count") or 0))
                            perm_den = max(0, int(fb_data.get("permission_denied_count") or 0))
                            unhelp_sup = max(0, int(fb_data.get("unhelpful_support_count") or 0))
                            resolved = max(0, int(fb_data.get("task_resolved_count") or 0))
                            soc_conf = max(0, int(fb_data.get("social_conflict_count") or 0))
                            pers_blocker = max(0, int(fb_data.get("persistent_blocker_count") or 0))

                            neg_load = (
                                web_err * 0.11
                                + perm_den * 0.08
                                + unhelp_sup * 0.10
                                + soc_conf * 0.09
                                + pers_blocker * 0.09
                            ) * self._work_friction_stress_scale
                            effective_resolved = 0 if (pers_blocker > 0 and web_err == 0 and resolved <= 0) else resolved
                            pos_relief = min(0.18, effective_resolved * 0.05) * self._recovery_rate_scale
                            stress_delta = (
                                min(0.32, neg_load * (0.75 + 0.60 * neuro))
                                - pos_relief * (1.10 - 0.30 * neuro)
                            )
                            fatigue_delta = min(0.18, (web_err + unhelp_sup) * 0.045)
                            mood_delta = -min(0.25, neg_load * 0.75) + min(0.14, pos_relief * 0.90)

                            if neg_load > 0 or pos_relief > 0:
                                st["stress"] = _clamp01(float(st["stress"]) + stress_delta)
                                st["fatigue"] = _clamp01(float(st["fatigue"]) + fatigue_delta)
                                st["mood"] = _clamp01(float(st["mood"]) + mood_delta)
                                reason_parts: list[str] = []
                                if web_err:
                                    reason_parts.append(f"{web_err} lỗi thao tác Web")
                                if perm_den:
                                    reason_parts.append(f"{perm_den} lỗi thiếu quyền")
                                if unhelp_sup:
                                    reason_parts.append(f"{unhelp_sup} lần CSKH chưa giải quyết")
                                if soc_conf:
                                    reason_parts.append("căng thẳng/từ chối công việc")
                                if pers_blocker and not (web_err or perm_den):
                                    reason_parts.append("vẫn bị chặn thao tác phần mềm chưa gỡ được")
                                if effective_resolved and not reason_parts:
                                    reason_parts.append(f"hoàn thành {effective_resolved} đầu việc suôn sẻ")
                                reason_txt = ", ".join(reason_parts)
                                st["last_friction_reason"] = reason_txt
                                if abs(stress_delta) >= 0.03 or neg_load > 0:
                                    self._emit_human_event(
                                        aid=aid,
                                        action="work_friction_impact",
                                        summary=(
                                            f"Phản ứng tâm sinh lý ({reason_txt}): "
                                            f"stress {'+' if stress_delta >= 0 else ''}{stress_delta:.2f}, "
                                            f"mood {'+' if mood_delta >= 0 else ''}{mood_delta:.2f}"
                                        ),
                                        details={
                                            "feedback_step": fb_step,
                                            "web_error_count": web_err,
                                            "permission_denied_count": perm_den,
                                            "unhelpful_support_count": unhelp_sup,
                                            "task_resolved_count": resolved,
                                            "social_conflict_count": soc_conf,
                                            "stress_delta": round(stress_delta, 4),
                                            "fatigue_delta": round(fatigue_delta, 4),
                                            "mood_delta": round(mood_delta, 4),
                                            "stress_after": float(st["stress"]),
                                            "mood_after": float(st["mood"]),
                                        },
                                    )

                # Queue-wait stress & fatigue from PhysicalAssetEnv IPC SSOT (Phase 1 WI-02)
                phys_path = rdir / "state" / "physical_assets_state.json"
                if phys_path.is_file():
                    try:
                        phys_data = json.loads(phys_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        phys_data = None
                    if isinstance(phys_data, dict):
                        q_waits = phys_data.get("agent_queue_waits")
                        if isinstance(q_waits, dict):
                            q_entry = q_waits.get(str(aid))
                            if isinstance(q_entry, dict):
                                wait_ticks = int(q_entry.get("wait_ticks") or 0)
                                if wait_ticks >= 1:
                                    capped_w = min(4, wait_ticks)
                                    q_stress_delta = round(0.045 * capped_w * (0.70 + 0.60 * neuro), 4)
                                    q_fatigue_delta = round(0.020 * capped_w, 4)
                                    st["stress"] = _clamp01(float(st["stress"]) + q_stress_delta)
                                    st["fatigue"] = _clamp01(float(st["fatigue"]) + q_fatigue_delta)
                                    st["mood"] = _clamp01(float(st["mood"]) - q_stress_delta * 0.55)
                                    if q_stress_delta >= 0.03:
                                        acode = str(q_entry.get("asset_code") or "")
                                        self._emit_human_event(
                                            aid=aid,
                                            action="asset_queue_wait_stress",
                                            summary=(
                                                f"Căng thẳng do chờ hàng đợi tại [{acode}] ({wait_ticks} lượt): "
                                                f"stress +{q_stress_delta:.2f}, fatigue +{q_fatigue_delta:.2f}"
                                            ),
                                            details={
                                                "asset_code": acode,
                                                "wait_ticks": wait_ticks,
                                                "stress_delta": q_stress_delta,
                                                "fatigue_delta": q_fatigue_delta,
                                                "stress_after": float(st["stress"]),
                                            },
                                        )

                # Emotional contagion feedback from SocialFabricEnv (Wave H2)
                cg_path = rdir / "agents" / f"agent_{aid:04d}" / "state" / "social_contagion_feedback.json"
                if cg_path.is_file():
                    try:
                        cg_data = json.loads(cg_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        cg_data = None
                    if isinstance(cg_data, dict):
                        try:
                            cg_step = int(cg_data.get("step_count") or 0)
                        except (TypeError, ValueError):
                            cg_step = 0
                        if cg_step > self._last_contagion_step.get(aid, 0):
                            self._last_contagion_step[aid] = cg_step
                            raw_sd = float(cg_data.get("stress_delta") or 0.0) * self._emotional_contagion_scale
                            raw_md = float(cg_data.get("mood_delta") or 0.0) * self._emotional_contagion_scale
                            scale_s = (0.75 + 0.65 * neuro) if raw_sd >= 0 else (1.05 - 0.25 * neuro)
                            eff_sd = max(-0.20, min(0.28, raw_sd * scale_s))
                            eff_md = max(-0.22, min(0.22, raw_md * (0.85 + 0.35 * neuro if raw_md < 0 else 1.0)))
                            if abs(eff_sd) >= 0.005 or abs(eff_md) >= 0.005:
                                st["stress"] = _clamp01(float(st["stress"]) + eff_sd)
                                st["mood"] = _clamp01(float(st["mood"]) + eff_md)
                                reasons_list = [str(r) for r in (cg_data.get("reasons") or []) if str(r).strip()]
                                reason_cg = ", ".join(reasons_list[:2]) or "lây lan cảm xúc xã hội"
                                if abs(eff_sd) >= 0.025:
                                    st["last_friction_reason"] = reason_cg
                                self._emit_human_event(
                                    aid=aid,
                                    action="emotional_contagion_impact",
                                    summary=(
                                        f"Lây lan cảm xúc ({reason_cg}): "
                                        f"stress {'+' if eff_sd >= 0 else ''}{eff_sd:.2f}, "
                                        f"mood {'+' if eff_md >= 0 else ''}{eff_md:.2f}"
                                    ),
                                    details={
                                        "contagion_step": cg_step,
                                        "stress_delta": round(eff_sd, 4),
                                        "mood_delta": round(eff_md, 4),
                                        "reasons": reasons_list,
                                        "sources": list(cg_data.get("sources") or []),
                                        "stress_after": float(st["stress"]),
                                        "mood_after": float(st["mood"]),
                                    },
                                )

            hist = self._stress_history.setdefault(aid, [])
            hist.append(
                {
                    "step": int(self._step_idx),
                    "sim_time": t.isoformat() if isinstance(t, datetime) else str(t),
                    "stress": round(float(st["stress"]), 3),
                    "mood": round(float(st["mood"]), 3),
                    "reason": str(st.get("last_friction_reason") or "")[:120],
                }
            )
            if len(hist) > 16:
                self._stress_history[aid] = hist[-16:]

            self._recompute_life_state(aid, st, reason_hint=hazard_reason)
            final_ls = normalize_life_state(st["life_state"])
            if final_ls == "ACTIVE":
                active_cnt += 1
            elif final_ls in ("SICK", "INJURED"):
                sick_cnt += 1
            elif final_ls == "HOSPITALIZED":
                hosp_cnt += 1
            elif final_ls == "INCAPACITATED":
                incap_cnt += 1
            stress_sum += float(st["stress"])

            records.append(
                {
                    "agent_id": aid,
                    "energy": float(st["energy"]),
                    "hunger": float(st["hunger"]),
                    "health": float(st["health"]),
                    "stress": float(st["stress"]),
                    "mood": float(st["mood"]),
                    "fatigue": float(st["fatigue"]),
                    "social_need": float(st["social_need"]),
                    "life_state": final_ls,
                }
            )

        self._sync_all_agent_state_files(force_create_dir=False)
        await self._write_agent_state_batch(self._step_idx, t, records)
        avg_stress = round(stress_sum / max(1, len(records)), 4)
        await self._write_env_state(
            self._step_idx,
            t,
            active_agents=active_cnt,
            sick_or_injured_agents=sick_cnt,
            hospitalized_agents=hosp_cnt,
            incapacitated_agents=incap_cnt,
            avg_stress=avg_stress,
        )

    @tool(readonly=True, kind="observe")
    async def observe_human_state(self, agent_id: int) -> dict[str, Any]:
        """Quan sát trạng thái sinh lý, căng thẳng, sức khỏe và life_state hiện tại của nhân vật."""
        aid = effective_caller_agent_id(agent_id)
        st = self._ensure_agent(aid)
        age = (self._personas.get(aid) or {}).get("age")
        ls = normalize_life_state(st.get("life_state"))
        return {
            "ok": True,
            "agent_id": aid,
            "life_state": ls,
            "allow_llm": ls not in BLOCKED_LIFE_STATES,
            "energy": float(st["energy"]),
            "hunger": float(st["hunger"]),
            "health": float(st["health"]),
            "stress": float(st["stress"]),
            "mood": float(st["mood"]),
            "fatigue": float(st["fatigue"]),
            "social_need": float(st["social_need"]),
            "mobility_factor": compute_human_mobility_multiplier(
                age=age,
                health=float(st["health"]),
                fatigue=float(st["fatigue"]),
                life_state=ls,
            ),
            "rendered_text": format_human_state_prompt(aid, st, age=age),
        }

    @tool(readonly=False)
    async def perform_human_activity(
        self,
        agent_id: int,
        activity: str,
        duration_minutes: int = 15,
    ) -> dict[str, Any]:
        """Thực hiện hoạt động chăm sóc bản thân (rest, eat, drink_water, exercise, socialize, calm_down, seek_medical_care)."""
        aid = effective_caller_agent_id(agent_id)
        st = self._ensure_agent(aid)
        ls = normalize_life_state(st.get("life_state"))
        if ls in BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể thực hiện hoạt động '{activity}'.",
            }

        act = str(activity or "").strip().lower()
        mins = max(5, min(120, int(duration_minutes or 15)))
        scale = min(1.5, mins / 30.0)

        effects: dict[str, dict[str, float]] = {
            "rest": {"energy": 0.16, "fatigue": -0.20, "stress": -0.06, "mood": 0.04},
            "eat": {"hunger": -0.35, "energy": 0.08, "mood": 0.05},
            "drink_water": {"hunger": -0.08, "energy": 0.04, "fatigue": -0.05},
            "exercise": {"energy": -0.08, "fatigue": 0.10, "stress": -0.10, "health": 0.03, "mood": 0.08},
            "socialize": {"social_need": -0.25, "stress": -0.07, "mood": 0.08},
            "calm_down": {"stress": -0.15, "mood": 0.06},
            "seek_medical_care": {"health": 0.22, "stress": -0.08, "fatigue": -0.05},
        }
        if act not in effects:
            return {
                "ok": False,
                "code": "INVALID_ACTIVITY",
                "error": f"Hoạt động '{activity}' không hợp lệ. Khả dụng: {sorted(effects.keys())}",
            }

        delta = effects[act]
        for k, d in delta.items():
            st[k] = _clamp01(float(st[k]) + d * scale)

        self._recompute_life_state(aid, st)
        self._sync_agent_state_files(aid, force_create_dir=True)
        self._emit_human_event(
            aid=aid,
            action="perform_human_activity",
            summary=f"Thực hiện '{act}' ({mins} phút)",
            details={"activity": act, "duration_minutes": mins, "state": dict(st)},
        )
        return {"ok": True, "activity": act, "duration_minutes": mins, "state": dict(st)}

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        payload = {
            "step_idx": int(self._step_idx),
            "run_seed": int(self._run_seed),
            "work_friction_stress_scale": float(self._work_friction_stress_scale),
            "emotional_contagion_scale": float(self._emotional_contagion_scale),
            "recovery_rate_scale": float(self._recovery_rate_scale),
            "states": {str(k): dict(v) for k, v in self._states.items()},
            "last_friction_step": {str(k): int(v) for k, v in self._last_friction_step.items()},
            "processed_medical_cmd_ids": sorted(getattr(self, "_processed_medical_cmd_ids", set())),
            "last_contagion_step": {str(k): int(v) for k, v in self._last_contagion_step.items()},
            "stress_history": {str(k): list(v) for k, v in self._stress_history.items()},
        }
        atomic_write_text(
            self._workspace_root / _STATE_REL,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        self._sync_all_agent_state_files(force_create_dir=False)

    async def restore(self, workspace_path) -> bool:
        self._bind_workspace(workspace_path)
        state_path = self._workspace_root / _STATE_REL
        if not state_path.is_file():
            return False
        data = json.loads(state_path.read_text(encoding="utf-8"))
        self._step_idx = int(data.get("step_idx") or 0)
        if data.get("run_seed") is not None:
            self._run_seed = int(data["run_seed"])
        if data.get("work_friction_stress_scale") is not None:
            self._work_friction_stress_scale = float(data["work_friction_stress_scale"])
        if data.get("emotional_contagion_scale") is not None:
            self._emotional_contagion_scale = float(data["emotional_contagion_scale"])
        if data.get("recovery_rate_scale") is not None:
            self._recovery_rate_scale = float(data["recovery_rate_scale"])
        self._processed_medical_cmd_ids = {
            int(x) for x in (data.get("processed_medical_cmd_ids") or [])
        }
        raw_states = data.get("states") or {}
        for k, v in raw_states.items():
            if not isinstance(v, dict):
                continue
            aid = int(k)
            base = self._initial_agent_state(aid)
            base.update(v)
            base["life_state"] = normalize_life_state(base.get("life_state"))
            self._states[aid] = base
        raw_last_fb = data.get("last_friction_step") or {}
        if isinstance(raw_last_fb, dict):
            self._last_friction_step = {int(k): int(v) for k, v in raw_last_fb.items()}
        raw_last_cg = data.get("last_contagion_step") or {}
        if isinstance(raw_last_cg, dict):
            self._last_contagion_step = {int(k): int(v) for k, v in raw_last_cg.items()}
        raw_hist = data.get("stress_history") or {}
        if isinstance(raw_hist, dict):
            self._stress_history = {
                int(k): list(v)[-16:] for k, v in raw_hist.items() if isinstance(v, list)
            }
        self._sync_all_agent_state_files(force_create_dir=False)
        return True
