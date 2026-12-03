"""ScenarioBlueprint v2 SSOT, Secure .aspack.zip Export/Import, Visual Diff & Undo Snapshots (Phase 3, WI-07, AC-07, FND-03, FND-05)."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, select

from agentsociety2.backend.path_security import extract_zip_under
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimBlueprintSnapshot,
    UrbanSimCheckpoint,
    UrbanSimConnector,
    UrbanSimEventSchedule,
    UrbanSimEventTemplate,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimVehicleFleet,
    UrbanSimZone,
)
from agentsociety2.backend.services.urban_sim.progressive_lab_memory import (
    scrub_lab_note_pii as scrub_pii_text,
)

CALIBRATION_UNVERIFIED = "UNVERIFIED_EXPLORATORY"

SCHEMA_VERSION = "scenario_blueprint_v2"
MAX_UNDO_SNAPSHOTS_PER_PROJECT = 20

_EXPLICIT_SECRET_KEYS = {
    "login_password_enc",
    "atlas_api_key_enc",
    "auth_secret_enc",
    "login_password",
    "password",
    "api_key",
    "auth_secret",
    "secret_key",
    "access_token",
}

_FREE_TEXT_PII_FIELDS = {
    "description",
    "description_md",
    "ambient_signals",
    "domain_knowledge_prompt",
    "note",
    "sensory_cue",
}


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def strip_secrets_and_pii(obj: Any, *, scrub_pii: bool = True) -> Any:
    """Recursively remove all ``*_enc`` / secret fields and optionally scrub PII from free-text fields (FND-03, INV-H07)."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl.endswith("_enc") or kl in _EXPLICIT_SECRET_KEYS:
                continue
            if scrub_pii and isinstance(v, str) and kl in _FREE_TEXT_PII_FIELDS:
                redacted, _ = scrub_pii_text(v)
                cleaned[k] = redacted
            else:
                cleaned[k] = strip_secrets_and_pii(v, scrub_pii=scrub_pii)
        return cleaned
    if isinstance(obj, list):
        return [strip_secrets_and_pii(item, scrub_pii=scrub_pii) for item in obj]
    return obj


def _require_project(session: Session, project_id: str) -> UrbanSimProject:
    proj = session.get(UrbanSimProject, project_id)
    if proj is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy dự án '{project_id}'.")
    return proj


