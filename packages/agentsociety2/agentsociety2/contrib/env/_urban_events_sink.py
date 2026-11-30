"""Shared helpers for Urban Simulation EnvBase modules (O(1) event JSONL sink & encrypted vault reader)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentsociety2.backend.services.urban_sim.crypto import decrypt_vault_blob
from agentsociety2.env.router_base import get_active_caller_agent_id

try:
    import fcntl
except ImportError:  # Windows local unit environment
    fcntl = None  # type: ignore[assignment]

_EVENT_LOCK = threading.Lock()
_SEQ_CACHE: dict[Path, int] = {}


def reset_seq_cache(events_log_path: str | Path | None = None) -> None:
    """Clear in-memory sequence cache (for isolated tests or log rotation)."""
    with _EVENT_LOCK:
        if events_log_path is None:
            _SEQ_CACHE.clear()
        else:
            _SEQ_CACHE.pop(Path(events_log_path).resolve(), None)


def _sidecar_path(target: Path) -> Path:
    return target.with_name(f"{target.name}.seq")


def _read_tail_seq(target: Path) -> int:
    """Recover highest seq in O(1) from the tail of an existing JSONL file."""
    try:
        size = target.stat().st_size
    except OSError:
        return 0
    if size <= 0:
        return 0
    chunk_size = min(size, 65536)
    with open(target, "rb") as fh:
        if size > chunk_size:
            fh.seek(size - chunk_size)
        raw = fh.read(chunk_size)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    for ln in reversed(lines):
        try:
            obj = json.loads(ln.decode("utf-8", errors="ignore"))
            if isinstance(obj, dict) and isinstance(obj.get("seq"), int):
                return int(obj["seq"])
        except Exception:
            continue
    # Fallback only for tiny legacy files whose lines lack "seq"
    if size <= 65536:
        return len(lines)
    return 0


def _read_sidecar_seq(sidecar: Path) -> int:
    try:
        if sidecar.is_file():
            txt = sidecar.read_text(encoding="utf-8").strip()
            if txt.isdigit():
                return int(txt)
    except OSError:
        pass
    return 0


def _write_sidecar_seq(sidecar: Path, seq: int) -> None:
    try:
        with open(sidecar, "w", encoding="utf-8") as sfh:
            sfh.write(f"{seq}\n")
    except OSError:
        pass


def effective_caller_agent_id(agent_id: int) -> int:
    """Enforce caller identity bound by Router.ask() context so generated tool args cannot spoof ACL."""
    bound = get_active_caller_agent_id()
    return int(bound) if bound is not None else int(agent_id)


_BLOCKED_LIFE_STATES = frozenset({"HOSPITALIZED", "INCAPACITATED", "DECEASED"})


def check_life_state_gate(run_dir: Path | str | None, agent_id: int) -> tuple[bool, str | None]:
    """Return ``(allowed, life_state)`` blocking non-ACTIVE/hospitalized agents from browser/external tools."""
    if not run_dir:
        return True, None
    life_path = Path(run_dir) / "agents" / f"agent_{int(agent_id):04d}" / "state" / "life.json"
    if not life_path.is_file():
        return True, None
    try:
        data = json.loads(life_path.read_text(encoding="utf-8"))
        ls = str((data or {}).get("life_state") or "ACTIVE").strip().upper()
        if ls in _BLOCKED_LIFE_STATES or ls != "ACTIVE":
            return False, ls
    except (OSError, ValueError):
        pass
    return True, None


def _infer_workspace_root_from_vault(vault_path: Path) -> Path | None:
    resolved_parent = vault_path.resolve().parent
    isolated_ws = resolved_parent / "_isolated_urban_sim_ws"
    if (isolated_ws / ".agentsociety").is_dir():
        return isolated_ws
    cur = resolved_parent
    while cur.parent != cur:
        if (cur / ".agentsociety").is_dir():
            return cur
        cur = cur.parent
    return None


def make_vault_accessor(secrets_vault_path: str | None):
    """Build a closure that loads decrypted run secrets without exposing them on ``self``."""
    resolved = Path(secrets_vault_path).resolve() if secrets_vault_path else None
    ws_root = _infer_workspace_root_from_vault(resolved) if resolved else None
    cached: dict[str, Any] = {}

    def _load() -> dict[str, Any]:
        nonlocal cached
        if cached:
            return cached
        if resolved is None or not resolved.is_file():
            return {}
        token = resolved.read_text(encoding="utf-8").strip()
        if not token:
            return {}
        cached = decrypt_vault_blob(token, ws_root)
        return cached

    return _load


def append_urban_event(
    events_log_path: str | Path | None,
    *,
    stream: str,
    agent_id: int | None,
    agent_name: str = "",
    role_title: str = "",
    action: str = "",
    summary: str = "",
    sim_time: datetime | None = None,
    details: dict[str, Any] | None = None,
    screenshot_file: str | None = None,
    ok: bool = True,
) -> dict[str, Any] | None:
    """Append one structured Urban Simulation event with O(1) monotonic ``seq`` to ``urban_events.jsonl``."""
    if not events_log_path:
        return None
    target = Path(events_log_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    sidecar = _sidecar_path(target)
    record_base = {
        "stream": stream,
        "agent_id": agent_id,
        "agent_name": agent_name,
        "role_title": role_title,
        "action": action,
        "summary": summary,
        "ok": bool(ok),
        "sim_time": sim_time.isoformat() if isinstance(sim_time, datetime) else (str(sim_time) if sim_time else None),
        "wall_time": datetime.now(UTC).isoformat(),
        "screenshot_file": screenshot_file,
        "details": details or {},
    }
    with _EVENT_LOCK:
        # Reset cache automatically if file was removed or truncated empty
        try:
            file_empty = (not target.exists()) or (target.stat().st_size == 0)
        except OSError:
            file_empty = True
        if file_empty:
            cur_seq = 0
        elif target in _SEQ_CACHE:
            cur_seq = _SEQ_CACHE[target]
        else:
            # Recover exact max seq on first open (crash-safe even without .seq)
            cur_seq = max(_read_sidecar_seq(sidecar), _read_tail_seq(target))

        seq = cur_seq + 1
        record = {"seq": seq, **record_base}
        line_bytes = (json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8")

        with open(target, "ab") as fh:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.write(line_bytes)
                fh.flush()
            finally:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

        _SEQ_CACHE[target] = seq
        _write_sidecar_seq(sidecar, seq)
        return record


async def append_urban_event_async(
    events_log_path: str | Path | None,
    *,
    stream: str,
    agent_id: int | None,
    agent_name: str = "",
    role_title: str = "",
    action: str = "",
    summary: str = "",
    sim_time: datetime | None = None,
    details: dict[str, Any] | None = None,
    screenshot_file: str | None = None,
    ok: bool = True,
) -> dict[str, Any] | None:
    """Async non-blocking wrapper offloading O(1) event append to a worker thread."""
    if not events_log_path:
        return None
    return await asyncio.to_thread(
        append_urban_event,
        events_log_path,
        stream=stream,
        agent_id=agent_id,
        agent_name=agent_name,
        role_title=role_title,
        action=action,
        summary=summary,
        sim_time=sim_time,
        details=details,
        screenshot_file=screenshot_file,
        ok=ok,
    )
