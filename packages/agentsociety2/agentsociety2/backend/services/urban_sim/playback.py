"""Cinema Replay Playback Compiler & Bounded LRU Cache (Phase 1+2, FND-01..05, FND-09, FND-11)."""

from __future__ import annotations

import json
import os
import re
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from agentsociety2.backend.path_security import resolve_urban_sim_screenshot
from agentsociety2.backend.services.urban_sim.timeline import classify_screenshot_file
from agentsociety2.backend.services.urban_sim.web_app_presets import resolve_project_web_app_profile
from agentsociety2.backend.services.urban_sim.world_events import (
    DEFAULT_EVENT_TEMPLATES,
    _phase_at_offset,
    aggregate_zone_hazards,
    expand_schedules_deterministic,
)

_MAX_CACHE_ENTRIES = 12
_MAX_MOVEMENT_SEGMENTS = 20_000
_CACHE_LOCK = threading.Lock()
_PLAYBACK_CACHE: OrderedDict[tuple[str, int], tuple[tuple[Any, ...], dict[str, Any]]] = OrderedDict()
_INFLIGHT_GUARD = threading.Lock()
_INFLIGHT_LOCKS: dict[str, threading.Lock] = {}

_MOVEMENT_ACTIONS: frozenset[str] = frozenset(
    {"move_to_checkpoint", "move_to_zone", "explore_curious_location"}
)
_WORLD_ACTIVE_ACTIONS: frozenset[str] = frozenset(
    {"world_event_started", "world_event_injected", "world_event_domino_triggered"}
)
_REDACTED_SUMMARY_LEN = 280


def _lock_for_run_dir(resolved_dir: str) -> threading.Lock:
    with _INFLIGHT_GUARD:
        lk = _INFLIGHT_LOCKS.get(resolved_dir)
        if lk is None:
            lk = threading.Lock()
            _INFLIGHT_LOCKS[resolved_dir] = lk
        return lk


def evict_playback_cache(run_dir: Path | str) -> None:
    """Evict all cached playback payloads for ``run_dir`` across every ``max_events`` variant (OBS-02)."""
    resolved = str(Path(run_dir).resolve())
    with _CACHE_LOCK:
        stale_keys = [k for k in _PLAYBACK_CACHE if k[0] == resolved]
        for k in stale_keys:
            _PLAYBACK_CACHE.pop(k, None)
    with _INFLIGHT_GUARD:
        lk = _INFLIGHT_LOCKS.get(resolved)
        if lk is not None and not lk.locked():
            _INFLIGHT_LOCKS.pop(resolved, None)


def _safe_read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _parse_iso_ms(raw: Any) -> tuple[int | None, int | None]:
    """Parse ISO-8601 timestamp into ``(utc_epoch_ms, tz_offset_minutes)`` without shifting naive dates."""
    text = str(raw or "").strip()
    if not text:
        return None, None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None, None
    offset_min: int | None = None
    if dt.tzinfo is not None:
        off = dt.utcoffset()
        if off is not None:
            offset_min = int(round(off.total_seconds() / 60.0))
        epoch_ms = int(round(dt.timestamp() * 1000))
    else:
        epoch_ms = int(round(dt.replace(tzinfo=timezone.utc).timestamp() * 1000))
    return epoch_ms, offset_min


def _strip_url_query(raw_url: Any) -> str | None:
    text = str(raw_url or "").strip()
    if not text:
        return None
    if text.startswith("/"):
        return text.split("?", 1)[0].split("#", 1)[0]
    try:
        parts = urlsplit(text)
        if parts.scheme and parts.netloc:
            return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        pass
    return text.split("?", 1)[0]


def _truncate_text(raw: Any, limit: int = _REDACTED_SUMMARY_LEN) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"([?&](?:token|api[_-]?key|secret|password|auth|code)=)[^&\s]+", r"\1<REDACTED>", txt, flags=re.IGNORECASE)
    if len(txt) <= limit:
        return txt
    return txt[: limit - 1].rstrip() + "…"


def _replay_dir_signature(run_dir: Path) -> tuple[int, int]:
    rdir = run_dir / "replay"
    if not rdir.is_dir():
        return 0, 0
    count = 0
    max_mtime = 0
    try:
        with os.scandir(rdir) as it:
            for ent in it:
                if ent.name.endswith(".jsonl") and ent.is_file():
                    count += 1
                    st = ent.stat()
                    if st.st_mtime_ns > max_mtime:
                        max_mtime = st.st_mtime_ns
    except OSError:
        return 0, 0
    return max_mtime, count


def _scan_replay_table(replay_dir: Path, prefix: str) -> list[dict[str, Any]]:
    if not replay_dir.is_dir():
        return []
    files: list[Path] = []
    try:
        with os.scandir(replay_dir) as it:
            for ent in it:
                if ent.name.startswith(prefix) and ent.name.endswith(".jsonl") and ent.is_file():
                    files.append(Path(ent.path))
    except OSError:
        return []
    files.sort(key=lambda p: p.name)
    rows: list[dict[str, Any]] = []
    for fp in files:
        try:
            with fp.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        obj = json.loads(s)
                    except ValueError:
                        continue
                    if isinstance(obj, dict):
                        rows.append(obj)
        except OSError:
            continue
    return rows


def _stream_urban_events(events_path: Path) -> list[dict[str, Any]]:
    """Stream-read ``urban_events.jsonl`` line by line, skipping any incomplete trailing line."""
    if not events_path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        with events_path.open("rb") as fh:
            for raw_line in fh:
                if not raw_line.endswith(b"\n"):
                    continue
                text = raw_line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    ev = json.loads(text)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    out.append(ev)
    except OSError:
        return []
    out.sort(key=lambda e: int(e.get("seq") or 0))
    return out