def build_scenario_blueprint_v2(
    session: Session,
    project_id: str,
    *,
    strip_pii: bool = True,
) -> dict[str, Any]:
    """Build complete ScenarioBlueprint v2 SSOT for a project with zero encrypted secrets or raw credentials."""
    proj = _require_project(session, project_id)

    zones = session.exec(
        select(UrbanSimZone)
        .where(UrbanSimZone.project_id == project_id)
        .order_by(UrbanSimZone.sort_order, UrbanSimZone.zone_key)
    ).all()
    checkpoints = session.exec(
        select(UrbanSimCheckpoint)
        .where(UrbanSimCheckpoint.project_id == project_id)
        .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.checkpoint_key)
    ).all()
    personas = session.exec(
        select(UrbanSimPersona)
        .where(UrbanSimPersona.project_id == project_id)
        .order_by(UrbanSimPersona.agent_id)
    ).all()
    placed_assets = session.exec(
        select(UrbanSimPlacedAsset)
        .where(UrbanSimPlacedAsset.project_id == project_id)
        .order_by(UrbanSimPlacedAsset.asset_code)
    ).all()
    vehicles = session.exec(
        select(UrbanSimVehicleFleet)
        .where(UrbanSimVehicleFleet.project_id == project_id)
        .order_by(UrbanSimVehicleFleet.vehicle_code)
    ).all()
    event_templates = session.exec(
        select(UrbanSimEventTemplate)
        .where(UrbanSimEventTemplate.project_id == project_id)
        .order_by(UrbanSimEventTemplate.template_key)
    ).all()
    event_schedules = session.exec(
        select(UrbanSimEventSchedule)
        .where(UrbanSimEventSchedule.project_id == project_id)
        .order_by(UrbanSimEventSchedule.start_offset_minutes, UrbanSimEventSchedule.template_key)
    ).all()
    connectors = session.exec(
        select(UrbanSimConnector)
        .where(UrbanSimConnector.project_id == project_id)
        .order_by(UrbanSimConnector.connector_key)
    ).all()
    atlas = session.get(UrbanSimAtlasConfig, project_id)

    bp: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "blueprint_version": int(getattr(proj, "blueprint_version", 1) or 1),
        "calibration_label": CALIBRATION_UNVERIFIED,
        "exported_at": _utcnow_iso(),
        "project": {
            "slug": proj.slug,
            "name": proj.name,
            "description": proj.description or "",
            "default_portal_url": proj.default_portal_url or "",
            "router_type": proj.router_type,
            "num_steps": int(proj.num_steps),
            "tick_seconds": int(proj.tick_seconds),
            "start_time_iso": proj.start_time_iso,
            "max_react_turns": int(proj.max_react_turns),
            "max_cost_usd_per_run": float(proj.max_cost_usd_per_run),
            "pilot_mode": bool(proj.pilot_mode),
            "map_width_m": float(proj.map_width_m),
            "map_aspect_ratio": proj.map_aspect_ratio,
            "domain_pack_key": getattr(proj, "domain_pack_key", None),
            "enable_physical_assets": bool(getattr(proj, "enable_physical_assets", True)),
            "adaptive_tick_enabled": bool(proj.adaptive_tick_enabled),
            "fractal_drainage_steps": int(proj.fractal_drainage_steps),
            "sim_days": int(proj.sim_days),
            "enable_emergency_skills": bool(proj.enable_emergency_skills),
        },
        "zones": [
            {
                "zone_key": z.zone_key,
                "name": z.name,
                "zone_type": z.zone_type,
                "description": z.description or "",
                "ambient_signals": z.ambient_signals or "",
                "sort_order": int(z.sort_order),
                "center_x_pct": z.center_x_pct,
                "center_y_pct": z.center_y_pct,
                "polygon_points": _safe_json_loads(z.polygon_points_json, None),
                "fill_color": z.fill_color,
            }
            for z in zones
        ],
        "checkpoints": [
            {
                "checkpoint_key": c.checkpoint_key,
                "name": c.name,
                "x_pct": float(c.x_pct),
                "y_pct": float(c.y_pct),
                "icon_emoji": c.icon_emoji or "📍",
                "description_md": c.description_md or "",
                "zone_key": c.zone_key,
                "category": c.category or "general",
                "sort_order": int(c.sort_order),
            }
            for c in checkpoints
        ],
        "personas": [
            {
                "agent_id": int(p.agent_id),
                "full_name": p.full_name,
                "role_code": p.role_code,
                "role_title": p.role_title,
                "department": p.department,
                "group_type": p.group_type,
                "activation_mode": getattr(p, "activation_mode", "always_active") or "always_active",
                "bound_event_templates": _safe_json_loads(getattr(p, "bound_event_templates_json", "[]"), []),
                "assigned_vehicle_key": getattr(p, "assigned_vehicle_key", None),
                "software_access_enabled": bool(p.software_access_enabled),
                "is_pilot_member": bool(p.is_pilot_member),
                "is_active": bool(p.is_active),
                "home_zone": p.home_zone,
                "avatar_icon": p.avatar_icon,
                "domain_knowledge_prompt": p.domain_knowledge_prompt or "",
                "initial_tasks": _safe_json_loads(p.initial_tasks_json, []),
                "portal_url": p.portal_url,
                "login_username": p.login_username,
                "profile_traits": _safe_json_loads(p.profile_traits_json, None),
                "persona_psych": _safe_json_loads(p.persona_psych_json, None),
                "social_household": _safe_json_loads(p.social_household_json, None),
                "identity_spec": _safe_json_loads(p.identity_spec_json, None),
            }
            for p in personas
        ],
        "placed_assets": [
            {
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
                "properties": _safe_json_loads(a.properties_json, {}),
            }
            for a in placed_assets
        ],
        "vehicles": [
            {
                "vehicle_code": v.vehicle_code,
                "asset_key": v.asset_key,
                "name": v.name,
                "vehicle_type": v.vehicle_type,
                "vehicle_subtype": getattr(v, "vehicle_subtype", "general") or "general",
                "standby_only": bool(getattr(v, "standby_only", False)),
                "bound_event_templates": _safe_json_loads(getattr(v, "bound_event_templates_json", "[]"), []),
                "icon_emoji": v.icon_emoji,
                "zone_key": v.zone_key,
                "x_pct": float(v.x_pct),
                "y_pct": float(v.y_pct),
                "floor": int(v.floor),
                "speed_mps": float(v.speed_mps),
                "capacity": int(v.capacity),
                "fuel_or_battery_pct": float(v.fuel_or_battery_pct),
                "status": v.status,
                "properties": _safe_json_loads(v.properties_json, {}),
            }
            for v in vehicles
        ],
        "event_templates": [
            {
                "template_key": et.template_key,
                "name": et.name,
                "category": et.category,
                "description": et.description or "",
                "severity_default": float(et.severity_default),
                "phases": _safe_json_loads(et.phases_json, []),
                "standby_roster": _safe_json_loads(getattr(et, "standby_roster_json", "[]"), []),
            }
            for et in event_templates
        ],
        "event_schedules": [
            {
                "template_key": es.template_key,
                "name": es.name,
                "trigger_mode": es.trigger_mode,
                "start_offset_minutes": int(es.start_offset_minutes),
                "poisson_rate_per_day": float(es.poisson_rate_per_day),
                "target_zones": _safe_json_loads(es.target_zones_json, []),
                "target_checkpoints": _safe_json_loads(es.target_checkpoints_json, []),
                "severity_override": es.severity_override,
                "enabled": bool(es.enabled),
            }
            for es in event_schedules
        ],
        "connectors": [
            {
                "connector_key": c.connector_key,
                "name": c.name,
                "description": c.description or "",
                "connector_type": c.connector_type,
                "preset_id": c.preset_id,
                "base_url": c.base_url,
                "auth_type": c.auth_type,
                "trust_level": c.trust_level,
                "cache_mode": c.cache_mode,
                "enabled": bool(c.enabled),
            }
            for c in connectors
        ],
        "atlas_config": (
            {
                "enabled": bool(atlas.enabled),
                "atlas_api_url": atlas.atlas_api_url,
                "actor_persona": atlas.actor_persona,
                "source_mode": atlas.source_mode,
                "guardrail_mode": atlas.guardrail_mode,
                "record_prefix": atlas.record_prefix,
            }
            if atlas is not None
            else None
        ),
    }

    return strip_secrets_and_pii(bp, scrub_pii=strip_pii)


