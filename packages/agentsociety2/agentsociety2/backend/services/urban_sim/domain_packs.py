"""Pluggable Business Domain Packs & Physical Asset Library service (Phase 1, WI-01)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAssetDefinition,
    UrbanSimDomainPack,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimVehicleFleet,
    UrbanSimZone,
    _utcnow_iso,
)

BUILTIN_PACKS_DIR = Path(__file__).resolve().parent / "domain_packs"

AssetCategory = Literal["portable_tool", "infrastructure", "vehicle", "cosmetic_prop"]
VehicleType = Literal["motorbike", "car", "service_ev", "emergency", "utility"]


class AssetDefinitionSpec(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=200)
    category: AssetCategory = "portable_tool"
    icon_emoji: str = "📦"
    description: str = ""
    portable: bool = False
    required_roles: list[str] = Field(default_factory=list)
    queue_capacity: int = Field(default=0, ge=0, le=500)
    service_duration_s: int = Field(default=60, ge=0, le=86400)
    travel_mode: str | None = None
    speed_mps: float | None = Field(default=None, ge=0.1, le=50.0)
    max_durability: float = Field(default=100.0, ge=1.0, le=1000.0)
    properties: dict[str, Any] = Field(default_factory=dict)


class PlacedAssetTemplateSpec(BaseModel):
    asset_code: str = Field(..., min_length=1, max_length=120)
    asset_key: str = Field(..., min_length=1, max_length=120)
    name: str | None = None
    zone_key: str = Field(..., min_length=1, max_length=120)
    zone_type_fallback: str | None = None
    x_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    y_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    floor: int = 0
    properties: dict[str, Any] = Field(default_factory=dict)


class VehicleTemplateSpec(BaseModel):
    vehicle_code: str = Field(..., min_length=1, max_length=120)
    asset_key: str = Field(..., min_length=1, max_length=120)
    name: str | None = None
    vehicle_type: VehicleType = "service_ev"
    zone_key: str = Field(..., min_length=1, max_length=120)
    zone_type_fallback: str | None = None
    x_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    y_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    floor: int = 0
    speed_mps: float = Field(default=6.0, ge=0.5, le=50.0)
    capacity: int = Field(default=2, ge=1, le=60)
    properties: dict[str, Any] = Field(default_factory=dict)


class DomainPackManifest(BaseModel):
    pack_key: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=200)
    industry: str = "Quản lý Vận hành Đô thị"
    version: str = "1.0.0"
    description: str = ""
    assets: list[AssetDefinitionSpec] = Field(default_factory=list)
    default_placements: list[PlacedAssetTemplateSpec] = Field(default_factory=list)
    default_vehicles: list[VehicleTemplateSpec] = Field(default_factory=list)


def _upsert_pack_manifest(
    session: Session,
    manifest: DomainPackManifest,
    *,
    is_builtin: bool,
) -> tuple[UrbanSimDomainPack, bool]:
    changed = False
    existing = session.exec(
        select(UrbanSimDomainPack).where(UrbanSimDomainPack.pack_key == manifest.pack_key)
    ).first()
    manifest_raw = manifest.model_dump_json()
    if existing is None:
        pack = UrbanSimDomainPack(
            pack_key=manifest.pack_key,
            name=manifest.name,
            industry=manifest.industry,
            version=manifest.version,
            description=manifest.description,
            is_builtin=is_builtin,
            manifest_json=manifest_raw,
        )
        session.add(pack)
        changed = True
    else:
        pack = existing
        if (
            pack.version != manifest.version
            or pack.name != manifest.name
            or pack.manifest_json != manifest_raw
        ):
            pack.name = manifest.name
            pack.industry = manifest.industry
            pack.version = manifest.version
            pack.description = manifest.description
            pack.manifest_json = manifest_raw
            pack.updated_at = _utcnow_iso()
            session.add(pack)
            changed = True

    existing_defs = {
        row.asset_key: row
        for row in session.exec(
            select(UrbanSimAssetDefinition).where(
                UrbanSimAssetDefinition.pack_key == manifest.pack_key
            )
        ).all()
    }
    for spec in manifest.assets:
        req_roles_json = json.dumps(spec.required_roles, ensure_ascii=False)
        props_json = json.dumps(spec.properties, ensure_ascii=False)
        row = existing_defs.get(spec.asset_key)
        if row is None:
            session.add(
                UrbanSimAssetDefinition(
                    pack_key=manifest.pack_key,
                    asset_key=spec.asset_key,
                    name=spec.name,
                    category=spec.category,
                    icon_emoji=spec.icon_emoji,
                    description=spec.description,
                    portable=bool(spec.portable),
                    required_roles_json=req_roles_json,
                    queue_capacity=int(spec.queue_capacity),
                    service_duration_s=int(spec.service_duration_s),
                    travel_mode=spec.travel_mode,
                    speed_mps=spec.speed_mps,
                    max_durability=float(spec.max_durability),
                    properties_json=props_json,
                )
            )
            changed = True
        else:
            if (
                row.name != spec.name
                or row.category != spec.category
                or row.icon_emoji != spec.icon_emoji
                or row.properties_json != props_json
            ):
                row.name = spec.name
                row.category = spec.category
                row.icon_emoji = spec.icon_emoji
                row.description = spec.description
                row.portable = bool(spec.portable)
                row.required_roles_json = req_roles_json
                row.queue_capacity = int(spec.queue_capacity)
                row.service_duration_s = int(spec.service_duration_s)
                row.travel_mode = spec.travel_mode
                row.speed_mps = spec.speed_mps
                row.max_durability = float(spec.max_durability)
                row.properties_json = props_json
                session.add(row)
                changed = True

    if changed:
        session.flush()
    return pack, changed


def ensure_builtin_domain_packs(session: Session) -> list[str]:
    """Idempotently load and upsert all built-in Domain Pack manifests."""
    loaded_changed: list[str] = []
    if not BUILTIN_PACKS_DIR.is_dir():
        return loaded_changed
    for manifest_path in sorted(BUILTIN_PACKS_DIR.glob("*/manifest.json")):
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = DomainPackManifest.model_validate(raw)
        except Exception:
            continue
        _, changed = _upsert_pack_manifest(session, manifest, is_builtin=True)
        if changed:
            loaded_changed.append(manifest.pack_key)
    return loaded_changed


def _serialize_asset_def(row: UrbanSimAssetDefinition) -> dict[str, Any]:
    try:
        req_roles = json.loads(row.required_roles_json or "[]")
    except ValueError:
        req_roles = []
    try:
        props = json.loads(row.properties_json or "{}")
    except ValueError:
        props = {}
    return {
        "id": row.id,
        "pack_key": row.pack_key,
        "asset_key": row.asset_key,
        "name": row.name,
        "category": row.category,
        "icon_emoji": row.icon_emoji,
        "description": row.description,
        "portable": bool(row.portable),
        "required_roles": req_roles if isinstance(req_roles, list) else [],
        "queue_capacity": int(row.queue_capacity or 0),
        "service_duration_s": int(row.service_duration_s or 0),
        "travel_mode": row.travel_mode,
        "speed_mps": row.speed_mps,
        "max_durability": float(row.max_durability or 100.0),
        "properties": props if isinstance(props, dict) else {},
    }


def list_domain_packs(session: Session) -> list[dict[str, Any]]:
    """Return all registered Domain Packs with their asset definition catalogs."""
    ensure_builtin_domain_packs(session)
    packs = session.exec(select(UrbanSimDomainPack).order_by(UrbanSimDomainPack.pack_key)).all()
    all_defs = session.exec(
        select(UrbanSimAssetDefinition).order_by(
            UrbanSimAssetDefinition.pack_key,
            UrbanSimAssetDefinition.category,
            UrbanSimAssetDefinition.asset_key,
        )
    ).all()
    defs_by_pack: dict[str, list[dict[str, Any]]] = {}
    for ad in all_defs:
        defs_by_pack.setdefault(ad.pack_key, []).append(_serialize_asset_def(ad))

    out: list[dict[str, Any]] = []
    for p in packs:
        cat_counts: dict[str, int] = {}
        items = defs_by_pack.get(p.pack_key, [])
        for it in items:
            c = str(it.get("category") or "other")
            cat_counts[c] = cat_counts.get(c, 0) + 1
        out.append(
            {
                "id": p.id,
                "pack_key": p.pack_key,
                "name": p.name,
                "industry": p.industry,
                "version": p.version,
                "description": p.description,
                "is_builtin": bool(p.is_builtin),
                "total_definitions": len(items),
                "category_counts": cat_counts,
                "assets": items,
                "created_at": p.created_at,
                "updated_at": p.updated_at,
            }
        )
    return out


def register_custom_domain_pack(session: Session, manifest_data: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist a custom Domain Pack manifest."""
    manifest = DomainPackManifest.model_validate(manifest_data)
    pack, _ = _upsert_pack_manifest(session, manifest, is_builtin=False)
    session.commit()
    session.refresh(pack)
    for item in list_domain_packs(session):
        if item["pack_key"] == pack.pack_key:
            return item
    return {"pack_key": pack.pack_key, "name": pack.name, "version": pack.version}