def _zone_center_map(zones: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    centers: dict[str, tuple[float, float]] = {}
    for idx, z in enumerate(zones):
        zkey = str(z.get("zone_key") or "").strip()
        if not zkey:
            continue
        cx = z.get("center_x_pct")
        cy = z.get("center_y_pct")
        pts = z.get("polygon_points")
        if (cx is None or cy is None) and isinstance(pts, list) and pts:
            xs = [float(p[0]) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            ys = [float(p[1]) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            if xs and ys:
                cx = sum(xs) / len(xs)
                cy = sum(ys) / len(ys)
        if cx is None or cy is None:
            col = idx % 3
            row = idx // 3
            cx = 18.0 + col * 32.0
            cy = 20.0 + row * 30.0
        centers[zkey] = (round(float(cx), 2), round(float(cy), 2))
    return centers


def _parse_polygon_json(raw: Any) -> list[list[float]] | None:
    if isinstance(raw, list):
        pts = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            pts = json.loads(raw)
        except ValueError:
            return None
    else:
        return None
    if not isinstance(pts, list):
        return None
    out: list[list[float]] = []
    for p in pts:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            out.append([round(float(p[0]), 2), round(float(p[1]), 2)])
    return out if len(out) >= 3 else None


def _file_sig(path: Path) -> tuple[int, int]:
    try:
        if path.is_file():
            st = path.stat()
            return st.st_mtime_ns, st.st_size
    except OSError:
        pass
    return 0, 0


def _build_signature(
    run_dir: Path,
    run_step_count: int,
    run_status: str,
    map_sig: tuple[Any, ...],
) -> tuple[Any, ...]:
    ev_mtime, ev_size = _file_sig(run_dir / "urban_events.jsonl")
    step_mtime, _ = _file_sig(run_dir / "SOCIETY_STEP.json")
    wsp_mtime, wsp_size = _file_sig(run_dir / "artifacts" / "whisper_events.jsonl")
    aud_mtime, aud_size = _file_sig(run_dir / "scientific_audit_g3.json")
    sb_mtime, sb_size = _file_sig(run_dir / "state" / "standby_history.jsonl")
    pa_mtime, pa_size = _file_sig(run_dir / "state" / "physical_assets_history.jsonl")
    rep_mtime, rep_count = _replay_dir_signature(run_dir)
    return (
        ev_mtime,
        ev_size,
        step_mtime,
        wsp_mtime,
        wsp_size,
        aud_mtime,
        aud_size,
        sb_mtime,
        sb_size,
        pa_mtime,
        pa_size,
        int(run_step_count),
        str(run_status or ""),
        rep_mtime,
        rep_count,
        map_sig,
    )


def _event_priority(cue: dict[str, Any]) -> int:
    stream = str(cue.get("stream") or "").upper()
    if stream in {"WORLD", "WHISPER"}:
        return 0
    if stream == "INCIDENT":
        return 1
    if stream == "WEB" and (not cue.get("ok") or cue.get("screenshot_url")):
        return 2
    if stream == "ATLAS":
        return 3
    if stream == "COMM" and cue.get("recipient_id") is not None:
        return 4
    return 5


def _cap_events_by_priority(cues: list[dict[str, Any]], max_events: int) -> list[dict[str, Any]]:
    if len(cues) <= max_events:
        return cues
    indexed = list(enumerate(cues))
    high = [(i, c) for i, c in indexed if _event_priority(c) <= 4]
    low = [(i, c) for i, c in indexed if _event_priority(c) > 4]

    chosen: dict[int, dict[str, Any]] = {}
    if len(high) >= max_events:
        # Uniform sample among high priority events by priority tiers
        high_sorted = sorted(high, key=lambda x: (_event_priority(x[1]), x[0]))
        for i, c in high_sorted[:max_events]:
            chosen[i] = c
    else:
        for i, c in high:
            chosen[i] = c
        rem = max_events - len(chosen)
        if rem > 0 and low:
            step = max(1.0, len(low) / float(rem))
            cursor = 0.0
            while len(chosen) < max_events and int(cursor) < len(low):
                i, c = low[int(cursor)]
                chosen[i] = c
                cursor += step
    return [chosen[i] for i in sorted(chosen)]


def _reconstruct_world_hazards_for_ticks(
    *,
    ticks: list[dict[str, Any]],
    init_cfg: dict[str, Any],
    events: list[dict[str, Any]],
    world_env_state: dict[str, Any],
    world_replay_by_ms: dict[int, dict[str, Any]],
    checkpoints: list[dict[str, Any]],
    default_zone_key: str,
    start_ms: int | None,
) -> None:
    """Reconstruct per-tick ``zone_hazards``, ``blocked_zones``, ``closed_checkpoints``, ``active_events`` (FND-01)."""
    templates_by_key: dict[str, dict[str, Any]] = {
        str(t["template_key"]): dict(t) for t in DEFAULT_EVENT_TEMPLATES
    }
    world_mod = next(
        (m for m in (init_cfg.get("env_modules") or []) if isinstance(m, dict) and m.get("module_type") == "WorldEventEnv"),
        None,
    )
    wkwargs = (world_mod.get("kwargs") or {}) if isinstance(world_mod, dict) else {}
    for tpl in (wkwargs.get("templates") or []):
        if isinstance(tpl, dict) and tpl.get("template_key"):
            templates_by_key[str(tpl["template_key"])] = dict(tpl)

    cp_zone_map: dict[str, str] = {
        str(cp.get("checkpoint_key") or "").upper(): str(cp.get("zone_key") or "")
        for cp in checkpoints
        if cp.get("checkpoint_key")
    }

    # Gather event instances from WORLD events in urban_events.jsonl + ENV_STATE.json + schedules
    instances_by_id: dict[str, dict[str, Any]] = {}
    end_ms_by_id: dict[str, int] = {}

    if start_ms is not None and wkwargs.get("schedules"):
        planned = expand_schedules_deterministic(
            templates_by_key=templates_by_key,
            schedules=list(wkwargs.get("schedules") or []),
            default_zone_key=default_zone_key,
            run_seed=int(wkwargs.get("run_seed") or 42),
            total_sim_minutes=int(wkwargs.get("total_sim_minutes") or 1440),
        )
        for p_idx, occ in enumerate(planned):
            eid = str(occ.get("event_id") or f"sched_{p_idx}")
            occ_start = start_ms + int(round(float(occ.get("start_offset_minutes") or 0) * 60_000))
            occ_end = start_ms + int(round(float(occ.get("end_offset_minutes") or 60) * 60_000))
            instances_by_id[eid] = {
                "event_id": eid,
                "template_key": occ.get("template_key"),
                "name": occ.get("name") or occ.get("template_key"),
                "severity": float(occ.get("severity") or 0.7),
                "target_zones": list(occ.get("target_zones") or []),
                "target_checkpoints": [str(c).upper() for c in (occ.get("target_checkpoints") or [])],
                "phases": list(occ.get("phases") or []),
                "start_ms": occ_start,
                "end_ms": occ_end,
            }

    raw_active_state = world_env_state.get("active_events")
    active_state_list = (
        list(raw_active_state.values())
        if isinstance(raw_active_state, dict)
        else list(raw_active_state or [])
    )
    for src_ev in list(world_env_state.get("event_history") or []) + active_state_list:
        if not isinstance(src_ev, dict):
            continue
        eid = str(src_ev.get("event_id") or "").strip()
        if not eid:
            continue
        tkey = str(src_ev.get("template_key") or "").strip()
        tpl = templates_by_key.get(tkey) or {}
        phases = list(src_ev.get("phases") or tpl.get("phases") or [])
        dur_min = float(src_ev.get("duration_minutes") or sum(max(5, int(p.get("duration_minutes") or 30)) for p in phases) or 60.0)
        ev_start = None
        if src_ev.get("applied_sim_time"):
            ev_start, _ = _parse_iso_ms(src_ev.get("applied_sim_time"))
        if ev_start is None and start_ms is not None and src_ev.get("start_offset_minutes") is not None:
            ev_start = start_ms + int(round(float(src_ev["start_offset_minutes"]) * 60_000))
        if ev_start is not None:
            instances_by_id[eid] = {
                "event_id": eid,
                "template_key": tkey,
                "name": str(src_ev.get("name") or tpl.get("name") or tkey),
                "severity": float(src_ev.get("severity") or tpl.get("severity_default") or 0.7),
                "target_zones": list(src_ev.get("target_zones") or []),
                "target_checkpoints": [str(c).upper() for c in (src_ev.get("target_checkpoints") or [])],
                "phases": phases,
                "start_ms": ev_start,
                "end_ms": ev_start + int(round(dur_min * 60_000)),
                "applied_tick": src_ev.get("applied_tick"),
                "source": str(src_ev.get("source") or ""),
                "injection_tier": str(src_ev.get("injection_tier") or "zone"),
            }

    for ev in events:
        if str(ev.get("stream") or "").upper() != "WORLD":
            continue
        act = str(ev.get("action") or "")
        det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
        ev_ms, _ = _parse_iso_ms(ev.get("sim_time"))
        eid = str(det.get("event_id") or "").strip()
        if not eid or ev_ms is None:
            continue
        if act == "world_event_ended":
            end_ms_by_id[eid] = ev_ms
            continue
        if act in _WORLD_ACTIVE_ACTIONS and eid not in instances_by_id:
            tkey = str(det.get("template_key") or "").strip()
            tpl = templates_by_key.get(tkey) or {}
            phases = list(det.get("phases") or tpl.get("phases") or [])
            dur_min = float(det.get("duration_minutes") or sum(max(5, int(p.get("duration_minutes") or 30)) for p in phases) or 60.0)
            tzones = [str(z).strip() for z in (det.get("target_zones") or []) if str(z).strip()] or ([default_zone_key] if default_zone_key else [])
            tcps = [str(c).strip().upper() for c in (det.get("target_checkpoints") or []) if str(c).strip()]
            instances_by_id[eid] = {
                "event_id": eid,
                "template_key": tkey,
                "name": str(det.get("name") or tpl.get("name") or tkey or eid),
                "severity": float(det.get("severity") or tpl.get("severity_default") or 0.7),
                "target_zones": tzones,
                "target_checkpoints": tcps,
                "phases": phases,
                "start_ms": ev_ms,
                "end_ms": ev_ms + int(round(dur_min * 60_000)),
            }

    for eid, end_ms in end_ms_by_id.items():
        if eid in instances_by_id:
            instances_by_id[eid]["end_ms"] = min(instances_by_id[eid]["end_ms"], end_ms)

    for tick in ticks:
        t_ms = tick["t_ms"]
        direct = world_replay_by_ms.get(t_ms)
        if isinstance(direct, dict) and ("zone_hazards" in direct or "active_events" in direct):
            tick["zone_hazards"] = direct.get("zone_hazards") or {}
            tick["blocked_zones"] = list(direct.get("blocked_zones") or [])
            tick["closed_checkpoints"] = list(direct.get("closed_checkpoints") or [])
            raw_da = direct.get("active_events")
            tick["active_events"] = list(raw_da.values()) if isinstance(raw_da, dict) else list(raw_da or [])
            if isinstance(direct.get("agent_sensory_exposures"), dict):
                tick["_sensory_exposures"] = direct.get("agent_sensory_exposures")
            continue

        entries_by_zone: dict[str, list[dict[str, Any]]] = {}
        blocked_zones: set[str] = set()
        closed_cps: set[str] = set()
        active_evs: list[dict[str, Any]] = []

        for inst in instances_by_id.values():
            if not (inst["start_ms"] <= t_ms < inst["end_ms"]):
                continue
            rel_min = max(0.0, (t_ms - inst["start_ms"]) / 60_000.0)
            ph = _phase_at_offset(inst, rel_min)
            if ph is None:
                continue
            active_evs.append(
                {
                    "event_id": inst["event_id"],
                    "template_key": inst["template_key"],
                    "name": inst["name"],
                    "current_phase": ph.get("phase_name"),
                    "severity": float(inst.get("severity") or 0.7),
                    "target_zones": inst["target_zones"],
                    "applied_tick": inst.get("applied_tick"),
                    "source": inst.get("source") or "",
                }
            )
            for z in inst["target_zones"]:
                entries_by_zone.setdefault(z, []).append(ph)
                if ph.get("block_zone"):
                    blocked_zones.add(z)
                if ph.get("close_checkpoints"):
                    for cp_k, cp_z in cp_zone_map.items():
                        if cp_z == z:
                            closed_cps.add(cp_k)
            if ph.get("close_checkpoints"):
                for cp_k in inst["target_checkpoints"]:
                    closed_cps.add(cp_k)

        zh = aggregate_zone_hazards(entries_by_zone) if entries_by_zone else {}
        for z, info in zh.items():
            if info.get("block_zone"):
                blocked_zones.add(z)
        tick["zone_hazards"] = zh
        tick["blocked_zones"] = sorted(blocked_zones)
        tick["closed_checkpoints"] = sorted(closed_cps)
        tick["active_events"] = active_evs


def _assign_smart_pacing(
    *,
    ticks: list[dict[str, Any]],
    movements: list[dict[str, Any]],
    cues: list[dict[str, Any]],
) -> None:
    """Compute staggered sub-tick ``paced_depart_ms`` / ``paced_arrive_ms`` & ``paced_epoch_ms`` without per-agent overlap (FND-09)."""
    if not ticks:
        for mv in movements:
            mv["paced_depart_ms"] = mv["depart_ms"]
            mv["paced_arrive_ms"] = mv["arrive_ms"]
        for c in cues:
            c["paced_epoch_ms"] = c["sim_epoch_ms"]
        return

    def _find_tick_window(epoch_ms: int) -> tuple[int, int]:
        chosen = ticks[0]
        for tk in ticks:
            if tk["t_ms"] <= epoch_ms < tk["next_t_ms"]:
                chosen = tk
                break
            if epoch_ms >= tk["t_ms"]:
                chosen = tk
        return chosen["t_ms"], max(1, chosen["duration_ms"])

    # Assign paced timestamps grouped by tick window, clamping wall-time pause gaps > 10m
    bucketed_moves: dict[int, list[dict[str, Any]]] = {}
    for mv in movements:
        t0, _ = _find_tick_window(mv["depart_ms"])
        bucketed_moves.setdefault(t0, []).append(mv)

    bucketed_cues: dict[int, list[dict[str, Any]]] = {}
    for c in cues:
        t0, _ = _find_tick_window(c["sim_epoch_ms"])
        bucketed_cues.setdefault(t0, []).append(c)

    for tk in ticks:
        t0 = tk["t_ms"]
        dur_ms = max(1, tk["duration_ms"])
        usable_ms = max(1, int(dur_ms * 0.85))
        tk_moves = bucketed_moves.get(t0) or []
        if tk_moves:
            tk_moves.sort(key=lambda m: m["seq"])
            # Build compressed wall-time progression (trim > 600s pause gaps)
            rel_walls = [0.0]
            for i in range(1, len(tk_moves)):
                w_prev = tk_moves[i - 1].get("wall_ms")
                w_cur = tk_moves[i].get("wall_ms")
                delta = 5.0
                if isinstance(w_prev, int) and isinstance(w_cur, int) and w_cur >= w_prev:
                    delta_sec = (w_cur - w_prev) / 1000.0
                    delta = min(delta_sec, 10.0) if delta_sec > 600.0 else max(0.5, delta_sec)
                rel_walls.append(rel_walls[-1] + delta)
            span = rel_walls[-1]
            for idx, mv in enumerate(tk_moves):
                frac = (rel_walls[idx] / span) if span > 0 else (idx / max(1, len(tk_moves)))
                p_dep = t0 + int(round(frac * usable_ms * 0.72))
                raw_len = max(12_000, mv["arrive_ms"] - mv["depart_ms"])
                if mv.get("in_transit") or raw_len > dur_ms:
                    p_arr = p_dep + raw_len
                else:
                    capped_len = min(raw_len, max(12_000, int(dur_ms * 0.45)))
                    p_arr = min(t0 + usable_ms, p_dep + capped_len)
                    if p_arr <= p_dep:
                        p_arr = p_dep + 12_000
                mv["paced_depart_ms"] = p_dep
                mv["paced_arrive_ms"] = p_arr

        tk_cues = bucketed_cues.get(t0) or []
        if tk_cues:
            tk_cues.sort(key=lambda c: c["seq"])
            total_c = len(tk_cues)
            for idx, c in enumerate(tk_cues):
                frac = idx / max(1, total_c)
                c["paced_epoch_ms"] = t0 + int(round(frac * usable_ms * 0.90))

    # Enforce per-agent strict non-overlapping invariant across entire timeline
    by_agent: dict[int, list[dict[str, Any]]] = {}
    for mv in movements:
        by_agent.setdefault(int(mv["agent_id"]), []).append(mv)
    for aid_moves in by_agent.values():
        aid_moves.sort(key=lambda m: m["seq"])
        prev_arr: int | None = None
        for mv in aid_moves:
            dur = max(8_000, int(mv["paced_arrive_ms"] - mv["paced_depart_ms"]))
            if prev_arr is not None and mv["paced_depart_ms"] < prev_arr:
                mv["paced_depart_ms"] = prev_arr
                mv["paced_arrive_ms"] = prev_arr + dur
            prev_arr = mv["paced_arrive_ms"]


def _merge_active_intervals(
    movements: list[dict[str, Any]],
    cues: list[dict[str, Any]],
    *,
    use_paced: bool,
) -> list[dict[str, int]]:
    raw_spans: list[tuple[int, int]] = []
    for mv in movements:
        s = int(mv["paced_depart_ms"] if use_paced else mv["depart_ms"]) - 5_000
        e = int(mv["paced_arrive_ms"] if use_paced else mv["arrive_ms"]) + 5_000
        raw_spans.append((s, max(s + 1_000, e)))
    for c in cues:
        t = int(c["paced_epoch_ms"] if use_paced else c["sim_epoch_ms"])
        raw_spans.append((t - 10_000, t + 15_000))
    if not raw_spans:
        return []
    raw_spans.sort(key=lambda x: x[0])
    merged: list[list[int]] = [[raw_spans[0][0], raw_spans[0][1]]]
    for s, e in raw_spans[1:]:
        if s <= merged[-1][1] + 5_000:
            if e > merged[-1][1]:
                merged[-1][1] = e
        else:
            merged.append([s, e])
    return [{"start_ms": s, "end_ms": e} for s, e in merged]


def _safe_read_bounded_lines(path: Path, max_bytes: int) -> list[str]:
    if not path.is_file() or path.is_symlink():
        return []
    try:
        raw = path.read_bytes()[:max_bytes].decode("utf-8", errors="replace")
        return raw.splitlines()
    except OSError:
        return []


def _clean_human_snippet(raw: Any, limit: int = 180) -> str:
    txt = " ".join(str(raw or "").strip().split())
    if not txt:
        return ""
    # Strip raw inline JSON tool blobs when preceded by readable Vietnamese narrative
    for marker in ('({"status"', '{"status"', '{"observe_'):
        idx = txt.find(marker)
        if idx >= 18:
            txt = txt[:idx].rstrip(" :(,-")
            break
    return _truncate_text(txt, limit)


def _extract_identity_l0_l1(agent_dir: Path) -> tuple[list[str], str]:
    aj = _safe_read_json(agent_dir / "AGENT.json")
    if not isinstance(aj, dict):
        return [], ""
    prof = aj.get("profile") if isinstance(aj.get("profile"), dict) else {}
    spec = prof.get("identity_spec") if isinstance(prof.get("identity_spec"), dict) else {}
    l0 = spec.get("l0") if isinstance(spec.get("l0"), dict) else {}
    raw_traits = l0.get("core_traits") or spec.get("innate_traits") or spec.get("innate") or []
    if isinstance(raw_traits, str):
        traits = [x.strip() for x in raw_traits.split(",") if x.strip()][:5]
    elif isinstance(raw_traits, list):
        traits = [str(x).strip() for x in raw_traits if str(x).strip()][:5]
    else:
        traits = []
    l1 = spec.get("l1") if isinstance(spec.get("l1"), dict) else {}
    l1_txt = str(
        l1.get("life_texture")
        or spec.get("learned_background")
        or prof.get("description")
        or ""
    ).strip()
    return traits, _truncate_text(l1_txt, 220)


def _collect_g1_g4_mind_telemetry(
    *,
    run_dir: Path,
    agents_by_id: dict[int, dict[str, Any]],
    ticks: list[dict[str, Any]],
    start_ms: int,
    end_ms: int,
    next_seq_start: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Thu thập tín hiệu G1-G4 (ISS, Memory, Reflection, Say-Do, CPU/GPU, Whisper) từ workspace của Run."""
    tick_by_step: dict[int, dict[str, Any]] = {
        int(tk.get("step_index") or 0): tk for tk in ticks if int(tk.get("step_index") or 0) > 0
    }
    max_step_no = max(tick_by_step.keys(), default=1)

    def _clamp_step(raw_step: Any) -> int:
        try:
            st = int(raw_step or 1)
        except (TypeError, ValueError):
            st = 1
        return max(1, min(max_step_no, st)) if tick_by_step else max(1, st)

    def _resolve_sim_ms_in_range(raw_sim_time: Any, step_idx: Any) -> tuple[int, int]:
        clamped = _clamp_step(step_idx)
        target_tk = tick_by_step.get(clamped) or (ticks[0] if ticks else None)
        ms, _ = _parse_iso_ms(raw_sim_time)
        if ms is not None and start_ms <= ms <= end_ms:
            return ms, clamped
        if target_tk is not None:
            return int(target_tk["t_ms"]), clamped
        return int(start_ms), clamped

    # 1. Scan trace/trace_*.jsonl once (bounded) for CPU/GPU roles, models & fallback react.thought
    trace_role_by_step: dict[tuple[int, int], tuple[str, str]] = {}
    trace_thought_by_step: dict[tuple[int, int], str] = {}
    default_spans = 0
    behavior_spans = 0
    cpu_models_set: set[str] = set()
    gpu_models_set: set[str] = set()

    trace_dir = run_dir / "trace"
    if trace_dir.is_dir():
        trace_to_step: dict[str, tuple[int, int]] = {}
        raw_llm_spans: list[tuple[str, int | None, str, str]] = []
        raw_react_thoughts: list[tuple[str, int | None, str]] = []
        for tf in sorted(trace_dir.glob("trace_*.jsonl"))[:120]:
            for ln in _safe_read_bounded_lines(tf, 2 * 1024 * 1024):
                if '"agent.step"' not in ln and '"llm.role"' not in ln and '"llm_role"' not in ln and '"react.thought"' not in ln:
                    continue
                try:
                    obj = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                nm = str(obj.get("name") or "")
                attrs = obj.get("attributes") if isinstance(obj.get("attributes"), dict) else {}
                res = obj.get("resource") if isinstance(obj.get("resource"), dict) else {}
                tid = str(obj.get("trace_id") or "")
                aid_raw = res.get("agent.id") if res.get("agent.id") is not None else attrs.get("agent.id")
                aid_val: int | None = None
                try:
                    if aid_raw is not None:
                        aid_val = int(aid_raw)
                except (TypeError, ValueError):
                    aid_val = None

                if nm == "agent.step" and tid and aid_val is not None:
                    st_cnt = int(attrs.get("step.count") or 0)
                    if st_cnt > 0:
                        trace_to_step[tid] = (aid_val, st_cnt)
                elif nm == "react.turn":
                    th = str(attrs.get("react.thought") or "").strip()
                    if th and tid:
                        raw_react_thoughts.append((tid, aid_val, th))
                raw_role = attrs.get("llm.role") or attrs.get("llm_role") or obj.get("llm_role")
                if nm == "llm.completion" or raw_role is not None:
                    role_s = str(raw_role or "default").strip().lower()
                    if role_s not in {"default", "behavior"}:
                        role_s = "default"
                    model_s = str(attrs.get("llm.model") or attrs.get("model") or obj.get("model") or "").strip()
                    if role_s == "behavior":
                        behavior_spans += 1
                        if model_s:
                            gpu_models_set.add(model_s)
                    else:
                        default_spans += 1
                        if model_s:
                            cpu_models_set.add(model_s)
                    if tid:
                        raw_llm_spans.append((tid, aid_val, role_s, model_s))

        for tid, aid_val, role_s, model_s in raw_llm_spans:
            key_pair = trace_to_step.get(tid)
            if not key_pair:
                continue
            prev = trace_role_by_step.get(key_pair)
            if prev is None or (prev[0] != "behavior" and role_s == "behavior"):
                trace_role_by_step[key_pair] = (role_s, model_s)
        for tid, _aid_val, th in raw_react_thoughts:
            key_pair = trace_to_step.get(tid)
            if key_pair and key_pair not in trace_thought_by_step:
                trace_thought_by_step[key_pair] = _clean_human_snippet(th, 220)

    # 2. Per-agent workspace files
    g1_g4_cues: list[dict[str, Any]] = []
    g1_g4_hotspots: list[dict[str, Any]] = []
    seen_reflection_hs: set[tuple[int, int]] = set()
    seen_disruption_hs: set[tuple[int, int]] = set()
    deep_reflections_total = 0

    pulses_by_agent_step: dict[tuple[int, int], dict[str, Any]] = {}
    l2_by_agent_step: dict[tuple[int, int], dict[str, Any]] = {}
    l2_latest_by_agent: dict[int, dict[str, Any]] = {}
    episodes_by_agent_step: dict[tuple[int, int], list[dict[str, Any]]] = {}
    reflections_by_agent_step: dict[tuple[int, int], dict[str, Any]] = {}
    attention_by_agent_step: dict[tuple[int, int], bool] = {}
    disruption_by_agent_step: dict[tuple[int, int], str] = {}

    for aid in sorted(agents_by_id):
        ag_dir = run_dir / "agents" / f"agent_{aid:04d}"
        if not ag_dir.is_dir():
            continue
        traits, l1_sum = _extract_identity_l0_l1(ag_dir)
        agents_by_id[aid]["identity_l0_traits"] = traits
        agents_by_id[aid]["identity_l1_summary"] = l1_sum

        l2_cur = _safe_read_json(ag_dir / "state" / "identity_l2.json")
        if isinstance(l2_cur, dict) and l2_cur:
            l2_latest_by_agent[aid] = {
                "currently": _truncate_text(l2_cur.get("currently"), 200),
                "concerns": [
                    _truncate_text(c, 120)
                    for c in (l2_cur.get("active_concerns") or [])[:3]
                    if str(c).strip()
                ],
            }
        for ln in _safe_read_bounded_lines(ag_dir / "state" / "identity_l2_history.jsonl", 256 * 1024):
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            st_l2 = _clamp_step(rec.get("step") or rec.get("step_index") or 1)
            l2_by_agent_step[(aid, st_l2)] = {
                "currently": _truncate_text(rec.get("currently"), 200),
                "concerns": [
                    _truncate_text(c, 120)
                    for c in (rec.get("active_concerns") or [])[:3]
                    if str(c).strip()
                ],
            }

        for ln in _safe_read_bounded_lines(ag_dir / "state" / "mind_pulses.jsonl", 512 * 1024):
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            st_p = _clamp_step(rec.get("step") or 1)
            pulses_by_agent_step[(aid, st_p)] = rec

        for ln in _safe_read_bounded_lines(ag_dir / "memory" / "episodes.jsonl", 1024 * 1024):
            try:
                ep = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(ep, dict):
                continue
            st_e = _clamp_step(ep.get("step_index") or ep.get("step_count") or 1)
            bkt = episodes_by_agent_step.setdefault((aid, st_e), [])
            if len(bkt) < 4:
                bkt.append(
                    {
                        "id": str(ep.get("id") or ""),
                        "type": str(ep.get("type") or "observation"),
                        "source": str(ep.get("source") or ""),
                        "importance": ep.get("importance"),
                        "text": _clean_human_snippet(ep.get("text"), 180),
                    }
                )

        for ln in _safe_read_bounded_lines(ag_dir / "memory" / "reflections.jsonl", 512 * 1024):
            try:
                rf = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rf, dict):
                continue
            depth = int(rf.get("depth") or 1)
            kind = str(rf.get("kind") or "")
            st_r = _clamp_step(
                rf.get("step_index")
                or ((rf.get("evidence_steps") or [1])[-1] if isinstance(rf.get("evidence_steps"), list) and rf.get("evidence_steps") else 1)
            )
            flash_obj = {
                "id": str(rf.get("id") or ""),
                "depth": depth,
                "kind": kind,
                "text": _clean_human_snippet(rf.get("text"), 220),
                "evidence_refs": [str(x) for x in (rf.get("evidence_refs") or [])[:4]],
                "step_index": st_r,
            }
            prev_r = reflections_by_agent_step.get((aid, st_r))
            if prev_r is None or depth >= int(prev_r.get("depth") or 1):
                reflections_by_agent_step[(aid, st_r)] = flash_obj
            if depth >= 2 or kind == "focal_insight":
                deep_reflections_total += 1
                if len(seen_reflection_hs) < 40 and (aid, st_r) not in seen_reflection_hs:
                    seen_reflection_hs.add((aid, st_r))
                    r_ms, clamped_r = _resolve_sim_ms_in_range(rf.get("sim_time"), st_r)
                    ag_name = agents_by_id[aid].get("full_name") or f"Agent #{aid}"
                    g1_g4_hotspots.append(
                        {
                            "seq": -10_000 - len(g1_g4_hotspots),
                            "kind": "REFLECTION",
                            "label": f"Phản tư #{aid} {ag_name}: {flash_obj['text'][:64]}",
                            "agent_id": aid,
                            "step_index": clamped_r,
                            "sim_epoch_ms": r_ms,
                        }
                    )

        for ln in _safe_read_bounded_lines(ag_dir / "state" / "attention_events.jsonl", 256 * 1024):
            try:
                att = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(att, dict) or not att.get("attention_narrowed"):
                continue
            st_a = _clamp_step(att.get("step") or 1)
            attention_by_agent_step[(aid, st_a)] = True
            if len(seen_disruption_hs) < 40 and (aid, st_a) not in seen_disruption_hs:
                seen_disruption_hs.add((aid, st_a))
                a_ms, clamped_a = _resolve_sim_ms_in_range(att.get("sim_time"), st_a)
                g1_g4_hotspots.append(
                    {
                        "seq": -20_000 - len(g1_g4_hotspots),
                        "kind": "DISRUPTION",
                        "label": f"Co hẹp chú ý #{aid}: lược bỏ {int(att.get('dropped_low_priority_count') or 0)} tín hiệu phụ",
                        "agent_id": aid,
                        "step_index": clamped_a,
                        "sim_epoch_ms": a_ms,
                    }
                )

        for ln in _safe_read_bounded_lines(ag_dir / "state" / "routine_disruptions.jsonl", 256 * 1024):
            try:
                dis = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(dis, dict) or not dis.get("disrupted"):
                continue
            st_d = _clamp_step(dis.get("step") or 1)
            reason = _truncate_text(dis.get("reason_vi") or dis.get("trigger") or "Gián đoạn lịch trình", 180)
            disruption_by_agent_step[(aid, st_d)] = reason
            if len(seen_disruption_hs) < 40 and (aid, st_d) not in seen_disruption_hs:
                seen_disruption_hs.add((aid, st_d))
                d_ms, clamped_d = _resolve_sim_ms_in_range(dis.get("sim_time"), st_d)
                g1_g4_hotspots.append(
                    {
                        "seq": -20_000 - len(g1_g4_hotspots),
                        "kind": "DISRUPTION",
                        "label": f"Gián đoạn lịch trình #{aid}: {reason[:64]}",
                        "agent_id": aid,
                        "step_index": clamped_d,
                        "sim_epoch_ms": d_ms,
                    }
                )

    # 3. Whisper interventions (clamp to sim time range!)
    whispers_raw: list[dict[str, Any]] = []
    try:
        from agentsociety2.society.whisper import list_whisper_events

        whispers_raw = list_whisper_events(run_dir)
    except Exception:
        whispers_raw = []

    whisper_by_agent_step: dict[tuple[int, int], dict[str, Any]] = {}
    synthetic_seq = max(1000, int(next_seq_start))
    for w in whispers_raw:
        if not isinstance(w, dict) or w.get("agent_id") is None:
            continue
        aid = int(w["agent_id"])
        w_ms, w_step = _resolve_sim_ms_in_range(w.get("sim_time"), w.get("step_count") or 1)
        thought_clean = _truncate_text(w.get("thought"), 240)
        w_obj = {
            "whisper_id": str(w.get("whisper_id") or ""),
            "thought": thought_clean,
            "branch_label": str(w.get("branch_label") or "") or None,
            "poignancy": float(w.get("poignancy") or 0.85),
            "step_count": w_step,
        }
        whisper_by_agent_step[(aid, w_step)] = w_obj
        if w_step + 1 <= max_step_no and (aid, w_step + 1) not in whisper_by_agent_step:
            whisper_by_agent_step[(aid, w_step + 1)] = w_obj

        synthetic_seq += 1
        ag_meta = agents_by_id.get(aid, {})
        ag_name = str(ag_meta.get("full_name") or f"Agent #{aid}")
        g1_g4_cues.append(
            {
                "seq": synthetic_seq,
                "stream": "WHISPER",
                "action": "whisper_intervention",
                "agent_id": aid,
                "agent_name": ag_name,
                "recipient_id": None,
                "recipient_name": None,
                "zone_key": ag_meta.get("home_zone"),
                "ok": True,
                "summary": f"Thì thầm nội tâm: {thought_clean[:160]}",
                "url": None,
                "error_code": None,
                "ticket_id": None,
                "incident_id": None,
                "screenshot_url": None,
                "screenshot_status": None,
                "sim_epoch_ms": w_ms,
            }
        )
        g1_g4_hotspots.append(
            {
                "seq": synthetic_seq,
                "kind": "WHISPER",
                "label": f"Thì thầm (#{aid} {ag_name}): {thought_clean[:64]}",
                "agent_id": aid,
                "step_index": w_step,
                "sim_epoch_ms": w_ms,
            }
        )

    # 4. Pre-computed scientific_audit_g3.json (ONLY read if already exists; never compute lazily here)
    audit_obj = _safe_read_json(run_dir / "scientific_audit_g3.json")
    say_do_by_agent_step: dict[tuple[int, int], dict[str, Any]] = {}
    say_do_gap_count = 0
    distortion_score: float | None = None
    distortion_critical_count: int | None = None
    say_do_adherence_rate: float | None = None
    calibration_label = "UNVERIFIED_EXPLORATORY"
    calibration_disclaimer = "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"

    if isinstance(audit_obj, dict) and audit_obj:
        calibration_label = str(audit_obj.get("calibration_label") or calibration_label)
        calibration_disclaimer = str(audit_obj.get("calibration_disclaimer") or calibration_disclaimer)
        da = audit_obj.get("distortion_audit") if isinstance(audit_obj.get("distortion_audit"), dict) else {}
        if da:
            if da.get("overall_distortion_score") is not None:
                distortion_score = float(da["overall_distortion_score"])
            if da.get("critical_count") is not None:
                distortion_critical_count = int(da["critical_count"])
        dmr = audit_obj.get("dual_model_routing") if isinstance(audit_obj.get("dual_model_routing"), dict) else {}
        if dmr:
            if default_spans == 0 and dmr.get("default_spans") is not None:
                default_spans = int(dmr["default_spans"])
            if behavior_spans == 0 and dmr.get("behavior_spans") is not None:
                behavior_spans = int(dmr["behavior_spans"])
            m_by_role = dmr.get("models_by_role") if isinstance(dmr.get("models_by_role"), dict) else {}
            if not cpu_models_set and isinstance(m_by_role.get("default"), dict):
                cpu_models_set.update(str(k) for k in m_by_role["default"].keys() if k)
            if not gpu_models_set and isinstance(m_by_role.get("behavior"), dict):
                gpu_models_set.update(str(k) for k in m_by_role["behavior"].keys() if k)

        sd = audit_obj.get("say_do_gap") if isinstance(audit_obj.get("say_do_gap"), dict) else {}
        if sd:
            if sd.get("behavioral_adherence_rate") is not None:
                say_do_adherence_rate = float(sd["behavioral_adherence_rate"])
            for pair in (sd.get("pairs") or []):
                if not isinstance(pair, dict) or pair.get("agent_id") is None:
                    continue
                status_val = str(pair.get("status") or "").upper()
                if status_val not in {"CONTEXTUAL_FRICTION", "EMPTY_PROMISE"}:
                    continue
                say_do_gap_count += 1
                aid_p = int(pair["agent_id"])
                sd_raw_step = int(pair.get("revealed_step") or pair.get("stated_step") or 1)
                sd_ms, sd_step = _resolve_sim_ms_in_range(
                    pair.get("revealed_sim_time") or pair.get("stated_sim_time"),
                    sd_raw_step,
                )
                flag_obj = {
                    "pair_id": str(pair.get("pair_id") or ""),
                    "status": status_val,
                    "stated_text": _clean_human_snippet(pair.get("stated_text"), 180),
                    "revealed_summary": _clean_human_snippet(pair.get("revealed_summary"), 180),
                }
                say_do_by_agent_step[(aid_p, sd_step)] = flag_obj
                if say_do_gap_count <= 40:
                    g1_g4_hotspots.append(
                        {
                            "seq": -30_000 - len(g1_g4_hotspots),
                            "kind": "SAY_DO_GAP",
                            "label": f"Lệch Nói–Làm ({status_val}) #{aid_p}: {flag_obj['stated_text'][:60]}",
                            "agent_id": aid_p,
                            "step_index": sd_step,
                            "sim_epoch_ms": sd_ms,
                        }
                    )

    # Also read LLM_STATS.json to ensure CPU/GPU models appear even if trace spans are minimal
    llm_stats = _safe_read_json(run_dir / "LLM_STATS.json")
    if isinstance(llm_stats, dict) and not cpu_models_set and not gpu_models_set:
        by_model = llm_stats.get("by_model") if isinstance(llm_stats.get("by_model"), dict) else {}
        for m_name in by_model:
            if m_name:
                cpu_models_set.add(str(m_name))

    # 5. Enrich every tick's agent snapshots with G1-G4 fields
    for tk in ticks:
        st_idx = int(tk.get("step_index") or 1)
        tk_agents = tk.get("agents") if isinstance(tk.get("agents"), dict) else {}
        for aid_str, st_dict in tk_agents.items():
            try:
                aid = int(aid_str)
            except ValueError:
                continue
            pulse = pulses_by_agent_step.get((aid, st_idx))
            l2_snap = l2_by_agent_step.get((aid, st_idx)) or l2_latest_by_agent.get(aid) or {}
            eps_list = episodes_by_agent_step.get((aid, st_idx)) or []
            ref_flash = reflections_by_agent_step.get((aid, st_idx))
            wsp_flash = whisper_by_agent_step.get((aid, st_idx))
            sd_flag = say_do_by_agent_step.get((aid, st_idx))
            tr_role, tr_model = trace_role_by_step.get((aid, st_idx), (None, ""))
            tr_thought = trace_thought_by_step.get((aid, st_idx), "")

            recalled = (
                pulse.get("recalled_memories")
                if isinstance(pulse, dict) and isinstance(pulse.get("recalled_memories"), list) and pulse.get("recalled_memories")
                else eps_list
            )
            att_narrowed = bool(
                (pulse.get("attention_narrowed") if isinstance(pulse, dict) else False)
                or attention_by_agent_step.get((aid, st_idx), False)
            )
            dis_reason = str(
                (pulse.get("routine_disruption_reason") if isinstance(pulse, dict) else "")
                or disruption_by_agent_step.get((aid, st_idx), "")
            )
            routine_disrupted = bool(
                (pulse.get("routine_disrupted") if isinstance(pulse, dict) else False)
                or dis_reason
            )

            stance_txt = _clean_human_snippet(pulse.get("behavioral_stance"), 220) if isinstance(pulse, dict) else ""
            inner_thought = ""
            thought_source: str | None = None
            if stance_txt:
                inner_thought = stance_txt
                thought_source = "gpu_stance"
            elif wsp_flash and wsp_flash.get("thought"):
                inner_thought = str(wsp_flash["thought"])
                thought_source = "whisper"
            elif ref_flash and ref_flash.get("text"):
                inner_thought = str(ref_flash["text"])
                thought_source = "reflection"
            elif tr_thought:
                inner_thought = tr_thought
                thought_source = "react"
            elif eps_list and eps_list[0].get("text"):
                inner_thought = str(eps_list[0]["text"])
                thought_source = "episode"

            active_role = (
                str(pulse.get("llm_role") or "")
                if isinstance(pulse, dict) and pulse.get("llm_role")
                else (tr_role or None)
            )
            active_model = (
                str(pulse.get("llm_model") or "")
                if isinstance(pulse, dict) and pulse.get("llm_model")
                else (tr_model or None)
            )

            st_dict["inner_thought"] = inner_thought or None
            st_dict["thought_source"] = thought_source
            st_dict["active_llm_role"] = active_role or None
            st_dict["active_llm_model"] = active_model or None
            if isinstance(pulse, dict):
                st_dict["chosen_impulse"] = str(pulse.get("chosen_impulse") or "") or None
                st_dict["emotion_tag"] = str(pulse.get("emotion_tag") or "") or None
                if pulse.get("patience_remaining") is not None:
                    try:
                        st_dict["patience_remaining"] = float(pulse["patience_remaining"])
                    except (TypeError, ValueError):
                        st_dict["patience_remaining"] = None
                else:
                    st_dict["patience_remaining"] = None
                st_dict["contradiction_triggered"] = (
                    _clean_human_snippet(pulse.get("contradiction_triggered"), 180)
                    if pulse.get("contradiction_triggered")
                    else None
                )
                st_dict["behavioral_lane"] = str(pulse.get("behavioral_lane") or "") or None
            st_dict["attention_narrowed"] = att_narrowed
            st_dict["routine_disrupted"] = routine_disrupted
            st_dict["routine_disruption_reason"] = dis_reason or None
            st_dict["reflection_flash"] = ref_flash
            st_dict["whisper_flash"] = wsp_flash
            st_dict["say_do_flag"] = sd_flag
            st_dict["l2_currently"] = l2_snap.get("currently") or None
            st_dict["l2_concerns"] = l2_snap.get("concerns") or []
            st_dict["recalled_memories"] = recalled or []

    scientific_truth: dict[str, Any] = {
        "calibration_label": calibration_label,
        "calibration_disclaimer": calibration_disclaimer,
        "dual_model_active": bool(behavior_spans > 0 or gpu_models_set),
        "cpu_models": sorted(cpu_models_set),
        "gpu_models": sorted(gpu_models_set),
        "default_spans": default_spans,
        "behavior_spans": behavior_spans,
        "distortion_score": distortion_score,
        "distortion_critical_count": distortion_critical_count,
        "say_do_adherence_rate": say_do_adherence_rate,
        "say_do_gap_count": say_do_gap_count,
        "whispers_count": len(whispers_raw),
        "reflections_deep_count": deep_reflections_total,
    }
    return g1_g4_cues, g1_g4_hotspots, scientific_truth


def build_run_playback(
    *,
    project_id: str,
    run_id: str,
    run_dir: Path,
    run_step_count: int,
    run_total_steps: int,
    run_status: str,
    project_name: str,
    project_tick_seconds: int,
    project_start_time_iso: str,
    project_map_meta: dict[str, Any],
    project_zones: list[dict[str, Any]],
    project_checkpoints: list[dict[str, Any]],
    project_personas: list[dict[str, Any]],
    project_web_app_name: str,
    project_web_app_enabled: bool,
    max_events: int = 5000,
) -> dict[str, Any]:
    """Compile and LRU-cache a deterministic Cinema Replay timeline payload for ``run_dir``."""
    resolved_dir = run_dir.resolve()
    if not resolved_dir.is_dir():
        raise FileNotFoundError(f"Run directory not found: {resolved_dir}")

    max_events_clamped = max(100, min(20_000, int(max_events or 5000)))
    stamp_sig = tuple(
        (
            str(z.get("zone_key") or ""),
            int(z.get("stamp_version") or 0),
            round(float(z.get("stamp_scale") or 1.0), 3),
            round(float(z.get("stamp_anchor_x") or 0.5), 3),
            round(float(z.get("stamp_anchor_y") or 0.85), 3),
            tuple(sorted((z.get("stamp_angle_urls") or {}).keys()))
            if isinstance(z.get("stamp_angle_urls"), dict)
            else (),
            int(z.get("model_3d_version") or 0),
            str(z.get("model_3d_source") or ""),
        )
        for z in project_zones
    )
    map_sig = (
        int(project_map_meta.get("map_image_version") or 0),
        bool(project_map_meta.get("has_map_image")),
        len(project_zones),
        len(project_checkpoints),
        stamp_sig,
    )
    sig = _build_signature(resolved_dir, run_step_count, run_status, map_sig)
    cache_key = (str(resolved_dir), max_events_clamped)

    with _CACHE_LOCK:
        cached = _PLAYBACK_CACHE.get(cache_key)
        if cached is not None and cached[0] == sig:
            _PLAYBACK_CACHE.move_to_end(cache_key)
            return cached[1]

    run_lock = _lock_for_run_dir(str(resolved_dir))
    with run_lock:
        with _CACHE_LOCK:
            cached = _PLAYBACK_CACHE.get(cache_key)
            if cached is not None and cached[0] == sig:
                _PLAYBACK_CACHE.move_to_end(cache_key)
                return cached[1]

        if not resolved_dir.is_dir():
            raise FileNotFoundError(f"Run directory deleted during playback compile: {resolved_dir}")

        init_cfg = _safe_read_json(resolved_dir / "init" / "init_config.json") or {}
        if not isinstance(init_cfg, dict):
            init_cfg = {}
        manifest = _safe_read_json(resolved_dir / "init" / "v3_manifest.json") or {}
        if not isinstance(manifest, dict):
            manifest = {}
        map_snap = _safe_read_json(resolved_dir / "init" / "digital_map_snapshot.json") or {}
        if not isinstance(map_snap, dict):
            map_snap = {}
        world_env_state = _safe_read_json(resolved_dir / "env" / "WorldEventEnv" / "state" / "ENV_STATE.json") or {}
        if not isinstance(world_env_state, dict):
            world_env_state = {}

        # Immutable web_app metadata: v3_manifest -> init_config -> project fallback (FND-05)
        web_app_enabled = bool(project_web_app_enabled)
        web_app_name = str(project_web_app_name or "Ứng dụng Web")
        if "web_app_enabled" in manifest:
            web_app_enabled = bool(manifest.get("web_app_enabled")) and not bool(manifest.get("disable_portal_env"))
            if manifest.get("web_app_name"):
                web_app_name = str(manifest["web_app_name"])
        else:
            env_mods = init_cfg.get("env_modules") or []
            web_mod = next(
                (m for m in env_mods if isinstance(m, dict) and m.get("module_type") in {"WebAppBrowserEnv", "DemegoWebPortalEnv"}),
                None,
            )
            if web_mod is not None:
                web_app_enabled = True
                wk = web_mod.get("kwargs") or {}
                prof = wk.get("web_app_profile") if isinstance(wk.get("web_app_profile"), dict) else {}
                web_app_name = str(prof.get("app_name") or ("Demego QLTN" if web_mod.get("module_type") == "DemegoWebPortalEnv" else web_app_name))
            elif env_mods:
                web_app_enabled = False

        # Immutable map / zones / checkpoints snapshot
        proj_zone_by_key = {
            str(pz.get("zone_key") or ""): pz
            for pz in project_zones
            if isinstance(pz, dict) and pz.get("zone_key")
        }
        has_snap_zones = isinstance(map_snap.get("zones"), list) and len(map_snap["zones"]) > 0
        if has_snap_zones:
            zones = []
            for raw_z in map_snap.get("zones", []):
                if not isinstance(raw_z, dict):
                    continue
                z_copy = dict(raw_z)
                pz = proj_zone_by_key.get(str(z_copy.get("zone_key") or ""))
                if pz:
                    if pz.get("id") and not z_copy.get("id"):
                        z_copy["id"] = pz["id"]
                    for sk in (
                        "stamp_image_url",
                        "stamp_angle_urls",
                        "stamp_scale",
                        "stamp_anchor_x",
                        "stamp_anchor_y",
                        "stamp_source",
                        "stamp_model",
                        "stamp_version",
                        "model_3d_spec",
                        "model_3d_glb_url",
                        "model_3d_source",
                        "model_3d_model",
                        "model_3d_version",
                    ):
                        z_copy[sk] = pz.get(sk)
                zones.append(z_copy)
            checkpoints = [dict(cp) for cp in (map_snap.get("checkpoints") or []) if isinstance(cp, dict)]
            snap_fname = str(map_snap.get("snapshot_image_filename") or "").strip()
            has_map_img = bool(snap_fname and (resolved_dir / "init" / Path(snap_fname).name).is_file())
            map_ver = int(map_snap.get("map_image_version") or 0)
            map_meta = {
                "has_digital_map": bool(map_snap.get("has_digital_map", True)),
                "has_map_image": has_map_img,
                "image_url": (
                    f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/map-image?v={map_ver}"
                    if has_map_img
                    else None
                ),
                "map_aspect_ratio": float(map_snap.get("map_aspect_ratio") or 1.6),
                "map_width_m": float(map_snap.get("map_width_m") or project_map_meta.get("map_width_m") or 300.0),
            }
        else:
            zones = [
                {
                    "id": z.get("id"),
                    "zone_key": z.get("zone_key"),
                    "name": z.get("name"),
                    "zone_type": z.get("zone_type"),
                    "center_x_pct": z.get("center_x_pct"),
                    "center_y_pct": z.get("center_y_pct"),
                    "polygon_points": _parse_polygon_json(z.get("polygon_points") or z.get("polygon_points_json")),
                    "fill_color": z.get("fill_color"),
                    "stamp_image_url": z.get("stamp_image_url"),
                    "stamp_angle_urls": z.get("stamp_angle_urls"),
                    "stamp_scale": float(z.get("stamp_scale") or 1.0),
                    "stamp_anchor_x": float(z.get("stamp_anchor_x") or 0.5),
                    "stamp_anchor_y": float(z.get("stamp_anchor_y") or 0.85),
                    "stamp_source": z.get("stamp_source"),
                    "stamp_model": z.get("stamp_model"),
                    "stamp_version": int(z.get("stamp_version") or 0),
                    "model_3d_spec": z.get("model_3d_spec"),
                    "model_3d_glb_url": z.get("model_3d_glb_url"),
                    "model_3d_source": z.get("model_3d_source"),
                    "model_3d_model": z.get("model_3d_model"),
                    "model_3d_version": int(z.get("model_3d_version") or 0),
                }
                for z in project_zones
            ]
            checkpoints = [dict(cp) for cp in project_checkpoints]
            has_map_img = bool(project_map_meta.get("has_map_image"))
            map_ver = int(project_map_meta.get("map_image_version") or 0)
            map_meta = {
                "has_digital_map": bool(project_map_meta.get("has_digital_map") or has_map_img or any(bool(z.get("polygon_points")) for z in zones)),
                "has_map_image": has_map_img,
                "image_url": (
                    f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/map-image?v={map_ver}"
                    if has_map_img
                    else None
                ),
                "map_aspect_ratio": float(project_map_meta.get("map_aspect_ratio") or 1.6),
                "map_width_m": float(project_map_meta.get("map_width_m") or 300.0),
            }

        zone_centers = _zone_center_map(zones)
        default_zone_key = next(iter(zone_centers), "LOBBY_MAIN")

        # Resolve participating agents strictly from init_config.json (fallback DB only for v2 icons / missing init_config) (FND-05)
        db_persona_by_id: dict[int, dict[str, Any]] = {int(p["agent_id"]): p for p in project_personas if p.get("agent_id") is not None}
        agents_by_id: dict[int, dict[str, Any]] = {}

        for a_rec in (init_cfg.get("agents") or []):
            if not isinstance(a_rec, dict):
                continue
            kw = a_rec.get("kwargs") or {}
            prof = kw.get("profile") if isinstance(kw.get("profile"), dict) else {}
            aid_raw = a_rec.get("agent_id") if a_rec.get("agent_id") is not None else prof.get("id")
            if aid_raw is None:
                continue
            aid = int(aid_raw)
            db_p = db_persona_by_id.get(aid, {})
            home_zone = str(prof.get("home_zone") or db_p.get("home_zone") or default_zone_key)
            hx, hy = zone_centers.get(home_zone, zone_centers.get(default_zone_key, (50.0, 50.0)))
            agents_by_id[aid] = {
                "agent_id": aid,
                "full_name": str(prof.get("name") or db_p.get("full_name") or f"Agent #{aid}"),
                "role_code": str(prof.get("role_code") or db_p.get("role_code") or ""),
                "role_title": str(prof.get("role") or db_p.get("role_title") or ""),
                "group_type": str(prof.get("group_type") or db_p.get("group_type") or "RESIDENT"),
                "avatar_icon": str(prof.get("avatar_icon") or db_p.get("avatar_icon") or "🧑"),
                "home_zone": home_zone,
                "home_x_pct": hx,
                "home_y_pct": hy,
            }

        # Fallback if init_config had no agents list -> inspect UrbanCommAndIncidentEnv.kwargs.personas or DB
        if not agents_by_id:
            comm_mod = next(
                (m for m in (init_cfg.get("env_modules") or []) if isinstance(m, dict) and m.get("module_type") == "UrbanCommAndIncidentEnv"),
                None,
            )
            comm_pers = ((comm_mod or {}).get("kwargs") or {}).get("personas") or []
            src_list = comm_pers if comm_pers else project_personas
            for p in src_list:
                if not isinstance(p, dict) or p.get("agent_id") is None:
                    continue
                aid = int(p["agent_id"])
                home_zone = str(p.get("home_zone") or default_zone_key)
                hx, hy = zone_centers.get(home_zone, zone_centers.get(default_zone_key, (50.0, 50.0)))
                agents_by_id[aid] = {
                    "agent_id": aid,
                    "full_name": str(p.get("full_name") or f"Agent #{aid}"),
                    "role_code": str(p.get("role_code") or ""),
                    "role_title": str(p.get("role_title") or ""),
                    "group_type": str(p.get("group_type") or "RESIDENT"),
                    "avatar_icon": str(p.get("avatar_icon") or db_persona_by_id.get(aid, {}).get("avatar_icon") or "🧑"),
                    "home_zone": home_zone,
                    "home_x_pct": hx,
                    "home_y_pct": hy,
                }

        # Stream urban_events.jsonl (FND-04)
        events_raw = _stream_urban_events(resolved_dir / "urban_events.jsonl")

        # Read replay/*.jsonl and index ALL tables strictly by UTC epoch t_ms (FND-02)
        replay_dir = resolved_dir / "replay"
        tl_rows = _scan_replay_table(replay_dir, "core_simulation_timeline")
        comm_agent_rows = _scan_replay_table(replay_dir, "urban_comm_and_incident_agent_state")
        comm_env_rows = _scan_replay_table(replay_dir, "urban_comm_and_incident_env_state")
        human_agent_rows = _scan_replay_table(replay_dir, "human_state_agent_state")
        world_env_rows = _scan_replay_table(replay_dir, "world_event_env_state")

        detected_tz: int | None = None
        timeline_times_ms: set[int] = set()

        _, tz0 = _parse_iso_ms(project_start_time_iso)
        if tz0 is not None:
            detected_tz = tz0

        for row in tl_rows:
            ms, tz = _parse_iso_ms(row.get("t"))
            if ms is not None:
                timeline_times_ms.add(ms)
            if detected_tz is None and tz is not None:
                detected_tz = tz

        comm_by_ms_aid: dict[int, dict[int, dict[str, Any]]] = {}
        for row in comm_agent_rows:
            ms, tz = _parse_iso_ms(row.get("t"))
            aid_raw = row.get("agent_id")
            if ms is None or aid_raw is None:
                continue
            if detected_tz is None and tz is not None:
                detected_tz = tz
            aid = int(aid_raw)
            timeline_times_ms.add(ms)
            comm_by_ms_aid.setdefault(ms, {})[aid] = {
                "zone": str(row.get("current_zone") or default_zone_key),
                "x_pct": round(float(row.get("current_x_pct") or 50.0), 2),
                "y_pct": round(float(row.get("current_y_pct") or 50.0), 2),
                "checkpoint_key": str(row.get("current_checkpoint_key") or ""),
                "activity": str(row.get("current_activity") or ""),
                "unread_messages": int(row.get("unread_messages") or 0),
                "open_incidents_owned": int(row.get("open_incidents_owned") or 0),
            }

        comm_env_by_ms: dict[int, dict[str, Any]] = {}
        for row in comm_env_rows:
            ms, _ = _parse_iso_ms(row.get("t"))
            if ms is None:
                continue
            timeline_times_ms.add(ms)
            comm_env_by_ms[ms] = {
                "total_messages": int(row.get("total_messages") or 0),
                "total_incidents": int(row.get("total_incidents") or 0),
                "open_incidents": int(row.get("open_incidents") or 0),
                "resolved_incidents": int(row.get("resolved_incidents") or 0),
            }

        human_by_ms_aid: dict[int, dict[int, dict[str, Any]]] = {}
        for row in human_agent_rows:
            ms, _ = _parse_iso_ms(row.get("t"))
            aid_raw = row.get("agent_id")
            if ms is None or aid_raw is None:
                continue
            aid = int(aid_raw)
            timeline_times_ms.add(ms)
            raw_ls = str(row.get("life_state") or "ACTIVE").strip().upper()
            ls = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
            human_by_ms_aid.setdefault(ms, {})[aid] = {
                "energy": round(float(row.get("energy") if row.get("energy") is not None else 1.0), 4),
                "stress": round(float(row.get("stress") if row.get("stress") is not None else 0.0), 4),
                "health": round(float(row.get("health") if row.get("health") is not None else 1.0), 4),
                "fatigue": round(float(row.get("fatigue") if row.get("fatigue") is not None else 0.0), 4),
                "mood": round(float(row.get("mood") if row.get("mood") is not None else 0.8), 4),
                "life_state": ls,
            }

        world_replay_by_ms: dict[int, dict[str, Any]] = {}
        for row in world_env_rows:
            ms, _ = _parse_iso_ms(row.get("t"))
            if ms is not None:
                world_replay_by_ms[ms] = row

        # Prefer exact per-tick snapshots from state/world_hazards_history.jsonl when present
        haz_hist_path = resolved_dir / "state" / "world_hazards_history.jsonl"
        if haz_hist_path.is_file():
            try:
                for raw_line in haz_hist_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    raw_line = raw_line.strip()
                    if not raw_line:
                        continue
                    rec = json.loads(raw_line)
                    if not isinstance(rec, dict):
                        continue
                    ms_h, _ = _parse_iso_ms(rec.get("sim_time"))
                    if ms_h is not None:
                        world_replay_by_ms[ms_h] = rec
            except (OSError, ValueError):
                pass

        # Ensure any agent_id seen in events or replay is registered (without adding DB ghosts)
        for ev in events_raw:
            ev_ms, tz = _parse_iso_ms(ev.get("sim_time"))
            if ev_ms is not None and not timeline_times_ms:
                timeline_times_ms.add(ev_ms)
            if detected_tz is None and tz is not None:
                detected_tz = tz
            aid_raw = ev.get("agent_id")
            if aid_raw is not None:
                aid = int(aid_raw)
                if aid not in agents_by_id:
                    db_p = db_persona_by_id.get(aid, {})
                    hz = str(db_p.get("home_zone") or default_zone_key)
                    hx, hy = zone_centers.get(hz, zone_centers.get(default_zone_key, (50.0, 50.0)))
                    agents_by_id[aid] = {
                        "agent_id": aid,
                        "full_name": str(ev.get("agent_name") or db_p.get("full_name") or f"Agent #{aid}"),
                        "role_code": str(db_p.get("role_code") or ""),
                        "role_title": str(ev.get("role_title") or db_p.get("role_title") or ""),
                        "group_type": str(db_p.get("group_type") or "RESIDENT"),
                        "avatar_icon": str(db_p.get("avatar_icon") or "🧑"),
                        "home_zone": hz,
                        "home_x_pct": hx,
                        "home_y_pct": hy,
                    }

        tz_offset_minutes = detected_tz if detected_tz is not None else 420
        sorted_times = sorted(timeline_times_ms)
        fallback_tick_ms = max(60, int(project_tick_seconds or 300)) * 1000

        ticks: list[dict[str, Any]] = []
        last_agent_comm: dict[int, dict[str, Any]] = {}
        last_agent_human: dict[int, dict[str, Any]] = {}
        last_env_metrics = {"total_messages": 0, "total_incidents": 0, "open_incidents": 0, "resolved_incidents": 0}

        for idx, t_ms in enumerate(sorted_times):
            if idx + 1 < len(sorted_times):
                dur_ms = max(1_000, sorted_times[idx + 1] - t_ms)
                next_t_ms = sorted_times[idx + 1]
            else:
                dur_ms = fallback_tick_ms
                next_t_ms = t_ms + dur_ms

            if t_ms in comm_env_by_ms:
                last_env_metrics = dict(comm_env_by_ms[t_ms])

            comm_map = comm_by_ms_aid.get(t_ms)
            if comm_map:
                for aid, st_val in comm_map.items():
                    last_agent_comm[aid] = dict(st_val)

            hum_map = human_by_ms_aid.get(t_ms)
            if hum_map:
                for aid, h_val in hum_map.items():
                    last_agent_human[aid] = dict(h_val)

            tick_agents: dict[str, dict[str, Any]] = {}
            for aid, a_meta in agents_by_id.items():
                cs = last_agent_comm.get(aid)
                hs = last_agent_human.get(aid)
                tick_agents[str(aid)] = {
                    "zone": (cs or {}).get("zone") or a_meta["home_zone"],
                    "x_pct": (cs or {}).get("x_pct") if cs else a_meta["home_x_pct"],
                    "y_pct": (cs or {}).get("y_pct") if cs else a_meta["home_y_pct"],
                    "checkpoint_key": (cs or {}).get("checkpoint_key") or "",
                    "activity": (cs or {}).get("activity") or "",
                    "unread_messages": (cs or {}).get("unread_messages") or 0,
                    "open_incidents_owned": (cs or {}).get("open_incidents_owned") or 0,
                    "energy": hs["energy"] if hs else None,
                    "stress": hs["stress"] if hs else None,
                    "health": hs["health"] if hs else None,
                    "fatigue": hs["fatigue"] if hs else None,
                    "mood": hs["mood"] if hs else None,
                    "life_state": hs["life_state"] if hs else "ACTIVE",
                }

            ticks.append(
                {
                    "step_index": idx + 1,
                    "t_ms": t_ms,
                    "next_t_ms": next_t_ms,
                    "duration_ms": dur_ms,
                    "env_metrics": dict(last_env_metrics),
                    "zone_hazards": {},
                    "blocked_zones": [],
                    "closed_checkpoints": [],
                    "active_events": [],
                    "agents": tick_agents,
                }
            )

        start_ms = ticks[0]["t_ms"] if ticks else (_parse_iso_ms(project_start_time_iso)[0] or 0)
        end_ms = (
            max(ticks[-1]["next_t_ms"], ticks[0]["t_ms"] + fallback_tick_ms)
            if ticks
            else start_ms
        )

        # Reconstruct world hazards deterministically per tick (FND-01)
        _reconstruct_world_hazards_for_ticks(
            ticks=ticks,
            init_cfg=init_cfg,
            events=events_raw,
            world_env_state=world_env_state,
            world_replay_by_ms=world_replay_by_ms,
            checkpoints=checkpoints,
            default_zone_key=default_zone_key,
            start_ms=start_ms,
        )

        # Build injected_events timeline & per-tick agent awareness channels (Zero-Telepathy auditability)
        cmd_notes_by_id: dict[str, str] = {}
        cmds_raw = _safe_read_json(resolved_dir / "state" / "event_commands.json")
        if isinstance(cmds_raw, list):
            for c_item in cmds_raw:
                if isinstance(c_item, dict) and c_item.get("command_id"):
                    cmd_notes_by_id[str(c_item["command_id"])] = str(c_item.get("note") or "")

        injected_events: list[dict[str, Any]] = []
        seen_inj_ids: set[str] = set()
        social_awareness_events: list[tuple[int, int, str, str]] = []
        for ev in events_raw:
            st_up = str(ev.get("stream") or "").upper()
            act = str(ev.get("action") or "")
            det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            ev_ms, _ = _parse_iso_ms(ev.get("sim_time"))
            if st_up == "WORLD" and act in {"world_event_injected", "world_event_domino_triggered"}:
                eid = str(det.get("event_id") or "").strip()
                if eid and eid not in seen_inj_ids and ev_ms is not None:
                    seen_inj_ids.add(eid)
                    cid = str(det.get("command_id") or "")
                    tkey = str(det.get("template_key") or "")
                    injected_events.append(
                        {
                            "event_id": eid,
                            "command_id": cid or None,
                            "name": str(det.get("name") or tkey or eid),
                            "template_key": tkey,
                            "target_zones": [str(z) for z in (det.get("target_zones") or []) if str(z)],
                            "severity": float(det.get("severity") or 0.8),
                            "injection_tier": str(det.get("injection_tier") or ("domino" if act == "world_event_domino_triggered" else "zone")),
                            "applied_tick": det.get("applied_tick"),
                            "sim_time": str(det.get("applied_sim_time") or ev.get("sim_time") or ""),
                            "sim_epoch_ms": int(ev_ms),
                            "note": str(det.get("note") or cmd_notes_by_id.get(cid) or ""),
                        }
                    )
            elif st_up == "SOCIAL" and ev.get("agent_id") is not None and ev_ms is not None:
                aid_s = int(ev["agent_id"])
                if act == "padm_cue_received":
                    ch_s = str(det.get("channel") or "sight")
                    social_awareness_events.append((int(ev_ms), aid_s, ch_s, str(ev.get("summary") or "")[:120]))
                elif act in {"official_warning_delivered", "social_dm_received", "group_chat_posted"}:
                    social_awareness_events.append((int(ev_ms), aid_s, "social", str(ev.get("summary") or "")[:120]))

        injected_events.sort(key=lambda x: int(x.get("sim_epoch_ms") or 0))
        cumulative_awareness: dict[int, tuple[str, str]] = {}
        for tk in ticks:
            t_end_ms = int(tk.get("next_t_ms") or tk.get("t_ms") or 0)
            sens_map = tk.pop("_sensory_exposures", None)
            if isinstance(sens_map, dict):
                for aid_k, exps in sens_map.items():
                    if isinstance(exps, list) and exps and str(aid_k).lstrip("-").isdigit():
                        aid_i = int(aid_k)
                        first_e = exps[0] if isinstance(exps[0], dict) else {}
                        ch_e = str(first_e.get("channel") or "sight")
                        if aid_i not in cumulative_awareness:
                            cumulative_awareness[aid_i] = (
                                ch_e,
                                str(first_e.get("sensory_cue") or first_e.get("event_name") or "")[:120],
                            )
            for ev_ms_s, aid_s, ch_s, sum_s in social_awareness_events:
                if ev_ms_s <= t_end_ms and aid_s not in cumulative_awareness:
                    cumulative_awareness[aid_s] = (ch_s, sum_s)
            for aid_k, a_st in (tk.get("agents") or {}).items():
                if not str(aid_k).lstrip("-").isdigit():
                    continue
                aw = cumulative_awareness.get(int(aid_k))
                a_st["awareness_channel"] = aw[0] if aw else None
                a_st["awareness_summary"] = aw[1] if aw else None

        # Scan screenshots directory once via os.scandir (FND-03)
        screenshots_dir = resolved_dir / "artifacts" / "screenshots"
        existing_shot_files: set[str] = set()
        if screenshots_dir.is_dir():
            try:
                with os.scandir(screenshots_dir) as it:
                    for ent in it:
                        if ent.is_file():
                            existing_shot_files.add(ent.name)
            except OSError:
                pass

        # Extract full-run movement segments, all event cues, hotspots & screenshot validation (FND-04, FND-05, FND-11)
        movement_segments: list[dict[str, Any]] = []
        all_cues: list[dict[str, Any]] = []
        hotspots: list[dict[str, Any]] = []
        total_screenshots = 0

        for ev in events_raw:
            seq = int(ev.get("seq") or 0)
            stream = str(ev.get("stream") or "").upper()
            action = str(ev.get("action") or "")
            aid_raw = ev.get("agent_id")
            aid = int(aid_raw) if aid_raw is not None else None
            det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            sim_ms, _ = _parse_iso_ms(ev.get("sim_time"))
            if sim_ms is None:
                sim_ms = start_ms
            wall_ms, _ = _parse_iso_ms(ev.get("wall_time"))

            # Movement segments (including explore_curious_location & v2 geometric fallback)
            if action in _MOVEMENT_ACTIONS and aid is not None and len(movement_segments) < _MAX_MOVEMENT_SEGMENTS:
                from_z = str(det.get("from_zone") or "")
                to_z = str(det.get("to_zone") or from_z or default_zone_key)
                fx = det.get("from_x_pct")
                fy = det.get("from_y_pct")
                tx = det.get("to_x_pct")
                ty = det.get("to_y_pct")
                if fx is None or fy is None:
                    fx, fy = zone_centers.get(from_z, zone_centers.get(default_zone_key, (50.0, 50.0)))
                if tx is None or ty is None:
                    tx, ty = zone_centers.get(to_z, zone_centers.get(default_zone_key, (50.0, 50.0)))
                poly_raw = det.get("polyline")
                if isinstance(poly_raw, list) and len(poly_raw) >= 2:
                    polyline = [[round(float(pt[0]), 2), round(float(pt[1]), 2)] for pt in poly_raw if isinstance(pt, (list, tuple)) and len(pt) >= 2]
                else:
                    polyline = [[round(float(fx), 2), round(float(fy), 2)], [round(float(tx), 2), round(float(ty), 2)]]
                if len(polyline) < 2:
                    polyline = [[round(float(fx), 2), round(float(fy), 2)], [round(float(tx), 2), round(float(ty), 2)]]

                dep_ms = _parse_iso_ms(det.get("depart_sim"))[0] or sim_ms
                arr_ms = _parse_iso_ms(det.get("arrive_sim"))[0]
                if arr_ms is None or arr_ms <= dep_ms:
                    dist_m = float(det.get("distance_m") or 40.0)
                    eta_s = float(det.get("eta_seconds") or max(15.0, min(fallback_tick_ms * 0.85 / 1000.0, dist_m / 1.25)))
                    arr_ms = dep_ms + max(12_000, int(round(eta_s * 1000)))

                movement_segments.append(
                    {
                        "seq": seq,
                        "agent_id": aid,
                        "action": action,
                        "from_zone": from_z,
                        "to_zone": to_z,
                        "checkpoint_key": det.get("checkpoint_key"),
                        "checkpoint_name": det.get("checkpoint_name"),
                        "icon_emoji": det.get("icon_emoji") or "📍",
                        "activity": _truncate_text(det.get("activity") or ev.get("summary"), 140),
                        "polyline": polyline,
                        "in_transit": bool(det.get("in_transit")),
                        "depart_ms": dep_ms,
                        "arrive_ms": arr_ms,
                        "wall_ms": wall_ms,
                    }
                )

            # Screenshot path security + readiness status (FND-05)
            raw_shot = ev.get("screenshot_file")
            shot_url: str | None = None
            shot_status: str | None = None
            if isinstance(raw_shot, str) and raw_shot.strip():
                candidate_name = raw_shot.strip()
                if candidate_name in existing_shot_files:
                    try:
                        resolved_shot = resolve_urban_sim_screenshot(resolved_dir, candidate_name)
                        if resolved_shot.is_file():
                            shot_status, _ = classify_screenshot_file(screenshots_dir, resolved_shot.name, det)
                            if shot_status and shot_status != "MISSING":
                                shot_url = f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/screenshots/{resolved_shot.name}"
                                total_screenshots += 1
                    except HTTPException:
                        shot_status = "BLOCKED_UNSAFE"
                else:
                    shot_status = "MISSING"

            # Extract normalized recipient_id & zone_key (FND-11)
            rec_raw = det.get("recipient_id")
            if rec_raw is None:
                rec_raw = det.get("assigned_to_id")
            recipient_id = int(rec_raw) if rec_raw is not None else None

            inc_obj = det.get("incident") if isinstance(det.get("incident"), dict) else {}
            tzones = det.get("target_zones") if isinstance(det.get("target_zones"), list) else []
            zone_key = (
                det.get("to_zone")
                or det.get("zone_key")
                or inc_obj.get("zone_key")
                or (tzones[0] if tzones else None)
            )

            cue = {
                "seq": seq,
                "stream": stream,
                "action": action,
                "agent_id": aid,
                "agent_name": str(ev.get("agent_name") or (agents_by_id.get(aid, {}).get("full_name") if aid is not None else "BQL/World")),
                "recipient_id": recipient_id,
                "recipient_name": str(det.get("recipient_name") or det.get("assigned_to_name") or "") or None,
                "zone_key": str(zone_key) if zone_key else None,
                "ok": bool(ev.get("ok", True)),
                "summary": _truncate_text(ev.get("summary")),
                "url": _strip_url_query(det.get("url")),
                "error_code": str(det.get("error") or "") or None,
                "ticket_id": str(det.get("ticket_id") or "") or None,
                "incident_id": str(det.get("incident_id") or inc_obj.get("incident_id") or "") or None,
                "screenshot_url": shot_url,
                "screenshot_status": shot_status,
                "sim_epoch_ms": sim_ms,
            }
            all_cues.append(cue)

            if stream == "WORLD" or stream == "INCIDENT" or (stream == "WEB" and not cue["ok"]) or stream == "ATLAS":
                hotspots.append(
                    {
                        "seq": seq,
                        "kind": "WEB_ERROR" if (stream == "WEB" and not cue["ok"]) else stream,
                        "label": cue["summary"][:80],
                        "agent_id": aid,
                        "step_index": None,
                        "sim_epoch_ms": sim_ms,
                    }
                )

        max_raw_seq = max((int(c.get("seq") or 0) for c in all_cues), default=0)
        g1_g4_cues, g1_g4_hotspots, scientific_truth = _collect_g1_g4_mind_telemetry(
            run_dir=resolved_dir,
            agents_by_id=agents_by_id,
            ticks=ticks,
            start_ms=start_ms,
            end_ms=end_ms,
            next_seq_start=max_raw_seq + 1000,
        )
        all_cues.extend(g1_g4_cues)
        hotspots.extend(g1_g4_hotspots)

        # Smart Pacing (FND-09)
        _assign_smart_pacing(ticks=ticks, movements=movement_segments, cues=all_cues)
        cues_by_seq = {int(c["seq"]): c for c in all_cues if c.get("seq") is not None}
        ticks_by_idx = {int(tk.get("step_index") or 0): tk for tk in ticks}
        for h in hotspots:
            matching = cues_by_seq.get(int(h["seq"])) if h.get("seq") is not None else None
            if matching and matching.get("paced_epoch_ms") is not None:
                h["paced_epoch_ms"] = int(matching["paced_epoch_ms"])
            elif h.get("step_index") and int(h["step_index"]) in ticks_by_idx:
                tk_h = ticks_by_idx[int(h["step_index"])]
                h["paced_epoch_ms"] = int(tk_h["t_ms"]) + min(
                    max(0, int(tk_h["duration_ms"] * 0.25)),
                    max(0, int(tk_h["duration_ms"] - 1_000)),
                )
            else:
                h["paced_epoch_ms"] = max(start_ms, min(end_ms, int(h["sim_epoch_ms"])))
        hotspots.sort(key=lambda h: (int(h.get("sim_epoch_ms") or 0), str(h.get("kind") or "")))

        raw_active = _merge_active_intervals(movement_segments, all_cues, use_paced=False)
        paced_active = _merge_active_intervals(movement_segments, all_cues, use_paced=True)

        capped_cues = _cap_events_by_priority(all_cues, max_events_clamped)

        # Clean transient wall_ms field from movement_segments
        for mv in movement_segments:
            mv.pop("wall_ms", None)

        phys_assets_snap = _safe_read_json(resolved_dir / "state" / "physical_assets_state.json")
        if not isinstance(phys_assets_snap, dict):
            phys_assets_snap = {}

        # Rev-3: Per-tick standby_history.jsonl & physical_assets_history.jsonl for 100% INV-H03 Replay Parity (FND-R3-02)
        standby_timeline: list[dict[str, Any]] = []
        sb_hist_path = resolved_dir / "state" / "standby_history.jsonl"
        if sb_hist_path.is_file():
            for raw_ln in sb_hist_path.read_text(encoding="utf-8", errors="replace").splitlines():
                s_ln = raw_ln.strip()
                if not s_ln:
                    continue
                try:
                    obj = json.loads(s_ln)
                    if isinstance(obj, dict):
                        sim_ms_sb = _parse_iso_ms(obj.get("sim_time"))
                        obj["t_ms"] = sim_ms_sb if sim_ms_sb is not None else start_ms
                        standby_timeline.append(obj)
                except ValueError:
                    continue

        physical_assets_timeline: list[dict[str, Any]] = []
        pa_hist_path = resolved_dir / "state" / "physical_assets_history.jsonl"
        if pa_hist_path.is_file():
            for raw_ln in pa_hist_path.read_text(encoding="utf-8", errors="replace").splitlines():
                s_ln = raw_ln.strip()
                if not s_ln:
                    continue
                try:
                    obj = json.loads(s_ln)
                    if isinstance(obj, dict):
                        sim_ms_pa = _parse_iso_ms(obj.get("sim_time"))
                        obj["t_ms"] = sim_ms_pa if sim_ms_pa is not None else start_ms
                        physical_assets_timeline.append(obj)
                except ValueError:
                    continue

        # Annotate per-tick agent lifecycle_status from standby_timeline (backward-compatible with legacy runs)
        sb_by_step = {int(rec.get("step_idx") or 0): rec.get("agents") or {} for rec in standby_timeline}
        init_roster_raw = _safe_read_json(resolved_dir / "init" / "standby_roster.json")
        standby_aid_set = {
            int(r["agent_id"])
            for r in ((init_roster_raw.get("roster") or []) if isinstance(init_roster_raw, dict) else [])
            if isinstance(r, dict) and r.get("agent_id") is not None
        }
        for tk in ticks:
            st_i = int(tk.get("step_index") or 0)
            sb_map = sb_by_step.get(st_i) or {}
            tk_agents = tk.get("agents") if isinstance(tk.get("agents"), dict) else {}
            for aid_k, a_snap in tk_agents.items():
                if not isinstance(a_snap, dict):
                    continue
                try:
                    aid_num = int(aid_k)
                except (TypeError, ValueError):
                    continue
                if aid_num in standby_aid_set or str(aid_k) in sb_map:
                    s_info = sb_map.get(str(aid_k)) if isinstance(sb_map, dict) else None
                    a_snap["lifecycle_status"] = (
                        str(s_info.get("status") or "DORMANT_STANDBY")
                        if isinstance(s_info, dict)
                        else "DORMANT_STANDBY"
                    )
                else:
                    a_snap["lifecycle_status"] = "ACTIVE"

        streamed_all_events = _stream_urban_events(resolved_dir / "urban_events.jsonl")
        asset_events = [
            ev
            for ev in streamed_all_events
            if str(ev.get("stream") or "").upper() == "ASSET"
        ]
        standby_dispatches = [
            {
                "seq": int(ev.get("seq") or 0),
                "action": str(ev.get("action") or ""),
                "summary": str(ev.get("summary") or ""),
                "sim_time": ev.get("sim_time"),
                "sim_epoch_ms": _parse_iso_ms(ev.get("sim_time")) or start_ms,
                "details": ev.get("details") if isinstance(ev.get("details"), dict) else {},
            }
            for ev in streamed_all_events
            if str(ev.get("action") or "") in {
                "standby_unit_dispatched",
                "standby_unit_on_scene",
                "emergency_vehicle_dispatched",
                "emergency_vehicle_arrived",
            }
        ]

        payload: dict[str, Any] = {
            "meta": {
                "project_id": project_id,
                "project_name": project_name,
                "run_id": run_id,
                "run_status": run_status,
                "step_count": int(run_step_count),
                "total_steps": int(run_total_steps),
                "tick_seconds": int(project_tick_seconds or 300),
                "tz_offset_minutes": tz_offset_minutes,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "web_app_enabled": web_app_enabled,
                "web_app_name": web_app_name,
                "scientific_truth": scientific_truth,
                "stats": {
                    "total_ticks": len(ticks),
                    "total_movements": len(movement_segments),
                    "total_events_count": len(all_cues),
                    "returned_events_count": len(capped_cues),
                    "truncated_events": len(capped_cues) < len(all_cues),
                    "total_screenshots": total_screenshots,
                },
            },
            "map": map_meta,
            "zones": zones,
            "checkpoints": checkpoints,
            "agents": [agents_by_id[aid] for aid in sorted(agents_by_id)],
            "ticks": ticks,
            "movement_segments": movement_segments,
            "event_cues": capped_cues,
            "hotspots": hotspots,
            "injected_events": injected_events,
            "physical_assets": phys_assets_snap,
            "standby_timeline": standby_timeline,
            "physical_assets_timeline": physical_assets_timeline,
            "standby_dispatches": standby_dispatches,
            "asset_events": asset_events,
            "active_intervals": {
                "raw": raw_active,
                "paced": paced_active,
            },
        }

        with _CACHE_LOCK:
            _PLAYBACK_CACHE[cache_key] = (sig, payload)
            _PLAYBACK_CACHE.move_to_end(cache_key)
            while len(_PLAYBACK_CACHE) > _MAX_CACHE_ENTRIES:
                _PLAYBACK_CACHE.popitem(last=False)

        return payload
