"""Record/Replay/Frozen connector tape and time-aware Feed resolver."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

from agentsociety2.backend.services.urban_sim.connectors.mapping import redact_secrets


def compute_request_hash(
    *,
    connector_key: str,
    op_name: str,
    method: str,
    url: str,
    params: dict[str, Any] | None = None,
    body: Any = None,
) -> str:
    """Tính khóa băm tất định của yêu cầu (KHÔNG gồm secret hay timestamp wall)."""
    canonical = json.dumps(
        {
            "connector_key": str(connector_key),
            "op_name": str(op_name),
            "method": str(method).upper(),
            "url": str(url),
            "params": params or {},
            "body": body,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def mark_non_reproducible(run_dir: Path | None, reason: str, request_hash: str) -> None:
    """Ghi cờ ``NON_REPRODUCIBLE`` vào thư mục Run khi chế độ strict replay gặp ``TAPE_MISS``."""
    if run_dir is None:
        return
    flag_path = Path(run_dir) / "reproducibility_flags.json"
    existing: dict[str, Any] = {"status": "REPRODUCIBLE", "misses": []}
    if flag_path.is_file():
        try:
            loaded = json.loads(flag_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            pass
    misses = list(existing.get("misses") or [])
    misses.append(
        {
            "reason": reason,
            "request_hash": request_hash,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
    )
    existing["status"] = "NON_REPRODUCIBLE"
    existing["misses"] = misses[-50:]
    flag_path.parent.mkdir(parents=True, exist_ok=True)
    flag_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


class ConnectorTape:
    """Băng ghi/phát lại kết quả gọi kênh ngoài ``connector_tape.jsonl`` theo từng Run."""

    def __init__(self, tape_path: Path | None) -> None:
        self._path = Path(tape_path) if tape_path else None
        self._lock = asyncio.Lock()
        self._entries_by_hash: dict[str, list[dict[str, Any]]] = {}
        self._replay_cursor: dict[str, int] = {}
        if self._path and self._path.is_file():
            self._load()

    def _load(self) -> None:
        if not self._path or not self._path.is_file():
            return
        try:
            for line in self._path.read_text(encoding="utf-8").splitlines():
                raw = line.strip()
                if not raw:
                    continue
                item = json.loads(raw)
                if isinstance(item, dict) and item.get("request_hash"):
                    self._entries_by_hash.setdefault(str(item["request_hash"]), []).append(item)
        except (OSError, ValueError):
            pass

    def lookup(self, request_hash: str, current_tick: int | None = None) -> dict[str, Any] | None:
        """Tìm bản ghi replay phù hợp trong tape (ưu tiên đúng ``delivered_tick`` nếu có)."""
        bucket = self._entries_by_hash.get(request_hash)
        if not bucket:
            return None
        if current_tick is not None:
            for idx, entry in enumerate(bucket):
                if entry.get("delivered_tick") == current_tick:
                    self._replay_cursor[request_hash] = idx + 1
                    return entry
        cursor = self._replay_cursor.get(request_hash, 0)
        if cursor < len(bucket):
            entry = bucket[cursor]
            self._replay_cursor[request_hash] = cursor + 1
            return entry
        return bucket[-1]

    async def record(
        self,
        *,
        request_hash: str,
        connector_key: str,
        op_name: str,
        response_payload: Any,
        status_code: int = 200,
        delivered_tick: int | None = None,
        as_of: str | None = None,
        secrets: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Ghi bản ghi đã redact secret vào ``connector_tape.jsonl`` kèm ``delivered_tick`` & ``as_of``."""
        entry = {
            "request_hash": request_hash,
            "connector_key": connector_key,
            "op_name": op_name,
            "status_code": int(status_code),
            "delivered_tick": delivered_tick,
            "as_of": as_of or datetime.now(UTC).isoformat(),
            "recorded_at": datetime.now(UTC).isoformat(),
            "response": redact_secrets(response_payload, secrets),
        }
        async with self._lock:
            self._entries_by_hash.setdefault(request_hash, []).append(entry)
            if self._path is not None:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                line = json.dumps(entry, ensure_ascii=False) + "\n"
                await asyncio.to_thread(self._append_line, line)
        return entry

    def _append_line(self, line: str) -> None:
        assert self._path is not None
        with open(self._path, "a", encoding="utf-8") as fh:
            fh.write(line)


def _parse_iso_dt(raw: str | None) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return None


async def resolve_feed_payload(
    *,
    connector_key: str,
    feed_config: dict[str, Any] | None,
    sim_time_iso: str,
    snapshot_store: dict[str, Any],
    live_fetcher: Callable[[], Awaitable[Any]] | None = None,
) -> dict[str, Any]:
    """Đọc Feed theo ``DEC-V3-14`` (``snapshot`` | ``historical_series`` | ``live``) luôn kèm ``as_of``."""
    cfg = dict(feed_config or {})
    mode = str(cfg.get("mode") or "snapshot").strip().lower()
    sim_now = _parse_iso_dt(sim_time_iso)

    if mode == "snapshot":
        if connector_key not in snapshot_store:
            raw = cfg.get("snapshot_data")
            if raw is None and live_fetcher is not None:
                raw = await live_fetcher()
            payload = dict(raw) if isinstance(raw, dict) else ({"items": raw} if raw is not None else {})
            if not payload.get("as_of"):
                payload["as_of"] = sim_time_iso or datetime.now(UTC).isoformat()
            snapshot_store[connector_key] = payload
        return dict(snapshot_store[connector_key])

    if mode == "historical_series":
        series = [item for item in (cfg.get("historical_series") or []) if isinstance(item, dict)]
        chosen: dict[str, Any] | None = None
        best_dt: datetime | None = None
        for item in series:
            ts_str = str(item.get("sim_time_iso") or item.get("as_of") or "").strip()
            item_dt = _parse_iso_dt(ts_str)
            if sim_now is not None and item_dt is not None:
                if item_dt <= sim_now and (best_dt is None or item_dt >= best_dt):
                    best_dt = item_dt
                    chosen = item
            elif chosen is None:
                chosen = item
        if chosen is None and series:
            chosen = series[0]
        payload = dict(chosen.get("data") if isinstance(chosen, dict) and isinstance(chosen.get("data"), dict) else (chosen or {}))
        payload["as_of"] = (
            payload.get("as_of")
            or (chosen.get("as_of") or chosen.get("sim_time_iso") if isinstance(chosen, dict) else None)
            or sim_time_iso
        )
        return payload

    # live
    if live_fetcher is not None:
        raw = await live_fetcher()
        payload = dict(raw) if isinstance(raw, dict) else {"value": raw}
    else:
        raw = cfg.get("snapshot_data") or {}
        payload = dict(raw) if isinstance(raw, dict) else {"value": raw}
    if not payload.get("as_of"):
        payload["as_of"] = sim_time_iso or datetime.now(UTC).isoformat()
    return payload
