"""Simulation State Stream WebSocket Protocol & Ephemeral Pairing Auth (Phase 4, WI-10, AC-09/AC-10, FND-04)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from sqlmodel import Session, select

from agentsociety2.backend.path_security import resolve_urban_sim_run_dir
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
)
from agentsociety2.backend.services.urban_sim.state_registry import (
    GLOBAL_EVENTS_INDEX,
    load_registered_env_states,
)

PairingRole = Literal["kiosk_readonly", "presenter_remote"]

STREAM_PROTOCOL_VERSION = "urban_state_stream_v1"
DEFAULT_PAIRING_TTL_SECONDS = 900
MAX_PAIRING_TTL_SECONDS = 7200
REMOTE_WRITE_WINDOW_SECONDS = 10.0
REMOTE_WRITE_MAX_COMMANDS = 6


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _iso_utc(dt: datetime) -> str:
    return dt.isoformat()


@dataclass
class PairingTokenRecord:
    token_id: str
    project_id: str
    run_id: str
    role: PairingRole
    pairing_code: str
    label: str
    created_at: float
    expires_at: float
    signature: str
    locked: bool = False
    revoked: bool = False
    active_client_id: str | None = None
    write_timestamps: deque[float] = field(default_factory=lambda: deque(maxlen=32))

    def to_public_dict(self) -> dict[str, Any]:
        now = time.time()
        return {
            "token_id": self.token_id,
            "project_id": self.project_id,
            "run_id": self.run_id,
            "role": self.role,
            "pairing_code": self.pairing_code,
            "label": self.label,
            "created_at": _iso_utc(datetime.fromtimestamp(self.created_at, tz=UTC)),
            "expires_at": _iso_utc(datetime.fromtimestamp(self.expires_at, tz=UTC)),
            "ttl_remaining_seconds": max(0, int(round(self.expires_at - now))),
            "locked": self.locked,
            "revoked": self.revoked,
            "expired": now >= self.expires_at,
        }


class EphemeralPairingTokenManager:
    """Thread-safe HMAC-SHA256 ephemeral pairing token store enforcing TTL, Lock, Revoke & RBAC (FND-04)."""

    def __init__(self, secret_key: bytes | None = None) -> None:
        self._secret = secret_key or secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._records: dict[str, PairingTokenRecord] = {}
        self._by_code: dict[str, str] = {}

    def _sign(self, token_id: str, project_id: str, run_id: str, role: str, exp_int: int) -> str:
        msg = f"{token_id}:{project_id}:{run_id}:{role}:{exp_int}".encode("utf-8")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def issue_token(
        self,
        *,
        project_id: str,
        run_id: str,
        role: PairingRole = "kiosk_readonly",
        ttl_seconds: int = DEFAULT_PAIRING_TTL_SECONDS,
        label: str = "",
    ) -> dict[str, Any]:
        if role not in ("kiosk_readonly", "presenter_remote"):
            raise ValueError(f"Vai trò pairing không hợp lệ: {role}")
        ttl = max(30, min(MAX_PAIRING_TTL_SECONDS, int(ttl_seconds)))
        now = time.time()
        exp = now + ttl
        exp_int = int(exp)
        token_id = f"pair_{uuid.uuid4().hex[:12]}"
        pairing_code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        sig = self._sign(token_id, project_id, run_id, role, exp_int)
        raw_token = f"{token_id}.{exp_int}.{sig}"

        rec = PairingTokenRecord(
            token_id=token_id,
            project_id=project_id,
            run_id=run_id,
            role=role,
            pairing_code=pairing_code,
            label=label.strip() or ("Màn hình Kiosk (Chỉ đọc)" if role == "kiosk_readonly" else "Điều khiển Presenter Remote"),
            created_at=now,
            expires_at=float(exp_int),
            signature=sig,
        )
        with self._lock:
            self._records[token_id] = rec
            self._by_code[pairing_code] = token_id
        out = rec.to_public_dict()
        out["token"] = raw_token
        return out

    def verify_token(
        self,
        raw_token: str,
        *,
        project_id: str,
        run_id: str,
        client_id: str | None = None,
        now_override: float | None = None,
    ) -> tuple[bool, str, PairingTokenRecord | None]:
        """Validate HMAC signature, scope, TTL, revoke, and single-client lock."""
        parts = str(raw_token or "").strip().split(".")
        if len(parts) != 3:
            return False, "INVALID_TOKEN_FORMAT", None
        token_id, exp_str, sig = parts
        try:
            exp_int = int(exp_str)
        except ValueError:
            return False, "INVALID_TOKEN_EXPIRY", None

        now = time.time() if now_override is None else float(now_override)
        with self._lock:
            rec = self._records.get(token_id)
            if rec is None:
                return False, "TOKEN_NOT_FOUND", None
            if rec.project_id != project_id or rec.run_id != run_id:
                return False, "TOKEN_SCOPE_MISMATCH", None
            expected_sig = self._sign(rec.token_id, rec.project_id, rec.run_id, rec.role, exp_int)
            if not hmac.compare_digest(sig, expected_sig) or not hmac.compare_digest(sig, rec.signature):
                return False, "INVALID_SIGNATURE", None
            if rec.revoked:
                return False, "TOKEN_REVOKED", None
            if now >= rec.expires_at:
                return False, "TOKEN_EXPIRED", None
            if rec.locked:
                if client_id is None or (rec.active_client_id and rec.active_client_id != client_id):
                    return False, "TOKEN_LOCKED", None
            if client_id and rec.active_client_id is None:
                rec.active_client_id = client_id
            return True, "OK", rec

    def check_write_permission(
        self,
        rec: PairingTokenRecord | None,
        *,
        now_override: float | None = None,
    ) -> tuple[bool, str]:
        """Enforce RBAC (kiosk_readonly cannot write) + sliding-window rate limit for presenter_remote."""
        if rec is None or rec.role != "presenter_remote":
            return False, "FORBIDDEN_READONLY"
        now = time.time() if now_override is None else float(now_override)
        with self._lock:
            if rec.revoked:
                return False, "TOKEN_REVOKED"
            if now >= rec.expires_at:
                return False, "TOKEN_EXPIRED"
            while rec.write_timestamps and (now - rec.write_timestamps[0]) > REMOTE_WRITE_WINDOW_SECONDS:
                rec.write_timestamps.popleft()
            if len(rec.write_timestamps) >= REMOTE_WRITE_MAX_COMMANDS:
                return False, "RATE_LIMITED"
            rec.write_timestamps.append(now)
            return True, "OK"

    def lock_token(self, token_id: str, locked: bool = True) -> dict[str, Any] | None:
        with self._lock:
            rec = self._records.get(token_id)
            if rec is None:
                return None
            rec.locked = bool(locked)
            return rec.to_public_dict()

    def revoke_token(self, token_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._records.get(token_id)
            if rec is None:
                return None
            rec.revoked = True
            return rec.to_public_dict()

    def list_tokens(self, project_id: str, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = [
                r.to_public_dict()
                for r in self._records.values()
                if r.project_id == project_id and r.run_id == run_id
            ]
        rows.sort(key=lambda x: x["created_at"], reverse=True)
        return rows

    def exchange_pairing_code(
        self,
        *,
        project_id: str,
        run_id: str,
        pairing_code: str,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Exchange a 6-character pairing code for its signed ephemeral token (enforcing TTL/Lock/Revoke)."""
        code = str(pairing_code or "").strip().upper()
        if not code:
            return False, "INVALID_PAIRING_CODE", None
        now = time.time()
        with self._lock:
            token_id = self._by_code.get(code)
            if not token_id:
                return False, "PAIRING_CODE_NOT_FOUND", None
            rec = self._records.get(token_id)
            if rec is None or rec.project_id != project_id or rec.run_id != run_id:
                return False, "TOKEN_SCOPE_MISMATCH", None
            if rec.revoked:
                return False, "TOKEN_REVOKED", None
            if now >= rec.expires_at:
                return False, "TOKEN_EXPIRED", None
            if rec.locked:
                return False, "TOKEN_LOCKED", None
            out = rec.to_public_dict()
            out["token"] = f"{rec.token_id}.{int(rec.expires_at)}.{rec.signature}"
            return True, "OK", out