def export_aspack_zip_bytes(session: Session, project_id: str) -> tuple[bytes, dict[str, Any]]:
    """Package ScenarioBlueprint v2 into a verifiable, secret-free ``.aspack.zip`` archive."""
    bp = build_scenario_blueprint_v2(session, project_id, strip_pii=True)
    bp_bytes = json.dumps(bp, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    digest = hashlib.sha256(bp_bytes).hexdigest()

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "project_slug": bp["project"]["slug"],
        "project_name": bp["project"]["name"],
        "blueprint_version": bp["blueprint_version"],
        "calibration_label": CALIBRATION_UNVERIFIED,
        "sha256": digest,
        "secrets_stripped": True,
        "pii_scrubbed": True,
        "exported_at": bp["exported_at"],
        "counts": {
            "zones": len(bp["zones"]),
            "checkpoints": len(bp["checkpoints"]),
            "personas": len(bp["personas"]),
            "placed_assets": len(bp["placed_assets"]),
            "vehicles": len(bp["vehicles"]),
            "event_templates": len(bp["event_templates"]),
            "event_schedules": len(bp["event_schedules"]),
        },
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest_bytes)
        zf.writestr("blueprint.json", bp_bytes)
    return buf.getvalue(), manifest


def _diff_entity_list(
    current_items: list[dict[str, Any]],
    draft_items: list[dict[str, Any]],
    *,
    key_field: str,
    label_field: str = "name",
) -> dict[str, Any]:
    cur_map = {str(item.get(key_field)): item for item in current_items if item.get(key_field) is not None}
    dft_map = {str(item.get(key_field)): item for item in draft_items if item.get(key_field) is not None}

    added: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    for k, d_item in dft_map.items():
        if k not in cur_map:
            added.append({"key": k, "label": str(d_item.get(label_field) or k), "after": d_item})
        else:
            c_item = cur_map[k]
            changed_fields = [
                fk
                for fk in sorted(set(c_item.keys()) | set(d_item.keys()))
                if c_item.get(fk) != d_item.get(fk)
            ]
            if changed_fields:
                modified.append(
                    {
                        "key": k,
                        "label": str(d_item.get(label_field) or c_item.get(label_field) or k),
                        "changed_fields": changed_fields,
                        "before": {fk: c_item.get(fk) for fk in changed_fields},
                        "after": {fk: d_item.get(fk) for fk in changed_fields},
                    }
                )

    for k, c_item in cur_map.items():
        if k not in dft_map:
            removed.append({"key": k, "label": str(c_item.get(label_field) or k), "before": c_item})

    return {"added": added, "modified": modified, "removed": removed}


def compute_blueprint_diff(current_bp: dict[str, Any], draft_bp: dict[str, Any]) -> dict[str, Any]:
    """Compute structured Before <-> After Visual Diff across all ScenarioBlueprint v2 entity groups."""
    specs = [
        ("zones", "zone_key", "name"),
        ("checkpoints", "checkpoint_key", "name"),
        ("personas", "agent_id", "full_name"),
        ("placed_assets", "asset_code", "name"),
        ("vehicles", "vehicle_code", "name"),
        ("event_templates", "template_key", "name"),
        ("event_schedules", "template_key", "name"),
    ]
    entities: dict[str, Any] = {}
    total_added = 0
    total_modified = 0
    total_removed = 0
    for field, key_f, label_f in specs:
        d = _diff_entity_list(
            list(current_bp.get(field) or []),
            list(draft_bp.get(field) or []),
            key_field=key_f,
            label_field=label_f,
        )
        entities[field] = d
        total_added += len(d["added"])
        total_modified += len(d["modified"])
        total_removed += len(d["removed"])

    return {
        "entities": entities,
        "summary": {
            "total_added": total_added,
            "total_modified": total_modified,
            "total_removed": total_removed,
            "has_changes": (total_added + total_modified + total_removed) > 0,
        },
    }