def _resolve_target_zone_for_template(
    zones: list[UrbanSimZone],
    preferred_zone_key: str,
    zone_type_fallback: str | None,
    default_x: float,
    default_y: float,
) -> tuple[str, float, float]:
    by_key = {z.zone_key: z for z in zones}
    if preferred_zone_key in by_key:
        return preferred_zone_key, round(float(default_x), 2), round(float(default_y), 2)
    if zone_type_fallback:
        want = zone_type_fallback.strip().upper()
        for z in zones:
            if str(z.zone_type or "").strip().upper() == want:
                cx = float(z.center_x_pct) if z.center_x_pct is not None else default_x
                cy = float(z.center_y_pct) if z.center_y_pct is not None else default_y
                return z.zone_key, round(cx, 2), round(cy, 2)
    if zones:
        z0 = zones[0]
        cx = float(z0.center_x_pct) if z0.center_x_pct is not None else default_x
        cy = float(z0.center_y_pct) if z0.center_y_pct is not None else default_y
        return z0.zone_key, round(cx, 2), round(cy, 2)
    return preferred_zone_key, round(float(default_x), 2), round(float(default_y), 2)


def apply_domain_pack_to_project(
    session: Session,
    project: UrbanSimProject,
    pack_key: str,
    *,
    replace_existing: bool = False,
) -> dict[str, Any]:
    """Apply a registered Domain Pack's default physical assets & vehicle fleet onto any project."""
    ensure_builtin_domain_packs(session)
    pack = session.exec(
        select(UrbanSimDomainPack).where(UrbanSimDomainPack.pack_key == pack_key)
    ).first()
    if pack is None:
        raise ValueError(f"Không tìm thấy Domain Pack '{pack_key}'.")

    manifest = DomainPackManifest.model_validate(json.loads(pack.manifest_json or "{}"))
    defs_by_key = {a.asset_key: a for a in manifest.assets}
    zones = session.exec(
        select(UrbanSimZone)
        .where(UrbanSimZone.project_id == project.id)
        .order_by(UrbanSimZone.sort_order, UrbanSimZone.zone_key)
    ).all()

    if replace_existing:
        for old_a in session.exec(
            select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == project.id)
        ).all():
            session.delete(old_a)
        for old_v in session.exec(
            select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == project.id)
        ).all():
            session.delete(old_v)
        session.flush()

    existing_asset_codes = {
        row.asset_code
        for row in session.exec(
            select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == project.id)
        ).all()
    }
    existing_vehicle_codes = {
        row.vehicle_code
        for row in session.exec(
            select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == project.id)
        ).all()
    }

    added_assets = 0
    for tpl in manifest.default_placements:
        if tpl.asset_code in existing_asset_codes:
            continue
        adef = defs_by_key.get(tpl.asset_key)
        zkey, x_pct, y_pct = _resolve_target_zone_for_template(
            zones, tpl.zone_key, tpl.zone_type_fallback, tpl.x_pct, tpl.y_pct
        )
        merged_props = dict(adef.properties if adef else {})
        merged_props.update(tpl.properties or {})
        session.add(
            UrbanSimPlacedAsset(
                project_id=project.id,
                asset_code=tpl.asset_code,
                asset_key=tpl.asset_key,
                name=tpl.name or (adef.name if adef else tpl.asset_key),
                category=adef.category if adef else "portable_tool",
                icon_emoji=adef.icon_emoji if adef else "📦",
                zone_key=zkey,
                x_pct=x_pct,
                y_pct=y_pct,
                floor=int(tpl.floor),
                status="AVAILABLE",
                durability=float(adef.max_durability if adef else 100.0),
                queue_capacity=int(adef.queue_capacity if adef else 0),
                holder_agent_id=None,
                properties_json=json.dumps(merged_props, ensure_ascii=False),
            )
        )
        existing_asset_codes.add(tpl.asset_code)
        added_assets += 1

    added_vehicles = 0
    for vtpl in manifest.default_vehicles:
        if vtpl.vehicle_code in existing_vehicle_codes:
            continue
        adef = defs_by_key.get(vtpl.asset_key)
        zkey, x_pct, y_pct = _resolve_target_zone_for_template(
            zones, vtpl.zone_key, vtpl.zone_type_fallback, vtpl.x_pct, vtpl.y_pct
        )
        merged_props = dict(adef.properties if adef else {})
        merged_props.update(vtpl.properties or {})
        session.add(
            UrbanSimVehicleFleet(
                project_id=project.id,
                vehicle_code=vtpl.vehicle_code,
                asset_key=vtpl.asset_key,
                name=vtpl.name or (adef.name if adef else vtpl.vehicle_code),
                vehicle_type=vtpl.vehicle_type,
                icon_emoji=adef.icon_emoji if adef else "🚗",
                zone_key=zkey,
                x_pct=x_pct,
                y_pct=y_pct,
                floor=int(vtpl.floor),
                speed_mps=float(vtpl.speed_mps),
                capacity=int(vtpl.capacity),
                fuel_or_battery_pct=100.0,
                status="PARKED",
                driver_agent_id=None,
                properties_json=json.dumps(merged_props, ensure_ascii=False),
            )
        )
        existing_vehicle_codes.add(vtpl.vehicle_code)
        added_vehicles += 1

    project.domain_pack_key = pack_key
    project.enable_physical_assets = True
    project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
    project.updated_at = _utcnow_iso()
    session.add(project)
    session.flush()

    return {
        "pack_key": pack_key,
        "pack_name": pack.name,
        "added_assets": added_assets,
        "added_vehicles": added_vehicles,
        "total_assets": len(existing_asset_codes),
        "total_vehicles": len(existing_vehicle_codes),
        "blueprint_version": project.blueprint_version,
    }