GLOBAL_PAIRING_MANAGER = EphemeralPairingTokenManager()


class ShowroomBroadcastHub:
    """Thread-safe async Pub/Sub hub pushing Presenter Remote directives & Live-Shock VFX to all Kiosk WebSockets."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[tuple[str, str], list[tuple[Any, Any]]] = {}

    def subscribe(self, project_id: str, run_id: str, loop: Any, queue: Any) -> None:
        key = (project_id, run_id)
        with self._lock:
            self._subscribers.setdefault(key, []).append((loop, queue))

    def unsubscribe(self, project_id: str, run_id: str, queue: Any) -> None:
        key = (project_id, run_id)
        with self._lock:
            subs = self._subscribers.get(key)
            if not subs:
                return
            self._subscribers[key] = [(lp, q) for (lp, q) in subs if q is not queue]
            if not self._subscribers[key]:
                self._subscribers.pop(key, None)

    def broadcast(self, project_id: str, run_id: str, message: dict[str, Any]) -> int:
        key = (project_id, run_id)
        with self._lock:
            subs = list(self._subscribers.get(key) or [])
        delivered = 0
        for lp, q in subs:
            try:
                lp.call_soon_threadsafe(q.put_nowait, message)
                delivered += 1
            except Exception:
                continue
        return delivered


GLOBAL_SHOWROOM_HUB = ShowroomBroadcastHub()


class BoundedFrameQueue:
    """Backpressure-safe bounded frame queue that drops stale intermediate deltas while preserving coherence."""

    def __init__(self, maxlen: int = 4) -> None:
        self._buf: deque[dict[str, Any]] = deque(maxlen=max(1, int(maxlen)))
        self.dropped_count: int = 0

    def push(self, frame: dict[str, Any]) -> None:
        if len(self._buf) >= (self._buf.maxlen or 4):
            self._buf.popleft()
            self.dropped_count += 1
        self._buf.append(frame)

    def pop(self) -> dict[str, Any] | None:
        if not self._buf:
            return None
        return self._buf.popleft()

    def __len__(self) -> int:
        return len(self._buf)


def derive_vfx_hints(
    world_events: dict[str, Any] | None,
    physical_assets: dict[str, Any] | None,
    zone_centers: dict[str, tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Derive deterministic 2.5D/3D volumetric VFX hints from active world events and live physical assets (<= 200ms trigger)."""
    hints: list[dict[str, Any]] = []
    zc = zone_centers or {}

    we = world_events or {}
    raw_active = we.get("active_events") or []
    active_events = list(raw_active.values()) if isinstance(raw_active, dict) else (raw_active if isinstance(raw_active, list) else [])
    for ev in active_events:
        if not isinstance(ev, dict):
            continue
        tkey = str(ev.get("template_key") or "").lower()
        name = str(ev.get("name") or tkey)
        sev = float(ev.get("severity") or 0.7)
        tzones = ev.get("target_zones") or []
        if "flood" in tkey or "ngập" in name.lower() or "mưa" in name.lower() or "storm" in tkey:
            vfx_kind = "flood"
        elif "fire" in tkey or "cháy" in name.lower() or "gas" in tkey or "explosion" in tkey:
            vfx_kind = "fire"
        elif "power" in tkey or "outage" in tkey or "mất điện" in name.lower() or "nước" in name.lower():
            vfx_kind = "power_water_outage"
        elif "heat" in tkey or "nắng" in name.lower():
            vfx_kind = "heatwave"
        else:
            vfx_kind = "hazard_alert"

        for zk in tzones or ["LOBBY_MAIN"]:
            cx, cy = zc.get(str(zk), (50.0, 50.0))
            hints.append(
                {
                    "id": f"ev:{ev.get('event_id', tkey)}:{zk}",
                    "kind": vfx_kind,
                    "zone_key": str(zk),
                    "x_pct": round(cx, 2),
                    "y_pct": round(cy, 2),
                    "severity": round(max(0.1, min(1.0, sev)), 2),
                    "label": name,
                    "phase": str(ev.get("current_phase") or "active"),
                }
            )

    pa = physical_assets or {}
    assets_map = pa.get("assets") or {}
    if isinstance(assets_map, dict):
        for acode, adata in assets_map.items():
            if not isinstance(adata, dict):
                continue
            st = str(adata.get("status") or "AVAILABLE").upper()
            x_pct = float(adata.get("x_pct") or 50.0)
            y_pct = float(adata.get("y_pct") or 50.0)
            zk = str(adata.get("zone_key") or "")
            if st == "BROKEN":
                hints.append(
                    {
                        "id": f"asset:broken:{acode}",
                        "kind": "broken_asset",
                        "asset_code": str(acode),
                        "zone_key": zk,
                        "x_pct": round(x_pct, 2),
                        "y_pct": round(y_pct, 2),
                        "severity": 0.95,
                        "label": f"Hỏng: {adata.get('name') or acode}",
                        "phase": "broken",
                    }
                )
            elif st == "UNDER_REPAIR":
                hints.append(
                    {
                        "id": f"asset:repair:{acode}",
                        "kind": "under_repair_asset",
                        "asset_code": str(acode),
                        "zone_key": zk,
                        "x_pct": round(x_pct, 2),
                        "y_pct": round(y_pct, 2),
                        "severity": 0.55,
                        "label": f"Đang sửa: {adata.get('name') or acode}",
                        "phase": "repair",
                    }
                )
            queue_list = adata.get("queue") or []
            if isinstance(queue_list, list) and len(queue_list) >= 2:
                hints.append(
                    {
                        "id": f"asset:queue:{acode}",
                        "kind": "congestion_queue",
                        "asset_code": str(acode),
                        "zone_key": zk,
                        "x_pct": round(x_pct, 2),
                        "y_pct": round(y_pct, 2),
                        "severity": round(min(1.0, len(queue_list) / 5.0), 2),
                        "label": f"Ùn tắc ({len(queue_list)} người): {adata.get('name') or acode}",
                        "phase": "congested",
                    }
                )

    return hints


