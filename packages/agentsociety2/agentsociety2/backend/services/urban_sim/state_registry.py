"""Stream and Env State Registry + O(Delta) Incremental Events Index for UrbanSim /state."""

from __future__ import annotations

import json
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STANDARD_STREAMS: tuple[str, ...] = (
    "COMM",
    "WEB",
    "ATLAS",
    "INCIDENT",
    "CHANNEL",
    "WORLD",
    "SOCIAL",
    "HUMAN",
    "ASSET",
    "SYSTEM",
)

REGISTERED_ENV_STATE_MODULES: tuple[str, ...] = (
    "UrbanCommAndIncidentEnv",
    "PhysicalAssetEnv",
    "WebAppBrowserEnv",
    "DemegoWebPortalEnv",
    "EvidenceAtlasSupportEnv",
    "UrbanSpatialEnv",
    "HumanStateEnv",
    "SocialFabricEnv",
    "HouseholdEconomyEnv",
    "ExternalChannelGatewayEnv",
    "WorldEventEnv",
)


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_registered_env_states(run_dir: Path) -> dict[str, dict[str, Any]]:
    """Load persisted ENV_STATE.json snapshots via a unified module registry."""
    out: dict[str, dict[str, Any]] = {}
    env_root = run_dir / "env"
    if env_root.is_dir():
        for mod_name in REGISTERED_ENV_STATE_MODULES:
            state = _read_json_safe(env_root / mod_name / "state" / "ENV_STATE.json")
            if state:
                out[mod_name] = state
    return out


@dataclass
class _RunEventsIndexState:
    byte_offset: int = 0
    latest_seq: int = 0
    stream_counts: dict[str, int] = field(
        default_factory=lambda: {s: 0 for s in STANDARD_STREAMS}
    )
    per_agent_events: dict[int, dict[str, Any]] = field(default_factory=dict)
    agent_trails: dict[int, deque[dict[str, Any]]] = field(default_factory=dict)
    recent_movements: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=30))
    recent_comm_arcs: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=16))
    live_move_overlay: dict[int, tuple[int, dict[str, Any]]] = field(default_factory=dict)
    agent_last_seq: dict[int, int] = field(default_factory=dict)