def save_undo_snapshot(
    session: Session,
    project: UrbanSimProject,
    reason: str = "auto_snapshot",
) -> UrbanSimBlueprintSnapshot:
    """Persist an Undo Snapshot of the project's current ScenarioBlueprint v2 (LRU trimmed to 20)."""
    bp = build_scenario_blueprint_v2(session, project.id, strip_pii=False)
    snap = UrbanSimBlueprintSnapshot(
        project_id=project.id,
        blueprint_version=int(getattr(project, "blueprint_version", 1) or 1),
        reason=str(reason or "auto_snapshot")[:120],
        snapshot_json=json.dumps(bp, ensure_ascii=False),
    )
    session.add(snap)
    session.flush()

    all_snaps = session.exec(
        select(UrbanSimBlueprintSnapshot)
        .where(UrbanSimBlueprintSnapshot.project_id == project.id)
        .order_by(UrbanSimBlueprintSnapshot.created_at.desc())  # type: ignore[union-attr]
    ).all()
    if len(all_snaps) > MAX_UNDO_SNAPSHOTS_PER_PROJECT:
        for old in all_snaps[MAX_UNDO_SNAPSHOTS_PER_PROJECT:]:
            session.delete(old)
    return snap


def list_undo_snapshots(session: Session, project_id: str) -> list[dict[str, Any]]:
    _require_project(session, project_id)
    rows = session.exec(
        select(UrbanSimBlueprintSnapshot)
        .where(UrbanSimBlueprintSnapshot.project_id == project_id)
        .order_by(UrbanSimBlueprintSnapshot.created_at.desc())  # type: ignore[union-attr]
    ).all()
    out: list[dict[str, Any]] = []
    for r in rows:
        bp = _safe_json_loads(r.snapshot_json, {})
        out.append(
            {
                "id": r.id,
                "project_id": r.project_id,
                "blueprint_version": int(r.blueprint_version),
                "reason": r.reason,
                "created_at": r.created_at,
                "counts": {
                    "zones": len(bp.get("zones") or []),
                    "personas": len(bp.get("personas") or []),
                    "placed_assets": len(bp.get("placed_assets") or []),
                    "vehicles": len(bp.get("vehicles") or []),
                    "event_templates": len(bp.get("event_templates") or []),
                },
            }
        )
    return out


