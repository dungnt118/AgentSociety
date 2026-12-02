"""Reproducibility primitives: seeded RNG streams, strict LLM replay tape & canonical event hashing (WI-E3)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentsociety2.config.llm_dispatcher import LLMDispatchError
from agentsociety2.storage.workspace_state import atomic_write_text

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host outside Docker
    fcntl = None  # type: ignore[assignment]


STREAM_PHASE_ORDER: dict[str, int] = {
    "WORLD": 10,
    "INCIDENT": 20,
    "COMM": 20,
    "HUMAN": 30,
    "SOCIAL": 40,
    "CHANNEL": 50,
    "ATLAS": 50,
    "WEB": 50,
    "SYSTEM": 60,
}

_VOLATILE_EVENT_KEYS: frozenset[str] = frozenset(
    {
        "wall_time",
        "seq",
        "recorded_at",
        "latency_ms",
        "pid",
        "run_id",
        "command_received_at",
        "created_at_wall",
        "wait_elapsed_ms",
        "screenshot_bytes",
        "screenshot_file",
        "screenshot",
    }
)

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "api_key",
    "secret",
    "token",
    "password",
    "authorization",
    "cookie",
)

_REQUEST_EXTRA_DROP_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "api_base",
        "timeout",
        "request_timeout",
        "headers",
        "extra_headers",
        "allowed_openai_params",
        "user",
        "stream",
        "stream_options",
    }
)


class LLMReplayTapeMissError(LLMDispatchError):
    """Fail-closed exception raised when strict LLM replay encounters a TAPE_MISS."""

    def __init__(self, message: str, *, request_hash: str = "", occurrence_idx: int = 0) -> None:
        super().__init__(message, rate_limit_like=False)
        self.request_hash = request_hash
        self.occurrence_idx = occurrence_idx


def derive_subsystem_seed(run_seed: int, subsystem: str, *extra: Any) -> int:
    """Derive a deterministic 64-bit unsigned integer seed for a subsystem RNG stream."""
    payload = json.dumps(
        [int(run_seed), str(subsystem), *extra],
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def _strip_sensitive_obj(val: Any) -> Any:
    if isinstance(val, dict):
        out: dict[str, Any] = {}
        for k, v in val.items():
            ks = str(k).lower()
            if any(tok in ks for tok in _SENSITIVE_KEY_TOKENS):
                continue
            out[str(k)] = _strip_sensitive_obj(v)
        return out
    if isinstance(val, list):
        return [_strip_sensitive_obj(item) for item in val]
    return val


def compute_llm_request_hash(
    model: str,
    messages: list[Any],
    extra_params: dict[str, Any] | None = None,
) -> str:
    """Compute canonical SHA-256 fingerprint for an LLM request without secrets or wall timestamps."""
    cleaned_extra: dict[str, Any] = {}
    for k, v in (extra_params or {}).items():
        ks = str(k)
        if ks.lower() in _REQUEST_EXTRA_DROP_KEYS or any(
            tok in ks.lower() for tok in _SENSITIVE_KEY_TOKENS
        ):
            continue
        cleaned_extra[ks] = _strip_sensitive_obj(v)
    normalized = {
        "model": str(model or ""),
        "messages": _strip_sensitive_obj(messages or []),
        "params": cleaned_extra,
    }
    raw = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def mark_non_reproducible(
    run_dir: Path | str | None,
    *,
    reason: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """Persist fail-closed NON_REPRODUCIBLE status artifact in run_dir."""
    if not run_dir:
        return
    rdir = Path(run_dir)
    if not rdir.exists():
        return
    status_path = rdir / "REPRODUCIBILITY_STATUS.json"
    existing: dict[str, Any] = {}
    if status_path.is_file():
        try:
            loaded = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            existing = {}
    reasons = list(existing.get("reasons") or [])
    if reason and reason not in reasons:
        reasons.append(reason)
    payload = {
        "reproducible": False,
        "label": "NON_REPRODUCIBLE",
        "reasons": reasons,
        "last_reason": reason,
        "detail": detail or {},
        "updated_at": datetime.now(UTC).isoformat(),
    }
    try:
        atomic_write_text(
            status_path,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
    except OSError:
        pass


class LLMReplayTape:
    """Thread/process-safe JSONL tape for strict deterministic LLM replay."""

    def __init__(self, tape_path: str | Path, *, run_dir: str | Path | None = None) -> None:
        self.tape_path = Path(tape_path)
        self.run_dir = Path(run_dir) if run_dir else None
        self._lock = threading.Lock()
        self._records_by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._cursors: dict[str, int] = defaultdict(int)
        self._loaded_size: int = -1

    def _reload_locked(self) -> None:
        if not self.tape_path.is_file():
            self._records_by_hash.clear()
            self._loaded_size = 0
            return
        try:
            sz = self.tape_path.stat().st_size
        except OSError:
            return
        if sz == self._loaded_size:
            return
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        try:
            with open(self.tape_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    ln = line.strip()
                    if not ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    rhash = str(obj.get("request_hash") or "")
                    if rhash:
                        buckets[rhash].append(obj)
        except OSError:
            return
        self._records_by_hash = buckets
        self._loaded_size = sz

    def record(
        self,
        *,
        request_hash: str,
        model: str,
        response_payload: dict[str, Any],
    ) -> int:
        """Append one sanitized LLM completion entry to the tape file."""
        clean_resp = _strip_sensitive_obj(response_payload)
        self.tape_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._reload_locked()
            occ_idx = len(self._records_by_hash.get(request_hash, []))
            entry = {
                "request_hash": request_hash,
                "occurrence_idx": occ_idx,
                "model": str(model or ""),
                "response": clean_resp,
            }
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
            with open(self.tape_path, "a", encoding="utf-8") as fh:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    fh.write(line)
                    fh.flush()
                finally:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            self._records_by_hash[request_hash].append(entry)
            try:
                self._loaded_size = self.tape_path.stat().st_size
            except OSError:
                pass
            return occ_idx

    def replay_next(self, request_hash: str) -> dict[str, Any]:
        """Return next recorded response for request_hash or fail closed with TAPE_MISS."""
        with self._lock:
            self._reload_locked()
            bucket = self._records_by_hash.get(request_hash) or []
            cursor = self._cursors[request_hash]
            if cursor < len(bucket):
                self._cursors[request_hash] = cursor + 1
                resp = bucket[cursor].get("response")
                if isinstance(resp, dict):
                    return dict(resp)

        mark_non_reproducible(
            self.run_dir,
            reason="TAPE_MISS",
            detail={"request_hash": request_hash, "occurrence_idx": cursor},
        )
        raise LLMReplayTapeMissError(
            f"TAPE_MISS: no recorded LLM response for request_hash={request_hash} (occurrence={cursor})",
            request_hash=request_hash,
            occurrence_idx=cursor,
        )


_SHARED_TAPE_LOCK = threading.Lock()
_SHARED_TAPES: dict[tuple[int, str, str], LLMReplayTape] = {}


def get_shared_replay_tape(
    tape_path: str | Path,
    *,
    run_dir: str | Path | None = None,
) -> LLMReplayTape:
    """Return a process-scoped cached ``LLMReplayTape`` so replay cursors persist across calls."""
    resolved_tape = str(Path(tape_path).resolve())
    resolved_run_dir = str(Path(run_dir).resolve()) if run_dir else ""
    key = (os.getpid(), resolved_tape, resolved_run_dir)
    with _SHARED_TAPE_LOCK:
        tape = _SHARED_TAPES.get(key)
        if tape is None:
            tape = LLMReplayTape(tape_path, run_dir=run_dir)
            _SHARED_TAPES[key] = tape
        return tape


def clear_shared_replay_tapes() -> None:
    """Clear the process-scoped ``LLMReplayTape`` cache (mainly for tests)."""
    with _SHARED_TAPE_LOCK:
        _SHARED_TAPES.clear()


def _strip_volatile_dict(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            str(k): _strip_volatile_dict(v)
            for k, v in obj.items()
            if str(k) not in _VOLATILE_EVENT_KEYS
        }
    if isinstance(obj, list):
        return [_strip_volatile_dict(item) for item in obj]
    return obj


def canonicalize_urban_events(events_path: Path) -> list[dict[str, Any]]:
    """Build QA-V3-25 canonical event projection ordered by (tick, phase_order, agent_id, intra_agent_index)."""
    if not events_path.is_file():
        return []
    rows: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    intra_counts: dict[tuple[str, int, int], int] = defaultdict(int)

    try:
        raw_lines = events_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    for line in raw_lines:
        ln = line.strip()
        if not ln:
            continue
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue

        stream = str(ev.get("stream") or "").upper()
        action = str(ev.get("action") or "")
        summary = str(ev.get("summary") or "")
        raw_details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
        details = _strip_volatile_dict(raw_details)
        phase_order = int(
            raw_details.get("phase_order")
            if isinstance(raw_details.get("phase_order"), int)
            else STREAM_PHASE_ORDER.get(stream, 50)
        )
        tick_key = str(ev.get("sim_time") or raw_details.get("tick") or "")
        raw_aid = ev.get("agent_id")
        aid_int = int(raw_aid) if isinstance(raw_aid, int) and not isinstance(raw_aid, bool) else -1
        intra_key = (tick_key, phase_order, aid_int)
        intra_idx = intra_counts[intra_key]
        intra_counts[intra_key] = intra_idx + 1

        proj = {
            "tick": tick_key,
            "phase_order": phase_order,
            "agent_id": None if aid_int < 0 else aid_int,
            "intra_agent_index": intra_idx,
            "stream": stream,
            "action": action,
            "summary": summary,
            "ok": bool(ev.get("ok", True)),
            "details": details,
        }
        sort_key = (tick_key, phase_order, aid_int, intra_idx, stream, action, summary)
        rows.append((sort_key, proj))

    rows.sort(key=lambda item: item[0])
    return [item[1] for item in rows]


def compute_canonical_events_hash(events_path: Path) -> tuple[str, int]:
    """Compute SHA-256 hex digest and count over the canonical event projection."""
    canonical = canonicalize_urban_events(events_path)
    raw = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), len(canonical)


def evaluate_run_reproducibility(run_dir: Path) -> dict[str, Any]:
    """Summarize run reproducibility state (REPRODUCIBLE_STRICT | STATISTICAL | NON_REPRODUCIBLE)."""
    reasons: list[str] = []
    manifest_mode = "STATISTICAL"
    manifest_path = run_dir / "init" / "v3_manifest.json"
    if manifest_path.is_file():
        try:
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(m, dict):
                manifest_mode = str(m.get("reproducibility_mode") or "STATISTICAL").upper()
        except (OSError, ValueError):
            pass

    status_path = run_dir / "REPRODUCIBILITY_STATUS.json"
    if status_path.is_file():
        try:
            st = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(st, dict) and not st.get("reproducible", True):
                for r in st.get("reasons") or ["NON_REPRODUCIBLE"]:
                    if str(r) not in reasons:
                        reasons.append(str(r))
        except (OSError, ValueError):
            pass

    conn_tape = run_dir / "connector_tape.jsonl"
    if conn_tape.is_file():
        try:
            for ln in conn_tape.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"TAPE_MISS"' in ln and "CONNECTOR_TAPE_MISS" not in reasons:
                    reasons.append("CONNECTOR_TAPE_MISS")
                    break
        except OSError:
            pass

    events_path = run_dir / "urban_events.jsonl"
    if events_path.is_file():
        try:
            for ln in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"tape_miss"' in ln.lower() and "EVENT_TAPE_MISS" not in reasons:
                    reasons.append("EVENT_TAPE_MISS")
                    break
        except OSError:
            pass

    ev_hash, ev_count = compute_canonical_events_hash(events_path)
    if reasons:
        label = "NON_REPRODUCIBLE"
        reproducible = False
    elif manifest_mode == "REPLAY_STRICT" or os.getenv("AGENTSOCIETY_LLM_REPLAY_MODE", "").lower() == "replay_strict":
        label = "REPRODUCIBLE_STRICT"
        reproducible = True
    else:
        label = "STATISTICAL"
        reproducible = True

    return {
        "reproducible": reproducible,
        "label": label,
        "reproducibility_mode": manifest_mode,
        "reasons": reasons,
        "canonical_events_hash": ev_hash,
        "event_count": ev_count,
    }