def serialize_project_assets_for_compile(session: Session, project_id: str) -> dict[str, Any]:
    """Serialize placed assets, vehicle fleet, and matching asset definitions for PhysicalAssetEnv."""
    placed = session.exec(
        select(UrbanSimPlacedAsset)
        .where(UrbanSimPlacedAsset.project_id == project_id)
        .order_by(UrbanSimPlacedAsset.asset_code)
    ).all()
    vehicles = session.exec(
        select(UrbanSimVehicleFleet)
        .where(UrbanSimVehicleFleet.project_id == project_id)
        .order_by(UrbanSimVehicleFleet.vehicle_code)
    ).all()
    proj = session.get(UrbanSimProject, project_id)
    pack_key = getattr(proj, "domain_pack_key", None) if proj is not None else None
    defs_rows: list[UrbanSimAssetDefinition] = []
    if pack_key:
        defs_rows = list(
            session.exec(
                select(UrbanSimAssetDefinition).where(
                    UrbanSimAssetDefinition.pack_key == pack_key
                )
            ).all()
        )
    defs_by_key = {r.asset_key: _serialize_asset_def(r) for r in defs_rows}

    placed_out: list[dict[str, Any]] = []
    for a in placed:
        try:
            props = json.loads(a.properties_json or "{}")
        except ValueError:
            props = {}
        adef = defs_by_key.get(a.asset_key, {})
        placed_out.append(
            {
                "id": a.id,
                "asset_code": a.asset_code,
                "asset_key": a.asset_key,
                "name": a.name,
                "category": a.category,
                "icon_emoji": a.icon_emoji,
                "zone_key": a.zone_key,
                "x_pct": float(a.x_pct),
                "y_pct": float(a.y_pct),
                "floor": int(a.floor),
                "status": a.status,
                "durability": float(a.durability),
                "queue_capacity": int(a.queue_capacity),
                "holder_agent_id": a.holder_agent_id,
                "portable": bool(adef.get("portable", a.category == "portable_tool")),
                "required_roles": list(adef.get("required_roles") or []),
                "service_duration_s": int(adef.get("service_duration_s", 60)),
                "tags": list(props.get("tags") or adef.get("properties", {}).get("tags") or []),
                "repair_tags": list(
                    props.get("repair_tags") or adef.get("properties", {}).get("repair_tags") or []
                ),
                "properties": props if isinstance(props, dict) else {},
            }
        )

    veh_out: list[dict[str, Any]] = []
    for v in vehicles:
        try:
            props = json.loads(v.properties_json or "{}")
        except ValueError:
            props = {}
        adef = defs_by_key.get(v.asset_key, {})
        veh_out.append(
            {
                "id": v.id,
                "vehicle_code": v.vehicle_code,
                "asset_key": v.asset_key,
                "name": v.name,
                "vehicle_type": v.vehicle_type,
                "vehicle_subtype": getattr(v, "vehicle_subtype", "general") or "general",
                "standby_only": bool(getattr(v, "standby_only", False)),
                "bound_event_templates": json.loads(getattr(v, "bound_event_templates_json", "[]") or "[]"),
                "icon_emoji": v.icon_emoji,
                "zone_key": v.zone_key,
                "x_pct": float(v.x_pct),
                "y_pct": float(v.y_pct),
                "floor": int(v.floor),
                "speed_mps": float(v.speed_mps),
                "capacity": int(v.capacity),
                "fuel_or_battery_pct": float(v.fuel_or_battery_pct),
                "status": v.status,
                "driver_agent_id": v.driver_agent_id,
                "required_roles": list(adef.get("required_roles") or []),
                "properties": props if isinstance(props, dict) else {},
            }
        )

    return {
        "domain_pack_key": pack_key,
        "asset_definitions": defs_by_key,
        "placed_assets": placed_out,
        "vehicles": veh_out,
    }