def _apply_entities_in_tx(
    session: Session,
    project: UrbanSimProject,
    draft_bp: dict[str, Any],
    *,
    merge_mode: str = "merge",
) -> None:
    """Apply ScenarioBlueprint v2 entities inside the caller's single SQLite transaction, preserving existing encrypted secrets."""
    pid = project.id
    replace = merge_mode == "replace"

    # Optional project metadata updates (non-secret fields only)
    pmeta = draft_bp.get("project")
    if isinstance(pmeta, dict):
        if pmeta.get("description") is not None:
            project.description = str(pmeta["description"])
        if pmeta.get("map_width_m") is not None:
            project.map_width_m = float(pmeta["map_width_m"])
        if pmeta.get("domain_pack_key") is not None:
            project.domain_pack_key = str(pmeta["domain_pack_key"]) or None
        session.add(project)

    # 1. Zones
    if "zones" in draft_bp and isinstance(draft_bp["zones"], list):
        existing_z = {
            z.zone_key: z
            for z in session.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == pid)).all()
        }
        seen_z: set[str] = set()
        for idx, zdata in enumerate(draft_bp["zones"]):
            zk = str(zdata.get("zone_key") or "").strip()
            if not zk:
                continue
            seen_z.add(zk)
            poly_json = (
                json.dumps(zdata["polygon_points"])
                if isinstance(zdata.get("polygon_points"), list)
                else None
            )
            if zk in existing_z:
                row = existing_z[zk]
                row.name = str(zdata.get("name") or row.name)
                row.zone_type = str(zdata.get("zone_type") or row.zone_type)
                row.description = str(zdata.get("description") or "")
                row.ambient_signals = str(zdata.get("ambient_signals") or "")
                row.sort_order = int(zdata.get("sort_order", idx + 1))
                if zdata.get("center_x_pct") is not None:
                    row.center_x_pct = float(zdata["center_x_pct"])
                if zdata.get("center_y_pct") is not None:
                    row.center_y_pct = float(zdata["center_y_pct"])
                if poly_json is not None:
                    row.polygon_points_json = poly_json
                if zdata.get("fill_color") is not None:
                    row.fill_color = str(zdata["fill_color"])
                session.add(row)
            else:
                session.add(
                    UrbanSimZone(
                        project_id=pid,
                        zone_key=zk,
                        name=str(zdata.get("name") or zk),
                        zone_type=str(zdata.get("zone_type") or "OTHER"),
                        description=str(zdata.get("description") or ""),
                        ambient_signals=str(zdata.get("ambient_signals") or ""),
                        sort_order=int(zdata.get("sort_order", idx + 1)),
                        center_x_pct=float(zdata["center_x_pct"]) if zdata.get("center_x_pct") is not None else 50.0,
                        center_y_pct=float(zdata["center_y_pct"]) if zdata.get("center_y_pct") is not None else 50.0,
                        polygon_points_json=poly_json,
                        fill_color=str(zdata.get("fill_color") or "#3b82f6"),
                    )
                )
        if replace:
            for zk, row in existing_z.items():
                if zk not in seen_z:
                    session.delete(row)

    # 2. Checkpoints
    if "checkpoints" in draft_bp and isinstance(draft_bp["checkpoints"], list):
        existing_c = {
            c.checkpoint_key: c
            for c in session.exec(select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == pid)).all()
        }
        seen_c: set[str] = set()
        for idx, cdata in enumerate(draft_bp["checkpoints"]):
            ck = str(cdata.get("checkpoint_key") or "").strip()
            if not ck:
                continue
            seen_c.add(ck)
            if ck in existing_c:
                row = existing_c[ck]
                row.name = str(cdata.get("name") or row.name)
                row.x_pct = float(cdata.get("x_pct", row.x_pct))
                row.y_pct = float(cdata.get("y_pct", row.y_pct))
                row.icon_emoji = str(cdata.get("icon_emoji") or row.icon_emoji or "📍")
                row.description_md = str(cdata.get("description_md") or "")
                row.zone_key = cdata.get("zone_key")
                row.category = str(cdata.get("category") or "general")
                row.sort_order = int(cdata.get("sort_order", idx + 1))
                session.add(row)
            else:
                session.add(
                    UrbanSimCheckpoint(
                        project_id=pid,
                        checkpoint_key=ck,
                        name=str(cdata.get("name") or ck),
                        x_pct=float(cdata.get("x_pct", 50.0)),
                        y_pct=float(cdata.get("y_pct", 50.0)),
                        icon_emoji=str(cdata.get("icon_emoji") or "📍"),
                        description_md=str(cdata.get("description_md") or ""),
                        zone_key=cdata.get("zone_key"),
                        category=str(cdata.get("category") or "general"),
                        sort_order=int(cdata.get("sort_order", idx + 1)),
                    )
                )
        if replace:
            for ck, row in existing_c.items():
                if ck not in seen_c:
                    session.delete(row)

    # 3. Personas (NEVER overwrite existing login_password_enc!)
    if "personas" in draft_bp and isinstance(draft_bp["personas"], list):
        existing_p = {
            int(p.agent_id): p
            for p in session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == pid)).all()
        }
        seen_p: set[int] = set()
        for pdata in draft_bp["personas"]:
            if pdata.get("agent_id") is None:
                continue
            aid = int(pdata["agent_id"])
            seen_p.add(aid)
            if aid in existing_p:
                row = existing_p[aid]
                row.full_name = str(pdata.get("full_name") or row.full_name)
                row.role_code = str(pdata.get("role_code") or row.role_code)
                row.role_title = str(pdata.get("role_title") or row.role_title)
                row.department = str(pdata.get("department") or row.department)
                row.group_type = str(pdata.get("group_type") or row.group_type)
                if pdata.get("activation_mode") is not None:
                    row.activation_mode = str(pdata["activation_mode"])
                if isinstance(pdata.get("bound_event_templates"), list):
                    row.bound_event_templates_json = json.dumps(pdata["bound_event_templates"], ensure_ascii=False)
                if "assigned_vehicle_key" in pdata:
                    row.assigned_vehicle_key = pdata.get("assigned_vehicle_key")
                row.home_zone = str(pdata.get("home_zone") or row.home_zone)
                row.is_active = bool(pdata.get("is_active", row.is_active))
                row.is_pilot_member = bool(pdata.get("is_pilot_member", row.is_pilot_member))
                row.software_access_enabled = bool(
                    pdata.get("software_access_enabled", row.software_access_enabled)
                )
                if pdata.get("domain_knowledge_prompt") is not None:
                    row.domain_knowledge_prompt = str(pdata["domain_knowledge_prompt"])
                if isinstance(pdata.get("initial_tasks"), list):
                    row.initial_tasks_json = json.dumps(pdata["initial_tasks"], ensure_ascii=False)
                row.updated_at = _utcnow_iso()
                session.add(row)
            else:
                session.add(
                    UrbanSimPersona(
                        project_id=pid,
                        agent_id=aid,
                        full_name=str(pdata.get("full_name") or f"Nhân vật #{aid}"),
                        role_code=str(pdata.get("role_code") or "RESIDENT"),
                        role_title=str(pdata.get("role_title") or "Cư dân"),
                        department=str(pdata.get("department") or "Cư dân"),
                        group_type=str(pdata.get("group_type") or "RESIDENT"),
                        activation_mode=str(pdata.get("activation_mode") or "always_active"),
                        bound_event_templates_json=json.dumps(pdata.get("bound_event_templates") or [], ensure_ascii=False),
                        assigned_vehicle_key=pdata.get("assigned_vehicle_key"),
                        software_access_enabled=bool(pdata.get("software_access_enabled", False)),
                        is_pilot_member=bool(pdata.get("is_pilot_member", False)),
                        is_active=bool(pdata.get("is_active", True)),
                        home_zone=str(pdata.get("home_zone") or "LOBBY_MAIN"),
                        avatar_icon=pdata.get("avatar_icon"),
                        domain_knowledge_prompt=str(pdata.get("domain_knowledge_prompt") or ""),
                        initial_tasks_json=json.dumps(pdata.get("initial_tasks") or [], ensure_ascii=False),
                        portal_url=pdata.get("portal_url"),
                        login_username=pdata.get("login_username"),
                    )
                )
        if replace:
            for aid, row in existing_p.items():
                if aid not in seen_p:
                    session.delete(row)

    # 4. Placed Physical Assets
    if "placed_assets" in draft_bp and isinstance(draft_bp["placed_assets"], list):
        existing_a = {
            a.asset_code: a
            for a in session.exec(select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == pid)).all()
        }
        seen_a: set[str] = set()
        for adata in draft_bp["placed_assets"]:
            ac = str(adata.get("asset_code") or "").strip()
            if not ac:
                continue
            seen_a.add(ac)
            props_json = json.dumps(adata.get("properties") or {}, ensure_ascii=False)
            if ac in existing_a:
                row = existing_a[ac]
                row.asset_key = str(adata.get("asset_key") or row.asset_key)
                row.name = str(adata.get("name") or row.name)
                row.category = str(adata.get("category") or row.category)
                row.icon_emoji = str(adata.get("icon_emoji") or row.icon_emoji)
                row.zone_key = str(adata.get("zone_key") or row.zone_key)
                row.x_pct = float(adata.get("x_pct", row.x_pct))
                row.y_pct = float(adata.get("y_pct", row.y_pct))
                row.floor = int(adata.get("floor", row.floor))
                row.status = str(adata.get("status") or row.status)
                row.durability = float(adata.get("durability", row.durability))
                row.queue_capacity = int(adata.get("queue_capacity", row.queue_capacity))
                row.properties_json = props_json
                row.updated_at = _utcnow_iso()
                session.add(row)
            else:
                session.add(
                    UrbanSimPlacedAsset(
                        project_id=pid,
                        asset_code=ac,
                        asset_key=str(adata.get("asset_key") or "custom_asset"),
                        name=str(adata.get("name") or ac),
                        category=str(adata.get("category") or "infrastructure"),
                        icon_emoji=str(adata.get("icon_emoji") or "📦"),
                        zone_key=str(adata.get("zone_key") or "LOBBY_MAIN"),
                        x_pct=float(adata.get("x_pct", 50.0)),
                        y_pct=float(adata.get("y_pct", 50.0)),
                        floor=int(adata.get("floor", 0)),
                        status=str(adata.get("status") or "AVAILABLE"),
                        durability=float(adata.get("durability", 100.0)),
                        queue_capacity=int(adata.get("queue_capacity", 0)),
                        properties_json=props_json,
                    )
                )
        if replace:
            for ac, row in existing_a.items():
                if ac not in seen_a:
                    session.delete(row)

    # 5. Vehicle Fleet
    if "vehicles" in draft_bp and isinstance(draft_bp["vehicles"], list):
        existing_v = {
            v.vehicle_code: v
            for v in session.exec(select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == pid)).all()
        }
        seen_v: set[str] = set()
        for vdata in draft_bp["vehicles"]:
            vc = str(vdata.get("vehicle_code") or "").strip()
            if not vc:
                continue
            seen_v.add(vc)
            props_json = json.dumps(vdata.get("properties") or {}, ensure_ascii=False)
            if vc in existing_v:
                row = existing_v[vc]
                row.asset_key = str(vdata.get("asset_key") or row.asset_key)
                row.name = str(vdata.get("name") or row.name)
                row.vehicle_type = str(vdata.get("vehicle_type") or row.vehicle_type)
                row.vehicle_subtype = str(vdata.get("vehicle_subtype") or getattr(row, "vehicle_subtype", "general") or "general")
                row.standby_only = bool(vdata.get("standby_only", getattr(row, "standby_only", False)))
                if isinstance(vdata.get("bound_event_templates"), list):
                    row.bound_event_templates_json = json.dumps(vdata["bound_event_templates"], ensure_ascii=False)
                row.icon_emoji = str(vdata.get("icon_emoji") or row.icon_emoji)
                row.zone_key = str(vdata.get("zone_key") or row.zone_key)
                row.x_pct = float(vdata.get("x_pct", row.x_pct))
                row.y_pct = float(vdata.get("y_pct", row.y_pct))
                row.floor = int(vdata.get("floor", row.floor))
                row.speed_mps = float(vdata.get("speed_mps", row.speed_mps))
                row.capacity = int(vdata.get("capacity", row.capacity))
                row.fuel_or_battery_pct = float(vdata.get("fuel_or_battery_pct", row.fuel_or_battery_pct))
                row.status = str(vdata.get("status") or row.status)
                row.properties_json = props_json
                row.updated_at = _utcnow_iso()
                session.add(row)
            else:
                session.add(
                    UrbanSimVehicleFleet(
                        project_id=pid,
                        vehicle_code=vc,
                        asset_key=str(vdata.get("asset_key") or "service_ev"),
                        name=str(vdata.get("name") or vc),
                        vehicle_type=str(vdata.get("vehicle_type") or "service_ev"),
                        vehicle_subtype=str(vdata.get("vehicle_subtype") or "general"),
                        standby_only=bool(vdata.get("standby_only", False)),
                        bound_event_templates_json=json.dumps(vdata.get("bound_event_templates") or [], ensure_ascii=False),
                        icon_emoji=str(vdata.get("icon_emoji") or "🚗"),
                        zone_key=str(vdata.get("zone_key") or "LOBBY_MAIN"),
                        x_pct=float(vdata.get("x_pct", 50.0)),
                        y_pct=float(vdata.get("y_pct", 50.0)),
                        floor=int(vdata.get("floor", 0)),
                        speed_mps=float(vdata.get("speed_mps", 6.0)),
                        capacity=int(vdata.get("capacity", 2)),
                        fuel_or_battery_pct=float(vdata.get("fuel_or_battery_pct", 100.0)),
                        status=str(vdata.get("status") or "PARKED"),
                        properties_json=props_json,
                    )
                )
        if replace:
            for vc, row in existing_v.items():
                if vc not in seen_v:
                    session.delete(row)

    # 6. Event Templates
    if "event_templates" in draft_bp and isinstance(draft_bp["event_templates"], list):
        existing_et = {
            et.template_key: et
            for et in session.exec(select(UrbanSimEventTemplate).where(UrbanSimEventTemplate.project_id == pid)).all()
        }
        seen_et: set[str] = set()
        for etdata in draft_bp["event_templates"]:
            tk = str(etdata.get("template_key") or "").strip()
            if not tk:
                continue
            seen_et.add(tk)
            phases_json = json.dumps(etdata.get("phases") or [], ensure_ascii=False)
            standby_roster_json = json.dumps(etdata.get("standby_roster") or [], ensure_ascii=False)
            if tk in existing_et:
                row = existing_et[tk]
                row.name = str(etdata.get("name") or row.name)
                row.category = str(etdata.get("category") or row.category)
                row.description = str(etdata.get("description") or "")
                row.severity_default = float(etdata.get("severity_default", row.severity_default))
                row.phases_json = phases_json
                if "standby_roster" in etdata:
                    row.standby_roster_json = standby_roster_json
                row.updated_at = _utcnow_iso()
                session.add(row)
            else:
                session.add(
                    UrbanSimEventTemplate(
                        project_id=pid,
                        template_key=tk,
                        name=str(etdata.get("name") or tk),
                        category=str(etdata.get("category") or "hazard"),
                        description=str(etdata.get("description") or ""),
                        severity_default=float(etdata.get("severity_default", 0.7)),
                        phases_json=phases_json,
                        standby_roster_json=standby_roster_json,
                    )
                )
        if replace:
            for tk, row in existing_et.items():
                if tk not in seen_et:
                    session.delete(row)

    # 7. Event Schedules
    if "event_schedules" in draft_bp and isinstance(draft_bp["event_schedules"], list):
        existing_es = session.exec(
            select(UrbanSimEventSchedule).where(UrbanSimEventSchedule.project_id == pid)
        ).all()
        if replace:
            for row in existing_es:
                session.delete(row)
            existing_es_keys: set[tuple[str, int]] = set()
        else:
            existing_es_keys = {(e.template_key, int(e.start_offset_minutes)) for e in existing_es}
        for esdata in draft_bp["event_schedules"]:
            tk = str(esdata.get("template_key") or "").strip()
            off = int(esdata.get("start_offset_minutes", 30))
            if not tk or (tk, off) in existing_es_keys:
                continue
            existing_es_keys.add((tk, off))
            session.add(
                UrbanSimEventSchedule(
                    project_id=pid,
                    template_key=tk,
                    name=str(esdata.get("name") or tk),
                    trigger_mode=str(esdata.get("trigger_mode") or "SCHEDULED"),
                    start_offset_minutes=off,
                    poisson_rate_per_day=float(esdata.get("poisson_rate_per_day", 0.0)),
                    target_zones_json=json.dumps(esdata.get("target_zones") or [], ensure_ascii=False),
                    target_checkpoints_json=json.dumps(esdata.get("target_checkpoints") or [], ensure_ascii=False),
                    severity_override=esdata.get("severity_override"),
                    enabled=bool(esdata.get("enabled", True)),
                )
            )


