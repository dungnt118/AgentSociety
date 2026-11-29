"""Minimal Household & Wallet Environment (WI-H1, DEC-V3-12=OPT-12-A)."""

from __future__ import annotations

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
_BLOCKED_LIFE_STATES = frozenset({"HOSPITALIZED", "INCAPACITATED"})


class HouseholdEconomyEnv(EnvBase):
    """Môi trường Hộ gia đình (đồng vị trí, người phụ thuộc, sơ tán cùng hộ) & Ví thu/chi/hạn mức (WI-H1)."""

    FASTPATH_ALLOWED_TOOLS: ClassVar[frozenset[str]] = frozenset(
        {
            "observe_household_wallet",
            "spend_from_wallet",
            "receive_income",
            "evacuate_household",
        }
    )

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("household_id", "TEXT"),
        ColumnDef("wallet_balance_vnd", "REAL"),
        ColumnDef("evacuation_status", "TEXT"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_households", "INTEGER"),
        ColumnDef("evacuating_households", "INTEGER"),
        ColumnDef("total_wallet_balance_vnd", "REAL"),
    ]
    STEP_PHASE_ORDER = 40

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Môi trường quản lý hộ gia đình tối thiểu (thành viên, người phụ thuộc, sơ tán cùng hộ) "
            "và ví tài chính (thu nhập, chi tiêu mua sắm qua connector, giới hạn hạn mức tín dụng)."
        )

    def __init__(
        self,
        personas: list[dict[str, Any]] | None = None,
        social_household_map: dict[str, dict[str, Any]] | dict[int, dict[str, Any]] | None = None,
        events_log_path: str | None = None,
        run_dir: str | None = None,
        **_: Any,
    ) -> None:
        super().__init__()
        self._personas: dict[int, dict[str, Any]] = {
            int(p["agent_id"]): dict(p)
            for p in (personas or [])
            if p.get("agent_id") is not None
        }
        self._cfg_map: dict[int, dict[str, Any]] = {
            int(k): dict(v)
            for k, v in (social_household_map or {}).items()
            if isinstance(v, dict)
        }
        self._events_log_path = Path(events_log_path) if events_log_path else None
        self._run_dir: Path | None = (
            Path(run_dir)
            if run_dir
            else (self._events_log_path.parent if self._events_log_path else None)
        )
        self._step_idx = 0
        self._last_settled_date: str | None = None

        self._households: dict[str, dict[str, Any]] = {}
        self._wallets: dict[str, dict[str, Any]] = {}
        self._agent_to_hh: dict[int, str] = {}
        self._init_households_and_wallets()

    def _init_households_and_wallets(self) -> None:
        for aid in sorted(self._personas):
            meta = self._personas[aid]
            zkey = str(meta.get("home_zone") or "LOBBY_MAIN")
            cfg = self._cfg_map.get(aid) or {}
            hh_id = str(cfg.get("household_id") or f"HH-{zkey}-{aid}").strip()
            self._agent_to_hh[aid] = hh_id

            hh = self._households.get(hh_id)
            if hh is None:
                hh = {
                    "household_id": hh_id,
                    "home_zone": zkey,
                    "head_agent_id": aid,
                    "members": [],
                    "dependents": [],
                    "evacuation_status": "HOME",
                    "evacuation_target_zone": None,
                    "evacuation_target_checkpoint": None,
                }
                self._households[hh_id] = hh

            if aid not in hh["members"]:
                hh["members"].append(aid)
            if str(cfg.get("household_role") or "").upper() == "HEAD":
                hh["head_agent_id"] = aid

            for dep in cfg.get("dependents") or []:
                if isinstance(dep, dict):
                    dep_copy = {
                        "name": str(dep.get("name") or "Thành viên phụ thuộc"),
                        "relation": str(dep.get("relation") or "dependent"),
                        "age": dep.get("age"),
                        "current_zone": zkey,
                    }
                    if not any(d["name"] == dep_copy["name"] for d in hh["dependents"]):
                        hh["dependents"].append(dep_copy)

            w_cfg = cfg.get("wallet") if isinstance(cfg.get("wallet"), dict) else {}
            if hh_id not in self._wallets:
                is_bql = str(meta.get("group_type") or "").upper() == "BQL"
                self._wallets[hh_id] = {
                    "household_id": hh_id,
                    "balance_vnd": round(float(w_cfg.get("balance_vnd", 15_000_000.0)), 2),
                    "credit_limit_vnd": round(max(0.0, float(w_cfg.get("credit_limit_vnd", 5_000_000.0))), 2),
                    "monthly_income_vnd": round(max(0.0, float(w_cfg.get("monthly_income_vnd", 22_000_000.0 if not is_bql else 16_000_000.0))), 2),
                    "daily_expense_vnd": round(max(0.0, float(w_cfg.get("daily_expense_vnd", 250_000.0))), 2),
                    "ledger": [],
                }
            elif w_cfg:
                # If head explicitly specifies wallet params, apply them
                if str(cfg.get("household_role") or "").upper() == "HEAD":
                    w = self._wallets[hh_id]
                    if w_cfg.get("balance_vnd") is not None:
                        w["balance_vnd"] = round(float(w_cfg["balance_vnd"]), 2)
                    if w_cfg.get("credit_limit_vnd") is not None:
                        w["credit_limit_vnd"] = round(max(0.0, float(w_cfg["credit_limit_vnd"])), 2)
                    if w_cfg.get("monthly_income_vnd") is not None:
                        w["monthly_income_vnd"] = round(max(0.0, float(w_cfg["monthly_income_vnd"])), 2)
                    if w_cfg.get("daily_expense_vnd") is not None:
                        w["daily_expense_vnd"] = round(max(0.0, float(w_cfg["daily_expense_vnd"])), 2)

    def _resolve_run_dir(self) -> Path | None:
        if self._run_dir is not None:
            return self._run_dir
        if self._workspace_root is not None:
            if self._workspace_root.parent.name == "env":
                return self._workspace_root.parent.parent
            return self._workspace_root.parent
        return None

    def _read_life_state(self, aid: int) -> str:
        rdir = self._resolve_run_dir()
        if rdir is None:
            return "ACTIVE"
        life_p = rdir / "agents" / f"agent_{int(aid):04d}" / "state" / "life.json"
        if life_p.is_file():
            try:
                raw_ls = str(json.loads(life_p.read_text(encoding="utf-8")).get("life_state") or "ACTIVE").upper()
                return "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
            except Exception:
                pass
        return "ACTIVE"

    def _check_life_gate_error(self, aid: int, action: str) -> dict[str, Any] | None:
        ls = self._read_life_state(aid)
        if ls in _BLOCKED_LIFE_STATES:
            return {
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": ls,
                "error": f"Nhân vật đang ở trạng thái {ls}, không thể thực hiện '{action}'.",
            }
        return None

    def _ensure_hh_and_wallet(self, aid: int) -> tuple[dict[str, Any], dict[str, Any]]:
        hh_id = self._agent_to_hh.get(aid)
        if not hh_id or hh_id not in self._households:
            hh_id = f"HH-DEFAULT-{aid}"
            self._agent_to_hh[aid] = hh_id
            self._households[hh_id] = {
                "household_id": hh_id,
                "home_zone": "LOBBY_MAIN",
                "head_agent_id": aid,
                "members": [aid],
                "dependents": [],
                "evacuation_status": "HOME",
                "evacuation_target_zone": None,
                "evacuation_target_checkpoint": None,
            }
            self._wallets[hh_id] = {
                "household_id": hh_id,
                "balance_vnd": 15_000_000.0,
                "credit_limit_vnd": 5_000_000.0,
                "monthly_income_vnd": 20_000_000.0,
                "daily_expense_vnd": 250_000.0,
                "ledger": [],
            }
        return self._households[hh_id], self._wallets[hh_id]

    def _emit_event(
        self,
        *,
        stream: str,
        aid: int,
        action: str,
        summary: str,
        details: dict[str, Any],
    ) -> None:
        if self._events_log_path is None:
            return
        meta = self._personas.get(aid, {})
        append_urban_event(
            self._events_log_path,
            stream=stream,
            agent_id=aid,
            agent_name=str(meta.get("full_name") or f"Agent-{aid}"),
            role_title=str(meta.get("role_title") or ""),
            action=action,
            summary=summary,
            sim_time=getattr(self, "t", None),
            details=details,
        )

    @tool(readonly=True, kind="observe")
    async def observe_household_wallet(self, agent_id: int) -> dict[str, Any]:
        """Quan sát thông tin hộ gia đình (thành viên, người phụ thuộc, trạng thái sơ tán) và ví tài chính."""
        aid = effective_caller_agent_id(agent_id)
        hh, w = self._ensure_hh_and_wallet(aid)
        bal = float(w["balance_vnd"])
        lim = float(w["credit_limit_vnd"])
        return {
            "ok": True,
            "agent_id": aid,
            "household": {
                "household_id": hh["household_id"],
                "home_zone": hh["home_zone"],
                "head_agent_id": hh["head_agent_id"],
                "members": list(hh["members"]),
                "dependents": list(hh["dependents"]),
                "evacuation_status": hh["evacuation_status"],
                "evacuation_target_zone": hh.get("evacuation_target_zone"),
                "evacuation_target_checkpoint": hh.get("evacuation_target_checkpoint"),
            },
            "wallet": {
                "balance_vnd": bal,
                "credit_limit_vnd": lim,
                "available_to_spend_vnd": round(bal + lim, 2),
                "monthly_income_vnd": float(w["monthly_income_vnd"]),
                "daily_expense_vnd": float(w["daily_expense_vnd"]),
                "recent_ledger": list(w.get("ledger") or [])[-8:],
            },
        }

    @tool(readonly=False)
    async def spend_from_wallet(
        self,
        agent_id: int,
        amount_vnd: float,
        item_name: str,
        merchant: str = "",
        connector_ref: str = "",
    ) -> dict[str, Any]:
        """Chi tiêu/mua sắm từ ví hộ gia đình (kiểm tra chặt hạn mức -credit_limit_vnd)."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "spend_from_wallet")
        if blocked is not None:
            return blocked

        amt = round(float(amount_vnd), 2)
        if amt <= 0:
            return {"ok": False, "code": "INVALID_AMOUNT", "error": "Số tiền chi tiêu phải > 0."}

        hh, w = self._ensure_hh_and_wallet(aid)
        bal = float(w["balance_vnd"])
        lim = float(w["credit_limit_vnd"])
        if bal - amt < -lim - 1e-6:
            return {
                "ok": False,
                "code": "INSUFFICIENT_FUNDS",
                "balance_vnd": bal,
                "credit_limit_vnd": lim,
                "available_to_spend_vnd": round(bal + lim, 2),
                "requested_vnd": amt,
                "error": f"Số dư ({bal:,.0f}đ) + hạn mức ({lim:,.0f}đ) không đủ thanh toán {amt:,.0f}đ.",
            }

        w["balance_vnd"] = round(bal - amt, 2)
        entry = {
            "kind": "spend",
            "amount_vnd": -amt,
            "balance_after_vnd": w["balance_vnd"],
            "item_name": item_name.strip() or "Chi tiêu sinh hoạt",
            "merchant": merchant.strip(),
            "connector_ref": connector_ref.strip(),
            "actor_agent_id": aid,
            "tick": self._step_idx,
        }
        w.setdefault("ledger", []).append(entry)
        w["ledger"] = w["ledger"][-100:]
        self._emit_event(
            stream="HUMAN",
            aid=aid,
            action="wallet_spend",
            summary=f"[{hh['household_id']}] -{amt:,.0f}đ ({entry['item_name']})",
            details=entry,
        )
        return {
            "ok": True,
            "household_id": hh["household_id"],
            "spent_vnd": amt,
            "balance_vnd": w["balance_vnd"],
            "ledger_entry": entry,
        }

    @tool(readonly=False)
    async def receive_income(
        self,
        agent_id: int,
        amount_vnd: float,
        source: str = "income",
    ) -> dict[str, Any]:
        """Ghi nhận thu nhập vào ví hộ gia đình."""
        aid = effective_caller_agent_id(agent_id)
        amt = round(float(amount_vnd), 2)
        if amt <= 0:
            return {"ok": False, "code": "INVALID_AMOUNT", "error": "Số tiền thu nhập phải > 0."}
        hh, w = self._ensure_hh_and_wallet(aid)
        w["balance_vnd"] = round(float(w["balance_vnd"]) + amt, 2)
        entry = {
            "kind": "income",
            "amount_vnd": amt,
            "balance_after_vnd": w["balance_vnd"],
            "source": source.strip() or "income",
            "actor_agent_id": aid,
            "tick": self._step_idx,
        }
        w.setdefault("ledger", []).append(entry)
        w["ledger"] = w["ledger"][-100:]
        self._emit_event(
            stream="HUMAN",
            aid=aid,
            action="wallet_income",
            summary=f"[{hh['household_id']}] +{amt:,.0f}đ ({entry['source']})",
            details=entry,
        )
        return {
            "ok": True,
            "household_id": hh["household_id"],
            "received_vnd": amt,
            "balance_vnd": w["balance_vnd"],
        }

    @tool(readonly=False)
    async def evacuate_household(
        self,
        agent_id: int,
        target_zone: str,
        target_checkpoint_key: str = "",
        reason: str = "Sơ tán khẩn cấp",
    ) -> dict[str, Any]:
        """Sơ tán toàn bộ thành viên và người phụ thuộc trong hộ gia đình tới khu vực an toàn."""
        aid = effective_caller_agent_id(agent_id)
        blocked = self._check_life_gate_error(aid, "evacuate_household")
        if blocked is not None:
            return blocked

        hh, _ = self._ensure_hh_and_wallet(aid)
        tgt_zone = target_zone.strip()
        tgt_cp = target_checkpoint_key.strip().upper()
        if not tgt_zone and not tgt_cp:
            return {"ok": False, "code": "INVALID_TARGET", "error": "Cần chỉ định target_zone hoặc target_checkpoint_key."}

        hh["evacuation_status"] = "EVACUATING"
        hh["evacuation_target_zone"] = tgt_zone or None
        hh["evacuation_target_checkpoint"] = tgt_cp or None

        active_members = [
            m for m in hh["members"] if self._read_life_state(int(m)) not in _BLOCKED_LIFE_STATES
        ]
        if aid not in active_members:
            active_members.insert(0, aid)

        dep_names: list[str] = []
        for dep in hh["dependents"]:
            dep["current_zone"] = tgt_zone or dep.get("current_zone")
            dep_names.append(dep["name"])

        rdir = self._resolve_run_dir()
        if rdir is not None:
            state_dir = rdir / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            evac_path = state_dir / "household_evacuations.json"
            existing_cmds: list[dict[str, Any]] = []
            if evac_path.is_file():
                try:
                    loaded = json.loads(evac_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, list):
                        existing_cmds = loaded
                except Exception:
                    existing_cmds = []
            existing_cmds.append(
                {
                    "household_id": hh["household_id"],
                    "initiated_by": aid,
                    "member_agent_ids": active_members,
                    "dependents_evacuated": dep_names,
                    "target_zone": tgt_zone,
                    "target_checkpoint_key": tgt_cp,
                    "reason": reason.strip() or "Sơ tán theo hộ gia đình",
                    "applied": False,
                }
            )
            atomic_write_text(evac_path, json.dumps(existing_cmds, ensure_ascii=False, indent=2))

        self._emit_event(
            stream="SOCIAL",
            aid=aid,
            action="household_evacuate",
            summary=f"Hộ {hh['household_id']} ({len(active_members)} thành viên + {len(dep_names)} phụ thuộc) sơ tán -> {tgt_cp or tgt_zone}",
            details={
                "household_id": hh["household_id"],
                "members_evacuated": active_members,
                "dependents_evacuated": dep_names,
                "target_zone": tgt_zone,
                "target_checkpoint_key": tgt_cp,
            },
        )
        return {
            "ok": True,
            "household_id": hh["household_id"],
            "evacuation_status": hh["evacuation_status"],
            "members_evacuated": active_members,
            "dependents_evacuated": dep_names,
            "target_zone": tgt_zone,
            "target_checkpoint_key": tgt_cp,
        }

    async def step(self, tick: int, t: datetime) -> None:
        self.t = t
        self._step_idx += 1

        # 1. Daily income & expense settlement on simulation date rollover (AC-V3-10)
        if isinstance(t, datetime):
            cur_date = t.date().isoformat()
            if self._last_settled_date is None:
                self._last_settled_date = cur_date
            elif cur_date > self._last_settled_date:
                days_diff = max(1, (t.date() - datetime.fromisoformat(self._last_settled_date).date()).days)
                self._last_settled_date = cur_date
                for hh_id, w in sorted(self._wallets.items()):
                    daily_inc = round((float(w["monthly_income_vnd"]) / 30.0) * days_diff, 2)
                    daily_exp = round(float(w["daily_expense_vnd"]) * days_diff, 2)
                    net = round(daily_inc - daily_exp, 2)
                    lim = float(w["credit_limit_vnd"])
                    w["balance_vnd"] = round(max(-lim, float(w["balance_vnd"]) + net), 2)
                    entry = {
                        "kind": "daily_settlement",
                        "income_vnd": daily_inc,
                        "expense_vnd": daily_exp,
                        "net_vnd": net,
                        "balance_after_vnd": w["balance_vnd"],
                        "settled_date": cur_date,
                        "tick": self._step_idx,
                    }
                    w.setdefault("ledger", []).append(entry)
                    w["ledger"] = w["ledger"][-100:]
                    hh = self._households.get(hh_id) or {}
                    head_id = int(hh.get("head_agent_id") or 1)
                    self._emit_event(
                        stream="HUMAN",
                        aid=head_id,
                        action="daily_wallet_settlement",
                        summary=f"Quyết toán ngày {cur_date} [{hh_id}]: thu {daily_inc:,.0f}đ - chi {daily_exp:,.0f}đ (dư {w['balance_vnd']:,.0f}đ)",
                        details={"household_id": hh_id, **entry},
                    )

        # 2. Record agent & env state telemetry
        records: list[dict[str, Any]] = []
        for aid in sorted(self._personas):
            hh, w = self._ensure_hh_and_wallet(aid)
            records.append(
                {
                    "agent_id": aid,
                    "household_id": hh["household_id"],
                    "wallet_balance_vnd": float(w["balance_vnd"]),
                    "evacuation_status": hh["evacuation_status"],
                }
            )
        await self._write_agent_state_batch(self._step_idx, t, records)
        evac_cnt = sum(1 for h in self._households.values() if h.get("evacuation_status") == "EVACUATING")
        total_bal = round(sum(float(w["balance_vnd"]) for w in self._wallets.values()), 2)
        await self._write_env_state(
            self._step_idx,
            t,
            total_households=len(self._households),
            evacuating_households=evac_cnt,
            total_wallet_balance_vnd=total_bal,
        )

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        payload = {
            "step_idx": int(self._step_idx),
            "last_settled_date": self._last_settled_date,
            "households": self._households,
            "wallets": self._wallets,
            "agent_to_hh": {str(k): v for k, v in self._agent_to_hh.items()},
        }
        atomic_write_text(
            self._workspace_root / _STATE_REL,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    async def restore(self, workspace_path) -> bool:
        self._bind_workspace(workspace_path)
        state_path = self._workspace_root / _STATE_REL
        if not state_path.is_file():
            return False
        data = json.loads(state_path.read_text(encoding="utf-8"))
        self._step_idx = int(data.get("step_idx") or 0)
        self._last_settled_date = data.get("last_settled_date")
        self._households = dict(data.get("households") or self._households)
        self._wallets = dict(data.get("wallets") or self._wallets)
        raw_map = data.get("agent_to_hh") or {}
        if isinstance(raw_map, dict):
            self._agent_to_hh = {int(k): str(v) for k, v in raw_map.items()}
        return True
