"""Deterministic Physical Asset, Tool Inventory, Infrastructure Queue & Vehicle Env (Phase 1, WI-02).

Runs at ``STEP_PHASE_ORDER = 15`` (after WorldEventEnv=10, before UrbanCommAndIncidentEnv=20
and HumanStateEnv=30). Persists atomic inter-env SSOT to ``<run_dir>/state/physical_assets_state.json``
and consumes damage commands from ``<run_dir>/state/asset_damage_commands.json``.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    effective_caller_agent_id,
)
from agentsociety2.env import EnvBase, tool
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

_STATE_REL = "state/ENV_STATE.json"


def _resolve_deterministic_winner(
    contender_agent_ids: list[int],
    *,
    run_seed: int,
    step_idx: int,
    resource_key: str,
) -> int:
    """Deterministic seeded tiebreak (reuses UrbanCommAndIncidentEnv.resolve_contention_tiebreak, INV-H03)."""
    from agentsociety2.contrib.env.urban_comm_incident import UrbanCommAndIncidentEnv

    return UrbanCommAndIncidentEnv.resolve_contention_tiebreak(
        contender_agent_ids,
        run_seed=int(run_seed),
        step_idx=int(step_idx),
        resource_key=str(resource_key),
    )


class PhysicalAssetEnv(EnvBase):
    """Physical tools, stateful queuing infrastructure, and multi-modal vehicles (STEP_PHASE_ORDER=15)."""

    STEP_PHASE_ORDER = 15
    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {
            "observe_nearby_assets",
            "checkout_asset_tool",
            "return_asset_tool",
            "deploy_asset_tool",
            "interact_infrastructure",
            "board_or_leave_vehicle",
        }
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("held_assets_count", "INTEGER"),
        ColumnDef("active_vehicle_code", "TEXT"),
        ColumnDef("queue_wait_ticks", "INTEGER"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_assets", "INTEGER"),
        ColumnDef("checked_out_assets", "INTEGER"),
        ColumnDef("broken_assets", "INTEGER"),
        ColumnDef("queued_agents", "INTEGER"),
        ColumnDef("active_vehicles", "INTEGER"),
    ]

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Môi trường quản lý vật thể vật lý, dụng cụ chuyên dụng, hạ tầng có hàng đợi "
            "(thang máy, barie, quầy lễ tân, trạm bơm) và đội phương tiện di chuyển nội khu."
        )

    def __init__(
        self,
        placed_assets: list[dict[str, Any]] | None = None,
        vehicles: list[dict[str, Any]] | None = None,
        asset_definitions: dict[str, dict[str, Any]] | None = None,
        personas: list[dict[str, Any]] | None = None,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        run_seed: int = 42,
        **_: Any,
    ) -> None:
        super().__init__()
        self._lock = asyncio.Lock()
        self._events_log_path = Path(events_log_path) if events_log_path else None
        self._run_dir: Path | None = (
            Path(run_dir)
            if run_dir
            else (self._events_log_path.parent if self._events_log_path else None)
        )
        self._run_seed = int(run_seed or 42)
        self._step_idx = 0
        self._defs: dict[str, dict[str, Any]] = dict(asset_definitions or {})
        self._personas: dict[int, dict[str, Any]] = {
            int(p["agent_id"]): dict(p)
            for p in (personas or [])
            if p.get("agent_id") is not None
        }

        self._assets: dict[str, dict[str, Any]] = {}
        for item in placed_assets or []:
            code = str(item.get("asset_code") or "").strip()
            if not code:
                continue
            self._assets[code] = {
                "asset_code": code,
                "asset_key": str(item.get("asset_key") or ""),
                "name": str(item.get("name") or code),
                "category": str(item.get("category") or "portable_tool"),
                "icon_emoji": str(item.get("icon_emoji") or "📦"),
                "zone_key": str(item.get("zone_key") or ""),
                "x_pct": float(item.get("x_pct", 50.0)),
                "y_pct": float(item.get("y_pct", 50.0)),
                "floor": int(item.get("floor", 0)),
                "status": str(item.get("status") or "AVAILABLE").upper(),
                "durability": float(item.get("durability", 100.0)),
                "queue_capacity": int(item.get("queue_capacity", 0)),
                "holder_agent_id": item.get("holder_agent_id"),
                "deployed_zone": item.get("deployed_zone"),
                "deployed_incident_id": item.get("deployed_incident_id"),
                "portable": bool(item.get("portable", str(item.get("category")) == "portable_tool")),
                "required_roles": [str(r).upper() for r in (item.get("required_roles") or [])],
                "service_duration_s": int(item.get("service_duration_s", 60)),
                "tags": [str(t).lower() for t in (item.get("tags") or [])],
                "repair_tags": [str(t).lower() for t in (item.get("repair_tags") or [])],
                "queue": [],
                "in_service": [],
            }

        self._vehicles: dict[str, dict[str, Any]] = {}
        for v in vehicles or []:
            vcode = str(v.get("vehicle_code") or "").strip()
            if not vcode:
                continue
            standby_only = bool(v.get("standby_only", False))
            init_status = str(v.get("status") or ("STANDBY_OFFMAP" if standby_only else "PARKED")).upper()
            self._vehicles[vcode] = {
                "vehicle_code": vcode,
                "asset_key": str(v.get("asset_key") or ""),
                "name": str(v.get("name") or vcode),
                "vehicle_type": str(v.get("vehicle_type") or "service_ev").lower(),
                "vehicle_subtype": str(v.get("vehicle_subtype") or "general").lower(),
                "standby_only": standby_only,
                "bound_event_templates": list(v.get("bound_event_templates") or []),
                "icon_emoji": str(v.get("icon_emoji") or "🚗"),
                "zone_key": str(v.get("zone_key") or ""),
                "entry_zone": str(v.get("zone_key") or ""),
                "target_zone": None,
                "target_x_pct": None,
                "target_y_pct": None,
                "x_pct": float(v.get("x_pct", 50.0)),
                "y_pct": float(v.get("y_pct", 50.0)),
                "floor": int(v.get("floor", 0)),
                "speed_mps": float(v.get("speed_mps", 6.0)),
                "capacity": int(v.get("capacity", 2)),
                "fuel_or_battery_pct": float(v.get("fuel_or_battery_pct", 100.0)),
                "status": init_status,
                "lifecycle_status": "STANDBY_OFFMAP" if standby_only and init_status == "STANDBY_OFFMAP" else ("PARKED" if not standby_only else init_status),
                "siren_active": False,
                "route_polyline": [],
                "assigned_agent_ids": [],
                "driver_agent_id": v.get("driver_agent_id"),
                "passengers": [],
                "required_roles": [str(r).upper() for r in (v.get("required_roles") or [])],
            }

        self._agent_inventory: dict[int, list[str]] = {}
        for code, ast in self._assets.items():
            hid = ast.get("holder_agent_id")
            if hid is not None:
                self._agent_inventory.setdefault(int(hid), []).append(code)

        self._agent_vehicles: dict[int, str] = {}
        for vcode, veh in self._vehicles.items():
            did = veh.get("driver_agent_id")
            if did is not None:
                self._agent_vehicles[int(did)] = vcode

        # Queue wait tick tracker: agent_id -> {"asset_code": str, "wait_ticks": int}
        self._agent_queue_waits: dict[int, dict[str, Any]] = {}
        # Pending reservation contentions for deterministic commit (INV-H03 / FND-02)
        self._pending_reservations: dict[str, set[int]] = {}
        # Single-Writer consumer cursor for WorldEventEnv vehicle_dispatch_commands.json (FND-R3-04)
        self._last_dispatch_cmd_id: int = 0
        self._write_shared_ipc_state_sync()

    def _resolve_run_dir(self) -> Path | None:
        if self._run_dir is not None:
            return self._run_dir
        if self._workspace_root is not None:
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _persona_meta(self, aid: int) -> tuple[str, str, str]:
        meta = self._personas.get(int(aid), {})
        return (
            str(meta.get("full_name") or f"Agent-{aid}"),
            str(meta.get("role_title") or ""),
            str(meta.get("role_code") or "").strip().upper(),
        )

    def _emit_asset_event(
        self,
        *,
        aid: int | None,
        action: str,
        summary: str,
        ok: bool = True,
        details: dict[str, Any] | None = None,
    ) -> None:
        a_name, a_role, _ = self._persona_meta(aid) if aid is not None else ("System", "", "")
        append_urban_event(
            self._events_log_path,
            stream="ASSET",
            agent_id=aid,
            agent_name=a_name,
            role_title=a_role,
            action=action,
            summary=summary,
            sim_time=getattr(self, "t", None),
            ok=ok,
            details=details or {},
        )

    def build_ipc_snapshot(self) -> dict[str, Any]:
        """Build deterministic JSON snapshot for inter-env IPC SSOT (physical_assets_state.json)."""
        agent_veh_map: dict[str, dict[str, Any]] = {}
        for aid, vcode in sorted(self._agent_vehicles.items()):
            veh = self._vehicles.get(vcode)
            if veh is not None:
                agent_veh_map[str(aid)] = {
                    "vehicle_code": vcode,
                    "vehicle_type": veh["vehicle_type"],
                    "travel_mode": veh["vehicle_type"],
                    "speed_mps": float(veh["speed_mps"]),
                }
        queue_waits_out: dict[str, dict[str, Any]] = {}
        for aid, qinfo in sorted(self._agent_queue_waits.items()):
            acode = str(qinfo.get("asset_code") or "")
            ast = self._assets.get(acode)
            pos = 0
            if ast and aid in ast.get("queue", []):
                pos = ast["queue"].index(aid) + 1
            queue_waits_out[str(aid)] = {
                "asset_code": acode,
                "wait_ticks": int(qinfo.get("wait_ticks", 0)),
                "queue_position": pos,
            }
        sim_t = getattr(self, "t", None)
        return {
            "step_idx": int(self._step_idx),
            "sim_time": sim_t.isoformat() if isinstance(sim_t, datetime) else None,
            "assets": {k: dict(v) for k, v in sorted(self._assets.items())},
            "vehicles": {k: dict(v) for k, v in sorted(self._vehicles.items())},
            "agent_inventory": {
                str(aid): sorted(codes) for aid, codes in sorted(self._agent_inventory.items()) if codes
            },
            "agent_vehicles": agent_veh_map,
            "agent_queue_waits": queue_waits_out,
        }

    def _write_shared_ipc_state_sync(self) -> None:
        rdir = self._resolve_run_dir()
        if rdir is None:
            return
        snap = self.build_ipc_snapshot()
        state_path = rdir / "state" / "physical_assets_state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(state_path, json.dumps(snap, ensure_ascii=False))

    def _apply_damage_commands_sync(self) -> list[dict[str, Any]]:
        """Read & consume atomic damage/repair commands written by WorldEventEnv or tests."""
        rdir = self._resolve_run_dir()
        if rdir is None:
            return []
        cmd_path = rdir / "state" / "asset_damage_commands.json"
        if not cmd_path.is_file():
            return []
        try:
            raw = json.loads(cmd_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list) or not raw:
            return []

        applied: list[dict[str, Any]] = []
        remaining: list[dict[str, Any]] = []
        for cmd in raw:
            if not isinstance(cmd, dict) or cmd.get("applied"):
                continue
            acode = str(cmd.get("asset_code") or "").strip()
            vcode = str(cmd.get("vehicle_code") or "").strip()
            dmg = float(cmd.get("damage_delta") or 0.0)
            force_st = str(cmd.get("force_status") or "").strip().upper()
            reason = str(cmd.get("reason") or "Sự cố môi trường").strip()

            if acode and acode in self._assets:
                ast = self._assets[acode]
                if dmg:
                    ast["durability"] = round(max(0.0, min(100.0, float(ast["durability"]) - dmg)), 2)
                if force_st in {"AVAILABLE", "BROKEN", "MAINTENANCE"}:
                    ast["status"] = force_st
                elif ast["durability"] <= 0.0:
                    ast["status"] = "BROKEN"
                applied.append({"asset_code": acode, "status": ast["status"], "durability": ast["durability"], "reason": reason})
            elif vcode and vcode in self._vehicles:
                veh = self._vehicles[vcode]
                if force_st in {"PARKED", "BROKEN", "MAINTENANCE"}:
                    veh["status"] = force_st
                if dmg:
                    veh["fuel_or_battery_pct"] = round(max(0.0, float(veh["fuel_or_battery_pct"]) - dmg), 2)
                applied.append({"vehicle_code": vcode, "status": veh["status"], "reason": reason})
            else:
                remaining.append(cmd)

        atomic_write_text(cmd_path, json.dumps(remaining, ensure_ascii=False))
        return applied

    def resolve_batch_checkout_requests(
        self,
        requests: list[tuple[int, str]],
        *,
        step_idx: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Resolve concurrent tool checkouts deterministically via seeded tiebreak (INV-H03 / FND-02)."""
        eff_step = int(self._step_idx if step_idx is None else step_idx)
        by_asset: dict[str, list[int]] = {}
        for aid, acode in requests:
            by_asset.setdefault(str(acode).strip(), []).append(int(aid))

        results: dict[str, dict[str, Any]] = {}
        for acode in sorted(by_asset):
            ast = self._assets.get(acode)
            contenders = sorted(set(by_asset[acode]))
            if ast is None:
                results[acode] = {"ok": False, "code": "ASSET_NOT_FOUND", "contenders": contenders}
                continue
            if not ast.get("portable"):
                results[acode] = {"ok": False, "code": "ASSET_NOT_PORTABLE", "contenders": contenders}
                continue
            if ast["status"] != "AVAILABLE":
                results[acode] = {"ok": False, "code": f"ASSET_{ast['status']}", "contenders": contenders}
                continue
            winner = _resolve_deterministic_winner(
                contenders,
                run_seed=self._run_seed,
                step_idx=eff_step,
                resource_key=acode,
            )
            ast["status"] = "CHECKED_OUT"
            ast["holder_agent_id"] = winner
            self._agent_inventory.setdefault(winner, [])
            if acode not in self._agent_inventory[winner]:
                self._agent_inventory[winner].append(acode)
            results[acode] = {
                "ok": True,
                "winner_agent_id": winner,
                "losers": [c for c in contenders if c != winner],
                "step_idx": eff_step,
            }
        self._write_shared_ipc_state_sync()
        return results

    def reserve_checkout_tool(self, agent_id: int, asset_code: str) -> None:
        """Queue a reservation to be deterministically committed at step() (reservation-commit mode)."""
        acode = str(asset_code).strip()
        if acode:
            self._pending_reservations.setdefault(acode, set()).add(int(agent_id))

    def commit_step_reservations(self, *, step_idx: int | None = None) -> dict[str, dict[str, Any]]:
        """Commit all pending reservations using deterministic seeded tiebreak."""
        if not self._pending_reservations:
            return {}
        reqs: list[tuple[int, str]] = []
        for acode, aids in sorted(self._pending_reservations.items()):
            for aid in sorted(aids):
                reqs.append((aid, acode))
        self._pending_reservations.clear()
        return self.resolve_batch_checkout_requests(reqs, step_idx=step_idx)

    @tool(readonly=True)
    async def observe_nearby_assets(
        self,
        agent_id: int,
        zone_key: str = "",
        category: str = "",
    ) -> dict[str, Any]:
        """Quan sát các công cụ, hạ tầng và phương tiện vật lý hiện có tại khu vực hoặc trên toàn khu."""
        aid = effective_caller_agent_id(agent_id)
        zfilter = zone_key.strip()
        cfilter = category.strip().lower()
        async with self._lock:
            matched_assets = [
                {
                    "asset_code": a["asset_code"],
                    "asset_key": a["asset_key"],
                    "name": a["name"],
                    "category": a["category"],
                    "icon_emoji": a["icon_emoji"],
                    "zone_key": a["zone_key"],
                    "floor": a["floor"],
                    "status": a["status"],
                    "durability": a["durability"],
                    "holder_agent_id": a["holder_agent_id"],
                    "queue_length": len(a["queue"]),
                    "queue_capacity": a["queue_capacity"],
                    "tags": a["tags"],
                }
                for a in self._assets.values()
                if (not zfilter or a["zone_key"] == zfilter)
                and (not cfilter or a["category"].lower() == cfilter)
            ]
            matched_vehicles = [
                {
                    "vehicle_code": v["vehicle_code"],
                    "name": v["name"],
                    "vehicle_type": v["vehicle_type"],
                    "icon_emoji": v["icon_emoji"],
                    "zone_key": v["zone_key"],
                    "floor": v["floor"],
                    "speed_mps": v["speed_mps"],
                    "status": v["status"],
                    "driver_agent_id": v["driver_agent_id"],
                    "fuel_or_battery_pct": v["fuel_or_battery_pct"],
                }
                for v in self._vehicles.values()
                if not zfilter or v["zone_key"] == zfilter
            ]
            held = list(self._agent_inventory.get(aid, []))
            veh_code = self._agent_vehicles.get(aid)
        return {
            "ok": True,
            "agent_id": aid,
            "held_assets": held,
            "active_vehicle": veh_code,
            "assets": matched_assets,
            "vehicles": matched_vehicles,
        }

    @tool(readonly=False)
    async def checkout_asset_tool(
        self,
        agent_id: int,
        asset_code: str,
        note: str = "",
    ) -> dict[str, Any]:
        """Lấy/mượn một công cụ cầm tay từ kho hoặc vị trí đặt để mang theo xử lý công việc/sự cố."""
        aid = effective_caller_agent_id(agent_id)
        acode = asset_code.strip()
        _, _, role_code = self._persona_meta(aid)
        async with self._lock:
            ast = self._assets.get(acode)
            if ast is None:
                return {"ok": False, "code": "ASSET_NOT_FOUND", "error": f"Không tìm thấy vật thể '{acode}'."}
            if not ast.get("portable"):
                return {
                    "ok": False,
                    "code": "ASSET_NOT_PORTABLE",
                    "error": f"'{ast['name']}' là hạ tầng cố định, không thể mang đi.",
                }
            if ast["status"] == "BROKEN":
                return {"ok": False, "code": "ASSET_BROKEN", "error": f"'{ast['name']}' đang bị hỏng, không thể sử dụng."}
            if ast["status"] != "AVAILABLE":
                return {
                    "ok": False,
                    "code": "ASSET_UNAVAILABLE",
                    "holder_agent_id": ast.get("holder_agent_id"),
                    "error": f"'{ast['name']}' hiện đang ở trạng thái {ast['status']}.",
                }
            req_roles = ast.get("required_roles") or []
            if req_roles and role_code and role_code not in req_roles:
                return {
                    "ok": False,
                    "code": "ROLE_NOT_AUTHORIZED_FOR_TOOL",
                    "required_roles": req_roles,
                    "error": f"Vai trò '{role_code}' không được phép sử dụng '{ast['name']}'.",
                }
            ast["status"] = "CHECKED_OUT"
            ast["holder_agent_id"] = aid
            self._agent_inventory.setdefault(aid, [])
            if acode not in self._agent_inventory[aid]:
                self._agent_inventory[aid].append(acode)
            self._write_shared_ipc_state_sync()
            ast_copy = dict(ast)

        self._emit_asset_event(
            aid=aid,
            action="checkout_asset_tool",
            summary=f"Đã lấy dụng cụ [{acode}] {ast_copy['name']}" + (f" ({note.strip()[:80]})" if note.strip() else ""),
            details={"asset_code": acode, "asset_name": ast_copy["name"], "zone_key": ast_copy["zone_key"]},
        )
        return {"ok": True, "asset": ast_copy}

    @tool(readonly=False)
    async def return_asset_tool(
        self,
        agent_id: int,
        asset_code: str,
        zone_key: str = "",
    ) -> dict[str, Any]:
        """Trả lại công cụ cầm tay đang mang theo về khu vực lưu trữ."""
        aid = effective_caller_agent_id(agent_id)
        acode = asset_code.strip()
        async with self._lock:
            ast = self._assets.get(acode)
            if ast is None:
                return {"ok": False, "code": "ASSET_NOT_FOUND", "error": f"Không tìm thấy vật thể '{acode}'."}
            if ast.get("holder_agent_id") != aid:
                return {"ok": False, "code": "NOT_ASSET_HOLDER", "error": f"Bạn hiện không nắm giữ '{ast['name']}'."}
            ast["holder_agent_id"] = None
            ast["deployed_zone"] = None
            ast["deployed_incident_id"] = None
            ast["status"] = "AVAILABLE" if float(ast["durability"]) > 0 else "BROKEN"
            if zone_key.strip():
                ast["zone_key"] = zone_key.strip()
            inv = self._agent_inventory.get(aid, [])
            if acode in inv:
                inv.remove(acode)
            self._write_shared_ipc_state_sync()
            ast_copy = dict(ast)

        self._emit_asset_event(
            aid=aid,
            action="return_asset_tool",
            summary=f"Đã trả dụng cụ [{acode}] {ast_copy['name']} tại {ast_copy['zone_key']}",
            details={"asset_code": acode, "zone_key": ast_copy["zone_key"]},
        )
        return {"ok": True, "asset": ast_copy}

    @tool(readonly=False)
    async def deploy_asset_tool(
        self,
        agent_id: int,
        asset_code: str,
        target_zone: str = "",
        target_incident_id: str = "",
    ) -> dict[str, Any]:
        """Triển khai công cụ cầm tay đang nắm giữ tại hiện trường để xử lý sự cố (VD: đặt bơm ngập, xả bình CO2, dùng đồng hồ đo)."""
        aid = effective_caller_agent_id(agent_id)
        acode = asset_code.strip()
        async with self._lock:
            ast = self._assets.get(acode)
            if ast is None:
                return {"ok": False, "code": "ASSET_NOT_FOUND", "error": f"Không tìm thấy vật thể '{acode}'."}
            if ast.get("holder_agent_id") != aid:
                return {
                    "ok": False,
                    "code": "NOT_ASSET_HOLDER",
                    "error": f"Bạn cần gọi checkout_asset_tool lấy '{ast['name']}' trước khi triển khai.",
                }
            if ast["status"] == "BROKEN":
                return {"ok": False, "code": "ASSET_BROKEN", "error": f"'{ast['name']}' đã hỏng."}
            dest_zone = target_zone.strip() or ast["zone_key"]
            ast["status"] = "DEPLOYED"
            ast["zone_key"] = dest_zone
            ast["deployed_zone"] = dest_zone
            ast["deployed_incident_id"] = target_incident_id.strip() or None
            ast["durability"] = round(max(0.0, float(ast["durability"]) - 5.0), 2)
            self._write_shared_ipc_state_sync()
            ast_copy = dict(ast)

        self._emit_asset_event(
            aid=aid,
            action="deploy_asset_tool",
            summary=f"Triển khai [{acode}] {ast_copy['name']} tại {dest_zone}"
            + (f" cho sự vụ {target_incident_id}" if target_incident_id.strip() else ""),
            details={
                "asset_code": acode,
                "target_zone": dest_zone,
                "target_incident_id": target_incident_id.strip() or None,
            },
        )
        return {"ok": True, "asset": ast_copy}

    @tool(readonly=False)
    async def interact_infrastructure(
        self,
        agent_id: int,
        asset_code: str,
        action: str = "use",
    ) -> dict[str, Any]:
        """Tương tác với hạ tầng có hàng đợi/trạng thái (thang máy, barie, quầy lễ tân, trạm bơm): action='use'|'leave_queue'|'repair'."""
        aid = effective_caller_agent_id(agent_id)
        acode = asset_code.strip()
        act = action.strip().lower() or "use"
        async with self._lock:
            ast = self._assets.get(acode)
            if ast is None:
                return {"ok": False, "code": "ASSET_NOT_FOUND", "error": f"Không tìm thấy hạ tầng '{acode}'."}

            if act == "leave_queue":
                if aid in ast["queue"]:
                    ast["queue"].remove(aid)
                if aid in ast["in_service"]:
                    ast["in_service"].remove(aid)
                if (self._agent_queue_waits.get(aid) or {}).get("asset_code") == acode:
                    self._agent_queue_waits.pop(aid, None)
                self._write_shared_ipc_state_sync()
                return {"ok": True, "action": "leave_queue", "asset_code": acode}

            if act == "repair":
                needed_tags = set(ast.get("repair_tags") or ["electrical", "plumbing", "elevator"])
                held_codes = self._agent_inventory.get(aid, [])
                has_tool = any(
                    needed_tags.intersection(set(self._assets[c].get("tags") or []))
                    for c in held_codes
                    if c in self._assets
                )
                if not has_tool:
                    return {
                        "ok": False,
                        "code": "MISSING_REQUIRED_TOOL",
                        "required_tags": sorted(needed_tags),
                        "error": f"Cần mang theo dụng cụ chuyên dụng ({', '.join(sorted(needed_tags))}) để sửa '{ast['name']}'.",
                    }
                ast["status"] = "AVAILABLE"
                ast["durability"] = 100.0
                self._write_shared_ipc_state_sync()
                self._emit_asset_event(
                    aid=aid,
                    action="interact_infrastructure",
                    summary=f"Đã sửa chữa xong hạ tầng [{acode}] {ast['name']}",
                    details={"asset_code": acode, "action": "repair"},
                )
                return {"ok": True, "action": "repair", "asset": dict(ast)}

            # Default action: "use"
            if ast["status"] in {"BROKEN", "MAINTENANCE"}:
                return {
                    "ok": False,
                    "code": "ASSET_BROKEN",
                    "status": ast["status"],
                    "error": f"Hạ tầng '{ast['name']}' đang ở trạng thái {ast['status']}, không thể sử dụng.",
                }

            cap = max(1, int(ast.get("queue_capacity") or 1))
            if aid in ast["in_service"]:
                return {"ok": True, "queued": False, "status": "IN_SERVICE", "asset_code": acode}
            if len(ast["in_service"]) < cap:
                ast["in_service"].append(aid)
                ast["status"] = "IN_USE"
                self._write_shared_ipc_state_sync()
                self._emit_asset_event(
                    aid=aid,
                    action="interact_infrastructure",
                    summary=f"Sử dụng hạ tầng [{acode}] {ast['name']}",
                    details={"asset_code": acode, "queued": False},
                )
                return {"ok": True, "queued": False, "status": "IN_SERVICE", "asset_code": acode}

            if aid not in ast["queue"]:
                ast["queue"].append(aid)
            qpos = ast["queue"].index(aid) + 1
            self._agent_queue_waits.setdefault(aid, {"asset_code": acode, "wait_ticks": 0})
            self._agent_queue_waits[aid]["asset_code"] = acode
            self._write_shared_ipc_state_sync()

        self._emit_asset_event(
            aid=aid,
            action="interact_infrastructure",
            summary=f"Đang xếp hàng vị trí #{qpos} tại [{acode}] {ast['name']}",
            details={"asset_code": acode, "queued": True, "queue_position": qpos},
        )
        return {
            "ok": True,
            "queued": True,
            "status": "QUEUED",
            "queue_position": qpos,
            "asset_code": acode,
        }

    @tool(readonly=False)
    async def board_or_leave_vehicle(
        self,
        agent_id: int,
        vehicle_code: str,
        action: str = "board",
    ) -> dict[str, Any]:
        """Lên hoặc rời phương tiện di chuyển (xe điện BQL, xe tuần tra, ô tô, xe máy) để thay đổi tốc độ di chuyển đa phương tiện."""
        aid = effective_caller_agent_id(agent_id)
        vcode = vehicle_code.strip()
        act = action.strip().lower() or "board"
        _, _, role_code = self._persona_meta(aid)

        async with self._lock:
            veh = self._vehicles.get(vcode)
            if veh is None:
                return {"ok": False, "code": "VEHICLE_NOT_FOUND", "error": f"Không tìm thấy phương tiện '{vcode}'."}

            if act == "leave":
                if veh.get("driver_agent_id") == aid:
                    veh["driver_agent_id"] = None
                if aid in veh["passengers"]:
                    veh["passengers"].remove(aid)
                if not veh["driver_agent_id"] and not veh["passengers"] and veh["status"] != "BROKEN":
                    veh["status"] = "PARKED"
                if self._agent_vehicles.get(aid) == vcode:
                    self._agent_vehicles.pop(aid, None)
                self._write_shared_ipc_state_sync()
                vcopy = dict(veh)
                self._emit_asset_event(
                    aid=aid,
                    action="board_or_leave_vehicle",
                    summary=f"Đã rời phương tiện [{vcode}] {vcopy['name']}",
                    details={"vehicle_code": vcode, "action": "leave"},
                )
                return {"ok": True, "action": "leave", "vehicle": vcopy}

            # Default action: "board"
            if veh["status"] in {"BROKEN", "MAINTENANCE"}:
                return {"ok": False, "code": "VEHICLE_BROKEN", "error": f"Phương tiện '{veh['name']}' đang hỏng."}
            if float(veh["fuel_or_battery_pct"]) <= 2.0:
                return {"ok": False, "code": "VEHICLE_EMPTY_BATTERY", "error": f"'{veh['name']}' đã hết pin/nhiên liệu."}
            req_roles = veh.get("required_roles") or []
            if req_roles and role_code and role_code not in req_roles:
                return {
                    "ok": False,
                    "code": "ROLE_NOT_AUTHORIZED_FOR_VEHICLE",
                    "required_roles": req_roles,
                    "error": f"Vai trò '{role_code}' không có quyền lái '{veh['name']}'.",
                }
            occupied = (1 if veh.get("driver_agent_id") is not None else 0) + len(veh["passengers"])
            if occupied >= int(veh["capacity"]) and veh.get("driver_agent_id") != aid and aid not in veh["passengers"]:
                return {"ok": False, "code": "VEHICLE_FULL", "error": f"Phương tiện '{veh['name']}' đã đủ chỗ."}

            # Leave any previous vehicle first
            prev_vcode = self._agent_vehicles.get(aid)
            if prev_vcode and prev_vcode != vcode and prev_vcode in self._vehicles:
                pv = self._vehicles[prev_vcode]
                if pv.get("driver_agent_id") == aid:
                    pv["driver_agent_id"] = None
                if aid in pv["passengers"]:
                    pv["passengers"].remove(aid)
                if not pv["driver_agent_id"] and not pv["passengers"] and pv["status"] != "BROKEN":
                    pv["status"] = "PARKED"

            if veh.get("driver_agent_id") is None:
                veh["driver_agent_id"] = aid
            elif veh.get("driver_agent_id") != aid and aid not in veh["passengers"]:
                veh["passengers"].append(aid)
            veh["status"] = "IN_USE"
            self._agent_vehicles[aid] = vcode
            self._write_shared_ipc_state_sync()
            vcopy = dict(veh)

        self._emit_asset_event(
            aid=aid,
            action="board_or_leave_vehicle",
            summary=f"Đã lên phương tiện [{vcode}] {vcopy['name']} ({vcopy['vehicle_type']}, {vcopy['speed_mps']} m/s)",
            details={"vehicle_code": vcode, "action": "board", "speed_mps": vcopy["speed_mps"]},
        )
        return {"ok": True, "action": "board", "vehicle": vcopy}

    async def step(self, tick: int, t: datetime):
        self.t = t
        async with self._lock:
            self._step_idx += 1
            step_idx = self._step_idx

            # 1. Apply any pending WorldEvent / external asset damage commands
            damage_applied = self._apply_damage_commands_sync()
            for item in damage_applied:
                self._emit_asset_event(
                    aid=None,
                    action="asset_damage_applied",
                    summary=f"Cập nhật trạng thái vật lý: {item.get('asset_code') or item.get('vehicle_code')} -> {item.get('status')} ({item.get('reason')})",
                    ok=item.get("status") != "BROKEN",
                    details=item,
                )

            # 2. Commit any pending reservation-mode checkouts deterministically
            self.commit_step_reservations(step_idx=step_idx)

            # 3. Advance infrastructure queues & increment queue wait ticks
            for ast in self._assets.values():
                if ast["category"] != "infrastructure":
                    continue
                if ast["status"] == "BROKEN":
                    for q_aid in ast["queue"]:
                        entry = self._agent_queue_waits.setdefault(
                            q_aid, {"asset_code": ast["asset_code"], "wait_ticks": 0}
                        )
                        entry["wait_ticks"] = int(entry.get("wait_ticks", 0)) + 1
                    continue
                # Complete current service slot(s) and pull next from queue
                ast["in_service"].clear()
                cap = max(1, int(ast.get("queue_capacity") or 1))
                while ast["queue"] and len(ast["in_service"]) < cap:
                    next_aid = ast["queue"].pop(0)
                    ast["in_service"].append(next_aid)
                    if (self._agent_queue_waits.get(next_aid) or {}).get("asset_code") == ast["asset_code"]:
                        self._agent_queue_waits.pop(next_aid, None)
                ast["status"] = "IN_USE" if ast["in_service"] else "AVAILABLE"
                for q_aid in ast["queue"]:
                    entry = self._agent_queue_waits.setdefault(
                        q_aid, {"asset_code": ast["asset_code"], "wait_ticks": 0}
                    )
                    entry["wait_ticks"] = int(entry.get("wait_ticks", 0)) + 1

            # 4. Rev-3: Consume vehicle_dispatch_commands.json (read-only cursor) & advance emergency vehicle kinematics
            self._consume_vehicle_dispatch_commands_and_move_sync(tick)

            # 4b. Gentle battery/fuel drain for active vehicles
            for veh in self._vehicles.values():
                if veh["status"] in {"IN_USE", "EN_ROUTE"}:
                    veh["fuel_or_battery_pct"] = round(max(0.0, float(veh["fuel_or_battery_pct"]) - 1.5), 2)

            # 5. Write atomic IPC state snapshot + per-tick history for INV-H03 Replay Parity (FND-R3-02)
            ipc_snap = self.build_ipc_snapshot()
            self._write_shared_ipc_state_sync()
            rdir = self._resolve_run_dir()
            if rdir is not None and step_idx > 0:
                hist_p = rdir / "state" / "physical_assets_history.jsonl"
                hist_p.parent.mkdir(parents=True, exist_ok=True)
                with hist_p.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(ipc_snap, ensure_ascii=False) + "\n")

            # 6. Persist ENV_STATE.json & storage records
            if self._workspace_root is not None:
                env_state_path = self._workspace_root / _STATE_REL
                env_state_path.parent.mkdir(parents=True, exist_ok=True)
                state_out = {**ipc_snap, "last_dispatch_cmd_id": int(self._last_dispatch_cmd_id)}
                atomic_write_text(env_state_path, json.dumps(state_out, ensure_ascii=False))

            records = []
            for aid in sorted(self._personas):
                records.append(
                    {
                        "agent_id": aid,
                        "held_assets_count": len(self._agent_inventory.get(aid, [])),
                        "active_vehicle_code": self._agent_vehicles.get(aid) or "",
                        "queue_wait_ticks": int((self._agent_queue_waits.get(aid) or {}).get("wait_ticks", 0)),
                    }
                )
            total_assets = len(self._assets)
            checked_out = sum(1 for a in self._assets.values() if a["status"] in {"CHECKED_OUT", "DEPLOYED"})
            broken_cnt = sum(1 for a in self._assets.values() if a["status"] == "BROKEN")
            queued_cnt = sum(len(a["queue"]) for a in self._assets.values())
            active_vehs = sum(1 for v in self._vehicles.values() if v["status"] == "IN_USE")

        await self._write_agent_state_batch(step_idx, t, records)
        await self._write_env_state(
            step_idx,
            t,
            total_assets=total_assets,
            checked_out_assets=checked_out,
            broken_assets=broken_cnt,
            queued_agents=queued_cnt,
            active_vehicles=active_vehs,
        )

    def _consume_vehicle_dispatch_commands_and_move_sync(self, tick: int) -> None:
        """Read-only consumer of state/vehicle_dispatch_commands.json + deterministic vehicle kinematics (FND-R3-03/04)."""
        rdir = self._resolve_run_dir()
        if rdir is not None:
            cmd_path = rdir / "state" / "vehicle_dispatch_commands.json"
            if cmd_path.is_file():
                try:
                    raw = json.loads(cmd_path.read_text(encoding="utf-8"))
                    cmds = raw.get("commands") if isinstance(raw, dict) else []
                    for cmd in cmds or []:
                        if not isinstance(cmd, dict):
                            continue
                        cid = int(cmd.get("command_id") or 0)
                        if cid <= self._last_dispatch_cmd_id:
                            continue
                        self._last_dispatch_cmd_id = cid
                        vcode = str(cmd.get("vehicle_code") or "").strip()
                        veh = self._vehicles.get(vcode)
                        if veh is None:
                            continue
                        act = str(cmd.get("action") or "dispatch").lower()
                        if act == "dispatch":
                            ex = float(cmd.get("entry_x_pct") if cmd.get("entry_x_pct") is not None else veh["x_pct"])
                            ey = float(cmd.get("entry_y_pct") if cmd.get("entry_y_pct") is not None else veh["y_pct"])
                            tx = float(cmd.get("target_x_pct") if cmd.get("target_x_pct") is not None else ex)
                            ty = float(cmd.get("target_y_pct") if cmd.get("target_y_pct") is not None else ey)
                            veh["entry_zone"] = str(cmd.get("entry_zone") or veh.get("entry_zone") or veh["zone_key"])
                            veh["zone_key"] = veh["entry_zone"]
                            veh["x_pct"] = round(ex, 2)
                            veh["y_pct"] = round(ey, 2)
                            veh["target_zone"] = str(cmd.get("target_zone") or veh["zone_key"])
                            veh["target_x_pct"] = round(tx, 2)
                            veh["target_y_pct"] = round(ty, 2)
                            veh["route_polyline"] = [[round(ex, 2), round(ey, 2)], [round(tx, 2), round(ty, 2)]]
                            veh["assigned_agent_ids"] = [int(a) for a in (cmd.get("assigned_agent_ids") or [])]
                            veh["status"] = "EN_ROUTE"
                            veh["lifecycle_status"] = "EN_ROUTE"
                            veh["siren_active"] = True
                            self._emit_asset_event(
                                aid=veh["assigned_agent_ids"][0] if veh["assigned_agent_ids"] else None,
                                action="emergency_vehicle_dispatched",
                                summary=f"{veh['icon_emoji']} {veh['name']} xuất kích từ {veh['entry_zone']} tới {veh['target_zone']}",
                                details={"vehicle_code": vcode, "target_zone": veh["target_zone"], "vehicle_subtype": veh.get("vehicle_subtype")},
                            )
                        elif act == "recall":
                            ex = float(cmd.get("entry_x_pct") if cmd.get("entry_x_pct") is not None else 17.0)
                            ey = float(cmd.get("entry_y_pct") if cmd.get("entry_y_pct") is not None else 81.5)
                            veh["zone_key"] = str(cmd.get("entry_zone") or veh.get("entry_zone") or "SEC_CONTROL")
                            veh["x_pct"] = round(ex, 2)
                            veh["y_pct"] = round(ey, 2)
                            veh["target_zone"] = None
                            veh["target_x_pct"] = None
                            veh["target_y_pct"] = None
                            veh["route_polyline"] = []
                            veh["status"] = "STANDBY_OFFMAP" if veh.get("standby_only") else "PARKED"
                            veh["lifecycle_status"] = "STANDBY_OFFMAP" if veh.get("standby_only") else "PARKED"
                            veh["siren_active"] = False
                except (OSError, ValueError):
                    pass

        # Advance EN_ROUTE emergency vehicles toward target_zone (emergency speed ~12-14 m/s reaches target within 1 tick)
        for veh in self._vehicles.values():
            if veh.get("lifecycle_status") == "EN_ROUTE" and veh.get("target_x_pct") is not None:
                tx = float(veh["target_x_pct"])
                ty = float(veh["target_y_pct"])
                veh["x_pct"] = round(tx, 2)
                veh["y_pct"] = round(ty, 2)
                if veh.get("target_zone"):
                    veh["zone_key"] = str(veh["target_zone"])
                veh["status"] = "IN_USE"
                veh["lifecycle_status"] = "ON_SCENE"
                veh["siren_active"] = True
                self._emit_asset_event(
                    aid=veh["assigned_agent_ids"][0] if veh.get("assigned_agent_ids") else None,
                    action="emergency_vehicle_arrived",
                    summary=f"{veh['icon_emoji']} {veh['name']} đã tới hiện trường {veh['zone_key']}",
                    details={"vehicle_code": veh["vehicle_code"], "zone_key": veh["zone_key"], "vehicle_subtype": veh.get("vehicle_subtype")},
                )

    async def to_workspace(self, workspace_path: Path | None = None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        async with self._lock:
            env_state_path = self._workspace_root / _STATE_REL
            env_state_path.parent.mkdir(parents=True, exist_ok=True)
            state_out = {**self.build_ipc_snapshot(), "last_dispatch_cmd_id": int(self._last_dispatch_cmd_id)}
            atomic_write_text(env_state_path, json.dumps(state_out, ensure_ascii=False, indent=2))

    async def restore(self, workspace_path: Path) -> bool:
        if workspace_path is None:
            return False
        self._bind_workspace(workspace_path)
        state_path = Path(workspace_path) / _STATE_REL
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
            self._last_dispatch_cmd_id = int(snap.get("last_dispatch_cmd_id") or 0)
            if isinstance(snap.get("assets"), dict):
                self._assets = {str(k): dict(v) for k, v in snap["assets"].items() if isinstance(v, dict)}
            if isinstance(snap.get("vehicles"), dict):
                self._vehicles = {str(k): dict(v) for k, v in snap["vehicles"].items() if isinstance(v, dict)}
            self._write_shared_ipc_state_sync()
        return True