def apply_blueprint_draft_atomic(
    session: Session,
    project_id: str,
    draft_bp: dict[str, Any],
    *,
    expected_version: int,
    reason: str = "studio_apply",
    merge_mode: str = "merge",
) -> dict[str, Any]:
    """Apply a ScenarioBlueprint v2 draft atomically with blueprint_version optimistic lock (FND-05) and Undo snapshot."""
    proj = _require_project(session, project_id)
    cur_ver = int(getattr(proj, "blueprint_version", 1) or 1)
    if int(expected_version) != cur_ver:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Xung đột phiên bản Blueprint (Optimistic Lock FND-05): "
                f"bản nháp dựa trên v{expected_version}, nhưng dự án hiện đã ở v{cur_ver}. "
                "Vui lòng tải lại trước khi áp dụng."
            ),
        )

    sanitized_draft = strip_secrets_and_pii(draft_bp, scrub_pii=False)
    before_bp = build_scenario_blueprint_v2(session, project_id, strip_pii=False)
    diff = compute_blueprint_diff(before_bp, sanitized_draft)
    snap = save_undo_snapshot(session, proj, reason=reason)

    _apply_entities_in_tx(session, proj, sanitized_draft, merge_mode=merge_mode)
    proj.blueprint_version = cur_ver + 1
    proj.updated_at = _utcnow_iso()
    session.add(proj)
    session.flush()

    after_bp = build_scenario_blueprint_v2(session, project_id, strip_pii=True)
    return {
        "blueprint_version": int(proj.blueprint_version),
        "previous_version": cur_ver,
        "snapshot_id": snap.id,
        "diff_summary": diff["summary"],
        "blueprint": after_bp,
    }