def build_state_stream_snapshot(
    session: Session,
    workspace: Path,
    project_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Build a standardized Simulation State Stream snapshot frame (10-20Hz WebSocket protocol)."""
    proj = session.get(UrbanSimProject, project_id)
    run = session.get(UrbanSimRun, run_id)
    if proj is None or run is None or run.project_id != project_id:
        raise ValueError(f"Không tìm thấy lượt chạy '{run_id}' thuộc dự án '{project_id}'.")

    zones = session.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)).all()
    z_centers: dict[str, tuple[float, float]] = {
        z.zone_key: (float(z.center_x_pct), float(z.center_y_pct)) for z in zones
    }

    raw_run_dir = Path(run.run_dir)
    candidate_run_dir = raw_run_dir if raw_run_dir.is_absolute() else (workspace / raw_run_dir)
    run_dir = resolve_urban_sim_run_dir(workspace, str(candidate_run_dir))
    env_states = load_registered_env_states(run_dir)
    events_snap = GLOBAL_EVENTS_INDEX.snapshot(
        run_dir / "urban_events.jsonl",
        z_centers=z_centers,
    )

    world_events = env_states.get("WorldEventEnv") or {
        "active_events": [],
        "zone_hazards": {},
        "blocked_zones": [],
        "closed_checkpoints": [],
    }
    physical_assets = env_states.get("PhysicalAssetEnv") or {
        "step_idx": int(run.step_count or 0),
        "assets": {},
        "vehicles": {},
        "agent_inventory": {},
        "agent_vehicles": {},
        "agent_queue_waits": {},
    }
    spatial = env_states.get("UrbanSpatialEnv") or {}
    agent_positions = spatial.get("agent_positions") or {}
    human_state = env_states.get("HumanStateEnv") or {}
    human_agents = human_state.get("agents") or {}

    agents_compact: dict[str, dict[str, Any]] = {}
    all_aids = set(str(k) for k in agent_positions.keys()) | set(str(k) for k in human_agents.keys())
    for aid_str in sorted(all_aids, key=lambda s: int(s) if s.isdigit() else 0):
        pos = agent_positions.get(aid_str) or {}
        hs = human_agents.get(aid_str) or {}
        agents_compact[aid_str] = {
            "zone_key": pos.get("zone_key") or "",
            "x_pct": round(float(pos.get("x_pct") or 50.0), 2),
            "y_pct": round(float(pos.get("y_pct") or 50.0), 2),
            "floor": int(pos.get("floor") or 0),
            "life_state": hs.get("life_state") or "normal",
            "stress": round(float(hs.get("stress") or 0.0), 3),
            "inventory": (physical_assets.get("agent_inventory") or {}).get(aid_str, []),
            "vehicle": (physical_assets.get("agent_vehicles") or {}).get(aid_str),
            "queue_wait": (physical_assets.get("agent_queue_waits") or {}).get(aid_str),
        }

    vfx_hints = derive_vfx_hints(world_events, physical_assets, z_centers)

    raw_we_active = world_events.get("active_events") or []
    norm_we_active = (
        list(raw_we_active.values())
        if isinstance(raw_we_active, dict)
        else (raw_we_active if isinstance(raw_we_active, list) else [])
    )
    return {
        "protocol": STREAM_PROTOCOL_VERSION,
        "type": "snapshot",
        "project_id": project_id,
        "run_id": run_id,
        "seq": int(events_snap.get("latest_seq") or 0),
        "step_idx": int(run.step_count or 0),
        "run_status": str(run.status or "unknown"),
        "server_ts_ms": int(time.time() * 1000),
        "stream_counts": events_snap.get("stream_counts") or {},
        "agents": agents_compact,
        "assets": physical_assets.get("assets") or {},
        "vehicles": physical_assets.get("vehicles") or {},
        "world_events": {
            "active_events": norm_we_active,
            "zone_hazards": world_events.get("zone_hazards") or {},
            "blocked_zones": world_events.get("blocked_zones") or [],
            "closed_checkpoints": world_events.get("closed_checkpoints") or [],
        },
        "recent_comm_arcs": (events_snap.get("recent_comm_arcs") or [])[:12],
        "vfx_hints": vfx_hints,
    }


def compute_state_delta(
    prev_frame: dict[str, Any],
    curr_frame: dict[str, Any],
) -> dict[str, Any] | None:
    """Compute minimal O(Delta) state frame between two consecutive snapshots; returns None if unchanged."""
    changed_agents = {
        k: v for k, v in (curr_frame.get("agents") or {}).items() if (prev_frame.get("agents") or {}).get(k) != v
    }
    changed_assets = {
        k: v for k, v in (curr_frame.get("assets") or {}).items() if (prev_frame.get("assets") or {}).get(k) != v
    }
    changed_vehicles = {
        k: v for k, v in (curr_frame.get("vehicles") or {}).items() if (prev_frame.get("vehicles") or {}).get(k) != v
    }
    we_changed = prev_frame.get("world_events") != curr_frame.get("world_events")
    vfx_changed = prev_frame.get("vfx_hints") != curr_frame.get("vfx_hints")
    status_changed = (
        prev_frame.get("seq") != curr_frame.get("seq")
        or prev_frame.get("step_idx") != curr_frame.get("step_idx")
        or prev_frame.get("run_status") != curr_frame.get("run_status")
    )

    if not (changed_agents or changed_assets or changed_vehicles or we_changed or vfx_changed or status_changed):
        return None

    delta: dict[str, Any] = {
        "protocol": STREAM_PROTOCOL_VERSION,
        "type": "delta",
        "project_id": curr_frame.get("project_id"),
        "run_id": curr_frame.get("run_id"),
        "seq": curr_frame.get("seq"),
        "step_idx": curr_frame.get("step_idx"),
        "run_status": curr_frame.get("run_status"),
        "server_ts_ms": curr_frame.get("server_ts_ms"),
    }
    if changed_agents:
        delta["agents"] = changed_agents
    if changed_assets:
        delta["assets"] = changed_assets
    if changed_vehicles:
        delta["vehicles"] = changed_vehicles
    if we_changed:
        delta["world_events"] = curr_frame.get("world_events")
    if vfx_changed:
        delta["vfx_hints"] = curr_frame.get("vfx_hints")
    return delta
