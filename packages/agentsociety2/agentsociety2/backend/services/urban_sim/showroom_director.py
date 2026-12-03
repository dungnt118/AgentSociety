"""Showroom Director: Pre-Baked Branching Cinema (LRU Quota FND-08) & Hybrid Live-Shock <=1.5s (Phase 5, WI-11, AC-10)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from agentsociety2.agent.dual_model_router import (
    FastReactionBudget,
    build_fast_showroom_reaction,
)
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
)
from agentsociety2.backend.services.urban_sim.state_stream_protocol import (
    GLOBAL_SHOWROOM_HUB,
    derive_vfx_hints,
)

MAX_BRANCHES_PER_PROJECT = 12
MAX_COST_USD_PER_RUN_SHOWROOM = 0.25
CALIBRATION_LABEL = "UNVERIFIED_EXPLORATORY"


class ShowroomDirectorService:
    """Coordinates Pre-Baked Cinema Branches (FND-08 LRU cache) & Hybrid Live-Shock overlays without mutating core runs."""

    def __init__(self, max_branches_per_project: int = MAX_BRANCHES_PER_PROJECT) -> None:
        self._lock = threading.Lock()
        self._max_branches = max(3, int(max_branches_per_project))
        self._branches_by_project: dict[str, OrderedDict[str, dict[str, Any]]] = {}
        self._active_overlay_by_run: dict[tuple[str, str], dict[str, Any]] = {}
        self._spent_cost_by_run: dict[tuple[str, str], float] = {}

    def purge_project_showroom_cache(self, project_id: str) -> int:
        """Cascade delete all cached Showroom branches & overlays when a project is deleted (FND-08)."""
        with self._lock:
            removed = len(self._branches_by_project.pop(project_id, {}))
            stale_keys = [k for k in self._active_overlay_by_run if k[0] == project_id]
            for k in stale_keys:
                self._active_overlay_by_run.pop(k, None)
                self._spent_cost_by_run.pop(k, None)
        return removed

    def get_active_overlay(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            ov = self._active_overlay_by_run.get((project_id, run_id))
            return dict(ov) if ov else None

    def register_branch_lru(self, project_id: str, branch: dict[str, Any]) -> int:
        """Insert/refresh branch in bounded LRU cache per project, returning number of evicted branches (FND-08)."""
        bid = str(branch["branch_id"])
        evicted = 0
        with self._lock:
            od = self._branches_by_project.setdefault(project_id, OrderedDict())
            if bid in od:
                od.move_to_end(bid)
            od[bid] = branch
            while len(od) > self._max_branches:
                od.popitem(last=False)
                evicted += 1
        return evicted

    def _collect_project_context(
        self,
        session: Session,
        project_id: str,
    ) -> tuple[list[UrbanSimZone], list[UrbanSimPlacedAsset], list[dict[str, Any]]]:
        zones = list(
            session.exec(
                select(UrbanSimZone).where(UrbanSimZone.project_id == project_id).order_by(UrbanSimZone.sort_order)
            ).all()
        )
        assets = list(
            session.exec(
                select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == project_id)
            ).all()
        )
        personas = list(
            session.exec(
                select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id).order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        z_centers = {z.zone_key: (float(z.center_x_pct), float(z.center_y_pct)) for z in zones}
        agent_dicts: list[dict[str, Any]] = []
        for p in personas:
            cx, cy = z_centers.get(p.home_zone, (50.0, 50.0))
            agent_dicts.append(
                {
                    "agent_id": int(p.agent_id),
                    "full_name": p.full_name,
                    "role_code": p.role_code,
                    "zone_key": p.home_zone,
                    "x_pct": cx,
                    "y_pct": cy,
                }
            )
        return zones, assets, agent_dicts

    def list_or_build_prebaked_branches(
        self,
        session: Session,
        workspace: Path,
        project_id: str,
        run_id: str,
    ) -> dict[str, Any]:
        """Return instant Pre-Baked Cinema Branches grounded in the project's actual zones & physical assets."""
        _ = workspace
        proj = session.get(UrbanSimProject, project_id)
        run = session.get(UrbanSimRun, run_id)
        if proj is None or run is None or run.project_id != project_id:
            raise ValueError(f"Không tìm thấy lượt chạy '{run_id}' thuộc dự án '{project_id}'.")

        zones, assets, agents = self._collect_project_context(session, project_id)
        with self._lock:
            existing = self._branches_by_project.get(project_id)
            has_built = bool(existing and len(existing) >= 4)

        if not has_built:
            z_sec = next((z for z in zones if "SEC" in z.zone_key.upper() or "B1" in z.zone_key.upper()), zones[0] if zones else None)
            z_lobby = next((z for z in zones if "LOBBY" in z.zone_key.upper() or "SANH" in z.name.upper()), zones[0] if zones else None)
            z_tech = next((z for z in zones if "TECH" in z.zone_key.upper() or "ENG" in z.zone_key.upper()), zones[-1] if zones else None)
            barrier = next((a for a in assets if "barrier" in (a.asset_key or "").lower() or "BARRIER" in a.asset_code.upper()), assets[0] if assets else None)

            sec_key = z_sec.zone_key if z_sec else "LOBBY_MAIN"
            sec_xy = (float(z_sec.center_x_pct), float(z_sec.center_y_pct)) if z_sec else (20.0, 80.0)
            lob_key = z_lobby.zone_key if z_lobby else sec_key
            lob_xy = (float(z_lobby.center_x_pct), float(z_lobby.center_y_pct)) if z_lobby else (50.0, 50.0)
            tech_key = z_tech.zone_key if z_tech else sec_key
            tech_xy = (float(z_tech.center_x_pct), float(z_tech.center_y_pct)) if z_tech else (35.0, 40.0)
            z_centers = {z.zone_key: (float(z.center_x_pct), float(z.center_y_pct)) for z in zones}

            templates: list[dict[str, Any]] = [
                {
                    "branch_id": "branch_baseline_calm",
                    "title": "Kịch bản Gốc (Vận hành Ổn định)",
                    "subtitle": "Khôi phục trạng thái vận hành bình thường, 0 sự cố.",
                    "shock_kind": "baseline",
                    "target_zone": lob_key,
                    "severity": 0.0,
                    "world_events": {"active_events": [], "zone_hazards": {}, "blocked_zones": [], "closed_checkpoints": []},
                    "asset_overrides": {},
                    "epicenter_xy": lob_xy,
                },
                {
                    "branch_id": "branch_flood_and_barrier",
                    "title": "Ngập Hầm B1 + Hỏng Barie + Domino Mất điện",
                    "subtitle": "Kịch bản trọng tâm hội thảo: nước ngập, Barie gãy, kỹ sư & an ninh ứng phó.",
                    "shock_kind": "flood",
                    "target_zone": sec_key,
                    "severity": 0.88,
                    "world_events": {
                        "active_events": [
                            {
                                "event_id": "prebaked_flood_b1",
                                "template_key": "flood_basement_b1",
                                "name": "Ngập hầm B1 (Pre-Baked)",
                                "current_phase": "peak",
                                "severity": 0.88,
                                "target_zones": [sec_key],
                            },
                            {
                                "event_id": "prebaked_outage_b1",
                                "template_key": "power_water_outage",
                                "name": "Domino Mất điện cục bộ",
                                "current_phase": "peak",
                                "severity": 0.72,
                                "target_zones": [sec_key],
                            },
                        ],
                        "zone_hazards": {sec_key: {"hazard_level": 0.88, "block_zone": True}},
                        "blocked_zones": [sec_key],
                        "closed_checkpoints": [],
                    },
                    "asset_overrides": (
                        {
                            barrier.asset_code: {
                                "asset_code": barrier.asset_code,
                                "asset_key": barrier.asset_key,
                                "name": barrier.name,
                                "zone_key": barrier.zone_key,
                                "x_pct": barrier.x_pct,
                                "y_pct": barrier.y_pct,
                                "floor": barrier.floor,
                                "status": "BROKEN",
                                "durability": 0.0,
                            }
                        }
                        if barrier
                        else {}
                    ),
                    "epicenter_xy": sec_xy,
                },
                {
                    "branch_id": "branch_fire_lobby",
                    "title": "Báo cháy Sảnh Lễ tân & Sơ tán Khẩn cấp",
                    "subtitle": "Khói lửa cục bộ tại Sảnh chính, kích hoạt sơ tán cư dân & PCCC.",
                    "shock_kind": "fire",
                    "target_zone": lob_key,
                    "severity": 0.92,
                    "world_events": {
                        "active_events": [
                            {
                                "event_id": "prebaked_fire_lobby",
                                "template_key": "apartment_fire",
                                "name": "Cháy cục bộ Sảnh chính",
                                "current_phase": "peak",
                                "severity": 0.92,
                                "target_zones": [lob_key],
                            }
                        ],
                        "zone_hazards": {lob_key: {"hazard_level": 0.92, "block_zone": True}},
                        "blocked_zones": [lob_key],
                        "closed_checkpoints": [],
                    },
                    "asset_overrides": {},
                    "epicenter_xy": lob_xy,
                },
                {
                    "branch_id": "branch_power_outage_tech",
                    "title": "Mất điện Trạm Kỹ thuật & Chuyển Máy phát",
                    "subtitle": "Gián đoạn điện lưới tại khu Kỹ thuật, đội ngũ kỹ sư ra kiểm tra.",
                    "shock_kind": "power_water_outage",
                    "target_zone": tech_key,
                    "severity": 0.78,
                    "world_events": {
                        "active_events": [
                            {
                                "event_id": "prebaked_outage_tech",
                                "template_key": "power_water_outage",
                                "name": "Mất điện Trạm Kỹ thuật",
                                "current_phase": "peak",
                                "severity": 0.78,
                                "target_zones": [tech_key],
                            }
                        ],
                        "zone_hazards": {tech_key: {"hazard_level": 0.78, "block_zone": False}},
                        "blocked_zones": [],
                        "closed_checkpoints": [],
                    },
                    "asset_overrides": {},
                    "epicenter_xy": tech_xy,
                },
            ]

            for tpl in templates:
                vfx_hints = derive_vfx_hints(
                    tpl["world_events"],
                    {"assets": tpl["asset_overrides"]},
                    z_centers,
                )
                reactions = (
                    {"reacted_agents": [], "unaffected_count": len(agents), "zero_telepathy_enforced": True, "calibration_label": CALIBRATION_LABEL}
                    if tpl["shock_kind"] == "baseline"
                    else build_fast_showroom_reaction(
                        shock_kind=tpl["shock_kind"],
                        shock_label=tpl["title"],
                        target_zone=tpl["target_zone"],
                        epicenter_xy=tpl["epicenter_xy"],
                        agents=agents,
                    )
                )
                self.register_branch_lru(
                    project_id,
                    {
                        "branch_id": tpl["branch_id"],
                        "title": tpl["title"],
                        "subtitle": tpl["subtitle"],
                        "shock_kind": tpl["shock_kind"],
                        "target_zone": tpl["target_zone"],
                        "severity": tpl["severity"],
                        "world_events": tpl["world_events"],
                        "asset_overrides": tpl["asset_overrides"],
                        "vfx_hints": vfx_hints,
                        "first_reactions": reactions["reacted_agents"],
                        "calibration_label": CALIBRATION_LABEL,
                    },
                )

        with self._lock:
            items = list((self._branches_by_project.get(project_id) or {}).values())
            active = self._active_overlay_by_run.get((project_id, run_id))
        return {
            "branches": items,
            "max_quota": self._max_branches,
            "active_overlay": dict(active) if active else None,
            "calibration_label": CALIBRATION_LABEL,
        }

    def activate_prebaked_branch(
        self,
        session: Session,
        workspace: Path,
        project_id: str,
        run_id: str,
        branch_id: str,
    ) -> dict[str, Any]:
        """Switch to a Pre-Baked Branch instantaneously (<= 50ms) and broadcast to all connected Kiosks."""
        t0 = time.perf_counter()
        catalog = self.list_or_build_prebaked_branches(session, workspace, project_id, run_id)
        branch = next((b for b in catalog["branches"] if b["branch_id"] == branch_id), None)
        if branch is None:
            raise ValueError(f"Không tìm thấy nhánh Pre-Baked '{branch_id}'.")

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        overlay = {
            "mode": "prebaked_branch",
            "branch_id": branch["branch_id"],
            "title": branch["title"],
            "shock_kind": branch["shock_kind"],
            "target_zone": branch["target_zone"],
            "world_events": branch["world_events"],
            "asset_overrides": branch["asset_overrides"],
            "vfx_hints": branch["vfx_hints"],
            "first_reactions": branch["first_reactions"],
            "vfx_ms": elapsed_ms,
            "reaction_ms": elapsed_ms,
            "calibration_label": CALIBRATION_LABEL,
            "activated_at_ms": int(time.time() * 1000),
        }
        with self._lock:
            self._active_overlay_by_run[(project_id, run_id)] = overlay

        delivered = GLOBAL_SHOWROOM_HUB.broadcast(
            project_id,
            run_id,
            {
                "type": "showroom_branch_activated",
                "project_id": project_id,
                "run_id": run_id,
                "overlay": overlay,
            },
        )
        return {**overlay, "kiosks_notified": delivered}

    def trigger_hybrid_live_shock(
        self,
        session: Session,
        workspace: Path,
        project_id: str,
        run_id: str,
        *,
        shock_kind: str,
        label: str,
        target_zone: str,
        severity: float = 0.85,
        asset_code: str | None = None,
    ) -> dict[str, Any]:
        """Inject a Hybrid Live-Shock (VFX <= 200ms, first reaction <= 1.5s) with cost cap & Kiosk WS broadcast."""
        _ = workspace
        t0 = time.perf_counter()
        proj = session.get(UrbanSimProject, project_id)
        run = session.get(UrbanSimRun, run_id)
        if proj is None or run is None or run.project_id != project_id:
            raise ValueError(f"Không tìm thấy lượt chạy '{run_id}'.")

        budget = FastReactionBudget()
        with self._lock:
            spent = self._spent_cost_by_run.get((project_id, run_id), 0.0)
            if spent + budget.max_cost_usd_per_shock > MAX_COST_USD_PER_RUN_SHOWROOM:
                raise PermissionError("COST_CAP_EXCEEDED")
            self._spent_cost_by_run[(project_id, run_id)] = round(spent + budget.max_cost_usd_per_shock, 4)

        zones, assets, agents = self._collect_project_context(session, project_id)
        z_centers = {z.zone_key: (float(z.center_x_pct), float(z.center_y_pct)) for z in zones}
        z_obj = next((z for z in zones if z.zone_key == target_zone), zones[0] if zones else None)
        eff_zone = z_obj.zone_key if z_obj else target_zone
        epicenter = (float(z_obj.center_x_pct), float(z_obj.center_y_pct)) if z_obj else (50.0, 50.0)

        sk = str(shock_kind or "flood").lower()
        sev = max(0.1, min(1.0, float(severity)))
        tkey = (
            "flood_basement_b1"
            if "flood" in sk
            else "apartment_fire"
            if "fire" in sk
            else "power_water_outage"
            if "power" in sk or "outage" in sk
            else "asset_breakdown"
        )
        world_events = {
            "active_events": [
                {
                    "event_id": f"live_shock_{int(time.time() * 1000)}",
                    "template_key": tkey,
                    "name": label or f"Sự cố Live ({sk})",
                    "current_phase": "peak",
                    "severity": sev,
                    "target_zones": [eff_zone],
                }
            ],
            "zone_hazards": {eff_zone: {"hazard_level": sev, "block_zone": sev >= 0.75}},
            "blocked_zones": [eff_zone] if sev >= 0.75 else [],
            "closed_checkpoints": [],
        }

        asset_overrides: dict[str, Any] = {}
        target_asset = None
        if asset_code:
            target_asset = next((a for a in assets if a.asset_code == asset_code), None)
        elif "broken" in sk or "barrier" in sk:
            target_asset = next((a for a in assets if a.zone_key == eff_zone), assets[0] if assets else None)
        if target_asset is not None:
            asset_overrides[target_asset.asset_code] = {
                "asset_code": target_asset.asset_code,
                "asset_key": target_asset.asset_key,
                "name": target_asset.name,
                "zone_key": target_asset.zone_key,
                "x_pct": target_asset.x_pct,
                "y_pct": target_asset.y_pct,
                "floor": target_asset.floor,
                "status": "BROKEN",
                "durability": 0.0,
            }

        vfx_hints = derive_vfx_hints(world_events, {"assets": asset_overrides}, z_centers)
        vfx_ms = round((time.perf_counter() - t0) * 1000, 1)

        fast_react = build_fast_showroom_reaction(
            shock_kind=sk,
            shock_label=label or sk,
            target_zone=eff_zone,
            epicenter_xy=epicenter,
            agents=agents,
            budget=budget,
        )
        reaction_ms = round((time.perf_counter() - t0) * 1000, 1)

        overlay = {
            "mode": "hybrid_live_shock",
            "branch_id": None,
            "title": label or f"Sự cố Live ({sk})",
            "shock_kind": sk,
            "target_zone": eff_zone,
            "severity": sev,
            "world_events": world_events,
            "asset_overrides": asset_overrides,
            "vfx_hints": vfx_hints,
            "first_reactions": fast_react["reacted_agents"],
            "unaffected_count": fast_react["unaffected_count"],
            "zero_telepathy_enforced": True,
            "vfx_ms": vfx_ms,
            "reaction_ms": reaction_ms,
            "calibration_label": CALIBRATION_LABEL,
            "activated_at_ms": int(time.time() * 1000),
        }
        with self._lock:
            self._active_overlay_by_run[(project_id, run_id)] = overlay

        delivered = GLOBAL_SHOWROOM_HUB.broadcast(
            project_id,
            run_id,
            {
                "type": "showroom_live_shock",
                "project_id": project_id,
                "run_id": run_id,
                "overlay": overlay,
            },
        )
        return {**overlay, "kiosks_notified": delivered}

    def reset_showroom_overlay(self, project_id: str, run_id: str) -> dict[str, Any]:
        with self._lock:
            self._active_overlay_by_run.pop((project_id, run_id), None)
        delivered = GLOBAL_SHOWROOM_HUB.broadcast(
            project_id,
            run_id,
            {"type": "showroom_reset", "project_id": project_id, "run_id": run_id},
        )
        return {"reset": True, "kiosks_notified": delivered}


GLOBAL_SHOWROOM_DIRECTOR = ShowroomDirectorService()