class IncrementalEventsIndex:
    """Thread-safe incremental offset reader for ``urban_events.jsonl`` (O(Delta) per /state poll)."""

    def __init__(self, max_cached_runs: int = 32) -> None:
        self._lock = threading.Lock()
        self._cache: dict[Path, _RunEventsIndexState] = {}
        self._lru: deque[Path] = deque()
        self._max_cached_runs = max(4, int(max_cached_runs))

    def clear(self, events_path: Path | None = None) -> None:
        with self._lock:
            if events_path is None:
                self._cache.clear()
                self._lru.clear()
            else:
                key = events_path.resolve()
                self._cache.pop(key, None)

    def snapshot(
        self,
        events_path: Path,
        *,
        z_centers: dict[str, tuple[float, float]],
        last_move_seq: int = 0,
    ) -> dict[str, Any]:
        resolved = events_path.resolve()
        with self._lock:
            if not resolved.is_file():
                self._cache.pop(resolved, None)
                return {
                    "latest_seq": 0,
                    "stream_counts": {s: 0 for s in STANDARD_STREAMS},
                    "per_agent_events": {},
                    "agent_trails": {},
                    "recent_movements": [],
                    "live_move_overlay": {},
                    "agent_last_seq": {},
                }

            try:
                file_size = resolved.stat().st_size
            except OSError:
                file_size = 0

            state = self._cache.get(resolved)
            if state is None or file_size < state.byte_offset:
                state = _RunEventsIndexState()
                self._cache[resolved] = state
                if resolved not in self._lru:
                    self._lru.append(resolved)
                while len(self._lru) > self._max_cached_runs:
                    old = self._lru.popleft()
                    if old != resolved:
                        self._cache.pop(old, None)

            if file_size > state.byte_offset:
                with open(resolved, "rb") as fh:
                    fh.seek(state.byte_offset)
                    chunk = fh.read()
                    # Advance offset only up to the last complete newline so partial writes wait cleanly
                    last_nl = chunk.rfind(b"\n")
                    if last_nl >= 0:
                        complete_bytes = chunk[: last_nl + 1]
                        state.byte_offset += len(complete_bytes)
                    else:
                        complete_bytes = b""

                if complete_bytes:
                    for raw_line in complete_bytes.decode("utf-8", errors="replace").splitlines():
                        line_s = raw_line.strip()
                        if not line_s:
                            continue
                        try:
                            ev = json.loads(line_s)
                        except ValueError:
                            continue
                        if not isinstance(ev, dict):
                            continue
                        self._ingest_event(state, ev, z_centers)

            # Build per-request shallow copies so callers never mutate cached structures
            live_overlay = {
                aid: (seq_v, dict(mv_pt))
                for aid, (seq_v, mv_pt) in state.live_move_overlay.items()
                if seq_v > last_move_seq
            }
            return {
                "latest_seq": state.latest_seq,
                "stream_counts": dict(state.stream_counts),
                "per_agent_events": {
                    aid: {
                        **bkt,
                        "last_event": dict(bkt["last_event"]) if bkt.get("last_event") else None,
                    }
                    for aid, bkt in state.per_agent_events.items()
                },
                "agent_trails": {aid: list(tr) for aid, tr in state.agent_trails.items()},
                "recent_movements": list(reversed(list(state.recent_movements))),
                "recent_comm_arcs": list(reversed(list(state.recent_comm_arcs))),
                "live_move_overlay": live_overlay,
                "agent_last_seq": dict(state.agent_last_seq),
            }

    @staticmethod
    def _ingest_event(
        state: _RunEventsIndexState,
        ev: dict[str, Any],
        z_centers: dict[str, tuple[float, float]],
    ) -> None:
        st = str(ev.get("stream") or "").upper()
        if st:
            state.stream_counts[st] = state.stream_counts.get(st, 0) + 1
        seq_val = int(ev.get("seq") or 0)
        if seq_val > state.latest_seq:
            state.latest_seq = seq_val

        raw_aid = ev.get("agent_id")
        act_name = str(ev.get("action") or "")
        if isinstance(raw_aid, int) and not isinstance(raw_aid, bool):
            if seq_val > state.agent_last_seq.get(raw_aid, 0):
                state.agent_last_seq[raw_aid] = seq_val
            bucket = state.per_agent_events.setdefault(
                raw_aid,
                {
                    "web_events": 0,
                    "web_fail": 0,
                    "atlas_events": 0,
                    "atlas_fail": 0,
                    "comm_events": 0,
                    "incident_events": 0,
                    "channel_events": 0,
                    "world_events": 0,
                    "social_events": 0,
                    "human_events": 0,
                    "asset_events": 0,
                    "system_events": 0,
                    "last_seq": -1,
                    "last_event": None,
                },
            )
            ev_ok = bool(ev.get("ok", True))
            if st == "WEB":
                bucket["web_events"] += 1
                if not ev_ok:
                    bucket["web_fail"] += 1
            elif st == "ATLAS":
                bucket["atlas_events"] += 1
                if not ev_ok:
                    bucket["atlas_fail"] += 1
            elif st == "COMM":
                bucket["comm_events"] += 1
            elif st == "INCIDENT":
                bucket["incident_events"] += 1
            elif st == "CHANNEL":
                bucket["channel_events"] += 1
            elif st == "WORLD":
                bucket["world_events"] += 1
            elif st == "SOCIAL":
                bucket["social_events"] += 1
            elif st == "HUMAN":
                bucket["human_events"] += 1
            elif st == "ASSET":
                bucket["asset_events"] += 1
            elif st == "SYSTEM":
                bucket["system_events"] += 1

            if seq_val >= bucket["last_seq"]:
                bucket["last_seq"] = seq_val
                bucket["last_event"] = {
                    "action": act_name,
                    "stream": st,
                    "summary": str(ev.get("summary") or "").strip(),
                    "sim_time": ev.get("sim_time"),
                    "ok": ev_ok,
                }

            if act_name in {"move_to_zone", "move_to_checkpoint"}:
                det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
                to_zone = str(det.get("to_zone") or "")
                fallback_xy = z_centers.get(to_zone, (50.0, 50.0))
                to_x = det.get("to_x_pct")
                to_y = det.get("to_y_pct")
                px = round(float(to_x), 2) if to_x is not None else fallback_xy[0]
                py = round(float(to_y), 2) if to_y is not None else fallback_xy[1]
                mv_pt = {
                    "seq": seq_val,
                    "action": act_name,
                    "x_pct": px,
                    "y_pct": py,
                    "zone_key": to_zone,
                    "checkpoint_key": det.get("checkpoint_key"),
                    "checkpoint_name": det.get("checkpoint_name"),
                    "icon_emoji": det.get("icon_emoji"),
                    "activity": str(det.get("activity") or ""),
                    "movement_status": str(det.get("movement_status") or "moving"),
                    "sim_time": ev.get("sim_time"),
                    "polyline": det.get("polyline"),
                    "depart_sim": det.get("depart_sim"),
                    "arrive_sim": det.get("arrive_sim"),
                    "eta_seconds": det.get("eta_seconds"),
                    "distance_m": det.get("distance_m"),
                    "speed_mps": det.get("speed_mps"),
                    "purpose": det.get("purpose"),
                    "in_transit": bool(det.get("in_transit", False)),
                }
                state.agent_trails.setdefault(raw_aid, deque(maxlen=12)).append(mv_pt)
                state.recent_movements.append(
                    {
                        **mv_pt,
                        "agent_id": raw_aid,
                        "agent_name": str(ev.get("agent_name") or ""),
                        "role_title": str(ev.get("role_title") or ""),
                        "from_x_pct": det.get("from_x_pct"),
                        "from_y_pct": det.get("from_y_pct"),
                        "from_zone": det.get("from_zone"),
                        "summary": str(ev.get("summary") or ""),
                    }
                )
                prev_ov = state.live_move_overlay.get(raw_aid)
                if prev_ov is None or seq_val >= prev_ov[0]:
                    state.live_move_overlay[raw_aid] = (seq_val, mv_pt)

            if st in {"COMM", "INCIDENT", "SOCIAL"}:
                det_comm = ev.get("details") if isinstance(ev.get("details"), dict) else {}
                rec_raw = det_comm.get("recipient_id")
                if rec_raw is None:
                    rec_raw = det_comm.get("assigned_to_id")
                try:
                    rec_id = int(rec_raw) if rec_raw is not None else None
                except (TypeError, ValueError):
                    rec_id = None
                if rec_id is not None and rec_id != raw_aid:
                    state.recent_comm_arcs.append(
                        {
                            "seq": seq_val,
                            "stream": st,
                            "from_agent_id": raw_aid,
                            "to_agent_id": rec_id,
                            "summary": str(ev.get("summary") or "").strip()[:140],
                            "sim_time": ev.get("sim_time"),
                        }
                    )


GLOBAL_EVENTS_INDEX = IncrementalEventsIndex()