def import_aspack_zip_atomic(
    session: Session,
    project_id: str,
    zip_bytes: bytes,
    workspace_root: Path,
    *,
    expected_version: int | None = None,
    merge_mode: str = "replace",
) -> dict[str, Any]:
    """Validate .aspack.zip in staging dir (zip-slip + SHA-256 + schema), then commit atomically in 1 SQLite tx (FND-03)."""
    proj = _require_project(session, project_id)
    cur_ver = int(getattr(proj, "blueprint_version", 1) or 1)
    eff_expected = cur_ver if expected_version is None else int(expected_version)
    if eff_expected != cur_ver:
        raise HTTPException(
            status_code=409,
            detail=f"Xung đột phiên bản khi nhập .aspack.zip: yêu cầu v{eff_expected}, hiện tại v{cur_ver}.",
        )

    staging_root = (Path(workspace_root).resolve() / ".agentsociety" / "tmp_aspack_staging" / uuid.uuid4().hex).resolve()
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r")
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=400, detail="Tệp tải lên không phải định dạng .aspack.zip hợp lệ.") from exc

        with zf:
            extract_zip_under(staging_root, zf)

        manifest_path = staging_root / "manifest.json"
        blueprint_path = staging_root / "blueprint.json"
        if not manifest_path.is_file() or not blueprint_path.is_file():
            raise HTTPException(
                status_code=400,
                detail="Gói .aspack.zip thiếu tệp bắt buộc manifest.json hoặc blueprint.json.",
            )

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="manifest.json không phải JSON hợp lệ.") from exc

        if str(manifest.get("schema_version") or "") != SCHEMA_VERSION:
            raise HTTPException(
                status_code=400,
                detail=f"Phiên bản schema không tương thích: cần '{SCHEMA_VERSION}', nhận '{manifest.get('schema_version')}'.",
            )

        bp_bytes = blueprint_path.read_bytes()
        actual_sha = hashlib.sha256(bp_bytes).hexdigest()
        expected_sha = str(manifest.get("sha256") or "").strip().lower()
        if not expected_sha or actual_sha != expected_sha:
            raise HTTPException(
                status_code=400,
                detail=f"Sai mã kiểm tra toàn vẹn SHA-256 của blueprint.json (kỳ vọng {expected_sha[:12]}..., thực tế {actual_sha[:12]}...). Đã hủy nhập an toàn, 0 thay đổi DB.",
            )

        try:
            draft_bp = json.loads(bp_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="blueprint.json không thể giải mã JSON.") from exc

        if not isinstance(draft_bp, dict):
            raise HTTPException(status_code=400, detail="blueprint.json phải là đối tượng JSON.")

        result = apply_blueprint_draft_atomic(
            session,
            project_id,
            draft_bp,
            expected_version=eff_expected,
            reason=f"aspack_import:{manifest.get('project_slug', 'pack')}",
            merge_mode=merge_mode,
        )
        result["verified_sha256"] = actual_sha
        result["manifest"] = manifest
        return result
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def undo_to_snapshot_atomic(
    session: Session,
    project_id: str,
    snapshot_id: str,
    *,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Atomically restore a project's ScenarioBlueprint v2 to a saved Undo snapshot."""
    proj = _require_project(session, project_id)
    cur_ver = int(getattr(proj, "blueprint_version", 1) or 1)
    eff_expected = cur_ver if expected_version is None else int(expected_version)
    if eff_expected != cur_ver:
        raise HTTPException(
            status_code=409,
            detail=f"Xung đột phiên bản khi hoàn tác: yêu cầu v{eff_expected}, hiện tại v{cur_ver}.",
        )

    snap = session.get(UrbanSimBlueprintSnapshot, snapshot_id)
    if snap is None or snap.project_id != project_id:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy bản lưu Undo '{snapshot_id}'.")

    target_bp = _safe_json_loads(snap.snapshot_json, None)
    if not isinstance(target_bp, dict):
        raise HTTPException(status_code=400, detail="Dữ liệu snapshot Undo bị hỏng.")

    res = apply_blueprint_draft_atomic(
        session,
        project_id,
        target_bp,
        expected_version=eff_expected,
        reason=f"undo_to_v{snap.blueprint_version}",
        merge_mode="replace",
    )
    res["restored_from_snapshot_id"] = snap.id
    res["restored_from_version"] = int(snap.blueprint_version)
    return res
