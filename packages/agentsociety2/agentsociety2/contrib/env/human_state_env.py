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
        **_: Any,
    ) -> None:
        super().__init__()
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
        agent_pos_map: dict[int, dict[str, Any]] = {}
        rdir = self._resolve_run_dir()
        if rdir is not None:
            haz_path = rdir / "state" / "world_hazards.json"
            if haz_path.is_file():
                try:
                    hdata = json.loads(haz_path.read_text(encoding="utf-8"))
                    if isinstance(hdata, dict) and isinstance(hdata.get("zone_hazards"), dict):
                        zone_hazards = dict(hdata["zone_hazards"])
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

        records: list[dict[str, Any]] = []
        active_cnt = 0
        sick_cnt = 0
        hosp_cnt = 0
        incap_cnt = 0
        stress_sum = 0.0

        for aid in sorted(self._states):
            st = self._states[aid]
            ls = normalize_life_state(st.get("life_state"))
            neuro = self._neuroticism(aid)
            extrav = self._extraversion(aid)
            consc = self._conscientiousness(aid)
            rng = random.Random(_derive_seed_int(self._run_seed, self._step_idx, aid))

            # Phase 30 World Hazard Exposure (capped per world_hazards.json; never triggers DECEASED)
            pos_info = agent_pos_map.get(aid) or {}
            cur_zone = str(pos_info.get("zone_key") or (self._personas.get(aid) or {}).get("home_zone") or "")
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
                st["health"] = _clamp01(float(st["health"]) + 0.14 * step_scale)
                st["energy"] = _clamp01(float(st["energy"]) + 0.12 * step_scale)
                st["fatigue"] = _clamp01(float(st["fatigue"]) - 0.15 * step_scale)
                st["stress"] = _clamp01(float(st["stress"]) - 0.06 * step_scale)
                st["hunger"] = _clamp01(float(st["hunger"]) + 0.03 * step_scale)
            elif is_sleeping:
                st["energy"] = _clamp01(float(st["energy"]) + 0.14 * step_scale)
                st["fatigue"] = _clamp01(float(st["fatigue"]) - 0.16 * step_scale)
                st["hunger"] = _clamp01(float(st["hunger"]) + 0.04 * step_scale)
                st["stress"] = _clamp01(
                    float(st["stress"]) - 0.08 * (1.15 - 0.45 * neuro) * step_scale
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
                recovery = 0.018 * (1.15 - 0.55 * neuro) * step_scale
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
            "states": {str(k): dict(v) for k, v in self._states.items()},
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
        raw_states = data.get("states") or {}
        for k, v in raw_states.items():
            if not isinstance(v, dict):
                continue
            aid = int(k)
            base = self._initial_agent_state(aid)
            base.update(v)
            base["life_state"] = normalize_life_state(base.get("life_state"))
            self._states[aid] = base
        self._sync_all_agent_state_files(force_create_dir=False)
        return True
