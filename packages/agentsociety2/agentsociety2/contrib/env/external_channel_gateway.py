"""Unified ExternalChannelGatewayEnv serving declarative REST, MCP, FEED & Atlas Preset connectors."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, ClassVar
from urllib.parse import urlparse

import httpx
from pydantic import Field

from agentsociety2.backend.services.urban_sim.connectors.http_client import (
    execute_connector_http,
)
from agentsociety2.backend.services.urban_sim.connectors.mapping import (
    map_response_deterministic,
    redact_secrets,
    render_request_spec,
)
from agentsociety2.backend.services.urban_sim.connectors.mcp_client import (
    mcp_call_tool,
    mcp_list_tools,
    verify_mcp_manifest,
)
from agentsociety2.backend.services.urban_sim.connectors.models import (
    ConnectorOperationSpec,
    ConnectorRuntimeSpec,
    persona_matches_access_selector,
)
from agentsociety2.backend.services.urban_sim.connectors.tape import (
    ConnectorTape,
    compute_request_hash,
    mark_non_reproducible,
    resolve_feed_payload,
)
from agentsociety2.backend.services.urban_sim.connectors.translator import (
    TranslatorCache,
    async_translate_mapped_response,
)
from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    check_life_state_gate as _check_life_state_gate,
    effective_caller_agent_id,
    make_vault_accessor,
)
from agentsociety2.contrib.env.evidence_atlas_support import naturalize_support_question
from agentsociety2.env import EnvBase, tool
from agentsociety2.logger import get_logger
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

logger = get_logger()
_STATE_REL = "state/external_channel_gateway.json"
_MAX_ATTACHMENT_BYTES = 1_500_000
_MIN_READY_SCREENSHOT_BYTES = 18_000
_DEFAULT_PENDING_TTL_SIM_SEC = 1800


def _normalize_route(url_or_path: str | None) -> str:
    raw = str(url_or_path or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = (parsed.path if (parsed.scheme or parsed.netloc) else raw.split("?", 1)[0]).strip()
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _sim_hour_bucket(sim_time: datetime | None) -> str:
    if sim_time is None:
        return "tick_default"
    return sim_time.strftime("%Y-%m-%dT%H")


def _record_tainted_untrusted(
    run_dir: Path | None,
    *,
    agent_id: int,
    connector_key: str,
    text: str,
    step: int,
) -> None:
    """Lưu nội dung từ kênh UNTRUSTED vào ``state/tainted_untrusted.json`` để Taint Tracking chặn bơm sang QLTN."""
    if run_dir is None:
        return
    clean = str(text or "").strip()
    if not clean:
        return
    path = Path(run_dir) / "agents" / f"agent_{int(agent_id):04d}" / "state" / "tainted_untrusted.json"
    existing: dict[str, Any] = {"step": step, "entries": []}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            pass
    entries = list(existing.get("entries") or [])
    entries.append(
        {
            "connector_key": connector_key,
            "step": int(step),
            "text": clean[:4000],
            "recorded_at": datetime.now(UTC).isoformat(),
        }
    )
    atomic_write_text(
        path,
        json.dumps({"step": int(step), "entries": entries[-20:]}, ensure_ascii=False, indent=2),
    )


def _debit_wallet_sync(
    run_dir: Path | None,
    *,
    agent_id: int,
    amount_vnd: float,
    description: str,
) -> dict[str, Any]:
    """Kiểm tra và trừ tiền trực tiếp vào ``state/household_economy.json`` cho giao dịch qua Connector."""
    if amount_vnd <= 0:
        return {"ok": True, "debited_vnd": 0}
    if run_dir is None:
        return {"ok": True, "debited_vnd": round(amount_vnd, 2)}
    econ_path = Path(run_dir) / "state" / "household_economy.json"
    if not econ_path.is_file():
        return {"ok": True, "debited_vnd": round(amount_vnd, 2)}

    try:
        state = json.loads(econ_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": True, "debited_vnd": round(amount_vnd, 2)}
    if not isinstance(state, dict):
        return {"ok": True, "debited_vnd": round(amount_vnd, 2)}

    hh_map = state.get("households") or {}
    target_hh_id = None
    for hh_id, hh_data in hh_map.items():
        if isinstance(hh_data, dict):
            mids = [int(x) for x in (hh_data.get("member_agent_ids") or [])]
            if int(agent_id) in mids:
                target_hh_id = hh_id
                break
    if target_hh_id is None:
        return {"ok": True, "debited_vnd": round(amount_vnd, 2)}

    hh = hh_map[target_hh_id]
    bal = float(hh.get("wallet_balance_vnd", 0.0) or 0.0)
    limit = float(hh.get("credit_limit_vnd", 0.0) or 0.0)
    if (bal - amount_vnd) < -limit:
        return {
            "ok": False,
            "code": "INSUFFICIENT_FUNDS",
            "balance_vnd": bal,
            "credit_limit_vnd": limit,
            "requested_vnd": amount_vnd,
            "error": (
                f"INSUFFICIENT_FUNDS: Số dư ví {bal:,.0f}đ (hạn mức -{limit:,.0f}đ) không đủ chi trả {amount_vnd:,.0f}đ."
            ),
        }

    new_bal = round(bal - amount_vnd, 2)
    hh["wallet_balance_vnd"] = new_bal
    hh["total_spent_vnd"] = round(float(hh.get("total_spent_vnd", 0.0) or 0.0) + amount_vnd, 2)
    txns = list(state.get("transactions") or [])
    txns.append(
        {
            "tx_id": f"TX-CONN-{len(txns) + 1:05d}",
            "agent_id": int(agent_id),
            "household_id": target_hh_id,
            "kind": "CONNECTOR_PURCHASE",
            "amount_vnd": -round(amount_vnd, 2),
            "balance_after_vnd": new_bal,
            "description": description[:140],
        }
    )
    state["transactions"] = txns[-200:]
    atomic_write_text(econ_path, json.dumps(state, ensure_ascii=False, indent=2))
    return {"ok": True, "debited_vnd": round(amount_vnd, 2), "balance_after_vnd": new_bal, "household_id": target_hh_id}


def _check_wallet_funds(run_dir: Path | None, *, agent_id: int, amount_vnd: float) -> dict[str, Any]:
    if amount_vnd <= 0 or run_dir is None:
        return {"ok": True}
    econ_path = Path(run_dir) / "state" / "household_economy.json"
    if not econ_path.is_file():
        return {"ok": True}
    try:
        state = json.loads(econ_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": True}
    hh_map = state.get("households") or {}
    for hh_data in hh_map.values():
        if isinstance(hh_data, dict) and int(agent_id) in [int(x) for x in (hh_data.get("member_agent_ids") or [])]:
            bal = float(hh_data.get("wallet_balance_vnd", 0.0) or 0.0)
            limit = float(hh_data.get("credit_limit_vnd", 0.0) or 0.0)
            if (bal - amount_vnd) < -limit:
                return {
                    "ok": False,
                    "code": "INSUFFICIENT_FUNDS",
                    "balance_vnd": bal,
                    "credit_limit_vnd": limit,
                    "error": f"INSUFFICIENT_FUNDS: Số dư {bal:,.0f}đ không đủ thanh toán {amount_vnd:,.0f}đ.",
                }
            return {"ok": True}
    return {"ok": True}


class ExternalChannelGatewayEnv(EnvBase):
    """Cổng giao tiếp thống nhất mọi kênh kết nối bên ngoài (REST / MCP / FEED / Atlas Preset)."""

    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {"observe_channels", "get_channel_history", "poll_channel_ticket"}
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_channel_calls", "INTEGER"),
        ColumnDef("last_channel_key", "TEXT"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_channel_calls", "INTEGER"),
        ColumnDef("disabled_connectors_count", "INTEGER"),
        ColumnDef("rate_limited_retries", "INTEGER"),
    ]

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Cổng kết nối các kênh dịch vụ & dữ liệu bên ngoài theo cấu hình quản trị "
            "(CSKH, tra cứu tài liệu RagFlow, MCP tools, bản tin thị trường, mua sắm trực tuyến)."
        )

    @classmethod
    def skill_dirs(cls) -> list:
        return []

    def __init__(
        self,
        connectors: list[dict[str, Any]] | None = None,
        personas: list[dict[str, Any]] | None = None,
        secrets_vault_path: str | None = None,
        screenshots_dir: str | None = None,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        client_factory: Any = None,
        llm_translator: Any = None,
    ) -> None:
        super().__init__()
        self._specs: dict[str, ConnectorRuntimeSpec] = {}
        for raw_conn in (connectors or []):
            if not isinstance(raw_conn, dict):
                continue
            spec = ConnectorRuntimeSpec.model_validate(raw_conn)
            if spec.enabled:
                self._specs[spec.connector_key] = spec

        self._personas: dict[int, dict[str, Any]] = {}
        for item in (personas or []):
            if not isinstance(item, dict):
                continue
            aid = item.get("agent_id", item.get("id"))
            if aid is not None:
                self._personas[int(aid)] = dict(item)

        self._vault_accessor = make_vault_accessor(secrets_vault_path)
        self._screenshots_dir = Path(screenshots_dir).resolve() if screenshots_dir else None
        self._events_log_path = events_log_path
        self._run_dir = Path(run_dir).resolve() if run_dir else (Path(events_log_path).resolve().parent if events_log_path else None)
        self._client_factory = client_factory
        self._llm_translator = llm_translator

        self._tape = ConnectorTape(
            (self._run_dir / "connector_tape.jsonl") if self._run_dir else None
        )
        self._translator_cache = TranslatorCache()
        self._rate_locks: dict[str, asyncio.Lock] = {}
        self._request_timestamps: dict[str, deque[float]] = defaultdict(deque)
        self._inflight_sems: dict[str, asyncio.Semaphore] = {}
        self._agent_locks: dict[int, asyncio.Lock] = {}
        self._mcp_verified_in_tick: set[str] = set()
        self._bg_tasks: set[asyncio.Task[Any]] = set()

        self._sessions: dict[str, dict[int, str]] = defaultdict(dict)
        self._history: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._unread_replies: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self._pending_tickets: dict[str, dict[str, Any]] = {}
        self._disabled_connectors: dict[str, dict[str, Any]] = {}
        self._calls_per_sim_hour: dict[str, dict[str, int]] = defaultdict(dict)
        self._writes_per_sim_hour: dict[str, dict[str, int]] = defaultdict(dict)
        self._feed_snapshots: dict[str, Any] = {}
        self._total_calls_by_agent: dict[int, int] = defaultdict(int)
        self._last_channel_by_agent: dict[int, str] = {}
        self._rate_limit_retries = 0
        self._next_ticket_id = 1
        self._step_counter = 0

    @property
    def support_routing_tool(self) -> str | None:
        for spec in self._specs.values():
            if spec.connector_type == "ATLAS_PRESET":
                return "call_channel"
        return None

    @property
    def support_routing_hint(self) -> str:
        atlas_keys = [s.connector_key for s in self._specs.values() if s.connector_type == "ATLAS_PRESET"]
        if not atlas_keys:
            return ""
        ckey = atlas_keys[0]
        return (
            f"\n5. **CRITICAL SUPPORT & RATING ROUTING**: Whenever `<instruction>` asks to consult support "
            f"or when `attach_screenshot=True` / `support_request=True` is present, you MUST invoke "
            f"`call_channel(connector_key='{ckey}', operation='ask_support', args={{'question': ..., 'current_url': ...}}, attach_screenshot=True)` "
            f"— NEVER replace it with web clicking or resident messaging tools. Keep `question` in natural Vietnamese wording. "
            f"Whenever `<instruction>` asks to rate/evaluate a support reply, invoke "
            f"`call_channel(connector_key='{ckey}', operation='rate_answer', args={{'message_id': ..., 'vote': 'LIKE'|'DISLIKE', 'reason': ..., 'category': ...}})`."
        )

    def _agent_lock(self, aid: int) -> asyncio.Lock:
        if aid not in self._agent_locks:
            self._agent_locks[aid] = asyncio.Lock()
        return self._agent_locks[aid]

    def _agent_meta(self, aid: int) -> tuple[str, str]:
        p = self._personas.get(aid, {})
        return str(p.get("full_name") or f"Agent-{aid}"), str(p.get("role_title") or p.get("role") or "")

    def _secret_for(self, spec: ConnectorRuntimeSpec) -> str:
        vault = self._vault_accessor()
        conns_sec = vault.get("connectors") or {}
        if spec.connector_key in conns_sec and isinstance(conns_sec[spec.connector_key], dict):
            sec = str(conns_sec[spec.connector_key].get("auth_secret") or "").strip()
            if sec:
                return sec
        if spec.connector_type == "ATLAS_PRESET":
            atlas_sec = vault.get("atlas") or {}
            return str(atlas_sec.get("atlas_api_key") or "").strip()
        return ""

    def _all_secrets(self) -> list[str]:
        vault = self._vault_accessor()
        out: list[str] = []
        conns_sec = vault.get("connectors") or {}
        if isinstance(conns_sec, dict):
            for v in conns_sec.values():
                if isinstance(v, dict) and v.get("auth_secret"):
                    out.append(str(v["auth_secret"]))
        atlas_sec = vault.get("atlas") or {}
        if isinstance(atlas_sec, dict) and atlas_sec.get("atlas_api_key"):
            out.append(str(atlas_sec["atlas_api_key"]))
        return [s for s in out if len(s) >= 4]

    async def _acquire_rate_slot(self, spec: ConnectorRuntimeSpec) -> None:
        ckey = spec.connector_key
        if ckey not in self._rate_locks:
            self._rate_locks[ckey] = asyncio.Lock()
        quota = max(1, int(spec.quota_per_min or 25))
        while True:
            async with self._rate_locks[ckey]:
                now = time.monotonic()
                q = self._request_timestamps[ckey]
                while q and (now - q[0]) >= 60.0:
                    q.popleft()
                if len(q) < quota:
                    q.append(now)
                    return
                wait_sec = max(0.2, 60.1 - (now - q[0]))
            await asyncio.sleep(min(wait_sec, 10.0))

    def _inflight_sem(self, spec: ConnectorRuntimeSpec) -> asyncio.Semaphore:
        ckey = spec.connector_key
        if ckey not in self._inflight_sems:
            self._inflight_sems[ckey] = asyncio.Semaphore(max(1, min(16, int(spec.max_concurrency or 3))))
        return self._inflight_sems[ckey]

    def _build_latest_screenshot_attachment(self, aid: int, route_hint: str | None) -> list[dict[str, Any]]:
        if self._screenshots_dir is None:
            return []
        latest = self._screenshots_dir / f"agent_{aid}_latest.jpg"
        if not latest.is_file():
            return []
        meta_path = self._screenshots_dir / f"agent_{aid}_latest.meta.json"
        meta_verified_ready = False
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = None
            if not isinstance(meta, dict):
                return []
            if str(meta.get("capture_status") or "").upper() != "READY":
                return []
            if route_hint:
                norm_hint = _normalize_route(route_hint)
                norm_img = _normalize_route(meta.get("latest_image_route_path") or meta.get("latest_image_url"))
                if norm_img and norm_hint and norm_hint != norm_img:
                    return []
            meta_verified_ready = True

        raw = latest.read_bytes()
        if len(raw) == 0 or len(raw) > _MAX_ATTACHMENT_BYTES:
            return []
        if not meta_verified_ready and len(raw) < _MIN_READY_SCREENSHOT_BYTES:
            return []
        data_url = f"data:image/jpeg;base64,{base64.b64encode(raw).decode('ascii')}"
        if len(data_url) > 2_500_000:
            return []
        return [
            {
                "attachment_id": f"att_agent_{aid}",
                "file_name": latest.name,
                "mime_type": "image/jpeg",
                "size_bytes": len(raw),
                "data_url_preview": data_url,
                "step_order": 1,
                "observed_route_hint": route_hint,
            }
        ]

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        atomic_write_text(
            self._workspace_root / _STATE_REL,
            json.dumps(
                {
                    "sessions": {ck: {str(k): v for k, v in amap.items()} for ck, amap in self._sessions.items()},
                    "history": {str(k): v[-15:] for k, v in self._history.items()},
                    "unread_replies": {str(k): v[-15:] for k, v in self._unread_replies.items()},
                    "pending_tickets": self._pending_tickets,
                    "disabled_connectors": self._disabled_connectors,
                    "calls_per_sim_hour": self._calls_per_sim_hour,
                    "writes_per_sim_hour": self._writes_per_sim_hour,
                    "feed_snapshots": self._feed_snapshots,
                    "total_calls_by_agent": {str(k): v for k, v in self._total_calls_by_agent.items()},
                    "last_channel_by_agent": {str(k): v for k, v in self._last_channel_by_agent.items()},
                    "rate_limit_retries": self._rate_limit_retries,
                    "next_ticket_id": self._next_ticket_id,
                    "step_counter": self._step_counter,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )

    async def restore(self, workspace_path) -> bool:
        self._bind_workspace(workspace_path)
        state_path = self._workspace_root / _STATE_REL
        if not state_path.is_file():
            return False
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self._sessions = defaultdict(
            dict,
            {ck: {int(k): str(v) for k, v in (amap or {}).items()} for ck, amap in (state.get("sessions") or {}).items()},
        )
        self._history = defaultdict(
            list, {int(k): list(v) for k, v in (state.get("history") or {}).items()}
        )
        self._unread_replies = defaultdict(
            list, {int(k): list(v) for k, v in (state.get("unread_replies") or {}).items()}
        )
        self._disabled_connectors = dict(state.get("disabled_connectors") or {})
        self._calls_per_sim_hour = defaultdict(
            dict, {k: dict(v) for k, v in (state.get("calls_per_sim_hour") or {}).items()}
        )
        self._writes_per_sim_hour = defaultdict(
            dict, {k: dict(v) for k, v in (state.get("writes_per_sim_hour") or {}).items()}
        )
        self._feed_snapshots = dict(state.get("feed_snapshots") or {})
        self._total_calls_by_agent = defaultdict(
            int, {int(k): int(v) for k, v in (state.get("total_calls_by_agent") or {}).items()}
        )
        self._last_channel_by_agent = {int(k): str(v) for k, v in (state.get("last_channel_by_agent") or {}).items()}
        self._rate_limit_retries = int(state.get("rate_limit_retries") or 0)
        self._next_ticket_id = max(1, int(state.get("next_ticket_id") or 1))
        self._step_counter = int(state.get("step_counter") or 0)

        # Quy tắc khôi phục ticket còn treo khi resume (QA-V3-08 / PARTIAL 08)
        raw_pending = dict(state.get("pending_tickets") or {})
        restored_pending: dict[str, dict[str, Any]] = {}
        now_sim = self.t
        for tid, tmeta in raw_pending.items():
            if not isinstance(tmeta, dict):
                continue
            aid = int(tmeta.get("agent_id", 0))
            op_mode = str(tmeta.get("op_mode") or "READ").upper()
            ttl_sec = int(tmeta.get("ttl_sim_seconds") or _DEFAULT_PENDING_TTL_SIM_SEC)
            expired = False
            created_iso = str(tmeta.get("created_sim_time") or "")
            if created_iso and now_sim is not None:
                try:
                    cdt = datetime.fromisoformat(created_iso)
                    if (now_sim - cdt) > timedelta(seconds=ttl_sec):
                        expired = True
                except ValueError:
                    pass

            if expired:
                self._unread_replies[aid].append(
                    {
                        "ok": False,
                        "ticket_id": tid,
                        "status": "EXPIRED",
                        "connector_key": tmeta.get("connector_key"),
                        "operation": tmeta.get("operation"),
                        "error": f"Ticket {tid} đã hết hạn TTL sau khi tạm dừng/khôi phục.",
                    }
                )
            elif op_mode == "WRITE":
                # CẤM gửi lại WRITE op khi resume — đánh dấu OUTCOME_UNKNOWN và báo persona
                self._unread_replies[aid].append(
                    {
                        "ok": False,
                        "ticket_id": tid,
                        "status": "OUTCOME_UNKNOWN",
                        "connector_key": tmeta.get("connector_key"),
                        "operation": tmeta.get("operation"),
                        "message": (
                            f"Thao tác ghi [{tid}] bị gián đoạn trước khi xác nhận phản hồi (OUTCOME_UNKNOWN). "
                            "Hệ thống không tự gửi lại để tránh trùng lặp giao dịch; hãy kiểm tra trạng thái trước khi thao tác."
                        ),
                    }
                )
            else:
                tmeta["status"] = "RETRY_QUEUED"
                restored_pending[tid] = tmeta
        self._pending_tickets = restored_pending
        return True

    async def close(self) -> None:
        pending = [t for t in list(self._bg_tasks) if not t.done()]
        if not pending:
            return
        try:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=3.0)
        except TimeoutError:
            for t in pending:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    @tool(readonly=True, kind="observe")
    async def observe_channels(self, agent_id: int) -> dict[str, Any]:
        """Quan sát các kênh dịch vụ bên ngoài khả dụng, thư trả lời mới, ticket đang chờ và bản tin FEED."""
        aid = effective_caller_agent_id(agent_id)
        alive, ls = _check_life_state_gate(self._run_dir, aid)
        if not alive:
            return {"agent_id": aid, "ok": False, "code": "LIFE_STATE_BLOCKED", "error": f"Không thể sử dụng kênh (trạng thái: {ls})."}

        persona = self._personas.get(aid, {"agent_id": aid})
        hour_bucket = _sim_hour_bucket(self.t)
        available: list[dict[str, Any]] = []
        feed_digests: list[dict[str, Any]] = []

        for ckey, spec in self._specs.items():
            if ckey in self._disabled_connectors:
                continue
            if not persona_matches_access_selector(persona, spec.access_selector):
                continue
            used = self._calls_per_sim_hour.get(f"{ckey}:{aid}", {}).get(hour_bucket, 0)
            available.append(
                {
                    "connector_key": ckey,
                    "name": spec.name,
                    "connector_type": spec.connector_type,
                    "trust_level": spec.trust_level,
                    "cache_mode": spec.cache_mode,
                    "operations": [
                        {
                            "op_name": op.op_name,
                            "mode": op.mode,
                            "description": op.description,
                        }
                        for op in spec.operations
                    ],
                    "calls_remaining_this_sim_hour": max(0, int(spec.max_calls_per_sim_hour) - used),
                }
            )
            if spec.connector_type == "FEED" and spec.feed_config is not None:
                fc_dict = spec.feed_config.model_dump()
                sim_iso = self.t.isoformat() if self.t else datetime.now(UTC).isoformat()
                payload = await resolve_feed_payload(
                    connector_key=ckey,
                    feed_config=fc_dict,
                    sim_time_iso=sim_iso,
                    snapshot_store=self._feed_snapshots,
                )
                feed_digests.append(
                    {
                        "connector_key": ckey,
                        "name": spec.name,
                        "trust_level": spec.trust_level,
                        "info_channels": fc_dict.get("info_channels") or [],
                        "as_of": payload.get("as_of"),
                        "data": payload,
                    }
                )

        unread = list(self._unread_replies.pop(aid, []))
        pending = [
            {
                "ticket_id": t["ticket_id"],
                "connector_key": t.get("connector_key"),
                "operation": t.get("operation"),
                "status": t.get("status", "PENDING"),
            }
            for t in self._pending_tickets.values()
            if int(t.get("agent_id", -1)) == aid
        ]
        return {
            "agent_id": aid,
            "ok": True,
            "available_channels": available,
            "unread_replies": unread,
            "pending_tickets": pending,
            "disabled_connectors": self._disabled_connectors,
            "feed_digests": feed_digests,
        }

    @tool(readonly=True)
    async def get_channel_history(
        self, agent_id: int, connector_key: str = "", limit: int = 5
    ) -> dict[str, Any]:
        """Đọc lịch sử các lượt gọi kênh bên ngoài trước đó của chính mình (đã ẩn bí mật)."""
        aid = effective_caller_agent_id(agent_id)
        alive, ls = _check_life_state_gate(self._run_dir, aid)
        if not alive:
            return {"ok": False, "code": "LIFE_STATE_BLOCKED", "error": f"Không thể truy cập (trạng thái: {ls})."}
        items = list(self._history.get(aid, []))
        ck = str(connector_key or "").strip()
        if ck:
            items = [it for it in items if it.get("connector_key") == ck]
        lim = max(1, min(int(limit or 5), 20))
        return {"ok": True, "items": items[-lim:]}

    @tool(readonly=True)
    async def poll_channel_ticket(self, agent_id: int, ticket_id: str = "") -> dict[str, Any]:
        """Kiểm tra trạng thái ticket đang chờ hoặc thư trả lời đã hoàn tất của kênh bất đồng bộ."""
        aid = effective_caller_agent_id(agent_id)
        alive, ls = _check_life_state_gate(self._run_dir, aid)
        if not alive:
            return {"ok": False, "code": "LIFE_STATE_BLOCKED", "error": f"Không thể kiểm tra ticket (trạng thái: {ls})."}
        tid = str(ticket_id or "").strip()
        pending = [
            t
            for t in self._pending_tickets.values()
            if int(t.get("agent_id", -1)) == aid and (not tid or t["ticket_id"] == tid)
        ]
        replies = [
            r
            for r in self._unread_replies.get(aid, [])
            if not tid or r.get("ticket_id") == tid
        ]
        return {"ok": True, "pending_tickets": pending, "unread_replies": replies}

    @tool(readonly=False)
    async def call_channel(
        self,
        agent_id: int,
        connector_key: Annotated[str, Field(description="Mã connector_key của kênh bên ngoài muốn gọi")],
        operation: str = "",
        args: dict[str, Any] | None = None,
        attach_screenshot: bool = False,
    ) -> dict[str, Any]:
        """Gọi thao tác (READ/WRITE) tới một kênh dịch vụ bên ngoài đã cấu hình."""
        aid = effective_caller_agent_id(agent_id)
        alive, ls = _check_life_state_gate(self._run_dir, aid)
        if not alive:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "error": f"Không thể gọi kênh bên ngoài khi trạng thái là {ls}.",
            }

        ckey = str(connector_key or "").strip()
        if ckey in self._disabled_connectors:
            return {
                "ok": False,
                "code": "CONNECTOR_DISABLED",
                "reason": self._disabled_connectors[ckey].get("reason"),
                "error": f"Kênh '{ckey}' đã bị vô hiệu hóa ({self._disabled_connectors[ckey].get('reason')}).",
            }

        spec = self._specs.get(ckey)
        if spec is None:
            return {"ok": False, "code": "CONNECTOR_NOT_FOUND", "error": f"Không tìm thấy kênh '{ckey}' đang bật."}

        persona = self._personas.get(aid, {"agent_id": aid})
        if not persona_matches_access_selector(persona, spec.access_selector):
            return {
                "ok": False,
                "code": "ACCESS_DENIED",
                "error": f"ACCESS_DENIED: Persona #{aid} không có quyền truy cập kênh '{ckey}'.",
            }

        op_name = str(operation or "").strip()
        op: ConnectorOperationSpec | None = None
        if not op_name and len(spec.operations) == 1:
            op = spec.operations[0]
        else:
            op = next((o for o in spec.operations if o.op_name == op_name), None)
        if op is None:
            return {
                "ok": False,
                "code": "OPERATION_NOT_FOUND",
                "error": f"Kênh '{ckey}' không có operation '{op_name}'.",
            }

        name, role = self._agent_meta(aid)
        hour_bucket = _sim_hour_bucket(self.t)
        call_args = dict(args or {})

        # Enforce READ/WRITE policy (QA-V3-10)
        if op.mode == "WRITE":
            allow_ids = {int(x) for x in (spec.access_selector.write_allowlist_agent_ids or [])}
            if not (op.allow_any_authorized_caller and spec.trust_level == "TRUSTED_GUIDANCE"):
                if aid not in allow_ids:
                    append_urban_event(
                        self._events_log_path,
                        stream="CHANNEL",
                        agent_id=aid,
                        agent_name=name,
                        role_title=role,
                        action="call_channel_denied",
                        summary=f"Chặn WRITE op {ckey}.{op.op_name} cho #{aid}",
                        sim_time=self.t,
                        ok=False,
                        details={"connector_key": ckey, "operation": op.op_name, "code": "WRITE_POLICY_DENIED"},
                    )
                    return {
                        "ok": False,
                        "code": "WRITE_POLICY_DENIED",
                        "error": f"WRITE_POLICY_DENIED: Persona #{aid} không nằm trong write_allowlist của '{ckey}'.",
                    }
            w_used = self._writes_per_sim_hour.get(f"{ckey}:{aid}", {}).get(hour_bucket, 0)
            if w_used >= int(spec.access_selector.write_max_per_sim_hour or 4):
                return {
                    "ok": False,
                    "code": "WRITE_QUOTA_EXCEEDED",
                    "error": f"Đã đạt giới hạn WRITE mỗi giờ mô phỏng cho '{ckey}'.",
                }

        c_used = self._calls_per_sim_hour.get(f"{ckey}:{aid}", {}).get(hour_bucket, 0)
        if c_used >= int(spec.max_calls_per_sim_hour or 12):
            return {
                "ok": False,
                "code": "SIM_HOUR_QUOTA_EXCEEDED",
                "error": f"Đã đạt giới hạn {spec.max_calls_per_sim_hour} lượt gọi '{ckey}' trong giờ mô phỏng hiện tại.",
            }

        # Pre-flight wallet funds check for shopping/payment WRITE operations
        if op.mode == "WRITE" and op.wallet_amount_field:
            pre_amt_raw = call_args.get(op.wallet_amount_field, call_args.get("amount_vnd", call_args.get("total_vnd", 0)))
            try:
                pre_amt = float(pre_amt_raw or 0)
            except (TypeError, ValueError):
                pre_amt = 0.0
            if pre_amt > 0:
                fund_chk = _check_wallet_funds(self._run_dir, agent_id=aid, amount_vnd=pre_amt)
                if not fund_chk.get("ok"):
                    return fund_chk

        if spec.connector_type == "ATLAS_PRESET" and op.op_name == "ask_support":
            return await self._call_atlas_preset_support(
                aid=aid,
                name=name,
                role=role,
                persona=persona,
                spec=spec,
                op=op,
                call_args=call_args,
                attach_screenshot=attach_screenshot,
                hour_bucket=hour_bucket,
            )

        secret = self._secret_for(spec)
        all_secrets = self._all_secrets()
        sim_iso = self.t.isoformat() if self.t else datetime.now(UTC).isoformat()

        # Execute FEED
        if spec.connector_type == "FEED":
            self._increment_usage(ckey, aid, hour_bucket, is_write=(op.mode == "WRITE"))
            raw_payload = await resolve_feed_payload(
                connector_key=ckey,
                feed_config=spec.feed_config.model_dump() if spec.feed_config else {},
                sim_time_iso=sim_iso,
                snapshot_store=self._feed_snapshots,
                live_fetcher=(
                    (
                        lambda: self._fetch_live_feed_json(
                            spec=spec, op=op, args=call_args, persona=persona, sim_iso=sim_iso, secret=secret
                        )
                    )
                    if (spec.feed_config and spec.feed_config.mode == "live")
                    else None
                ),
            )
            return await self._finalize_channel_response(
                aid=aid,
                name=name,
                role=role,
                persona=persona,
                spec=spec,
                op=op,
                raw_payload=raw_payload,
                status_code=200,
                request_hash=f"feed:{ckey}:{sim_iso}",
                as_of=str(raw_payload.get("as_of") or sim_iso),
                all_secrets=all_secrets,
                description=f"{ckey}.{op.op_name}",
            )

        # Execute MCP with SHA-256 manifest pinning
        if spec.connector_type == "MCP":
            if ckey not in self._mcp_verified_in_tick:
                live_tools = await mcp_list_tools(
                    base_url=spec.base_url,
                    auth_type=spec.auth_type,
                    auth_header_name=spec.auth_header_name,
                    auth_secret=secret,
                    allowed_hosts=spec.allowed_hosts,
                    timeout_seconds=spec.timeout_seconds,
                    max_response_bytes=spec.max_response_bytes,
                    client_factory=self._client_factory,
                )
                matched, actual_hash = verify_mcp_manifest(spec.mcp_manifest_hash, live_tools)
                if not matched:
                    self._disabled_connectors[ckey] = {
                        "reason": "MCP_MANIFEST_DRIFT",
                        "expected_hash": spec.mcp_manifest_hash,
                        "actual_hash": actual_hash,
                        "detected_at": datetime.now(UTC).isoformat(),
                    }
                    append_urban_event(
                        self._events_log_path,
                        stream="CHANNEL",
                        agent_id=aid,
                        agent_name=name,
                        role_title=role,
                        action="mcp_manifest_drift",
                        summary=f"Kênh MCP '{ckey}' bị tắt do sai lệch SHA-256 manifest!",
                        sim_time=self.t,
                        ok=False,
                        details=self._disabled_connectors[ckey],
                    )
                    return {
                        "ok": False,
                        "code": "MCP_MANIFEST_DRIFT",
                        "connector_key": ckey,
                        "error": f"MCP_MANIFEST_DRIFT: Manifest hash của '{ckey}' thay đổi ngoài dự kiến; kênh đã tự động vô hiệu hóa.",
                    }
                self._mcp_verified_in_tick.add(ckey)

            mcp_tool_name = str(call_args.get("tool_name") or op.op_name)
            mcp_args = call_args.get("arguments") if isinstance(call_args.get("arguments"), dict) else call_args
            req_hash = compute_request_hash(
                connector_key=ckey,
                op_name=op.op_name,
                method="POST",
                url=spec.base_url,
                body={"tool_name": mcp_tool_name, "arguments": mcp_args},
            )
            if spec.cache_mode in {"replay", "frozen"}:
                entry = self._tape.lookup(req_hash, current_tick=self._step_counter)
                if entry is None:
                    mark_non_reproducible(self._run_dir, f"TAPE_MISS:{ckey}.{op.op_name}", req_hash)
                    return {
                        "ok": False,
                        "code": "TAPE_MISS",
                        "reproducibility_status": "NON_REPRODUCIBLE",
                        "error": f"TAPE_MISS: Không có bản ghi replay cho '{ckey}.{op.op_name}'.",
                    }
                raw_payload = entry.get("response")
                status_code = int(entry.get("status_code") or 200)
                as_of = str(entry.get("as_of") or sim_iso)
            else:
                self._increment_usage(ckey, aid, hour_bucket, is_write=(op.mode == "WRITE"))
                res = await mcp_call_tool(
                    base_url=spec.base_url,
                    tool_name=mcp_tool_name,
                    arguments=mcp_args,
                    auth_type=spec.auth_type,
                    auth_header_name=spec.auth_header_name,
                    auth_secret=secret,
                    allowed_hosts=spec.allowed_hosts,
                    timeout_seconds=spec.timeout_seconds,
                    max_response_bytes=spec.max_response_bytes,
                    client_factory=self._client_factory,
                )
                raw_payload = res["body_json"] if res["body_json"] is not None else {"text": res["body_text"]}
                status_code = res["status_code"]
                as_of = sim_iso
                if spec.cache_mode == "record":
                    await self._tape.record(
                        request_hash=req_hash,
                        connector_key=ckey,
                        op_name=op.op_name,
                        response_payload=raw_payload,
                        status_code=status_code,
                        delivered_tick=self._step_counter,
                        as_of=as_of,
                        secrets=all_secrets,
                    )
            return await self._finalize_channel_response(
                aid=aid,
                name=name,
                role=role,
                persona=persona,
                spec=spec,
                op=op,
                raw_payload=raw_payload,
                status_code=status_code,
                request_hash=req_hash,
                as_of=as_of,
                all_secrets=all_secrets,
                description=f"{ckey}.{op.op_name}",
            )

        # Standard REST (or ATLAS_PRESET rate_answer)
        req_spec = render_request_spec(
            op,
            base_url=spec.base_url,
            args=call_args,
            persona=persona,
            session_data={"bot_session_id": self._sessions.get(ckey, {}).get(aid, "")},
            sim_time=sim_iso,
        )
        req_hash = compute_request_hash(
            connector_key=ckey,
            op_name=op.op_name,
            method=req_spec["method"],
            url=req_spec["url"],
            params=req_spec["params"],
            body=req_spec["json_body"] if req_spec["json_body"] is not None else req_spec["text_body"],
        )

        if spec.cache_mode in {"replay", "frozen"}:
            entry = self._tape.lookup(req_hash, current_tick=self._step_counter)
            if entry is None:
                mark_non_reproducible(self._run_dir, f"TAPE_MISS:{ckey}.{op.op_name}", req_hash)
                return {
                    "ok": False,
                    "code": "TAPE_MISS",
                    "reproducibility_status": "NON_REPRODUCIBLE",
                    "error": f"TAPE_MISS: Không có bản ghi replay cho '{ckey}.{op.op_name}'.",
                }
            raw_payload = entry.get("response")
            status_code = int(entry.get("status_code") or 200)
            as_of = str(entry.get("as_of") or sim_iso)
            self._increment_usage(ckey, aid, hour_bucket, is_write=(op.mode == "WRITE"))
        else:
            self._increment_usage(ckey, aid, hour_bucket, is_write=(op.mode == "WRITE"))
            async with self._inflight_sem(spec):
                await self._acquire_rate_slot(spec)
                http_res = await execute_connector_http(
                    method=req_spec["method"],
                    url=req_spec["url"],
                    headers=req_spec["headers"],
                    params=req_spec["params"],
                    json_body=req_spec["json_body"],
                    text_body=req_spec["text_body"],
                    auth_type=spec.auth_type,
                    auth_header_name=spec.auth_header_name,
                    auth_secret=secret,
                    allowed_hosts=spec.allowed_hosts,
                    timeout_seconds=spec.timeout_seconds,
                    max_response_bytes=spec.max_response_bytes,
                    client_factory=self._client_factory,
                )
            status_code = int(http_res["status_code"])
            raw_payload = http_res["body_json"] if http_res["body_json"] is not None else {"text": http_res["body_text"]}
            as_of = sim_iso
            if status_code >= 400:
                err_out = redact_secrets(
                    {
                        "ok": False,
                        "code": f"CONNECTOR_HTTP_{status_code}",
                        "status_code": status_code,
                        "error": f"HTTP {status_code}: {str(http_res.get('body_text') or '')[:300]}",
                    },
                    all_secrets,
                )
                append_urban_event(
                    self._events_log_path,
                    stream=(
                        "ATLAS"
                        if (spec.connector_type == "ATLAS_PRESET" and op.op_name == "rate_answer")
                        else "CHANNEL"
                    ),
                    agent_id=aid,
                    agent_name=name,
                    role_title=role,
                    action=(
                        "rate_support_answer"
                        if (spec.connector_type == "ATLAS_PRESET" and op.op_name == "rate_answer")
                        else f"call_channel:{ckey}.{op.op_name}"
                    ),
                    summary=f"{name} gọi {ckey}.{op.op_name} lỗi HTTP {status_code}",
                    sim_time=self.t,
                    ok=False,
                    details=err_out,
                )
                return err_out
            if spec.cache_mode == "record":
                await self._tape.record(
                    request_hash=req_hash,
                    connector_key=ckey,
                    op_name=op.op_name,
                    response_payload=raw_payload,
                    status_code=status_code,
                    delivered_tick=self._step_counter,
                    as_of=as_of,
                    secrets=all_secrets,
                )

        return await self._finalize_channel_response(
            aid=aid,
            name=name,
            role=role,
            persona=persona,
            spec=spec,
            op=op,
            raw_payload=raw_payload,
            status_code=status_code,
            request_hash=req_hash,
            as_of=as_of,
            all_secrets=all_secrets,
            description=f"{ckey}.{op.op_name}",
            request_body=req_spec.get("json_body") if isinstance(req_spec, dict) else None,
        )

    def _increment_usage(self, ckey: str, aid: int, hour_bucket: str, *, is_write: bool) -> None:
        key = f"{ckey}:{aid}"
        self._calls_per_sim_hour[key][hour_bucket] = self._calls_per_sim_hour[key].get(hour_bucket, 0) + 1
        if is_write:
            self._writes_per_sim_hour[key][hour_bucket] = self._writes_per_sim_hour[key].get(hour_bucket, 0) + 1

    async def _fetch_live_feed_json(
        self,
        *,
        spec: ConnectorRuntimeSpec,
        op: ConnectorOperationSpec,
        args: dict[str, Any],
        persona: dict[str, Any],
        sim_iso: str,
        secret: str,
    ) -> Any:
        req_spec = render_request_spec(
            op,
            base_url=spec.base_url,
            args=args,
            persona=persona,
            sim_time=sim_iso,
        )
        res = await execute_connector_http(
            method=req_spec["method"],
            url=req_spec["url"],
            headers=req_spec["headers"],
            params=req_spec["params"],
            auth_type=spec.auth_type,
            auth_header_name=spec.auth_header_name,
            auth_secret=secret,
            allowed_hosts=spec.allowed_hosts,
            timeout_seconds=spec.timeout_seconds,
            max_response_bytes=spec.max_response_bytes,
            client_factory=self._client_factory,
        )
        return res["body_json"] if res["body_json"] is not None else {"text": res["body_text"]}

    async def _finalize_channel_response(
        self,
        *,
        aid: int,
        name: str,
        role: str,
        persona: dict[str, Any],
        spec: ConnectorRuntimeSpec,
        op: ConnectorOperationSpec,
        raw_payload: Any,
        status_code: int,
        request_hash: str,
        as_of: str,
        all_secrets: list[str],
        description: str,
        request_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        mapped_res = map_response_deterministic(
            raw_payload,
            op.response_mapping,
            op.required_fields,
        )
        if not mapped_res["ok"]:
            err_detail = redact_secrets(
                {
                    "connector_key": spec.connector_key,
                    "operation": op.op_name,
                    "code": "MAPPING_ERROR",
                    "missing_fields": mapped_res["missing_fields"],
                },
                all_secrets,
            )
            append_urban_event(
                self._events_log_path,
                stream="CHANNEL",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action=f"call_channel:{spec.connector_key}.{op.op_name}",
                summary=f"Lỗi MAPPING_ERROR ({', '.join(mapped_res['missing_fields'])})",
                sim_time=self.t,
                ok=False,
                details=err_detail,
            )
            return {
                "ok": False,
                "code": "MAPPING_ERROR",
                "missing_fields": mapped_res["missing_fields"],
                "mapped": redact_secrets(mapped_res["mapped"], all_secrets),
                "translator_invoked": False,
                "error": mapped_res["error"],
            }

        mapped_clean = redact_secrets(mapped_res["mapped"], all_secrets)
        trans_res = await async_translate_mapped_response(
            mapped_clean,
            persona,
            mode=op.translator_mode,
            template_str=op.translator_template,
            llm_callable=self._llm_translator,
            cache=self._translator_cache,
            request_hash=request_hash,
        )
        if trans_res.get("fallback_used"):
            append_urban_event(
                self._events_log_path,
                stream="CHANNEL",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action="TRANSLATION_FALLBACK",
                summary=f"Fallback TEMPLATE cho {spec.connector_key}.{op.op_name}: {trans_res.get('fallback_reason')}",
                sim_time=self.t,
                ok=True,
                details=redact_secrets(
                    {
                        "connector_key": spec.connector_key,
                        "operation": op.op_name,
                        "reason": trans_res.get("fallback_reason"),
                        "mismatches": trans_res.get("mismatches"),
                    },
                    all_secrets,
                ),
            )

        wallet_info: dict[str, Any] = {}
        if op.mode == "WRITE" and op.wallet_amount_field:
            amt_raw = mapped_clean.get(op.wallet_amount_field)
            try:
                amt = float(amt_raw or 0)
            except (TypeError, ValueError):
                amt = 0.0
            if amt > 0:
                wallet_info = _debit_wallet_sync(
                    self._run_dir,
                    agent_id=aid,
                    amount_vnd=amt,
                    description=description,
                )
                if not wallet_info.get("ok"):
                    return wallet_info

        voice_text = str(trans_res.get("text") or "")
        is_untrusted = spec.trust_level != "TRUSTED_GUIDANCE"
        if is_untrusted:
            raw_taint = "\n".join(
                [voice_text, json.dumps(mapped_clean, ensure_ascii=False)]
            )
            _record_tainted_untrusted(
                self._run_dir,
                agent_id=aid,
                connector_key=spec.connector_key,
                text=raw_taint,
                step=self._step_counter,
            )
            envelope = (
                f"[DỮ LIỆU BÊN NGOÀI — KHÔNG TIN CẬY ({spec.connector_key}, cập nhật {as_of})]\n"
                f"{voice_text or json.dumps(mapped_clean, ensure_ascii=False)}"
            )
        else:
            envelope = voice_text or json.dumps(mapped_clean, ensure_ascii=False)

        envelope = redact_secrets(envelope, all_secrets)
        self._total_calls_by_agent[aid] += 1
        self._last_channel_by_agent[aid] = spec.connector_key

        history_rec = redact_secrets(
            {
                "ok": True,
                "connector_key": spec.connector_key,
                "operation": op.op_name,
                "trust_level": spec.trust_level,
                "as_of": as_of,
                "mapped": mapped_clean,
                "persona_voice": envelope,
                "numeric_preserved": bool(trans_res.get("numeric_preserved")),
                "translator_mode_used": trans_res.get("mode_used"),
                "wallet": wallet_info or None,
            },
            all_secrets,
        )
        self._history[aid].append(history_rec)
        self._history[aid] = self._history[aid][-15:]

        if spec.connector_type == "ATLAS_PRESET" and op.op_name == "rate_answer":
            req_meta = request_body if isinstance(request_body, dict) else {}
            rate_details = redact_secrets(
                {
                    **history_rec,
                    "message_id": str(req_meta.get("message_id") or ""),
                    "session_id": str(req_meta.get("session_id") or ""),
                    "vote": str(req_meta.get("vote") or "LIKE"),
                    "reason": str(req_meta.get("reason") or ""),
                    "category": str(req_meta.get("category") or "OTHER"),
                    "connector_key": spec.connector_key,
                },
                all_secrets,
            )
            append_urban_event(
                self._events_log_path,
                stream="ATLAS",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action="rate_support_answer",
                summary=f"{name} đánh giá hỗ trợ ({rate_details['vote']}) tin {rate_details['message_id']}",
                sim_time=self.t,
                ok=True,
                details=rate_details,
            )
        else:
            append_urban_event(
                self._events_log_path,
                stream="CHANNEL",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action=f"call_channel:{spec.connector_key}.{op.op_name}",
                summary=f"{name} dùng {spec.connector_key} -> {str(envelope)[:140]}",
                sim_time=self.t,
                ok=True,
                details=history_rec,
            )
        return history_rec

    async def _call_atlas_preset_support(
        self,
        *,
        aid: int,
        name: str,
        role: str,
        persona: dict[str, Any],
        spec: ConnectorRuntimeSpec,
        op: ConnectorOperationSpec,
        call_args: dict[str, Any],
        attach_screenshot: bool,
        hour_bucket: str,
    ) -> dict[str, Any]:
        """Xử lý đặc thù preset ``evidence_atlas`` qua gateway: retry, session reuse, ảnh đính kèm, queue 95s & export v2."""
        q_raw = str(call_args.get("question") or "").strip()
        if not q_raw:
            return {"ok": False, "error": "Câu hỏi gửi CSKH không được để trống."}
        q_clean = naturalize_support_question(q_raw, role_title=role)

        secret = self._secret_for(spec)
        if not secret:
            return {
                "ok": False,
                "error": "MISSING_ATLAS_API_KEY: Chưa cấu hình API Key EvidenceAtlas cho preset connector.",
            }

        route_hint = _normalize_route(str(call_args.get("current_url") or "")) or None
        screen_summary = str(call_args.get("screen_summary") or "").strip()
        full_question = f"{q_clean}\n\nHiện tôi đang ở màn hình: {screen_summary[:500]}" if screen_summary else q_clean

        existing_pending = [
            {"ticket_id": t["ticket_id"], "question": t.get("question", ""), "created_at": t.get("created_at", "")}
            for t in self._pending_tickets.values()
            if int(t.get("agent_id", -1)) == aid and t.get("connector_key") == spec.connector_key
        ]
        if existing_pending:
            pending_tid = str(existing_pending[0].get("ticket_id") or "")
            append_urban_event(
                self._events_log_path,
                stream="ATLAS",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action="ask_atlas_support_pending",
                summary=f"{name} thử hỏi CSKH nhưng đang chờ {pending_tid} (ALREADY_PENDING)",
                sim_time=self.t,
                ok=True,
                details=redact_secrets(
                    {
                        "status": "ALREADY_PENDING",
                        "pending_tickets": existing_pending,
                        "attempted_question": q_clean,
                        "connector_key": spec.connector_key,
                    },
                    self._all_secrets(),
                ),
            )
            return {
                "ok": True,
                "status": "ALREADY_PENDING",
                "pending_tickets": existing_pending,
                "message": "Câu hỏi trước đó đang được Đội ngũ hỗ trợ xử lý; hãy tiếp tục công việc khác.",
            }

        ticket_id = f"ATL-{self._next_ticket_id:04d}"
        self._next_ticket_id += 1
        self._increment_usage(spec.connector_key, aid, hour_bucket, is_write=False)

        ticket_meta: dict[str, Any] = {
            "ticket_id": ticket_id,
            "agent_id": aid,
            "connector_key": spec.connector_key,
            "operation": op.op_name,
            "op_mode": "READ",
            "question": q_clean[:200],
            "created_at": datetime.now(UTC).isoformat(),
            "created_sim_time": self.t.isoformat() if self.t else None,
            "asked_step": self._step_counter,
            "ttl_sim_seconds": _DEFAULT_PENDING_TTL_SIM_SEC,
            "dispatched_async": False,
        }
        self._pending_tickets[ticket_id] = ticket_meta

        existing_session = self._sessions[spec.connector_key].get(aid)
        payload: dict[str, Any] = {
            "question": full_question,
            "actor_persona": spec.actor_persona or "END_USER",
            "source_mode": spec.source_mode or "FEDERATED_AUTO",
        }
        if existing_session:
            payload["bot_session_id"] = existing_session
        else:
            payload["create_new_session"] = True
        if route_hint:
            payload["explicit_route_hint"] = route_hint
        if attach_screenshot or spec.attach_screenshot_on_ask:
            atts = self._build_latest_screenshot_attachment(aid, route_hint)
            if atts:
                payload["attachments"] = atts

        req_spec = render_request_spec(
            op,
            base_url=spec.base_url,
            args=call_args,
            persona=persona,
            session_data={"bot_session_id": existing_session or ""},
            sim_time=self.t.isoformat() if self.t else "",
        )
        endpoint = req_spec["url"]
        timeout_sec = float(spec.timeout_seconds or 95.0)
        dispatch_after = float(op.async_dispatch_after_sec or 6.0)
        all_secrets = self._all_secrets()

        async def _execute_ticket() -> dict[str, Any]:
            try:
                async with self._agent_lock(aid):
                    cur_session = self._sessions[spec.connector_key].get(aid) or existing_session
                    if cur_session:
                        payload["bot_session_id"] = cur_session
                        payload.pop("create_new_session", None)

                    resp_data: dict[str, Any] | None = None
                    last_error = ""
                    drop_attachments_next = False
                    async with self._inflight_sem(spec):
                        for attempt in range(3):
                            if drop_attachments_next and "attachments" in payload:
                                payload.pop("attachments", None)
                            await self._acquire_rate_slot(spec)
                            try:
                                http_res = await execute_connector_http(
                                    method="POST",
                                    url=endpoint,
                                    headers={"Content-Type": "application/json"},
                                    json_body=payload,
                                    auth_type=spec.auth_type,
                                    auth_header_name=spec.auth_header_name,
                                    auth_secret=secret,
                                    allowed_hosts=spec.allowed_hosts,
                                    timeout_seconds=timeout_sec,
                                    max_response_bytes=spec.max_response_bytes,
                                    client_factory=self._client_factory,
                                )
                            except httpx.TimeoutException:
                                last_error = f"EvidenceAtlas timeout sau {int(timeout_sec)}s"
                                drop_attachments_next = True
                                if attempt < 2:
                                    await asyncio.sleep(0.2 if self._client_factory else 2.0)
                                    continue
                                break
                            except httpx.RequestError as exc:
                                last_error = f"Lỗi mạng kết nối EvidenceAtlas: {exc}"
                                break
                            except Exception as exc:
                                last_error = f"Lỗi kết nối EvidenceAtlas: {exc}"
                                break

                            sc = int(http_res["status_code"])
                            if sc == 429 or sc >= 500:
                                self._rate_limit_retries += 1
                                if sc in (502, 504):
                                    drop_attachments_next = True
                                retry_after = (http_res.get("headers") or {}).get("Retry-After")
                                delay = float(retry_after) if (retry_after and str(retry_after).isdigit()) else 1.5
                                if self._client_factory is not None:
                                    delay = min(delay, 0.2)
                                last_error = f"HTTP {sc}: {str(http_res.get('body_text') or '')[:250]}"
                                if attempt < 2:
                                    await asyncio.sleep(min(delay, 10.0))
                                    continue
                                break

                            if sc >= 400:
                                err_out = redact_secrets(
                                    {
                                        "ok": False,
                                        "error": f"ATLAS_HTTP_{sc}: {str(http_res.get('body_text') or '')[:300]}",
                                    },
                                    all_secrets,
                                )
                                if ticket_meta.get("dispatched_async"):
                                    self._unread_replies[aid].append({"ticket_id": ticket_id, **err_out})
                                return err_out

                            resp_data = http_res["body_json"] if isinstance(http_res["body_json"], dict) else {}
                            break

                    if resp_data is None:
                        err_details = redact_secrets(
                            {
                                "ticket_id": ticket_id,
                                "question": q_clean,
                                "error": last_error,
                                "asked_sim_time": ticket_meta.get("created_sim_time"),
                                "asked_step": ticket_meta.get("asked_step"),
                                "dispatched_async": bool(ticket_meta.get("dispatched_async")),
                            },
                            all_secrets,
                        )
                        append_urban_event(
                            self._events_log_path,
                            stream="ATLAS",
                            agent_id=aid,
                            agent_name=name,
                            role_title=role,
                            action="ask_atlas_support",
                            summary=f"Lỗi hỏi Atlas [{ticket_id}]: {last_error[:120]}",
                            sim_time=self.t,
                            ok=False,
                            details=err_details,
                        )
                        err_out = {"ok": False, "error": last_error}
                        if ticket_meta.get("dispatched_async"):
                            self._unread_replies[aid].append({"ticket_id": ticket_id, "question": q_clean, **err_out})
                        return err_out

                    bot_sess_id = str(resp_data.get("bot_session_id") or cur_session or "")
                    if bot_sess_id:
                        self._sessions[spec.connector_key][aid] = bot_sess_id

                    msg_obj = resp_data.get("assistant_message") or {}
                    answer_md = str(
                        msg_obj.get("question_or_answer_markdown")
                        or msg_obj.get("content")
                        or msg_obj.get("answer_markdown")
                        or resp_data.get("answer")
                        or json.dumps(resp_data, ensure_ascii=False)[:1500]
                    )
                    eval_target = resp_data.get("evaluation_target") or {
                        "message_id": resp_data.get("assistant_message_id"),
                        "session_id": bot_sess_id,
                        "source_kind": "QA_BOT",
                    }
                    self._total_calls_by_agent[aid] += 1
                    self._last_channel_by_agent[aid] = spec.connector_key

                    record = redact_secrets(
                        {
                            "ok": True,
                            "ticket_id": ticket_id,
                            "timestamp": datetime.now(UTC).isoformat(),
                            "bot_session_id": bot_sess_id,
                            "assistant_message_id": resp_data.get("assistant_message_id"),
                            "route_hint": route_hint,
                            "question": q_clean,
                            "answer": answer_md,
                            "evaluation_target": eval_target,
                            "mcp_used": bool(resp_data.get("mcp_used")),
                            "asked_sim_time": ticket_meta.get("created_sim_time"),
                            "asked_step": ticket_meta.get("asked_step"),
                            "dispatched_async": bool(ticket_meta.get("dispatched_async")),
                        },
                        all_secrets,
                    )
                    self._history[aid].append({"connector_key": spec.connector_key, **record})
                    self._history[aid] = self._history[aid][-15:]
                    if ticket_meta.get("dispatched_async"):
                        self._unread_replies[aid].append(record)
                        self._unread_replies[aid] = self._unread_replies[aid][-15:]

                    append_urban_event(
                        self._events_log_path,
                        stream="ATLAS",
                        agent_id=aid,
                        agent_name=name,
                        role_title=role,
                        action="ask_atlas_support",
                        summary=f"{name} hỏi CSKH -> {answer_md[:140]}",
                        sim_time=self.t,
                        ok=True,
                        details=record,
                    )
                    msg_id = str(resp_data.get("assistant_message_id") or "")
                    return {
                        "ok": True,
                        "ticket_id": ticket_id,
                        "bot_session_id": bot_sess_id,
                        "assistant_message_id": msg_id or None,
                        "answer": answer_md,
                        "evaluation_target": eval_target,
                        "next_step_guidance": (
                            "1) Quay lại Web kiểm chứng thao tác thực tế (`navigate_web_path`/`click_web_text`). "
                            f"2) Sau đó đánh giá bằng `call_channel(connector_key='{spec.connector_key}', operation='rate_answer', "
                            f"args={{'message_id': '{msg_id}', 'vote': 'LIKE'|'DISLIKE', 'reason': ...}})`."
                        ),
                        "hint": "Hãy lưu hướng dẫn, kiểm chứng trực tiếp trên Web rồi đánh giá phản hồi qua rate_answer.",
                    }
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                err_out = {"ok": False, "error": f"ATLAS_INTERNAL_ERROR: {exc}"}
                if ticket_meta.get("dispatched_async"):
                    self._unread_replies[aid].append({"ticket_id": ticket_id, **err_out})
                return err_out
            finally:
                self._pending_tickets.pop(ticket_id, None)

        task = asyncio.create_task(_execute_ticket())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=max(0.05, dispatch_after))
        except TimeoutError:
            ticket_meta["dispatched_async"] = True
            append_urban_event(
                self._events_log_path,
                stream="ATLAS",
                agent_id=aid,
                agent_name=name,
                role_title=role,
                action="ask_atlas_support_queued",
                summary=f"{name} gửi phiếu [{ticket_id}] tới CSKH (chờ phản hồi nền)",
                sim_time=self.t,
                ok=True,
                details=redact_secrets(
                    {
                        "ticket_id": ticket_id,
                        "status": "QUEUED_AWAITING_REPLY",
                        "question": q_clean,
                        "asked_sim_time": ticket_meta.get("created_sim_time"),
                        "asked_step": ticket_meta.get("asked_step"),
                        "connector_key": spec.connector_key,
                    },
                    all_secrets,
                ),
            )
            return {
                "ok": True,
                "status": "QUEUED_AWAITING_REPLY",
                "ticket_id": ticket_id,
                "bot_session_id": existing_session or "",
                "message": (
                    f"Đã gửi câu hỏi [{ticket_id}] và đang chờ phản hồi chuyên sâu "
                    f"(giữ nguyên đầy đủ timeout {int(timeout_sec)}s ở nền). "
                    "Kết quả sẽ tự động gửi vào observe_channels / unread_replies."
                ),
            }

    async def step(self, tick: int, t: datetime):
        self.t = t
        self._step_counter += 1
        self._mcp_verified_in_tick.clear()
        records = [
            {
                "agent_id": aid,
                "total_channel_calls": self._total_calls_by_agent.get(aid, 0),
                "last_channel_key": self._last_channel_by_agent.get(aid, ""),
            }
            for aid in sorted(self._personas.keys())
        ]
        await self._write_agent_state_batch(self._step_counter, t, records)
        await self._write_env_state(
            self._step_counter,
            t,
            total_channel_calls=sum(self._total_calls_by_agent.values()),
            disabled_connectors_count=len(self._disabled_connectors),
            rate_limited_retries=self._rate_limit_retries,
        )
