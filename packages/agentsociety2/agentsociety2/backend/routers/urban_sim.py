"""Dynamic Urban Simulation REST API Control Plane (/api/v1/urban-sim/*)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import uuid
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from agentsociety2.backend.path_security import (
    _configured_workspace_root,
    resolve_under_root,
    resolve_urban_sim_3d_model,
    resolve_urban_sim_map_image,
    resolve_urban_sim_run_dir,
    resolve_urban_sim_screenshot,
    resolve_urban_sim_stamp_image,
)
from agentsociety2.backend.services.platform_resources import (
    PlatformLLMConfig,
    serialize_llm_config,
)
from agentsociety2.backend.services.urban_sim.landmark_3d import (
    MAX_GLB_UPLOAD_BYTES,
    generate_zone_3d_blueprint,
    get_3d_preset_by_id,
    list_3d_presets,
    normalize_3d_spec,
    parse_stored_3d_spec,
    validate_glb_bytes,
)
from agentsociety2.backend.services.urban_sim.landmark_stamps import (
    BUILTIN_STAMP_PRESETS,
    MAX_STAMP_UPLOAD_BYTES,
    VALID_STAMP_ANGLES,
    analyze_landmark_reference_photo,
    build_stamp_angle_urls,
    fetch_provider_models,
    generate_zone_landmark_stamp,
    generate_zone_stamp_4_angles,
    get_stamp_preset_by_id,
    parse_stamp_angle_map,
    sanitize_isometric_svg,
)
from agentsociety2.backend.services.urban_sim.competency import (
    DEFAULT_MULBERRYLANE_RUBRIC,
    evaluate_run_competency,
    get_competency_audit_manager,
    render_competency_markdown,
    validate_competency_rubric_json,
)
from agentsociety2.backend.services.urban_sim.research_dashboards import (
    ResearchDashboardConfigPayload,
    ResearchTargetSelector,
    compute_live_activity_sentiments,
    dashboard_row_to_dict,
    execute_research_dashboard_for_run,
    get_research_dashboard_templates,
    load_saved_dashboard_result,
    render_research_dashboard_csv,
    resolve_target_personas,
)
from agentsociety2.backend.services.urban_sim.crypto import (
    decrypt_secret,
    encrypt_secret,
    mask_encrypted_password,
    mask_secret,
    validate_external_url,
)
from agentsociety2.backend.services.urban_sim.state_registry import (
    GLOBAL_EVENTS_INDEX,
    STANDARD_STREAMS,
    load_registered_env_states,
)
from agentsociety2.backend.services.urban_sim.web_app_presets import (
    WebAppProfile,
    get_web_app_presets,
    is_web_app_skill,
    resolve_project_web_app_profile,
    sync_web_app_profile_tx,
)
from agentsociety2.backend.services.urban_sim.persona_psych import (
    normalize_persona_psych,
    parse_persona_psych,
    sample_project_personas_psych,
)
from agentsociety2.backend.services.urban_sim.skill_matcher import (
    load_skill_applies_catalog,
)
from agentsociety2.agent.humanity_config import (
    POPULATION_PRIOR_PRESETS,
    PopulationTraitPrior,
    parse_humanity_mechanics_config,
    sample_behavioral_economics_traits,
)
from agentsociety2.agent.identity import parse_identity_spec
from agentsociety2.agent.persona_grounding import ground_persona
from agentsociety2.backend.services.urban_sim.connectors import (
    ConnectorAccessSelector,
    ConnectorFeedConfig,
    ConnectorOperationSpec,
    async_translate_mapped_response,
    build_atlas_connector_dict_from_legacy,
    execute_connector_http,
    get_connector_preset,
    list_connector_presets,
    map_response_deterministic,
    normalize_connector_key,
    parse_json_dict as _parse_conn_dict,
    parse_json_list as _parse_conn_list,
    redact_secrets,
    render_request_spec,
    resolve_feed_payload,
    validate_no_crlf,
    validate_operation_templates,
)
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimCheckpoint,
    UrbanSimConnector,
    UrbanSimEventSchedule,
    UrbanSimEventTemplate,
    UrbanSimExperimentBatch,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimResearchDashboard,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
    resolve_default_persona_icon,
)
from agentsociety2.backend.services.urban_sim.experiments_lab import (
    build_batch_statistical_report,
    evaluate_batch_admission,
)
from agentsociety2.backend.services.urban_sim.lifecycle import (
    UrbanSimLifecycleManager,
    compute_run_cost,
    derive_execution_phase,
)
from agentsociety2.backend.services.urban_sim.reproducibility import (
    evaluate_run_reproducibility,
)
from agentsociety2.backend.services.urban_sim.world_events import (
    DryRunRequest,
    EventInjectCommandPayload,
    EventSchedulePayload,
    EventTemplatePayload,
    enqueue_event_command,
    ensure_default_event_templates,
    list_event_commands,
    simulate_event_schedule_dry_run,
)
from agentsociety2.backend.services.urban_sim.map_generator import (
    MAX_CHECKPOINT_MD_CHARS,
    MAX_PROMPT_CHARS,
    build_digital_map_geojson,
    find_containing_zone_key,
    generate_checkpoints_draft,
    generate_digital_map_draft,
    generate_zone_from_point_draft,
    normalize_map_key,
    parse_image_dimensions,
    parse_polygon_json,
    project_has_digital_map,
    recompute_checkpoint_zones,
    validate_and_normalize_polygon,
)
from agentsociety2.backend.services.urban_sim.seed_mulberrylane import (
    ACCOUNTING_PERSONA_TEMPLATE,
    MULBERRYLANE_CHECKPOINTS,
    MULBERRYLANE_MAP_PROMPT,
    MULBERRYLANE_PERSONAS,
    MULBERRYLANE_SCENARIO_BRIEF,
    MULBERRYLANE_ZONE_GEOMETRIES,
    MULBERRYLANE_ZONES,
    ensure_mulberrylane_seed,
)
from agentsociety2.backend.services.urban_sim.timeline import (
    build_agent_timeline,
    classify_screenshot_file,
)
from agentsociety2.logger import get_logger
from agentsociety2.society.society import LLM_STATS_JSON, SOCIETY_STEP_JSON

logger = get_logger()

router = APIRouter(prefix="/api/v1/urban-sim", tags=["Urban Simulation"])

_lifecycle_manager = UrbanSimLifecycleManager()
_MAX_MAP_UPLOAD_BYTES = 5 * 1024 * 1024


def get_lifecycle_manager() -> UrbanSimLifecycleManager:
    """Return shared UrbanSimLifecycleManager instance for app lifespan & API handlers."""
    return _lifecycle_manager


def _ws_root() -> Path:
    return Path(_configured_workspace_root()).resolve()


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _is_mask_placeholder(value: str | None) -> bool:
    clean = (value or "").strip()
    return not clean or set(clean) <= {"•", "*"} or "•" in clean


def _parse_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _read_json_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _detect_raster_magic(data: bytes) -> tuple[str, str]:
    """Verify magic bytes strictly (allow PNG/JPEG/WEBP only; reject SVG/HTML/arbitrary)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    raise HTTPException(
        status_code=400,
        detail="Định dạng ảnh không hợp lệ. Chỉ chấp nhận PNG, JPEG hoặc WEBP thực tế (từ chối SVG/HTML).",
    )


def _parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _serialize_persona(
    p: UrbanSimPersona,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    from agentsociety2.agent.identity import parse_identity_spec

    has_pw = bool(p.login_password_enc and p.login_password_enc.strip())
    raw_activated = getattr(p, "default_activated_skill_ids_json", None)
    raw_disabled = getattr(p, "disabled_skill_ids_json", None)
    id_spec = parse_identity_spec(getattr(p, "identity_spec_json", None))
    return {
        "id": p.id,
        "project_id": p.project_id,
        "agent_id": p.agent_id,
        "full_name": p.full_name,
        "role_code": p.role_code,
        "role_title": p.role_title,
        "department": p.department,
        "group_type": p.group_type,
        "activation_mode": getattr(p, "activation_mode", "always_active") or "always_active",
        "bound_event_templates": [str(x) for x in _parse_json_list(getattr(p, "bound_event_templates_json", "[]") or "[]")],
        "assigned_vehicle_key": getattr(p, "assigned_vehicle_key", None),
        "software_access_enabled": bool(p.software_access_enabled),
        "is_pilot_member": bool(p.is_pilot_member),
        "is_active": bool(p.is_active),
        "home_zone": p.home_zone,
        "avatar_icon": (getattr(p, "avatar_icon", None) or "").strip()
        or resolve_default_persona_icon(p.role_code, p.group_type, p.full_name),
        "domain_knowledge_prompt": p.domain_knowledge_prompt,
        "initial_tasks": [str(x) for x in _parse_json_list(p.initial_tasks_json)],
        "default_activated_skill_ids": (
            [str(x) for x in _parse_json_list(raw_activated)]
            if raw_activated is not None
            else None
        ),
        "disabled_skill_ids": (
            [str(x) for x in _parse_json_list(raw_disabled)]
            if raw_disabled is not None
            else None
        ),
        "profile_traits": _parse_json_dict(getattr(p, "profile_traits_json", None)),
        "persona_psych": parse_persona_psych(getattr(p, "persona_psych_json", None)),
        "social_household": _parse_json_dict(getattr(p, "social_household_json", None)) or None,
        "identity_spec": id_spec.model_dump(mode="json") if id_spec is not None else None,
        "portal_url": p.portal_url,
        "login_username": p.login_username,
        "has_password": has_pw,
        "password_masked": mask_encrypted_password(p.login_password_enc, workspace_root),
        "account_configured": bool(
            (p.login_username or "").strip() and has_pw
        ),
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _serialize_atlas(
    cfg: UrbanSimAtlasConfig | None,
    project_id: str,
    project: UrbanSimProject | None = None,
) -> dict[str, Any]:
    prof = resolve_project_web_app_profile(project, cfg) if project is not None else None
    if cfg is None:
        return {
            "project_id": project_id,
            "enabled": True,
            "atlas_api_url": "https://atlas.demego.vn",
            "has_api_key": False,
            "api_key_masked": "",
            "actor_persona": "END_USER",
            "source_mode": "FEDERATED_AUTO",
            "attach_screenshot_on_ask": False,
            "quota_per_min": 25,
            "max_asks_per_tick": 2,
            "max_concurrency": 3,
            "timeout_seconds": 150.0,
            "qa_protocol_mode": "auto",
            "bypass_cache": False,
            "guardrail_mode": prof.guardrail_mode if prof else "SAFE_WRITE",
            "record_prefix": prof.record_prefix if prof else "[SIM]",
            "blocked_keywords": list(prof.blocked_keywords) if prof else [],
            "last_verified_at": None,
            "last_verified_project_id": None,
            "last_verified_project_name": None,
            "last_verified_scopes": [],
            "updated_at": None,
        }
    return {
        "project_id": cfg.project_id,
        "enabled": bool(cfg.enabled),
        "atlas_api_url": cfg.atlas_api_url,
        "has_api_key": bool(cfg.atlas_api_key_enc and cfg.atlas_api_key_enc.strip()),
        "api_key_masked": mask_secret(cfg.atlas_api_key_enc),
        "actor_persona": cfg.actor_persona,
        "source_mode": cfg.source_mode,
        "attach_screenshot_on_ask": bool(cfg.attach_screenshot_on_ask),
        "quota_per_min": int(cfg.quota_per_min),
        "max_asks_per_tick": int(cfg.max_asks_per_tick),
        "max_concurrency": max(1, min(16, int(getattr(cfg, "max_concurrency", 3) or 3))),
        "timeout_seconds": float(getattr(cfg, "timeout_seconds", 150.0) or 150.0),
        "qa_protocol_mode": (
            str(getattr(cfg, "qa_protocol_mode", "auto") or "auto").strip().lower()
            if str(getattr(cfg, "qa_protocol_mode", "auto") or "auto").strip().lower() in {"auto", "sync", "async_sse"}
            else "auto"
        ),
        "bypass_cache": bool(getattr(cfg, "bypass_cache", False)),
        "guardrail_mode": prof.guardrail_mode if prof else cfg.guardrail_mode,
        "record_prefix": prof.record_prefix if prof else cfg.record_prefix,
        "blocked_keywords": (
            list(prof.blocked_keywords)
            if prof is not None
            else [str(k) for k in _parse_json_list(cfg.blocked_keywords_json)]
        ),
        "last_verified_at": cfg.last_verified_at,
        "last_verified_project_id": cfg.last_verified_project_id,
        "last_verified_project_name": cfg.last_verified_project_name,
        "last_verified_scopes": [str(s) for s in _parse_json_list(cfg.last_verified_scopes_json)],
        "updated_at": cfg.updated_at,
    }


def _serialize_run(run: UrbanSimRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "run_number": int(run.run_number),
        "run_dir": run.run_dir,
        "status": run.status,
        "pause_reason": run.pause_reason,
        "pid": run.pid,
        "step_count": int(run.step_count),
        "total_steps": int(run.total_steps),
        "active_agent_count": int(run.active_agent_count),
        "pilot_mode": bool(run.pilot_mode),
        "router_type": run.router_type,
        "total_tokens": int(run.total_tokens),
        "total_cost_usd": float(run.total_cost_usd),
        "error_message": run.error_message,
        "experiment_batch_id": getattr(run, "experiment_batch_id", None),
        "variant_key": getattr(run, "variant_key", None),
        "run_seed": getattr(run, "run_seed", None),
        "reproducibility_label": getattr(run, "reproducibility_label", None),
        "canonical_events_hash": getattr(run, "canonical_events_hash", None),
        "started_at": run.started_at,
        "paused_at": run.paused_at,
        "ended_at": run.ended_at,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def _serialize_project_summary(
    session: Session, project: UrbanSimProject
) -> dict[str, Any]:
    personas = session.exec(
        select(UrbanSimPersona).where(UrbanSimPersona.project_id == project.id)
    ).all()
    zones = session.exec(
        select(UrbanSimZone).where(UrbanSimZone.project_id == project.id)
    ).all()
    checkpoints = session.exec(
        select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project.id)
    ).all()
    has_digital_map = bool(project.zone_map_image_rel) or any(
        (parse_polygon_json(getattr(z, "polygon_points_json", None)) is not None)
        for z in zones
    )
    atlas = session.get(UrbanSimAtlasConfig, project.id)
    latest_run = session.exec(
        select(UrbanSimRun)
        .where(UrbanSimRun.project_id == project.id)
        .order_by(UrbanSimRun.run_number.desc())  # type: ignore[union-attr]
    ).first()

    bql = [p for p in personas if p.group_type == "BQL"]
    residents = [p for p in personas if p.group_type == "RESIDENT"]
    configured_bql = [
        p
        for p in bql
        if (p.login_username or "").strip() and (p.login_password_enc or "").strip()
    ]
    web_profile = resolve_project_web_app_profile(project, atlas)
    return {
        "id": project.id,
        "slug": project.slug,
        "name": project.name,
        "description": project.description,
        "default_portal_url": web_profile.default_url if web_profile.enabled else project.default_portal_url,
        "web_app_profile": web_profile.model_dump(mode="json"),
        "router_type": project.router_type,
        "num_steps": int(project.num_steps),
        "tick_seconds": int(project.tick_seconds),
        "start_time_iso": project.start_time_iso,
        "max_react_turns": int(project.max_react_turns),
        "max_cost_usd_per_run": float(project.max_cost_usd_per_run),
        "pilot_mode": bool(project.pilot_mode),
        "zone_map_image_rel": project.zone_map_image_rel,
        "has_zone_map_image": bool(project.zone_map_image_rel),
        "has_digital_map": has_digital_map,
        "map_prompt": getattr(project, "map_prompt", None) or "",
        "map_width": getattr(project, "map_width", None),
        "map_height": getattr(project, "map_height", None),
        "map_aspect_ratio": getattr(project, "map_aspect_ratio", None) or 1.6,
        "map_image_version": int(getattr(project, "map_image_version", 0) or 0),
        "map_image_updated_at": getattr(project, "map_image_updated_at", None),
        "llm_config_id": project.llm_config_id,
        "behavior_llm_config_id": getattr(project, "behavior_llm_config_id", None),
        "enable_dual_model_behavior": bool(
            getattr(project, "enable_dual_model_behavior", True)
        ),
        "behavioral_realism_mode": (
            "strict_qa"
            if str(getattr(project, "behavioral_realism_mode", "authentic") or "").strip().lower() == "strict_qa"
            else "authentic"
        ),
        "enable_sociological_debrief": bool(getattr(project, "enable_sociological_debrief", True)),
        "enable_pre_shift_intention_survey": bool(getattr(project, "enable_pre_shift_intention_survey", True)),
        "enable_competency_prepost_quiz": bool(getattr(project, "enable_competency_prepost_quiz", False)),
        "competency_rubric_json": getattr(project, "competency_rubric_json", None),
        "map_width_m": float(getattr(project, "map_width_m", None) or 300.0),
        "map_width_m_is_default": getattr(project, "map_width_m", None) in (None, 300.0),
        "adaptive_tick_enabled": bool(getattr(project, "adaptive_tick_enabled", False)),
        "fractal_drainage_steps": int(getattr(project, "fractal_drainage_steps", 2) or 0),
        "humanity_mechanics_config": parse_humanity_mechanics_config(
            getattr(project, "humanity_mechanics_json", None)
        ).model_dump(mode="json"),
        "sim_days": int(getattr(project, "sim_days", 1) or 1),
        "enable_emergency_skills": bool(getattr(project, "enable_emergency_skills", False)),
        "domain_pack_key": getattr(project, "domain_pack_key", None),
        "enable_physical_assets": bool(getattr(project, "enable_physical_assets", True)),
        "blueprint_version": int(getattr(project, "blueprint_version", 1) or 1),
        "stats": {
            "total_personas": len(personas),
            "active_personas": sum(1 for p in personas if p.is_active),
            "pilot_personas": sum(1 for p in personas if p.is_active and p.is_pilot_member),
            "bql_count": len(bql),
            "resident_count": len(residents),
            "bql_credentials_configured": len(configured_bql),
            "zones_count": len(zones),
            "checkpoints_count": len(checkpoints),
            "atlas_key_configured": bool(atlas and (atlas.atlas_api_key_enc or "").strip()),
            "atlas_verified_at": atlas.last_verified_at if atlas else None,
        },
        "latest_run": _serialize_run(latest_run) if latest_run else None,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


def _require_project(session: Session, project_id: str) -> UrbanSimProject:
    proj = session.get(UrbanSimProject, project_id)
    if proj is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án mô phỏng.")
    return proj


# ==================== REQUEST SCHEMAS ====================


class ProjectCreateRequest(BaseModel):
    slug: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    description: str = ""
    default_portal_url: str = ""
    web_app_preset: Literal["generic_web_app", "demego_qltn_pilot", "no_web_app"] | None = None
    web_app_profile: dict[str, Any] | None = None
    router_type: Literal["react", "codegen"] = "react"
    num_steps: int = Field(8, ge=1, le=200)
    tick_seconds: int = Field(900, ge=60, le=86400)
    start_time_iso: str = "2026-06-15T08:00:00+07:00"
    max_react_turns: int = Field(6, ge=2, le=20)
    max_cost_usd_per_run: float = Field(5.0, gt=0.0, le=500.0)
    pilot_mode: bool = True
    llm_config_id: str | None = None
    behavior_llm_config_id: str | None = None
    enable_dual_model_behavior: bool = True
    behavioral_realism_mode: Literal["authentic", "strict_qa"] = "authentic"
    enable_sociological_debrief: bool = True
    enable_pre_shift_intention_survey: bool = True
    enable_competency_prepost_quiz: bool = False
    competency_rubric_json: str | None = None
    map_width_m: float = Field(300.0, ge=20.0, le=10000.0)
    adaptive_tick_enabled: bool = False
    fractal_drainage_steps: int = Field(2, ge=0, le=10)
    humanity_mechanics_config: dict[str, Any] | None = None
    sim_days: int = Field(1, ge=1, le=30)
    enable_emergency_skills: bool = False
    domain_pack_key: str | None = None
    enable_physical_assets: bool = True
    seed_mulberrylane_template: bool = False


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=200)
    description: str | None = None
    default_portal_url: str | None = None
    web_app_preset: Literal["generic_web_app", "demego_qltn_pilot", "no_web_app"] | None = None
    web_app_profile: dict[str, Any] | None = None
    router_type: Literal["react", "codegen"] | None = None
    num_steps: int | None = Field(None, ge=1, le=200)
    tick_seconds: int | None = Field(None, ge=60, le=86400)
    start_time_iso: str | None = None
    max_react_turns: int | None = Field(None, ge=2, le=20)
    max_cost_usd_per_run: float | None = Field(None, gt=0.0, le=500.0)
    pilot_mode: bool | None = None
    llm_config_id: str | None = None
    behavior_llm_config_id: str | None = None
    enable_dual_model_behavior: bool | None = None
    behavioral_realism_mode: Literal["authentic", "strict_qa"] | None = None
    enable_sociological_debrief: bool | None = None
    enable_pre_shift_intention_survey: bool | None = None
    enable_competency_prepost_quiz: bool | None = None
    competency_rubric_json: str | None = None
    map_width_m: float | None = Field(None, ge=20.0, le=10000.0)
    adaptive_tick_enabled: bool | None = None
    fractal_drainage_steps: int | None = Field(None, ge=0, le=10)
    humanity_mechanics_config: dict[str, Any] | None = None
    sim_days: int | None = Field(None, ge=1, le=30)
    enable_emergency_skills: bool | None = None


class PersonaCreateRequest(BaseModel):
    agent_id: int | None = Field(None, ge=1)
    full_name: str = Field(..., min_length=1, max_length=160)
    role_code: str = Field("BQL_STAFF", min_length=1, max_length=64)
    role_title: str = Field(..., min_length=1, max_length=160)
    department: str = Field("Ban Quản lý", max_length=160)
    group_type: Literal["BQL", "RESIDENT", "EMERGENCY_STANDBY"] = "BQL"
    activation_mode: Literal["always_active", "standby_reserve"] = "always_active"
    bound_event_templates: list[str] = Field(default_factory=list)
    assigned_vehicle_key: str | None = None
    software_access_enabled: bool = True
    is_pilot_member: bool = False
    is_active: bool = True
    home_zone: str = "LOBBY_MAIN"
    avatar_icon: str | None = Field(None, max_length=16)
    domain_knowledge_prompt: str = ""
    initial_tasks: list[str] = Field(default_factory=list)
    default_activated_skill_ids: list[str] | None = None
    disabled_skill_ids: list[str] | None = None
    profile_traits: dict[str, Any] | None = None
    persona_psych: dict[str, Any] | None = None
    social_household: dict[str, Any] | None = None
    identity_spec: dict[str, Any] | None = None
    portal_url: str | None = None
    login_username: str | None = None
    login_password: str | None = None


class PersonaUpdateRequest(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=160)
    role_code: str | None = None
    role_title: str | None = None
    department: str | None = None
    group_type: Literal["BQL", "RESIDENT", "EMERGENCY_STANDBY"] | None = None
    activation_mode: Literal["always_active", "standby_reserve"] | None = None
    bound_event_templates: list[str] | None = None
    assigned_vehicle_key: str | None = None
    software_access_enabled: bool | None = None
    is_pilot_member: bool | None = None
    is_active: bool | None = None
    home_zone: str | None = None
    avatar_icon: str | None = Field(None, max_length=16)
    domain_knowledge_prompt: str | None = None
    initial_tasks: list[str] | None = None
    default_activated_skill_ids: list[str] | None = None
    disabled_skill_ids: list[str] | None = None
    profile_traits: dict[str, Any] | None = None
    persona_psych: dict[str, Any] | None = None
    social_household: dict[str, Any] | None = None
    identity_spec: dict[str, Any] | None = None
    portal_url: str | None = None
    login_username: str | None = None
    login_password: str | None = None
    clear_password: bool = False


class SamplePsychRequest(BaseModel):
    seed: int = Field(42, ge=0, le=2_147_483_647)
    overwrite_manual: bool = False
    persona_ids: list[str] | None = None


class ApplyPopulationPriorRequest(BaseModel):
    preset: Literal[
        "balanced_human",
        "high_trust_cooperative",
        "pragmatic_cautious",
        "custom",
    ] = "balanced_human"
    population_prior: dict[str, Any] | None = None
    seed: int = Field(42, ge=0, le=2_147_483_647)
    respect_pinned: bool = True
    also_save_project_prior: bool = True
    persona_ids: list[str] | None = None


class GroundingEnrichRequest(BaseModel):
    mode: Literal["exploratory_enriched", "survey_anchored", "interview_import"] = "exploratory_enriched"
    seed: int = Field(42, ge=0, le=2_147_483_647)
    overwrite_existing: bool = False
    persona_id: str | None = None
    persona_ids: list[str] | None = None
    raw_interview_text: str | None = None
    consent_id: str | None = None
    apply_immediately: bool = False
    survey_priors: dict[str, Any] | None = None


class ZoneAssignPersonasRequest(BaseModel):
    persona_ids: list[str] = Field(default_factory=list, max_length=200)
    fallback_zone_key: str | None = None


class AtlasConfigUpdateRequest(BaseModel):
    enabled: bool = True
    atlas_api_url: str = "https://atlas.demego.vn"
    atlas_api_key: str | None = None
    clear_api_key: bool = False
    actor_persona: Literal["END_USER", "ADMIN", "OPERATOR"] = "END_USER"
    source_mode: Literal["FEDERATED_AUTO", "LOCAL_ONLY", "HYBRID"] = "FEDERATED_AUTO"
    attach_screenshot_on_ask: bool = False
    quota_per_min: int = Field(25, ge=1, le=5000)
    max_asks_per_tick: int = Field(2, ge=1, le=10)
    max_concurrency: int = Field(3, ge=1, le=16)
    timeout_seconds: float = Field(150.0, ge=10.0, le=240.0)
    qa_protocol_mode: Literal["auto", "sync", "async_sse"] = "auto"
    bypass_cache: bool = False
    guardrail_mode: Literal["SAFE_WRITE", "READ_ONLY", "FULL_RBAC"] = "SAFE_WRITE"
    record_prefix: str = Field("[SIM-BQL]", max_length=40)
    blocked_keywords: list[str] | None = None


class AtlasTestConnectionRequest(BaseModel):
    atlas_api_url: str | None = None
    atlas_api_key: str | None = None


ZoneTypeLiteral = Literal[
    "LOBBY",
    "OFFICE",
    "TECHNICAL",
    "SECURITY",
    "TOWER",
    "UTILITY",
    "PARKING",
    "COMMERCIAL",
    "OTHER",
]


class ZoneCreateRequest(BaseModel):
    zone_key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=160)
    zone_type: ZoneTypeLiteral = "OFFICE"
    description: str = Field("", max_length=500)
    ambient_signals: str = Field("", max_length=2000)
    sort_order: int = 99
    center_x_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    center_y_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    polygon_points: list[list[float]] | None = None
    fill_color: str | None = Field(None, max_length=32)


class ZoneUpdateRequest(BaseModel):
    zone_key: str | None = Field(None, min_length=2, max_length=64)
    name: str | None = Field(None, min_length=2, max_length=160)
    zone_type: ZoneTypeLiteral | None = None
    description: str | None = Field(None, max_length=500)
    ambient_signals: str | None = Field(None, max_length=2000)
    sort_order: int | None = None
    center_x_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    center_y_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    polygon_points: list[list[float]] | None = None
    fill_color: str | None = Field(None, max_length=32)


class ZoneLayoutItem(BaseModel):
    id: str = Field(..., min_length=1)
    polygon_points: list[list[float]] | None = None
    center_x_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    center_y_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    fill_color: str | None = Field(None, max_length=32)


class ZonesLayoutRequest(BaseModel):
    zones: list[ZoneLayoutItem] = Field(..., max_length=100)


class DigitalMapMetaPatchRequest(BaseModel):
    map_prompt: str | None = Field(None, max_length=MAX_PROMPT_CHARS)
    map_aspect_ratio: float | None = Field(None, ge=0.4, le=3.5, allow_inf_nan=False)


class DigitalMapGenerateRequest(BaseModel):
    map_prompt: str = Field(..., min_length=5, max_length=MAX_PROMPT_CHARS)
    use_image: bool = True
    max_zones: int = Field(12, ge=1, le=25)


class DigitalMapApplyZoneItem(BaseModel):
    zone_key: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    zone_type: ZoneTypeLiteral = "OTHER"
    description: str = Field("", max_length=500)
    ambient_signals: str = Field("", max_length=2000)
    fill_color: str | None = Field(None, max_length=32)
    polygon_points: list[list[float]] = Field(..., min_length=3, max_length=64)
    sort_order: int = 1


class DigitalMapApplyRequest(BaseModel):
    mode: Literal["MERGE", "REPLACE"] = "MERGE"
    map_prompt: str | None = Field(None, max_length=MAX_PROMPT_CHARS)
    aspect_ratio: float | None = Field(None, ge=0.4, le=3.5, allow_inf_nan=False)
    zones: list[DigitalMapApplyZoneItem] = Field(..., min_length=1, max_length=40)


class ZoneFromPointRequest(BaseModel):
    center_x_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    center_y_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    prompt: str = Field(..., min_length=5, max_length=MAX_PROMPT_CHARS)


CheckpointCategoryLiteral = Literal["security", "facility", "amenity", "service", "general"]


class CheckpointCreateRequest(BaseModel):
    checkpoint_key: str | None = Field(None, min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    x_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    y_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    icon_emoji: str = Field("📍", min_length=1, max_length=16)
    description_md: str = Field("", max_length=MAX_CHECKPOINT_MD_CHARS)
    category: CheckpointCategoryLiteral = "general"
    sort_order: int = 99


class CheckpointUpdateRequest(BaseModel):
    checkpoint_key: str | None = Field(None, min_length=2, max_length=64)
    name: str | None = Field(None, min_length=1, max_length=160)
    x_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    y_pct: float | None = Field(None, ge=0.0, le=100.0, allow_inf_nan=False)
    icon_emoji: str | None = Field(None, min_length=1, max_length=16)
    description_md: str | None = Field(None, max_length=MAX_CHECKPOINT_MD_CHARS)
    category: CheckpointCategoryLiteral | None = None
    sort_order: int | None = None


class CheckpointLayoutItem(BaseModel):
    id: str = Field(..., min_length=1)
    x_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    y_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)


class CheckpointsLayoutRequest(BaseModel):
    checkpoints: list[CheckpointLayoutItem] = Field(..., max_length=150)


class CheckpointsGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=5, max_length=MAX_PROMPT_CHARS)
    max_checkpoints: int = Field(20, ge=1, le=50)


class CheckpointApplyItem(BaseModel):
    checkpoint_key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    x_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    y_pct: float = Field(..., ge=0.0, le=100.0, allow_inf_nan=False)
    icon_emoji: str = Field("📍", min_length=1, max_length=16)
    description_md: str = Field("", max_length=MAX_CHECKPOINT_MD_CHARS)
    category: CheckpointCategoryLiteral = "general"
    sort_order: int = 99


class CheckpointsApplyBatchRequest(BaseModel):
    checkpoints: list[CheckpointApplyItem] = Field(..., min_length=1, max_length=50)


def _normalize_zone_key(raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "").strip().upper()).strip("_")
    if len(clean) < 2:
        raise HTTPException(
            status_code=400,
            detail="Mã khu vực (zone_key) phải chứa ít nhất 2 ký tự chữ/số (A-Z, 0-9, _).",
        )
    return clean[:64]


def _zone_stamp_fields(project_id: str, z: UrbanSimZone) -> dict[str, Any]:
    rel = (getattr(z, "stamp_image_rel", None) or "").strip()
    ver = int(getattr(z, "stamp_version", 0) or 0)
    angle_map = parse_stamp_angle_map(getattr(z, "stamp_angle_images_json", None))
    glb_rel = (getattr(z, "model_3d_glb_rel", None) or "").strip()
    ver3d = int(getattr(z, "model_3d_version", 0) or 0)
    return {
        "stamp_image_url": (
            f"/api/v1/urban-sim/projects/{project_id}/zones/{z.id}/stamp/image?v={ver}"
            if rel
            else None
        ),
        "stamp_angle_urls": build_stamp_angle_urls(project_id, z.id, rel, angle_map, ver),
        "stamp_scale": float(getattr(z, "stamp_scale", 1.0) or 1.0),
        "stamp_anchor_x": float(getattr(z, "stamp_anchor_x", 0.5) or 0.5),
        "stamp_anchor_y": float(getattr(z, "stamp_anchor_y", 0.85) or 0.85),
        "stamp_source": getattr(z, "stamp_source", None),
        "stamp_prompt": getattr(z, "stamp_prompt", None),
        "stamp_model": getattr(z, "stamp_model", None),
        "stamp_version": ver,
        "model_3d_spec": parse_stored_3d_spec(getattr(z, "model_3d_spec_json", None)),
        "model_3d_glb_url": (
            f"/api/v1/urban-sim/projects/{project_id}/zones/{z.id}/model-3d/glb?v={ver3d}"
            if glb_rel
            else None
        ),
        "model_3d_source": getattr(z, "model_3d_source", None),
        "model_3d_model": getattr(z, "model_3d_model", None),
        "model_3d_version": ver3d,
    }


def _serialize_zone(z: UrbanSimZone, persona_count: int = 0) -> dict[str, Any]:
    return {
        "id": z.id,
        "project_id": z.project_id,
        "zone_key": z.zone_key,
        "name": z.name,
        "zone_type": z.zone_type,
        "description": z.description,
        "ambient_signals": getattr(z, "ambient_signals", "") or "",
        "sort_order": int(z.sort_order),
        "persona_count": int(persona_count),
        "center_x_pct": getattr(z, "center_x_pct", None),
        "center_y_pct": getattr(z, "center_y_pct", None),
        "polygon_points": parse_polygon_json(getattr(z, "polygon_points_json", None)),
        "fill_color": getattr(z, "fill_color", None),
        **_zone_stamp_fields(z.project_id, z),
    }


def _serialize_checkpoint(cp: UrbanSimCheckpoint) -> dict[str, Any]:
    return {
        "id": cp.id,
        "project_id": cp.project_id,
        "checkpoint_key": cp.checkpoint_key,
        "name": cp.name,
        "x_pct": round(float(cp.x_pct), 2),
        "y_pct": round(float(cp.y_pct), 2),
        "icon_emoji": cp.icon_emoji or "📍",
        "description_md": cp.description_md or "",
        "zone_key": cp.zone_key,
        "category": cp.category or "general",
        "sort_order": int(cp.sort_order),
        "created_at": cp.created_at,
        "updated_at": cp.updated_at,
    }


def _default_project_zone(session: Session, project_id: str) -> str:
    first_zone = session.exec(
        select(UrbanSimZone)
        .where(UrbanSimZone.project_id == project_id)
        .order_by(UrbanSimZone.sort_order)
    ).first()
    return first_zone.zone_key if first_zone is not None else "LOBBY_MAIN"


class SupportFeedbackRequest(BaseModel):
    message_id: str = Field(..., min_length=1)
    session_id: str = ""
    vote: Literal["LIKE", "DISLIKE", "NEUTRAL"] = "LIKE"
    reason: str = ""
    category: str = "OTHER"


# ==================== PROJECT ENDPOINTS ====================


@router.get("/projects")
async def list_projects():
    """Liệt kê các dự án mô phỏng khu đô thị (tự động seed MulberryLane nếu trống)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    ensure_mulberrylane_seed(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        projects = session.exec(
            select(UrbanSimProject).order_by(UrbanSimProject.created_at)
        ).all()
        return {
            "success": True,
            "items": [_serialize_project_summary(session, p) for p in projects],
        }


@router.post("/projects")
async def create_project(payload: ProjectCreateRequest):
    """Tạo mới một dự án mô phỏng đa miền (hỗ trợ generic_web_app, no_web_app & demego_qltn_pilot)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    raw_url = (payload.default_portal_url or "").strip()
    try:
        clean_portal = validate_external_url(raw_url) if raw_url else ""
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    presets = get_web_app_presets()
    preset_key = payload.web_app_preset
    if preset_key is None:
        if payload.seed_mulberrylane_template:
            preset_key = "demego_qltn_pilot"
        else:
            preset_key = "generic_web_app"
    base_profile_dict = dict(presets[preset_key])
    if clean_portal and preset_key != "no_web_app":
        base_profile_dict["default_url"] = clean_portal
    elif preset_key == "generic_web_app" and not clean_portal:
        base_profile_dict["default_url"] = ""
    if payload.web_app_profile:
        base_profile_dict.update(payload.web_app_profile)
    try:
        init_web_profile = WebAppProfile.model_validate(base_profile_dict)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    effective_portal_url = init_web_profile.default_url if init_web_profile.enabled else ""

    try:
        clean_rubric = validate_competency_rubric_json(payload.competency_rubric_json)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    engine = get_engine(ws)
    with Session(engine) as session:
        dup = session.exec(
            select(UrbanSimProject).where(UrbanSimProject.slug == payload.slug.strip())
        ).first()
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Slug '{payload.slug}' đã tồn tại.",
            )
        project = UrbanSimProject(
            slug=payload.slug.strip(),
            name=payload.name.strip(),
            description=payload.description.strip(),
            default_portal_url=effective_portal_url,
            web_app_profile_json=init_web_profile.model_dump_json(),
            router_type=payload.router_type,
            num_steps=payload.num_steps,
            tick_seconds=payload.tick_seconds,
            start_time_iso=payload.start_time_iso,
            max_react_turns=payload.max_react_turns,
            max_cost_usd_per_run=payload.max_cost_usd_per_run,
            pilot_mode=payload.pilot_mode,
            map_prompt=MULBERRYLANE_MAP_PROMPT if payload.seed_mulberrylane_template else None,
            map_aspect_ratio=1.6 if payload.seed_mulberrylane_template else None,
            llm_config_id=payload.llm_config_id,
            behavior_llm_config_id=payload.behavior_llm_config_id,
            enable_dual_model_behavior=bool(payload.enable_dual_model_behavior),
            behavioral_realism_mode=payload.behavioral_realism_mode,
            enable_sociological_debrief=bool(payload.enable_sociological_debrief),
            enable_pre_shift_intention_survey=bool(payload.enable_pre_shift_intention_survey),
            enable_competency_prepost_quiz=bool(payload.enable_competency_prepost_quiz),
            competency_rubric_json=clean_rubric,
            map_width_m=float(payload.map_width_m),
            adaptive_tick_enabled=bool(payload.adaptive_tick_enabled),
            fractal_drainage_steps=int(payload.fractal_drainage_steps),
            humanity_mechanics_json=(
                parse_humanity_mechanics_config(payload.humanity_mechanics_config).model_dump_json()
                if payload.humanity_mechanics_config is not None
                else None
            ),
            sim_days=int(payload.sim_days),
            enable_emergency_skills=bool(payload.enable_emergency_skills),
            domain_pack_key=(payload.domain_pack_key or ("urban_residential_ops_v1" if payload.seed_mulberrylane_template else None)),
            enable_physical_assets=bool(payload.enable_physical_assets),
        )
        session.add(project)
        session.flush()
        if payload.seed_mulberrylane_template:
            for z_key, z_name, z_type, z_desc, z_order, z_signals in MULBERRYLANE_ZONES:
                geom = MULBERRYLANE_ZONE_GEOMETRIES.get(z_key, {})
                session.add(
                    UrbanSimZone(
                        project_id=project.id,
                        zone_key=z_key,
                        name=z_name,
                        zone_type=z_type,
                        description=z_desc,
                        ambient_signals=z_signals,
                        sort_order=z_order,
                        center_x_pct=float(geom["center_x_pct"]) if "center_x_pct" in geom else None,  # type: ignore[arg-type]
                        center_y_pct=float(geom["center_y_pct"]) if "center_y_pct" in geom else None,  # type: ignore[arg-type]
                        fill_color=str(geom["fill_color"]) if "fill_color" in geom else None,
                        polygon_points_json=(
                            json.dumps(geom["polygon_points"])
                            if "polygon_points" in geom
                            else None
                        ),
                    )
                )
            for cp in MULBERRYLANE_CHECKPOINTS:
                session.add(
                    UrbanSimCheckpoint(
                        project_id=project.id,
                        checkpoint_key=str(cp["checkpoint_key"]),
                        name=str(cp["name"]),
                        x_pct=float(cp["x_pct"]),  # type: ignore[arg-type]
                        y_pct=float(cp["y_pct"]),  # type: ignore[arg-type]
                        icon_emoji=str(cp["icon_emoji"]),
                        description_md=str(cp["description_md"]),
                        zone_key=str(cp["zone_key"]),
                        category=str(cp["category"]),
                        sort_order=int(cp["sort_order"]),  # type: ignore[arg-type]
                    )
                )
            for item in MULBERRYLANE_PERSONAS:
                session.add(
                    UrbanSimPersona(
                        project_id=project.id,
                        agent_id=int(item["agent_id"]),
                        full_name=str(item["full_name"]),
                        role_code=str(item["role_code"]),
                        role_title=str(item["role_title"]),
                        department=str(item["department"]),
                        group_type=str(item["group_type"]),
                        software_access_enabled=bool(item["software_access_enabled"]),
                        is_pilot_member=bool(item["is_pilot_member"]),
                        is_active=True,
                        home_zone=str(item["home_zone"]),
                        domain_knowledge_prompt=str(item["domain_knowledge_prompt"]),
                        initial_tasks_json=json.dumps(item["initial_tasks"], ensure_ascii=False),
                        portal_url=effective_portal_url if item["software_access_enabled"] else None,
                    )
                )
        atlas_row = UrbanSimAtlasConfig(
            project_id=project.id,
            enabled=(preset_key == "demego_qltn_pilot"),
            guardrail_mode=init_web_profile.guardrail_mode,
            record_prefix=init_web_profile.record_prefix,
            blocked_keywords_json=json.dumps(init_web_profile.blocked_keywords, ensure_ascii=False),
        )
        session.add(atlas_row)
        session.flush()
        eff_pack_key = payload.domain_pack_key or (
            "urban_residential_ops_v1" if payload.seed_mulberrylane_template else None
        )
        if eff_pack_key:
            from agentsociety2.backend.services.urban_sim.domain_packs import (
                apply_domain_pack_to_project,
                ensure_builtin_domain_packs,
            )

            ensure_builtin_domain_packs(session)
            try:
                apply_domain_pack_to_project(
                    session, project, eff_pack_key.strip(), replace_existing=False
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        session.commit()
        session.refresh(project)
        return {"success": True, "project": _serialize_project_summary(session, project)}


@router.get("/projects/web-app-presets")
async def list_web_app_presets_endpoint():
    """Trả về danh mục Preset cấu hình Ứng dụng Web dùng cho UI Tạo dự án & /connectors."""
    return {"success": True, "presets": get_web_app_presets()}


@router.get("/projects/{project_id}/web-app-profile")
async def get_web_app_profile_endpoint(project_id: str):
    """Đọc Hồ sơ Ứng dụng Web SSOT của dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        prof = resolve_project_web_app_profile(proj, atlas)
        return {"success": True, "web_app_profile": prof.model_dump(mode="json")}


@router.put("/projects/{project_id}/web-app-profile")
async def update_web_app_profile_endpoint(project_id: str, payload: dict[str, Any]):
    """Cập nhật SSOT ``web_app_profile_json`` & đồng bộ 2 chiều với default_portal_url + AtlasConfig trong 1 transaction."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    try:
        prof = WebAppProfile.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        synced = sync_web_app_profile_tx(session, proj, prof, atlas)
        proj.updated_at = _utcnow_iso()
        session.commit()
        session.refresh(proj)
        return {
            "success": True,
            "web_app_profile": synced.model_dump(mode="json"),
            "project": _serialize_project_summary(session, proj),
        }


@router.get("/projects/{project_id}")
async def get_project(project_id: str):
    """Lấy chi tiết dự án kèm tổng quan thống kê."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        return {"success": True, "project": _serialize_project_summary(session, proj)}


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, payload: ProjectUpdateRequest):
    """Cập nhật động cấu hình dự án trên DB (đồng bộ 2 chiều ``web_app_profile_json`` nguyên tử)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        cur_prof = resolve_project_web_app_profile(proj, atlas)
        prof_updates: dict[str, Any] = {}
        if payload.web_app_profile is not None:
            prof_updates.update(payload.web_app_profile)
        if payload.web_app_preset is not None:
            presets = get_web_app_presets()
            base_p = dict(presets[payload.web_app_preset])
            base_p.update(prof_updates)
            prof_updates = base_p
            cur_prof = WebAppProfile.model_validate(base_p)
        if payload.default_portal_url is not None:
            raw_u = payload.default_portal_url.strip()
            try:
                clean_u = validate_external_url(raw_u) if raw_u else ""
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            proj.default_portal_url = clean_u
            prof_updates["default_url"] = clean_u
        if prof_updates:
            try:
                merged_prof = WebAppProfile.model_validate(
                    {**cur_prof.model_dump(mode="json"), **prof_updates}
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            sync_web_app_profile_tx(session, proj, merged_prof, atlas)
        if payload.name is not None:
            proj.name = payload.name.strip()
        if payload.description is not None:
            proj.description = payload.description.strip()
        if payload.router_type is not None:
            proj.router_type = payload.router_type
        if payload.num_steps is not None:
            proj.num_steps = payload.num_steps
        if payload.tick_seconds is not None:
            proj.tick_seconds = payload.tick_seconds
        if payload.start_time_iso is not None:
            proj.start_time_iso = payload.start_time_iso.strip()
        if payload.max_react_turns is not None:
            proj.max_react_turns = payload.max_react_turns
        if payload.max_cost_usd_per_run is not None:
            proj.max_cost_usd_per_run = payload.max_cost_usd_per_run
        if payload.pilot_mode is not None:
            proj.pilot_mode = payload.pilot_mode
        if "llm_config_id" in payload.model_fields_set:
            proj.llm_config_id = (payload.llm_config_id or "").strip() or None
        if "behavior_llm_config_id" in payload.model_fields_set:
            proj.behavior_llm_config_id = (
                payload.behavior_llm_config_id or ""
            ).strip() or None
        if payload.enable_dual_model_behavior is not None:
            proj.enable_dual_model_behavior = bool(payload.enable_dual_model_behavior)
        if payload.behavioral_realism_mode is not None:
            proj.behavioral_realism_mode = payload.behavioral_realism_mode
        if payload.enable_sociological_debrief is not None:
            proj.enable_sociological_debrief = bool(payload.enable_sociological_debrief)
        if payload.enable_pre_shift_intention_survey is not None:
            proj.enable_pre_shift_intention_survey = bool(
                payload.enable_pre_shift_intention_survey
            )
        if payload.enable_competency_prepost_quiz is not None:
            proj.enable_competency_prepost_quiz = bool(payload.enable_competency_prepost_quiz)
        if "competency_rubric_json" in payload.model_fields_set:
            try:
                proj.competency_rubric_json = validate_competency_rubric_json(
                    payload.competency_rubric_json
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if payload.map_width_m is not None:
            proj.map_width_m = float(payload.map_width_m)
        if payload.adaptive_tick_enabled is not None:
            proj.adaptive_tick_enabled = bool(payload.adaptive_tick_enabled)
        if payload.fractal_drainage_steps is not None:
            proj.fractal_drainage_steps = int(payload.fractal_drainage_steps)
        if "humanity_mechanics_config" in payload.model_fields_set:
            if payload.humanity_mechanics_config is not None:
                proj.humanity_mechanics_json = parse_humanity_mechanics_config(
                    payload.humanity_mechanics_config
                ).model_dump_json()
            else:
                proj.humanity_mechanics_json = None
        if payload.sim_days is not None:
            proj.sim_days = int(payload.sim_days)
        if payload.enable_emergency_skills is not None:
            proj.enable_emergency_skills = bool(payload.enable_emergency_skills)
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.commit()
        session.refresh(proj)
        return {"success": True, "project": _serialize_project_summary(session, proj)}


@router.get("/projects/{project_id}/preflight")
async def get_project_preflight(project_id: str):
    """Kiểm tra mức độ sẵn sàng chạy thực tế (LLM Key, BQL Accounts, Atlas Key, Sandbox L2)."""
    import os

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        personas = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        web_profile = resolve_project_web_app_profile(proj, atlas)

        active = [p for p in personas if p.is_active]
        selected = (
            [p for p in active if p.is_pilot_member] or active
            if proj.pilot_mode
            else active
        )
        bql_selected = [p for p in selected if p.software_access_enabled]
        needs_form_creds = bool(web_profile.enabled and web_profile.auth_strategy == "FORM_LOGIN")
        bql_missing_creds = (
            [
                {"agent_id": p.agent_id, "full_name": p.full_name, "role_title": p.role_title}
                for p in bql_selected
                if not ((p.login_username or "").strip() and (p.login_password_enc or "").strip())
            ]
            if needs_form_creds
            else []
        )
        from agentsociety2.backend.services.platform_resources import (
            resolve_llm_env_override,
        )
        from agentsociety2.config.llm_catalog import (
            DEFAULT_LLM_MODEL,
            DEFAULT_LLM_THINKING,
        )

        llm_overrides = resolve_llm_env_override(session, proj.llm_config_id, ws)
        effective_llm_key = (
            llm_overrides.get("AGENTSOCIETY_LLM_API_KEY")
            or os.getenv("AGENTSOCIETY_LLM_API_KEY", "").strip()
        )
        effective_llm_model = (
            llm_overrides.get("AGENTSOCIETY_LLM_MODEL")
            or os.getenv("AGENTSOCIETY_LLM_MODEL", "").strip()
            or DEFAULT_LLM_MODEL
        )
        effective_coder_model = (
            llm_overrides.get("AGENTSOCIETY_CODER_LLM_MODEL")
            or os.getenv("AGENTSOCIETY_CODER_LLM_MODEL", "").strip()
            or effective_llm_model
        )
        effective_thinking = (
            llm_overrides.get("AGENTSOCIETY_LLM_THINKING")
            or os.getenv("AGENTSOCIETY_LLM_THINKING", "").strip()
            or DEFAULT_LLM_THINKING
        )
        llm_key_ok = bool(effective_llm_key)
        atlas_enabled = bool(atlas and atlas.enabled)
        atlas_key_ok = bool(atlas and (atlas.atlas_api_key_enc or "").strip())
        atlas_verified_ok = bool(atlas and atlas.last_verified_at)

        warnings: list[str] = []
        if not llm_key_ok:
            warnings.append("Chưa có API Key LLM (cả cấu hình LLM liên kết và AGENTSOCIETY_LLM_API_KEY đều trống).")
        if atlas_enabled and not atlas_key_ok:
            warnings.append(
                "Đã bật EvidenceAtlas nhưng chưa nhập API Key — phù hợp chạy thử L1 (mock), nhưng không gọi được kênh hỗ trợ thật."
            )
        elif atlas_enabled and not atlas_verified_ok:
            warnings.append("Đã nhập Atlas API Key nhưng chưa bấm Kiểm tra kết nối (/api/v1/me).")
        if bql_missing_creds:
            warnings.append(
                f"Còn {len(bql_missing_creds)}/{len(bql_selected)} nhân sự chưa nhập tài khoản đăng nhập '{web_profile.app_name}'."
            )

        return {
            "success": True,
            "preflight": {
                "llm_api_key_present": llm_key_ok,
                "effective_llm_model": effective_llm_model,
                "effective_coder_model": effective_coder_model,
                "effective_llm_thinking": effective_thinking,
                "active_selected_count": len(selected),
                "bql_selected_count": len(bql_selected),
                "bql_credentials_ready": len(bql_selected) - len(bql_missing_creds),
                "bql_missing_credentials": bql_missing_creds,
                "web_app_enabled": bool(web_profile.enabled),
                "web_app_name": web_profile.app_name,
                "auth_strategy": web_profile.auth_strategy,
                "atlas_enabled": atlas_enabled,
                "atlas_api_key_present": atlas_key_ok,
                "atlas_verified": atlas_verified_ok,
                "ready_for_l1": llm_key_ok and len(selected) > 0,
                "ready_for_l2_sandbox": bool(
                    llm_key_ok
                    and len(selected) > 0
                    and len(bql_missing_creds) == 0
                    and (not atlas_enabled or atlas_key_ok)
                ),
                "warnings": warnings,
            },
        }


# ==================== PERSONA ENDPOINTS ====================


@router.get("/projects/{project_id}/personas")
async def list_personas(project_id: str):
    """Liệt kê toàn bộ Persona (mật khẩu luôn trả ở dạng masked)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
        return {"success": True, "items": [_serialize_persona(r) for r in rows]}


@router.post("/projects/{project_id}/personas")
async def create_persona(project_id: str, payload: PersonaCreateRequest):
    """Thêm mới một Persona (BQL hoặc Cư dân) vào dự án."""
    from agentsociety2.agent.identity import parse_identity_spec

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        existing = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        used_ids = {r.agent_id for r in existing}
        aid = int(payload.agent_id) if payload.agent_id is not None else (max(used_ids, default=0) + 1)
        if aid in used_ids:
            raise HTTPException(
                status_code=409,
                detail=f"agent_id={aid} đã tồn tại trong dự án này.",
            )

        clean_portal: str | None = None
        if payload.portal_url is not None and payload.portal_url.strip():
            try:
                clean_portal = validate_external_url(payload.portal_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif payload.group_type == "BQL" and payload.software_access_enabled:
            clean_portal = proj.default_portal_url

        pw_enc: str | None = None
        if payload.login_password and not _is_mask_placeholder(payload.login_password):
            pw_enc = encrypt_secret(payload.login_password, ws)

        sw_enabled = False if payload.group_type in {"RESIDENT", "EMERGENCY_STANDBY"} else bool(payload.software_access_enabled)
        eff_activation = (
            "standby_reserve"
            if payload.group_type == "EMERGENCY_STANDBY"
            else (payload.activation_mode or "always_active")
        )
        act_skills = payload.default_activated_skill_ids
        if act_skills is not None and not sw_enabled:
            act_skills = [
                str(s).strip()
                for s in act_skills
                if str(s).strip() and not is_web_app_skill(str(s).strip())
            ]
        persona = UrbanSimPersona(
            project_id=project_id,
            agent_id=aid,
            full_name=payload.full_name.strip(),
            role_code=payload.role_code.strip(),
            role_title=payload.role_title.strip(),
            department=payload.department.strip(),
            group_type=payload.group_type,
            activation_mode=eff_activation,
            bound_event_templates_json=json.dumps(
                [str(x).strip() for x in (payload.bound_event_templates or []) if str(x).strip()],
                ensure_ascii=False,
            ),
            assigned_vehicle_key=(payload.assigned_vehicle_key or "").strip() or None,
            software_access_enabled=sw_enabled,
            is_pilot_member=payload.is_pilot_member,
            is_active=payload.is_active,
            home_zone=payload.home_zone.strip() or _default_project_zone(session, project_id),
            avatar_icon=(
                payload.avatar_icon.strip()[:16]
                if payload.avatar_icon and payload.avatar_icon.strip()
                else resolve_default_persona_icon(
                    payload.role_code.strip(), payload.group_type, payload.full_name.strip()
                )
            ),
            domain_knowledge_prompt=payload.domain_knowledge_prompt.strip(),
            initial_tasks_json=json.dumps(payload.initial_tasks, ensure_ascii=False),
            default_activated_skill_ids_json=(
                json.dumps(
                    [str(s).strip() for s in act_skills if str(s).strip()],
                    ensure_ascii=False,
                )
                if act_skills is not None
                else None
            ),
            disabled_skill_ids_json=(
                json.dumps(
                    [str(s).strip() for s in payload.disabled_skill_ids if str(s).strip()],
                    ensure_ascii=False,
                )
                if payload.disabled_skill_ids is not None
                else None
            ),
            profile_traits_json=(
                json.dumps(payload.profile_traits, ensure_ascii=False)
                if payload.profile_traits
                else None
            ),
            persona_psych_json=(
                json.dumps(
                    normalize_persona_psych(payload.persona_psych, default_provenance="MANUAL"),
                    ensure_ascii=False,
                )
                if payload.persona_psych
                else None
            ),
            social_household_json=(
                json.dumps(payload.social_household, ensure_ascii=False)
                if payload.social_household
                else None
            ),
            identity_spec_json=(
                json.dumps(
                    parse_identity_spec(payload.identity_spec).model_dump(mode="json"),
                    ensure_ascii=False,
                )
                if payload.identity_spec and parse_identity_spec(payload.identity_spec) is not None
                else None
            ),
            portal_url=clean_portal,
            login_username=payload.login_username.strip() if payload.login_username else None,
            login_password_enc=pw_enc,
        )
        session.add(persona)
        session.commit()
        session.refresh(persona)
        return {"success": True, "persona": _serialize_persona(persona)}


@router.get("/available-skills")
async def list_available_urban_sim_skills():
    """Liệt kê toàn bộ Agent Skill (/skills + built-in + env UrbanSim) để gắn cho từng Persona."""
    from agentsociety2.agent.base.skill_registry import get_skill_registry
    from agentsociety2.backend.path_security import custom_skills_root
    from agentsociety2.backend.routers.agent_skills import _ensure_env_skills_scanned

    ws = _ws_root()
    reg = get_skill_registry()
    reg.scan_builtin()
    c_root = custom_skills_root(str(ws))
    if c_root.is_dir():
        reg.scan_custom(c_root)
    _ensure_env_skills_scanned(reg)

    # Fallback scan for UrbanSim env skills in case env registry hasn't loaded modules yet
    contrib_skills_root = Path(__file__).resolve().parents[2] / "contrib" / "env" / "urban_sim_skills"
    if (contrib_skills_root / "web_app").is_dir():
        reg.scan_env(contrib_skills_root / "web_app", "WebAppBrowserEnv")
    if (contrib_skills_root / "bql").is_dir():
        reg.scan_env(contrib_skills_root / "bql", "DemegoWebPortalEnv")
    if (contrib_skills_root / "resident").is_dir():
        reg.scan_env(contrib_skills_root / "resident", "UrbanCommAndIncidentEnv")
    if (contrib_skills_root / "common").is_dir():
        reg.scan_env(contrib_skills_root / "common", "UrbanCommAndIncidentEnv")

    applies_by_sid = {
        str(entry.get("skill_id") or ""): entry.get("applies_to")
        for entry in load_skill_applies_catalog()
    }

    items = []
    for desc in sorted(reg.list_all(), key=lambda d: (d.source != "env", d.source != "custom", d.name.lower())):
        req_sw = is_web_app_skill(desc.skill_id)
        rec_group = (
            "BQL"
            if req_sw
            else ("RESIDENT" if desc.skill_id == "env:UrbanCommAndIncidentEnv@urban-resident-vn" else "ALL")
        )
        items.append(
            {
                "skill_id": desc.skill_id,
                "name": desc.name,
                "description": desc.description,
                "source": desc.source,
                "source_label": desc.source_label,
                "requires_software_access": req_sw,
                "recommended_group": rec_group,
                "applies_to": applies_by_sid.get(desc.skill_id),
            }
        )
    return {"success": True, "items": items}


@router.post("/projects/{project_id}/personas/sample-psych")
async def sample_personas_psych_endpoint(project_id: str, payload: SamplePsychRequest):
    """Sinh có seed bộ chỉ số tâm lý (Big Five & Năng lực kênh) cho các Persona, giữ nguyên trường MANUAL."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        target_ids = {str(x) for x in payload.persona_ids} if payload.persona_ids else None
        selected = [r for r in rows if target_ids is None or r.id in target_ids]
        metas: list[dict[str, Any]] = []
        by_aid: dict[int, UrbanSimPersona] = {}
        for r in selected:
            traits = _parse_json_dict(getattr(r, "profile_traits_json", None))
            existing = parse_persona_psych(getattr(r, "persona_psych_json", None))
            aid_i = int(r.agent_id)
            by_aid[aid_i] = r
            metas.append(
                {
                    "agent_id": aid_i,
                    "group_type": r.group_type,
                    "role_code": r.role_code,
                    "age": traits.get("age"),
                    "existing_psych": existing,
                }
            )
        sampled_list, pop_hash = sample_project_personas_psych(
            metas,
            seed=int(payload.seed),
            overwrite_manual=bool(payload.overwrite_manual),
        )
        for item in sampled_list:
            per_row = by_aid.get(int(item["agent_id"]))
            if per_row is None:
                continue
            per_row.persona_psych_json = json.dumps(item["persona_psych"], ensure_ascii=False)
            per_row.updated_at = _utcnow_iso()
            session.add(per_row)
        session.commit()
        for per_row in selected:
            session.refresh(per_row)
        return {
            "success": True,
            "seed": int(payload.seed),
            "overwrite_manual": bool(payload.overwrite_manual),
            "sampled_count": len(sampled_list),
            "population_hash": pop_hash,
            "personas": [_serialize_persona(r) for r in selected],
        }


@router.get("/humanity-presets")
async def get_humanity_presets_endpoint():
    """Trả về danh sách phân phối dân số mẫu và giá trị mặc định cơ chế tính con người (Wave H3)."""
    return {
        "success": True,
        "presets": POPULATION_PRIOR_PRESETS,
        "defaults": parse_humanity_mechanics_config(None).model_dump(mode="json"),
    }


@router.post("/projects/{project_id}/personas/apply-population-prior")
async def apply_population_prior_endpoint(
    project_id: str, payload: ApplyPopulationPriorRequest
):
    """Gieo phân phối 5 trục kinh tế–hành vi cho toàn bộ Persona của dự án (tôn trọng ``pinned``)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        if payload.population_prior:
            try:
                prior_obj = PopulationTraitPrior.model_validate(payload.population_prior)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Phân phối population_prior không hợp lệ: {exc}") from exc
        elif payload.preset in POPULATION_PRIOR_PRESETS:
            prior_obj = PopulationTraitPrior.model_validate(
                POPULATION_PRIOR_PRESETS[payload.preset]["prior"]
            )
        else:
            prior_obj = PopulationTraitPrior()

        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        target_ids = {str(x) for x in payload.persona_ids} if payload.persona_ids else None
        selected = [r for r in rows if target_ids is None or r.id in target_ids]
        updated_count = 0
        skipped_pinned_count = 0
        summary_rows: list[dict[str, Any]] = []

        for r in selected:
            spec = parse_identity_spec(getattr(r, "identity_spec_json", None))
            psych = parse_persona_psych(getattr(r, "persona_psych_json", None))
            traits = _parse_json_dict(getattr(r, "profile_traits_json", None))
            if spec is not None and payload.respect_pinned and bool(spec.l0.behavioral_economics.pinned):
                skipped_pinned_count += 1
                summary_rows.append(
                    {
                        "persona_id": r.id,
                        "agent_id": int(r.agent_id),
                        "full_name": r.full_name,
                        "skipped_pinned": True,
                        "behavioral_economics": spec.l0.behavioral_economics.model_dump(mode="json"),
                    }
                )
                continue

            if spec is None:
                spec, _ = ground_persona(
                    "exploratory_enriched",
                    base_meta={
                        "agent_id": int(r.agent_id),
                        "full_name": r.full_name,
                        "role_title": r.role_title,
                        "role_code": r.role_code,
                        "department": r.department,
                        "group_type": r.group_type,
                        "home_zone": r.home_zone,
                        "profile_traits": traits,
                    },
                    population_prior=prior_obj,
                    seed=int(payload.seed),
                    existing_psych=psych,
                )
            else:
                spec = spec.model_copy(deep=True)
                bf_dict = spec.l0.big_five_anchor or (
                    (psych or {}).get("big_five") if isinstance(psych, dict) else None
                )
                spec.l0.behavioral_economics = sample_behavioral_economics_traits(
                    seed=int(payload.seed),
                    agent_id=int(r.agent_id),
                    population_prior=prior_obj,
                    big_five=bf_dict if isinstance(bf_dict, dict) else None,
                    pinned=bool(spec.l0.behavioral_economics.pinned) if not payload.respect_pinned else False,
                )

            r.identity_spec_json = spec.model_dump_json()
            r.updated_at = _utcnow_iso()
            session.add(r)
            updated_count += 1
            summary_rows.append(
                {
                    "persona_id": r.id,
                    "agent_id": int(r.agent_id),
                    "full_name": r.full_name,
                    "skipped_pinned": False,
                    "behavioral_economics": spec.l0.behavioral_economics.model_dump(mode="json"),
                }
            )

        if payload.also_save_project_prior:
            cur_hm = parse_humanity_mechanics_config(
                getattr(proj, "humanity_mechanics_json", None)
            )
            cur_hm = cur_hm.model_copy(
                update={
                    "population_prior_preset": payload.preset,
                    "population_prior": prior_obj,
                }
            )
            proj.humanity_mechanics_json = cur_hm.model_dump_json()
            proj.updated_at = _utcnow_iso()
            session.add(proj)

        session.commit()
        for r in selected:
            session.refresh(r)
        return {
            "success": True,
            "seed": int(payload.seed),
            "preset": payload.preset,
            "respect_pinned": bool(payload.respect_pinned),
            "updated_count": updated_count,
            "skipped_pinned_count": skipped_pinned_count,
            "personas_summary": summary_rows,
            "personas": [_serialize_persona(r) for r in selected],
        }


@router.get("/scenario-brief-template")
async def get_scenario_brief_template():
    """Trả về mẫu Thực trạng Khu đô thị chi tiết làm gợi ý nạp trực tiếp vào bối cảnh mô phỏng."""
    return {
        "success": True,
        "template": MULBERRYLANE_SCENARIO_BRIEF,
    }


@router.post("/projects/{project_id}/sync-accounting-persona")
async def sync_accounting_persona(project_id: str):
    """Bổ sung an toàn nhân sự Kế toán Công nợ (BQL_ACCOUNTANT) mà không ghi đè persona hiện hữu."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        existing = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        already = next(
            (p for p in existing if (p.role_code or "").strip().upper() == "BQL_ACCOUNTANT"),
            None,
        )
        if already is not None:
            return {
                "success": True,
                "created": False,
                "persona": _serialize_persona(already),
            }

        used_ids = {int(r.agent_id) for r in existing}
        preferred_id = int(ACCOUNTING_PERSONA_TEMPLATE["agent_id"])
        target_id = preferred_id if preferred_id not in used_ids else (max(used_ids, default=21) + 1)

        tpl = ACCOUNTING_PERSONA_TEMPLATE
        persona = UrbanSimPersona(
            project_id=project_id,
            agent_id=target_id,
            full_name=str(tpl["full_name"]),
            role_code=str(tpl["role_code"]),
            role_title=str(tpl["role_title"]),
            department=str(tpl["department"]),
            group_type=str(tpl["group_type"]),
            software_access_enabled=bool(tpl["software_access_enabled"]),
            is_pilot_member=bool(tpl["is_pilot_member"]),
            is_active=True,
            home_zone=str(tpl["home_zone"]),
            domain_knowledge_prompt=str(tpl["domain_knowledge_prompt"]),
            initial_tasks_json=json.dumps(tpl["initial_tasks"], ensure_ascii=False),
            portal_url=proj.default_portal_url,
            login_username=None,
            login_password_enc=None,
        )
        session.add(persona)
        session.commit()
        session.refresh(persona)
        return {
            "success": True,
            "created": True,
            "persona": _serialize_persona(persona),
        }


@router.patch("/projects/{project_id}/personas/{persona_id}")
async def update_persona(project_id: str, persona_id: str, payload: PersonaUpdateRequest):
    """Cập nhật Persona & tài khoản QLTN (chỉ mã hóa lại mật khẩu khi có nhập mật khẩu mới)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        persona = session.get(UrbanSimPersona, persona_id)
        if persona is None or persona.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Persona.")

        if payload.full_name is not None:
            persona.full_name = payload.full_name.strip()
        if payload.role_code is not None:
            persona.role_code = payload.role_code.strip()
        if payload.role_title is not None:
            persona.role_title = payload.role_title.strip()
        if payload.department is not None:
            persona.department = payload.department.strip()
        if payload.group_type is not None:
            persona.group_type = payload.group_type
            if payload.group_type in {"RESIDENT", "EMERGENCY_STANDBY"}:
                persona.software_access_enabled = False
            if payload.group_type == "EMERGENCY_STANDBY" and payload.activation_mode is None:
                persona.activation_mode = "standby_reserve"
        if payload.activation_mode is not None:
            persona.activation_mode = payload.activation_mode
        if payload.bound_event_templates is not None:
            persona.bound_event_templates_json = json.dumps(
                [str(x).strip() for x in payload.bound_event_templates if str(x).strip()],
                ensure_ascii=False,
            )
        if "assigned_vehicle_key" in payload.model_fields_set:
            persona.assigned_vehicle_key = (payload.assigned_vehicle_key or "").strip() or None
        if payload.software_access_enabled is not None and persona.group_type not in {"RESIDENT", "EMERGENCY_STANDBY"}:
            persona.software_access_enabled = bool(payload.software_access_enabled)
        if payload.is_pilot_member is not None:
            persona.is_pilot_member = bool(payload.is_pilot_member)
        if payload.is_active is not None:
            persona.is_active = bool(payload.is_active)
        if payload.home_zone is not None:
            persona.home_zone = payload.home_zone.strip() or _default_project_zone(session, project_id)
        if "avatar_icon" in payload.model_fields_set:
            clean_icon = (payload.avatar_icon or "").strip()[:16]
            persona.avatar_icon = clean_icon or resolve_default_persona_icon(
                persona.role_code, persona.group_type, persona.full_name
            )
        if payload.domain_knowledge_prompt is not None:
            persona.domain_knowledge_prompt = payload.domain_knowledge_prompt.strip()
        if payload.initial_tasks is not None:
            persona.initial_tasks_json = json.dumps(
                [str(t).strip() for t in payload.initial_tasks if str(t).strip()],
                ensure_ascii=False,
            )
        if "default_activated_skill_ids" in payload.model_fields_set:
            if payload.default_activated_skill_ids is None:
                persona.default_activated_skill_ids_json = None
            else:
                persona.default_activated_skill_ids_json = json.dumps(
                    [str(s).strip() for s in payload.default_activated_skill_ids if str(s).strip()],
                    ensure_ascii=False,
                )
        if "disabled_skill_ids" in payload.model_fields_set:
            if payload.disabled_skill_ids is None:
                persona.disabled_skill_ids_json = None
            else:
                persona.disabled_skill_ids_json = json.dumps(
                    [str(s).strip() for s in payload.disabled_skill_ids if str(s).strip()],
                    ensure_ascii=False,
                )
        if "profile_traits" in payload.model_fields_set:
            if not payload.profile_traits:
                persona.profile_traits_json = None
            else:
                persona.profile_traits_json = json.dumps(
                    payload.profile_traits,
                    ensure_ascii=False,
                )
        if "persona_psych" in payload.model_fields_set:
            if not payload.persona_psych:
                persona.persona_psych_json = None
            else:
                persona.persona_psych_json = json.dumps(
                    normalize_persona_psych(payload.persona_psych, default_provenance="MANUAL"),
                    ensure_ascii=False,
                )
        if "social_household" in payload.model_fields_set:
            if not payload.social_household:
                persona.social_household_json = None
            else:
                persona.social_household_json = json.dumps(
                    payload.social_household,
                    ensure_ascii=False,
                )
        if "identity_spec" in payload.model_fields_set:
            if not payload.identity_spec:
                persona.identity_spec_json = None
            else:
                from agentsociety2.agent.identity import parse_identity_spec

                parsed_spec = parse_identity_spec(payload.identity_spec)
                if parsed_spec is None:
                    raise HTTPException(status_code=400, detail="Cấu trúc Bản sắc 3 lớp (identity_spec) không hợp lệ.")
                persona.identity_spec_json = json.dumps(
                    parsed_spec.model_dump(mode="json"),
                    ensure_ascii=False,
                )
        if payload.group_type == "RESIDENT" or not persona.software_access_enabled:
            if getattr(persona, "default_activated_skill_ids_json", None):
                cur_act = _parse_json_list(persona.default_activated_skill_ids_json)
                cleaned_act = [
                    str(s) for s in cur_act if not is_web_app_skill(str(s))
                ]
                persona.default_activated_skill_ids_json = json.dumps(
                    cleaned_act, ensure_ascii=False
                )
        if payload.portal_url is not None:
            if payload.portal_url.strip():
                try:
                    persona.portal_url = validate_external_url(payload.portal_url)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
            else:
                persona.portal_url = None
        if payload.login_username is not None:
            persona.login_username = payload.login_username.strip() or None
        if payload.clear_password:
            persona.login_password_enc = None
        elif payload.login_password is not None and not _is_mask_placeholder(payload.login_password):
            persona.login_password_enc = encrypt_secret(payload.login_password, ws)

        persona.updated_at = _utcnow_iso()
        session.add(persona)
        session.commit()
        session.refresh(persona)
        return {"success": True, "persona": _serialize_persona(persona)}


@router.delete("/projects/{project_id}/personas/{persona_id}")
async def delete_persona(project_id: str, persona_id: str):
    """Xóa một Persona khỏi dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        persona = session.get(UrbanSimPersona, persona_id)
        if persona is None or persona.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Persona.")
        session.delete(persona)
        session.commit()
        return {"success": True, "deleted_id": persona_id}


# ==================== ATLAS & GUARDRAIL ENDPOINTS ====================


@router.get("/projects/{project_id}/atlas")
async def get_atlas_config(project_id: str):
    """Đọc cấu hình EvidenceAtlas & Guardrail phản chiếu từ SSOT ``web_app_profile_json``."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cfg = session.get(UrbanSimAtlasConfig, project_id)
        return {"success": True, "atlas": _serialize_atlas(cfg, project_id, proj)}


@router.put("/projects/{project_id}/atlas")
async def update_atlas_config(project_id: str, payload: AtlasConfigUpdateRequest):
    """Cập nhật cấu hình EvidenceAtlas & Sandbox Guardrail đồng bộ 2 chiều về ``web_app_profile_json``."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    try:
        clean_url = validate_external_url(payload.atlas_api_url).rstrip("/")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cfg = session.get(UrbanSimAtlasConfig, project_id)
        if cfg is None:
            cfg = UrbanSimAtlasConfig(project_id=project_id)

        cfg.enabled = bool(payload.enabled)
        cfg.atlas_api_url = clean_url
        if payload.clear_api_key:
            cfg.atlas_api_key_enc = None
            cfg.last_verified_at = None
        elif payload.atlas_api_key is not None and not _is_mask_placeholder(payload.atlas_api_key):
            cfg.atlas_api_key_enc = encrypt_secret(payload.atlas_api_key, ws)

        cfg.actor_persona = payload.actor_persona
        cfg.source_mode = payload.source_mode
        cfg.attach_screenshot_on_ask = bool(payload.attach_screenshot_on_ask)
        cfg.quota_per_min = int(payload.quota_per_min)
        cfg.max_asks_per_tick = int(payload.max_asks_per_tick)
        cfg.max_concurrency = int(payload.max_concurrency)
        cfg.timeout_seconds = float(payload.timeout_seconds)
        cfg.qa_protocol_mode = str(payload.qa_protocol_mode or "auto")
        cfg.bypass_cache = bool(payload.bypass_cache)
        cfg.guardrail_mode = payload.guardrail_mode
        cfg.record_prefix = payload.record_prefix.strip() or "[SIM]"
        if payload.blocked_keywords is not None:
            cfg.blocked_keywords_json = json.dumps(
                [str(k).strip() for k in payload.blocked_keywords if str(k).strip()],
                ensure_ascii=False,
            )
        cfg.updated_at = _utcnow_iso()
        session.add(cfg)

        # 2-way atomic SSOT sync back into project.web_app_profile_json (`FND-P2-02`)
        cur_prof = resolve_project_web_app_profile(proj, cfg)
        next_bk = (
            [str(k).strip() for k in payload.blocked_keywords if str(k).strip()]
            if payload.blocked_keywords is not None
            else list(cur_prof.blocked_keywords)
        )
        updated_prof = WebAppProfile.model_validate(
            {
                **cur_prof.model_dump(mode="json"),
                "guardrail_mode": payload.guardrail_mode,
                "record_prefix": cfg.record_prefix,
                "blocked_keywords": next_bk,
            }
        )
        sync_web_app_profile_tx(session, proj, updated_prof, cfg)

        session.commit()
        session.refresh(cfg)
        session.refresh(proj)
        return {"success": True, "atlas": _serialize_atlas(cfg, project_id, proj)}


@router.post("/projects/{project_id}/atlas/test-connection")
async def test_atlas_connection(
    project_id: str, payload: AtlasTestConnectionRequest | None = None
):
    """Kiểm tra kết nối EvidenceAtlas qua GET /api/v1/me (kiểm SSRF & đọc bound_project_id)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    body = payload or AtlasTestConnectionRequest()

    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cfg = session.get(UrbanSimAtlasConfig, project_id)
        raw_url = (body.atlas_api_url or (cfg.atlas_api_url if cfg else "https://atlas.demego.vn")).strip()
        try:
            target_url = validate_external_url(raw_url).rstrip("/")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        api_key = ""
        if body.atlas_api_key and not _is_mask_placeholder(body.atlas_api_key):
            api_key = body.atlas_api_key.strip()
        elif cfg and cfg.atlas_api_key_enc:
            api_key = decrypt_secret(cfg.atlas_api_key_enc, ws)

        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="Chưa có EvidenceAtlas API Key để kiểm tra kết nối.",
            )

    me_endpoint = f"{target_url}/api/v1/me"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(me_endpoint, headers={"X-API-KEY": api_key})
    except httpx.TimeoutException:
        return {
            "success": False,
            "ok": False,
            "status_code": 504,
            "error": "Hết thời gian chờ khi kết nối tới EvidenceAtlas (/api/v1/me).",
        }
    except httpx.RequestError as exc:
        return {
            "success": False,
            "ok": False,
            "status_code": 502,
            "error": f"Không kết nối được tới máy chủ EvidenceAtlas: {exc}",
        }

    if resp.status_code >= 400:
        return {
            "success": False,
            "ok": False,
            "status_code": resp.status_code,
            "error": f"EvidenceAtlas từ chối kết nối (HTTP {resp.status_code}): {resp.text[:300]}",
        }

    try:
        data = resp.json()
    except ValueError:
        return {
            "success": False,
            "ok": False,
            "status_code": 502,
            "error": "Phản hồi từ /api/v1/me không phải JSON hợp lệ.",
        }

    bound_project_id = str(data.get("bound_project_id") or data.get("project_id") or "")
    project_name = str(data.get("project_name") or "")
    scopes = data.get("scopes") if isinstance(data.get("scopes"), list) else []
    isolation_mode = str(data.get("isolation_mode") or "")
    qa_api_protocol = data.get("qa_api_protocol") if isinstance(data.get("qa_api_protocol"), dict) else None
    endpoints = data.get("endpoints") if isinstance(data.get("endpoints"), dict) else {}
    supports_async_qa = bool(qa_api_protocol or endpoints.get("qa_bot_jobs"))
    verified_at = _utcnow_iso()

    with Session(engine) as session:
        cfg = session.get(UrbanSimAtlasConfig, project_id)
        if cfg is not None:
            cfg.last_verified_at = verified_at
            cfg.last_verified_project_id = bound_project_id
            cfg.last_verified_project_name = project_name
            cfg.last_verified_scopes_json = json.dumps(scopes, ensure_ascii=False)
            cfg.updated_at = verified_at
            session.add(cfg)
            session.commit()
            session.refresh(cfg)

    return {
        "success": True,
        "ok": True,
        "bound_project_id": bound_project_id,
        "project_name": project_name,
        "scopes": scopes,
        "isolation_mode": isolation_mode,
        "supports_async_qa": supports_async_qa,
        "qa_api_protocol": qa_api_protocol,
        "verified_at": verified_at,
    }


# ==================== ZONES, DIGITAL MAP & CHECKPOINT ENDPOINTS ====================


def _require_digital_map_or_409(session: Session, proj: UrbanSimProject) -> None:
    if not project_has_digital_map(session, proj):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DIGITAL_MAP_REQUIRED",
                "message": "Cần khởi tạo Bản đồ Số (tải ảnh mặt bằng 2D hoặc vẽ/tạo ít nhất 1 Khu vực Polygon) trước khi tạo Chốt/Pin.",
            },
        )


def _require_no_active_runs_or_409(session: Session, project_id: str) -> None:
    runs = session.exec(
        select(UrbanSimRun).where(UrbanSimRun.project_id == project_id)
    ).all()
    active = [r.id for r in runs if str(r.status or "").upper() in {"STARTING", "RUNNING", "PAUSING", "RESUMING"}]
    if active:
        raise HTTPException(
            status_code=409,
            detail=f"Đang có ca mô phỏng hoạt động ({', '.join(active)}). Vui lòng tạm dừng trước khi thay thế cấu trúc bản đồ.",
        )


@router.get("/projects/{project_id}/zones")
async def list_zones(project_id: str):
    """Liệt kê danh sách các khu vực (Zone Topology & Polygon) kèm trạng thái Bản đồ Số."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimZone)
            .where(UrbanSimZone.project_id == project_id)
            .order_by(UrbanSimZone.sort_order)
        ).all()
        personas = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        counts_by_zone: dict[str, int] = {}
        for p in personas:
            zk = (p.home_zone or "").strip()
            if zk:
                counts_by_zone[zk] = counts_by_zone.get(zk, 0) + 1
        return {
            "success": True,
            "has_zone_map_image": bool(proj.zone_map_image_rel),
            "has_digital_map": project_has_digital_map(session, proj),
            "map_prompt": getattr(proj, "map_prompt", None) or "",
            "map_width": getattr(proj, "map_width", None),
            "map_height": getattr(proj, "map_height", None),
            "map_aspect_ratio": getattr(proj, "map_aspect_ratio", None) or 1.6,
            "map_image_version": int(getattr(proj, "map_image_version", 0) or 0),
            "items": [
                _serialize_zone(z, counts_by_zone.get(z.zone_key, 0)) for z in rows
            ],
        }


@router.post("/projects/{project_id}/zones")
async def create_zone(project_id: str, payload: ZoneCreateRequest):
    """Thêm Zone mới cho dự án (hỗ trợ tọa độ tâm & Polygon)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    norm_pts: list[list[float]] | None = None
    cx = payload.center_x_pct
    cy = payload.center_y_pct
    if payload.polygon_points is not None:
        try:
            norm_pts, auto_cx, auto_cy = validate_and_normalize_polygon(payload.polygon_points)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if cx is None:
            cx = auto_cx
        if cy is None:
            cy = auto_cy

    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        key_norm = _normalize_zone_key(payload.zone_key)
        dup = session.exec(
            select(UrbanSimZone).where(
                UrbanSimZone.project_id == project_id,
                UrbanSimZone.zone_key == key_norm,
            )
        ).first()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Zone '{key_norm}' đã tồn tại.")
        zone = UrbanSimZone(
            project_id=project_id,
            zone_key=key_norm,
            name=payload.name.strip(),
            zone_type=payload.zone_type,
            description=payload.description.strip(),
            ambient_signals=payload.ambient_signals.strip(),
            sort_order=payload.sort_order,
            center_x_pct=cx,
            center_y_pct=cy,
            polygon_points_json=json.dumps(norm_pts) if norm_pts is not None else None,
            fill_color=(payload.fill_color or "").strip() or None,
        )
        session.add(zone)
        session.flush()
        recompute_checkpoint_zones(session, project_id)
        session.commit()
        session.refresh(zone)
        return {
            "success": True,
            "zone": _serialize_zone(zone, 0),
        }


@router.post("/projects/{project_id}/zones/map-image")
async def upload_zone_map_image(project_id: str, file: UploadFile = File(...)):
    """Upload ảnh sơ đồ 2D mặt bằng khu đô thị (atomic content-addressed, kiểm decompression bomb)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    data = await file.read(_MAX_MAP_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="File ảnh tải lên bị rỗng.")
    if len(data) > _MAX_MAP_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Kích thước ảnh sơ đồ vượt quá giới hạn 5 MB.",
        )
    ext, _media = _detect_raster_magic(data)
    try:
        img_w, img_h = parse_image_dimensions(data, ext)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    new_ratio = round(img_w / max(1, img_h), 4)
    hash8 = hashlib.sha256(data).hexdigest()[:8]
    filename = f"{project_id}_{hash8}.{ext}"
    dest = resolve_urban_sim_map_image(ws, filename)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_name(f".tmp_{uuid.uuid4().hex[:8]}_{filename}")

    engine = get_engine(ws)
    old_rel: str | None = None
    aspect_ratio_changed = False
    try:
        tmp_dest.write_bytes(data)
        os.replace(tmp_dest, dest)
    except OSError as exc:
        tmp_dest.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Không thể ghi tệp ảnh lên ổ đĩa: {exc}") from exc

    with Session(engine) as session:
        proj = _require_project(session, project_id)
        old_rel = proj.zone_map_image_rel
        old_ratio = float(getattr(proj, "map_aspect_ratio", None) or 0.0)
        has_shapes = bool(
            session.exec(
                select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project_id)
            ).first()
            or any(
                parse_polygon_json(getattr(z, "polygon_points_json", None)) is not None
                for z in session.exec(
                    select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
                ).all()
            )
        )
        if has_shapes and old_ratio > 0 and abs(new_ratio - old_ratio) / old_ratio > 0.10:
            aspect_ratio_changed = True

        proj.zone_map_image_rel = filename
        proj.map_width = img_w
        proj.map_height = img_h
        proj.map_aspect_ratio = new_ratio
        proj.map_image_version = int(getattr(proj, "map_image_version", 0) or 0) + 1
        proj.map_image_updated_at = _utcnow_iso()
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.commit()
        session.refresh(proj)

    if old_rel and old_rel != filename:
        try:
            resolve_urban_sim_map_image(ws, old_rel).unlink(missing_ok=True)
        except HTTPException:
            pass

    return {
        "success": True,
        "filename": filename,
        "size_bytes": len(data),
        "map_width": img_w,
        "map_height": img_h,
        "map_aspect_ratio": new_ratio,
        "map_image_version": int(proj.map_image_version),
        "aspect_ratio_changed": aspect_ratio_changed,
    }


@router.get("/projects/{project_id}/zones/map-image")
async def get_zone_map_image(project_id: str):
    """Trả ảnh sơ đồ 2D đã upload (kèm header X-Content-Type-Options: nosniff)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        if not proj.zone_map_image_rel:
            raise HTTPException(status_code=404, detail="Dự án chưa tải lên ảnh sơ đồ 2D.")
        img_path = resolve_urban_sim_map_image(ws, proj.zone_map_image_rel)
        if not img_path.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy file ảnh sơ đồ trên ổ đĩa.")
        return FileResponse(
            img_path,
            headers={"X-Content-Type-Options": "nosniff"},
        )


@router.delete("/projects/{project_id}/zones/map-image")
async def delete_zone_map_image(
    project_id: str,
    clear_orphaned_checkpoints: bool = Query(False),
):
    """Xóa ảnh sơ đồ 2D tùy chọn (bảo vệ bất biến Bản đồ Số khi còn Chốt và không còn Polygon)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    old_rel: str | None = None
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cps = session.exec(
            select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project_id)
        ).all()
        zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
        ).all()
        has_polygon_zone = any(
            parse_polygon_json(getattr(z, "polygon_points_json", None)) is not None
            for z in zones
        )
        if cps and not has_polygon_zone:
            if not clear_orphaned_checkpoints:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "DIGITAL_MAP_REQUIRED",
                        "message": f"Không thể xóa ảnh 2D khi chưa có khu vực Polygon nào và đang có {len(cps)} Chốt/Pin (trừ khi clear_orphaned_checkpoints=true).",
                    },
                )
            for cp in cps:
                session.delete(cp)

        if proj.zone_map_image_rel:
            old_rel = proj.zone_map_image_rel
            proj.zone_map_image_rel = None
            proj.map_width = None
            proj.map_height = None
            proj.map_image_version = int(getattr(proj, "map_image_version", 0) or 0) + 1
            proj.map_image_updated_at = _utcnow_iso()
            proj.updated_at = _utcnow_iso()
            session.add(proj)
        session.commit()

    if old_rel:
        try:
            resolve_urban_sim_map_image(ws, old_rel).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True}


@router.patch("/projects/{project_id}/zones/{zone_id}")
async def update_zone(project_id: str, zone_id: str, payload: ZoneUpdateRequest):
    """Cập nhật Zone (cascade đổi zone_key sang Persona & Checkpoint; recompute Point-in-Polygon)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Zone.")

        old_key = zone.zone_key
        poly_changed = False
        if payload.zone_key is not None:
            new_key = _normalize_zone_key(payload.zone_key)
            if new_key != old_key:
                dup = session.exec(
                    select(UrbanSimZone).where(
                        UrbanSimZone.project_id == project_id,
                        UrbanSimZone.zone_key == new_key,
                        UrbanSimZone.id != zone.id,
                    )
                ).first()
                if dup is not None:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Mã khu vực '{new_key}' đã tồn tại trong dự án.",
                    )
                zone.zone_key = new_key
                attached_personas = session.exec(
                    select(UrbanSimPersona).where(
                        UrbanSimPersona.project_id == project_id,
                        UrbanSimPersona.home_zone == old_key,
                    )
                ).all()
                for p in attached_personas:
                    p.home_zone = new_key
                    p.updated_at = _utcnow_iso()
                    session.add(p)
                attached_cps = session.exec(
                    select(UrbanSimCheckpoint).where(
                        UrbanSimCheckpoint.project_id == project_id,
                        UrbanSimCheckpoint.zone_key == old_key,
                    )
                ).all()
                for cp in attached_cps:
                    cp.zone_key = new_key
                    cp.updated_at = _utcnow_iso()
                    session.add(cp)

        if payload.name is not None:
            clean_name = payload.name.strip()
            if not clean_name:
                raise HTTPException(status_code=400, detail="Tên khu vực không được để trống.")
            zone.name = clean_name
        if payload.zone_type is not None:
            zone.zone_type = payload.zone_type
        if payload.description is not None:
            zone.description = payload.description.strip()
        if payload.ambient_signals is not None:
            zone.ambient_signals = payload.ambient_signals.strip()
        if payload.sort_order is not None:
            zone.sort_order = int(payload.sort_order)
        if payload.fill_color is not None:
            zone.fill_color = payload.fill_color.strip() or None
        if "polygon_points" in payload.model_fields_set:
            if payload.polygon_points is None:
                zone.polygon_points_json = None
                poly_changed = True
            else:
                try:
                    norm_pts, auto_cx, auto_cy = validate_and_normalize_polygon(payload.polygon_points)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                zone.polygon_points_json = json.dumps(norm_pts)
                zone.center_x_pct = auto_cx
                zone.center_y_pct = auto_cy
                poly_changed = True
        if payload.center_x_pct is not None:
            zone.center_x_pct = round(float(payload.center_x_pct), 2)
        if payload.center_y_pct is not None:
            zone.center_y_pct = round(float(payload.center_y_pct), 2)

        session.add(zone)
        session.flush()
        if poly_changed:
            recompute_checkpoint_zones(session, project_id)
        session.commit()
        session.refresh(zone)

        persona_cnt = len(
            session.exec(
                select(UrbanSimPersona).where(
                    UrbanSimPersona.project_id == project_id,
                    UrbanSimPersona.home_zone == zone.zone_key,
                )
            ).all()
        )
        return {
            "success": True,
            "zone": _serialize_zone(zone, persona_cnt),
        }


class StampSettingsPatchRequest(BaseModel):
    stamp_llm_config_id: str | None = None
    stamp_model_override: str | None = Field(None, max_length=160)


class StampGenerateRequest(BaseModel):
    llm_config_id: str | None = None
    model_override: str | None = Field(None, max_length=160)
    generation_mode: Literal["auto", "raster", "svg"] = "auto"
    art_style: Literal["simile_pixel", "illustrated_25d"] = "simile_pixel"
    custom_prompt: str = Field("", max_length=1800)
    reference_image_data_url: str | None = Field(None, max_length=9_000_000)
    reference_fidelity: Literal["balanced", "strict", "creative"] = "balanced"


class StampReferenceAnalyzeRequest(BaseModel):
    llm_config_id: str | None = None
    model_override: str | None = Field(None, max_length=160)
    reference_image_data_url: str = Field(..., min_length=30, max_length=9_000_000)


class StampPresetApplyRequest(BaseModel):
    preset_id: str = Field(..., min_length=1, max_length=80)
    stamp_scale: float | None = Field(None, ge=0.4, le=2.4)
    stamp_anchor_x: float | None = Field(None, ge=0.1, le=0.9)
    stamp_anchor_y: float | None = Field(None, ge=0.4, le=1.0)


class StampTransformPatchRequest(BaseModel):
    stamp_scale: float | None = Field(None, ge=0.4, le=2.4)
    stamp_anchor_x: float | None = Field(None, ge=0.1, le=0.9)
    stamp_anchor_y: float | None = Field(None, ge=0.4, le=1.0)


class StampGenerate4AnglesRequest(BaseModel):
    llm_config_id: str | None = None
    model_override: str | None = Field(None, max_length=160)
    art_style: Literal["simile_pixel", "illustrated_25d"] = "simile_pixel"
    angles: list[Literal[90, 180, 270]] = Field(default_factory=lambda: [90, 180, 270])


@router.get("/projects/{project_id}/stamps/catalog")
async def get_stamp_catalog(project_id: str):
    """Trả về kho mẫu Landmark 2:1 dựng sẵn, danh sách Provider AI đã cấu hình và thiết lập mặc định của dự án."""
    import base64

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        llm_rows = session.exec(select(PlatformLLMConfig).order_by(PlatformLLMConfig.name)).all()
        presets_out = [
            {
                "id": p.id,
                "label": p.label,
                "description": p.description,
                "zone_types": list(p.zone_types),
                "recommended_scale": p.recommended_scale,
                "anchor_x": p.anchor_x,
                "anchor_y": p.anchor_y,
                "preview_svg_data_url": (
                    "data:image/svg+xml;base64,"
                    + base64.b64encode(p.svg.encode("utf-8")).decode("ascii")
                ),
            }
            for p in BUILTIN_STAMP_PRESETS
        ]
        providers_out = [serialize_llm_config(r) for r in llm_rows]
        return {
            "success": True,
            "stamp_llm_config_id": getattr(proj, "stamp_llm_config_id", None),
            "stamp_model_override": getattr(proj, "stamp_model_override", None),
            "presets": presets_out,
            "presets_3d": list_3d_presets(),
            "providers": providers_out,
        }


@router.get("/projects/{project_id}/stamps/provider-models")
async def get_stamp_provider_models(
    project_id: str,
    llm_config_id: str | None = Query(None),
):
    """Dò danh sách model (Raster PNG & Vector SVG) đang khả dụng từ Provider Gateway."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        result = await fetch_provider_models(
            session,
            proj,
            ws,
            llm_config_id=llm_config_id,
        )
        return {"success": True, **result}


@router.patch("/projects/{project_id}/stamps/settings")
async def patch_project_stamp_settings(
    project_id: str,
    payload: StampSettingsPatchRequest,
):
    """Lưu Provider & Model ưu tiên sinh Landmark Stamp cho dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        if "stamp_llm_config_id" in payload.model_fields_set:
            proj.stamp_llm_config_id = (payload.stamp_llm_config_id or "").strip() or None
        if "stamp_model_override" in payload.model_fields_set:
            proj.stamp_model_override = (payload.stamp_model_override or "").strip() or None
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.commit()
        return {
            "success": True,
            "stamp_llm_config_id": proj.stamp_llm_config_id,
            "stamp_model_override": proj.stamp_model_override,
        }


@router.post("/projects/{project_id}/zones/{zone_id}/stamp/analyze-reference")
async def analyze_zone_stamp_reference_endpoint(
    project_id: str,
    zone_id: str,
    payload: StampReferenceAnalyzeRequest,
):
    """Phân tích ảnh chụp thực tế Landmark bằng Vision LLM để gợi ý đặc tả kiến trúc 2.5D."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        result = await analyze_landmark_reference_photo(
            session,
            proj,
            zone,
            ws,
            reference_image_data_url=payload.reference_image_data_url,
            llm_config_id=payload.llm_config_id,
            model_override=payload.model_override,
        )
        return {"success": True, **result}


@router.post("/projects/{project_id}/zones/{zone_id}/stamp/generate")
async def generate_zone_stamp_endpoint(
    project_id: str,
    zone_id: str,
    payload: StampGenerateRequest,
):
    """Gọi AI Provider bên ngoài vẽ bản xem trước Stamp (PNG nền trong suốt hoặc Vector SVG 2:1), tùy chọn kèm ảnh chụp thực tế."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        preview = await generate_zone_landmark_stamp(
            session,
            proj,
            zone,
            ws,
            llm_config_id=payload.llm_config_id,
            model_override=payload.model_override,
            generation_mode=payload.generation_mode,
            art_style=payload.art_style,
            custom_prompt=payload.custom_prompt,
            reference_image_data_url=payload.reference_image_data_url,
            reference_fidelity=payload.reference_fidelity,
        )
        return {"success": True, **preview}


@router.post("/projects/{project_id}/zones/{zone_id}/stamp/generate-4-angles")
async def generate_zone_stamp_4_angles_endpoint(
    project_id: str,
    zone_id: str,
    payload: StampGenerate4AnglesRequest,
):
    """Sinh các góc xoay 90° / 180° / 270° từ Stamp góc 0° đang gắn trên Khu vực."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        res = await generate_zone_stamp_4_angles(
            session,
            proj,
            zone,
            ws,
            llm_config_id=payload.llm_config_id,
            model_override=payload.model_override,
            art_style=payload.art_style,
            target_angles=tuple(payload.angles or [90, 180, 270]),
        )
        return {
            "success": True,
            "zone": _serialize_zone(zone, 0),
            "generated_angles": res["generated_angles"],
            "failed_angles": res["failed_angles"],
            "model_used": res["model_used"],
            "provider": res["provider"],
        }


@router.post("/projects/{project_id}/zones/{zone_id}/stamp/upload")
async def upload_zone_stamp_endpoint(
    project_id: str,
    zone_id: str,
    file: UploadFile = File(...),
    angle: int = Form(0),
    stamp_scale: float = Form(1.0),
    stamp_anchor_x: float = Form(0.5),
    stamp_anchor_y: float = Form(0.85),
    stamp_source: str = Form("upload"),
    stamp_prompt: str = Form(""),
    stamp_model: str = Form(""),
):
    """Lưu tệp Stamp PNG/WebP/SVG cho Khu vực theo góc 0/90/180/270 (tự sanitize SVG & kiểm tra kích thước raster)."""
    if angle not in (0, 90, 180, 270):
        raise HTTPException(status_code=400, detail="Góc xoay Stamp chỉ hỗ trợ 0, 90, 180 hoặc 270.")

    ws = _ws_root()
    init_urban_sim_db(ws)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Tệp Stamp bị rỗng.")
    if len(raw) > MAX_STAMP_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Tệp Stamp vượt quá giới hạn 5 MB.")

    fname_low = (file.filename or "").lower()
    ctype_low = (file.content_type or "").lower()
    is_svg = (
        fname_low.endswith(".svg")
        or "svg" in ctype_low
        or raw.lstrip()[:64].lower().startswith((b"<svg", b"<?xml"))
    )

    if is_svg:
        try:
            clean_svg = sanitize_isometric_svg(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"SVG không hợp lệ: {exc}") from exc
        ext = "svg"
        bytes_to_save = clean_svg.encode("utf-8")
    else:
        ext = "webp" if raw.startswith(b"RIFF") else "png"
        try:
            parse_image_dimensions(raw, ext=ext)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Ảnh Stamp PNG/WebP không hợp lệ: {exc}") from exc
        bytes_to_save = raw

    safe_scale = max(0.4, min(2.4, float(stamp_scale)))
    safe_ax = max(0.1, min(0.9, float(stamp_anchor_x)))
    safe_ay = max(0.4, min(1.0, float(stamp_anchor_y)))
    safe_source = (stamp_source or "upload").strip()[:32] or "upload"

    engine = get_engine(ws)
    files_to_unlink: list[str] = []
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")

        angle_map = parse_stamp_angle_map(getattr(zone, "stamp_angle_images_json", None))
        if angle == 0:
            old_rel = (getattr(zone, "stamp_image_rel", None) or "").strip() or None
            if old_rel:
                files_to_unlink.append(old_rel)
            files_to_unlink.extend(angle_map.values())

            new_fname = f"stamp_{project_id}_{zone.id}_{uuid.uuid4().hex[:8]}.{ext}"
            dest = resolve_urban_sim_stamp_image(ws, new_fname)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bytes_to_save)

            zone.stamp_image_rel = new_fname
            zone.stamp_angle_images_json = None
            zone.stamp_scale = safe_scale
            zone.stamp_anchor_x = safe_ax
            zone.stamp_anchor_y = safe_ay
            zone.stamp_source = safe_source
            zone.stamp_prompt = (stamp_prompt or "").strip()[:2000] or None
            zone.stamp_model = (stamp_model or "").strip()[:160] or None
        else:
            if not (getattr(zone, "stamp_image_rel", None) or "").strip():
                raise HTTPException(status_code=400, detail="Cần có Stamp góc 0° trước khi tải thêm góc xoay phụ.")
            old_angle_rel = angle_map.get(str(angle))
            if old_angle_rel:
                files_to_unlink.append(old_angle_rel)
            new_fname = f"stamp_{project_id}_{zone.id}_a{angle}_{uuid.uuid4().hex[:8]}.{ext}"
            dest = resolve_urban_sim_stamp_image(ws, new_fname)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bytes_to_save)
            angle_map[str(angle)] = new_fname
            zone.stamp_angle_images_json = json.dumps(angle_map, ensure_ascii=False)

        zone.stamp_version = int(getattr(zone, "stamp_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    for rel_rm in files_to_unlink:
        if rel_rm and rel_rm != serialized.get("stamp_image_url"):
            try:
                resolve_urban_sim_stamp_image(ws, rel_rm).unlink(missing_ok=True)
            except HTTPException:
                pass
    return {"success": True, "zone": serialized}


@router.post("/projects/{project_id}/zones/{zone_id}/stamp/preset")
async def apply_zone_stamp_preset(
    project_id: str,
    zone_id: str,
    payload: StampPresetApplyRequest,
):
    """Áp dụng 1 mẫu Isometric có sẵn trong Kho mẫu cho Khu vực."""
    spec = get_stamp_preset_by_id(payload.preset_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy mẫu '{payload.preset_id}'.")
    clean_svg = sanitize_isometric_svg(spec.svg)

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    files_to_unlink: list[str] = []
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        old_rel = (getattr(zone, "stamp_image_rel", None) or "").strip() or None
        if old_rel:
            files_to_unlink.append(old_rel)
        files_to_unlink.extend(
            parse_stamp_angle_map(getattr(zone, "stamp_angle_images_json", None)).values()
        )
        new_fname = f"stamp_{project_id}_{zone.id}_{uuid.uuid4().hex[:8]}.svg"
        dest = resolve_urban_sim_stamp_image(ws, new_fname)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(clean_svg, encoding="utf-8")

        zone.stamp_image_rel = new_fname
        zone.stamp_angle_images_json = None
        zone.stamp_scale = float(payload.stamp_scale if payload.stamp_scale is not None else spec.recommended_scale)
        zone.stamp_anchor_x = float(payload.stamp_anchor_x if payload.stamp_anchor_x is not None else spec.anchor_x)
        zone.stamp_anchor_y = float(payload.stamp_anchor_y if payload.stamp_anchor_y is not None else spec.anchor_y)
        zone.stamp_source = "preset"
        zone.stamp_prompt = spec.label
        zone.stamp_model = spec.id
        zone.stamp_version = int(getattr(zone, "stamp_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    for rel_rm in files_to_unlink:
        try:
            resolve_urban_sim_stamp_image(ws, rel_rm).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, "zone": serialized}


@router.patch("/projects/{project_id}/zones/{zone_id}/stamp")
async def patch_zone_stamp_transform(
    project_id: str,
    zone_id: str,
    payload: StampTransformPatchRequest,
):
    """Điều chỉnh nhanh tỷ lệ & điểm neo chân đế cho Stamp đang gắn trên Khu vực."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        if payload.stamp_scale is not None:
            zone.stamp_scale = float(payload.stamp_scale)
        if payload.stamp_anchor_x is not None:
            zone.stamp_anchor_x = float(payload.stamp_anchor_x)
        if payload.stamp_anchor_y is not None:
            zone.stamp_anchor_y = float(payload.stamp_anchor_y)
        zone.stamp_version = int(getattr(zone, "stamp_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        return {"success": True, "zone": _serialize_zone(zone, 0)}


@router.delete("/projects/{project_id}/zones/{zone_id}/stamp")
async def delete_zone_stamp(project_id: str, zone_id: str):
    """Gỡ bỏ Stamp (tất cả góc) để khu vực quay lại khối 2.5D Nấc 1 mặc định."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    files_to_unlink: list[str] = []
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        old_rel = (getattr(zone, "stamp_image_rel", None) or "").strip() or None
        if old_rel:
            files_to_unlink.append(old_rel)
        files_to_unlink.extend(
            parse_stamp_angle_map(getattr(zone, "stamp_angle_images_json", None)).values()
        )
        zone.stamp_image_rel = None
        zone.stamp_angle_images_json = None
        zone.stamp_source = None
        zone.stamp_prompt = None
        zone.stamp_model = None
        zone.stamp_scale = 1.0
        zone.stamp_anchor_x = 0.5
        zone.stamp_anchor_y = 0.85
        zone.stamp_version = int(getattr(zone, "stamp_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    for rel_rm in files_to_unlink:
        try:
            resolve_urban_sim_stamp_image(ws, rel_rm).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, "zone": serialized}


@router.get("/projects/{project_id}/zones/{zone_id}/stamp/image")
async def get_zone_stamp_image(
    project_id: str,
    zone_id: str,
    angle: int = Query(0),
):
    """Phục vụ tệp ảnh Landmark Stamp (PNG/WebP/SVG) theo góc xoay 0/90/180/270 với header bảo mật chống XSS."""
    if angle not in VALID_STAMP_ANGLES:
        raise HTTPException(
            status_code=400,
            detail="Góc xoay Stamp không hợp lệ (chỉ chấp nhận 0, 90, 180, 270).",
        )
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        if angle == 0:
            rel = (getattr(zone, "stamp_image_rel", None) or "").strip()
        else:
            angle_map = parse_stamp_angle_map(getattr(zone, "stamp_angle_images_json", None))
            rel = (angle_map.get(str(angle)) or "").strip()
            if not rel:
                rel = (getattr(zone, "stamp_image_rel", None) or "").strip()
        if not rel:
            raise HTTPException(status_code=404, detail="Khu vực này chưa gắn Stamp.")
        img_path = resolve_urban_sim_stamp_image(ws, rel)
        if not img_path.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp ảnh Stamp.")
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=300"}
        if img_path.suffix.lower() == ".svg":
            headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
            return FileResponse(img_path, media_type="image/svg+xml", headers=headers)
        return FileResponse(img_path, headers=headers)


class Model3DGenerateRequest(BaseModel):
    llm_config_id: str | None = None
    model_override: str | None = Field(None, max_length=160)
    custom_prompt: str = Field("", max_length=1500)
    reference_image_data_url: str | None = None
    use_existing_stamp_as_reference: bool = False
    apply_immediately: bool = False


class Model3DSpecSaveRequest(BaseModel):
    spec: dict[str, Any] | None = None
    preset_id: str | None = Field(None, max_length=80)
    model_3d_source: str | None = Field(None, max_length=32)
    model_3d_model: str | None = Field(None, max_length=160)


@router.post("/projects/{project_id}/zones/{zone_id}/model-3d/generate")
async def generate_zone_3d_model_endpoint(
    project_id: str,
    zone_id: str,
    payload: Model3DGenerateRequest,
):
    """Sinh bản vẽ tham số ParametricBuilding3DSpec từ LLM/VLM (Cloud hoặc Local Ollama/vLLM)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")

        gen = await generate_zone_3d_blueprint(
            session,
            proj,
            zone,
            ws,
            llm_config_id=payload.llm_config_id,
            model_override=payload.model_override,
            custom_prompt=payload.custom_prompt,
            reference_image_data_url=payload.reference_image_data_url,
            use_existing_stamp_as_reference=payload.use_existing_stamp_as_reference,
        )
        zone_out: dict[str, Any] | None = None
        old_glb: str | None = None
        if payload.apply_immediately:
            old_glb = (getattr(zone, "model_3d_glb_rel", None) or "").strip() or None
            zone.model_3d_spec_json = json.dumps(gen["spec"], ensure_ascii=False)
            zone.model_3d_glb_rel = None
            zone.model_3d_source = "llm_parametric"
            zone.model_3d_model = str(gen["model_used"])[:160]
            zone.model_3d_version = int(getattr(zone, "model_3d_version", 0) or 0) + 1
            session.add(zone)
            session.commit()
            session.refresh(zone)
            zone_out = _serialize_zone(zone, 0)

    if old_glb:
        try:
            resolve_urban_sim_3d_model(ws, old_glb).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, **gen, "zone": zone_out}


@router.put("/projects/{project_id}/zones/{zone_id}/model-3d/spec")
async def save_zone_3d_spec_endpoint(
    project_id: str,
    zone_id: str,
    payload: Model3DSpecSaveRequest,
):
    """Lưu bản vẽ 3D (Parametric JSON, Preset 3D sẵn có hoặc chế độ 4-View Stamp Billboard)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    old_glb: str | None = None
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")

        old_glb = (getattr(zone, "model_3d_glb_rel", None) or "").strip() or None
        source = (payload.model_3d_source or "").strip()[:32]
        if payload.preset_id:
            preset = get_3d_preset_by_id(payload.preset_id)
            if preset is None:
                raise HTTPException(status_code=404, detail=f"Không tìm thấy Preset 3D '{payload.preset_id}'.")
            norm_spec = normalize_3d_spec(preset.spec, zone.zone_type)
            zone.model_3d_spec_json = json.dumps(norm_spec, ensure_ascii=False)
            zone.model_3d_source = source or "preset_3d"
            zone.model_3d_model = (payload.model_3d_model or preset.id).strip()[:160]
            zone.model_3d_glb_rel = None
        elif source == "stamp_billboard":
            if not (getattr(zone, "stamp_image_rel", None) or "").strip():
                raise HTTPException(
                    status_code=400,
                    detail="Khu vực này chưa có Landmark Stamp 2.5D để làm Billboard 3D.",
                )
            zone.model_3d_source = "stamp_billboard"
            zone.model_3d_model = "4-view-billboard"
            zone.model_3d_glb_rel = None
            if payload.spec is not None:
                norm_spec = normalize_3d_spec(payload.spec, zone.zone_type)
                zone.model_3d_spec_json = json.dumps(norm_spec, ensure_ascii=False)
        else:
            if payload.spec is None:
                raise HTTPException(status_code=400, detail="Thiếu dữ liệu cấu hình 3D (spec hoặc preset_id).")
            norm_spec = normalize_3d_spec(payload.spec, zone.zone_type)
            zone.model_3d_spec_json = json.dumps(norm_spec, ensure_ascii=False)
            zone.model_3d_source = source or "llm_parametric"
            zone.model_3d_model = (payload.model_3d_model or zone.model_3d_model or "manual").strip()[:160]
            zone.model_3d_glb_rel = None

        zone.model_3d_version = int(getattr(zone, "model_3d_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    if old_glb:
        try:
            resolve_urban_sim_3d_model(ws, old_glb).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, "zone": serialized}


@router.post("/projects/{project_id}/zones/{zone_id}/model-3d/upload-glb")
async def upload_zone_3d_glb_endpoint(
    project_id: str,
    zone_id: str,
    file: UploadFile = File(...),
):
    """Tải lên tệp mô hình 3D chuẩn nhị phân glTF 2.0 (.glb <= 15 MB) tùy chọn cho khu vực."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    raw = await file.read()
    if len(raw) > MAX_GLB_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Tệp .glb vượt quá giới hạn tối đa 15 MB.")
    try:
        meta = validate_glb_bytes(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    engine = get_engine(ws)
    old_glb: str | None = None
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        old_glb = (getattr(zone, "model_3d_glb_rel", None) or "").strip() or None
        new_fname = f"m3d_{project_id}_{zone.id}_{uuid.uuid4().hex[:8]}.glb"
        dest = resolve_urban_sim_3d_model(ws, new_fname)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)

        zone.model_3d_glb_rel = new_fname
        zone.model_3d_source = "upload_glb"
        zone.model_3d_model = (file.filename or new_fname)[:160]
        zone.model_3d_version = int(getattr(zone, "model_3d_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    if old_glb and old_glb != getattr(zone, "model_3d_glb_rel", None):
        try:
            resolve_urban_sim_3d_model(ws, old_glb).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, "glb_meta": meta, "zone": serialized}


@router.get("/projects/{project_id}/zones/{zone_id}/model-3d/glb")
async def get_zone_3d_glb_endpoint(project_id: str, zone_id: str):
    """Phục vụ tệp mô hình 3D (.glb) đã tải lên cho Three.js GLTFLoader."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        rel = (getattr(zone, "model_3d_glb_rel", None) or "").strip()
        if not rel:
            raise HTTPException(status_code=404, detail="Khu vực này chưa gắn tệp mô hình .glb.")
        glb_path = resolve_urban_sim_3d_model(ws, rel)
        if not glb_path.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp .glb trên ổ đĩa.")
        return FileResponse(
            glb_path,
            media_type="model/gltf-binary",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=300"},
        )


@router.delete("/projects/{project_id}/zones/{zone_id}/model-3d")
async def delete_zone_3d_model_endpoint(project_id: str, zone_id: str):
    """Gỡ bỏ cấu hình mô hình 3D tùy biến & xóa tệp .glb (quay về khối 3D tự động mặc định)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    old_glb: str | None = None
    with Session(engine) as session:
        _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")
        old_glb = (getattr(zone, "model_3d_glb_rel", None) or "").strip() or None
        zone.model_3d_spec_json = None
        zone.model_3d_glb_rel = None
        zone.model_3d_source = None
        zone.model_3d_model = None
        zone.model_3d_version = int(getattr(zone, "model_3d_version", 0) or 0) + 1
        session.add(zone)
        session.commit()
        session.refresh(zone)
        serialized = _serialize_zone(zone, 0)

    if old_glb:
        try:
            resolve_urban_sim_3d_model(ws, old_glb).unlink(missing_ok=True)
        except HTTPException:
            pass
    return {"success": True, "zone": serialized}


@router.put("/projects/{project_id}/zones/{zone_id}/personas")
async def assign_zone_personas(
    project_id: str,
    zone_id: str,
    payload: ZoneAssignPersonasRequest,
):
    """Gắn/chuyển nguyên tử danh sách Nhân sự & Cư dân thuộc Khu vực (home_zone = zone.zone_key)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Khu vực.")

        all_zones = session.exec(
            select(UrbanSimZone)
            .where(UrbanSimZone.project_id == project_id)
            .order_by(UrbanSimZone.sort_order, UrbanSimZone.zone_key)
        ).all()
        other_zones = [z for z in all_zones if z.id != zone.id]
        target_ids = {str(pid).strip() for pid in payload.persona_ids if str(pid).strip()}

        all_personas = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        valid_persona_ids = {p.id for p in all_personas}
        unknown = target_ids - valid_persona_ids
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Danh sách nhân sự chứa ID không tồn tại trong dự án: {', '.join(sorted(unknown))}",
            )

        leaving = [
            p for p in all_personas if p.home_zone == zone.zone_key and p.id not in target_ids
        ]
        fallback_key: str | None = None
        if leaving:
            if not other_zones:
                raise HTTPException(
                    status_code=409,
                    detail="Không thể bỏ gắn nhân sự khỏi khu vực duy nhất của dự án. Hãy tạo thêm ít nhất 1 khu vực khác trước.",
                )
            req_fb = (payload.fallback_zone_key or "").strip().upper()
            if req_fb and any(z.zone_key == req_fb for z in other_zones):
                fallback_key = req_fb
            else:
                fallback_key = other_zones[0].zone_key

        now = _utcnow_iso()
        assigned_ids: list[str] = []
        reassigned_out_count = 0
        for p in all_personas:
            if p.id in target_ids:
                if p.home_zone != zone.zone_key:
                    p.home_zone = zone.zone_key
                    p.updated_at = now
                    session.add(p)
                assigned_ids.append(p.id)
            elif p.home_zone == zone.zone_key and fallback_key:
                p.home_zone = fallback_key
                p.updated_at = now
                session.add(p)
                reassigned_out_count += 1

        session.commit()
        session.refresh(zone)
        return {
            "success": True,
            "zone": _serialize_zone(zone, len(assigned_ids)),
            "assigned_persona_ids": assigned_ids,
            "reassigned_out_count": reassigned_out_count,
            "fallback_zone_key": fallback_key,
        }


@router.delete("/projects/{project_id}/zones/{zone_id}")
async def delete_zone(
    project_id: str,
    zone_id: str,
    reassign_to: str | None = None,
    clear_orphaned_checkpoints: bool = Query(False),
):
    """Xóa Zone khỏi dự án (bảo vệ home_zone Persona và bất biến Bản đồ Số khi còn Chốt/Pin)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zone = session.get(UrbanSimZone, zone_id)
        if zone is None or zone.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Zone.")

        attached = session.exec(
            select(UrbanSimPersona).where(
                UrbanSimPersona.project_id == project_id,
                UrbanSimPersona.home_zone == zone.zone_key,
            )
        ).all()
        reassigned_count = 0
        if attached:
            target_key = (reassign_to or "").strip().upper()
            if not target_key:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Không thể xóa '{zone.name}' ({zone.zone_key}) vì đang có {len(attached)} "
                        "nhân sự/cư dân thuộc khu vực này. Hãy chọn khu vực thay thế để chuyển trước khi xóa."
                    ),
                )
            target_zone = session.exec(
                select(UrbanSimZone).where(
                    UrbanSimZone.project_id == project_id,
                    UrbanSimZone.zone_key == target_key,
                )
            ).first()
            if target_zone is None or target_zone.id == zone.id:
                raise HTTPException(
                    status_code=400,
                    detail=f"Khu vực chuyển đến '{target_key}' không hợp lệ.",
                )
            for p in attached:
                p.home_zone = target_zone.zone_key
                p.updated_at = _utcnow_iso()
                session.add(p)
            reassigned_count = len(attached)

        # Check dynamically whether deleting this zone leaves zero Digital Map while checkpoints exist
        cps = session.exec(
            select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project_id)
        ).all()
        if cps and not (proj.zone_map_image_rel or "").strip():
            other_zones = session.exec(
                select(UrbanSimZone).where(
                    UrbanSimZone.project_id == project_id,
                    UrbanSimZone.id != zone.id,
                )
            ).all()
            still_has_polygon = any(
                parse_polygon_json(getattr(z, "polygon_points_json", None)) is not None
                for z in other_zones
            )
            if not still_has_polygon:
                if not clear_orphaned_checkpoints:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "DIGITAL_MAP_REQUIRED",
                            "message": f"Không thể xóa khu vực Polygon cuối cùng khi dự án còn {len(cps)} Chốt/Pin (trừ khi chọn clear_orphaned_checkpoints=true).",
                        },
                    )
                for cp in cps:
                    session.delete(cp)

        session.delete(zone)
        session.flush()
        recompute_checkpoint_zones(session, project_id)
        session.commit()
        return {
            "success": True,
            "deleted_id": zone_id,
            "reassigned_personas": reassigned_count,
        }


@router.patch("/projects/{project_id}/digital-map")
async def update_digital_map_meta(project_id: str, payload: DigitalMapMetaPatchRequest):
    """Cập nhật prompt mô tả tổng thể & tỷ lệ khung của Bản đồ Số."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        if "map_prompt" in payload.model_fields_set:
            proj.map_prompt = (payload.map_prompt or "").strip()
        if payload.map_aspect_ratio is not None:
            proj.map_aspect_ratio = round(float(payload.map_aspect_ratio), 4)
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.commit()
        session.refresh(proj)
        return {"success": True, "project": _serialize_project_summary(session, proj)}


@router.get("/projects/{project_id}/digital-map/geojson")
async def export_digital_map_geojson(project_id: str):
    """Xuất Bản đồ Số (Polygon Khu vực + Point Chốt/Pin) theo chuẩn GeoJSON FeatureCollection."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zones = session.exec(
            select(UrbanSimZone)
            .where(UrbanSimZone.project_id == project_id)
            .order_by(UrbanSimZone.sort_order)
        ).all()
        cps = session.exec(
            select(UrbanSimCheckpoint)
            .where(UrbanSimCheckpoint.project_id == project_id)
            .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.name)  # type: ignore[arg-type]
        ).all()
        return build_digital_map_geojson(proj, zones, cps)


@router.post("/projects/{project_id}/digital-map/generate")
async def generate_digital_map(project_id: str, payload: DigitalMapGenerateRequest):
    """Dùng LLM dự án (Vision fail-fast -> Text fallback minh bạch) sinh bản nháp Polygon Bản đồ Số."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        draft = await generate_digital_map_draft(
            session,
            proj,
            ws,
            map_prompt=payload.map_prompt,
            use_image=payload.use_image,
            max_zones=payload.max_zones,
        )
        return {"success": True, **draft}


@router.post("/projects/{project_id}/digital-map/apply")
async def apply_digital_map(project_id: str, payload: DigitalMapApplyRequest):
    """Áp dụng bản nháp Bản đồ Số (MERGE bảo toàn Persona hoặc REPLACE có kiểm soát active run & remap home_zone)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    validated_zones: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, item in enumerate(payload.zones):
        zkey = _normalize_zone_key(item.zone_key)
        if zkey in seen_keys:
            raise HTTPException(status_code=400, detail=f"Trùng zone_key '{zkey}' trong danh sách áp dụng.")
        seen_keys.add(zkey)
        try:
            pts, cx, cy = validate_and_normalize_polygon(item.polygon_points)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Polygon của '{zkey}' không hợp lệ: {exc}",
            ) from exc
        validated_zones.append(
            {
                "zone_key": zkey,
                "name": item.name.strip(),
                "zone_type": item.zone_type,
                "description": item.description.strip(),
                "ambient_signals": item.ambient_signals.strip(),
                "fill_color": (item.fill_color or "").strip() or None,
                "polygon_points": pts,
                "center_x_pct": cx,
                "center_y_pct": cy,
                "sort_order": int(item.sort_order or (idx + 1)),
            }
        )

    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        if payload.mode == "REPLACE":
            _require_no_active_runs_or_409(session, project_id)

        existing_zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
        ).all()
        by_key = {z.zone_key: z for z in existing_zones}

        if payload.mode == "REPLACE":
            target_keys = {vz["zone_key"] for vz in validated_zones}
            for ez in existing_zones:
                if ez.zone_key not in target_keys:
                    session.delete(ez)
            session.flush()

        for vz in validated_zones:
            ez = by_key.get(vz["zone_key"])
            if ez is not None:
                ez.name = vz["name"]
                ez.zone_type = vz["zone_type"]
                ez.description = vz["description"] or ez.description
                ez.ambient_signals = vz["ambient_signals"] or ez.ambient_signals
                ez.fill_color = vz["fill_color"] or ez.fill_color
                ez.polygon_points_json = json.dumps(vz["polygon_points"])
                ez.center_x_pct = vz["center_x_pct"]
                ez.center_y_pct = vz["center_y_pct"]
                ez.sort_order = vz["sort_order"]
                session.add(ez)
            else:
                session.add(
                    UrbanSimZone(
                        project_id=project_id,
                        zone_key=vz["zone_key"],
                        name=vz["name"],
                        zone_type=vz["zone_type"],
                        description=vz["description"],
                        ambient_signals=vz["ambient_signals"],
                        fill_color=vz["fill_color"],
                        polygon_points_json=json.dumps(vz["polygon_points"]),
                        center_x_pct=vz["center_x_pct"],
                        center_y_pct=vz["center_y_pct"],
                        sort_order=vz["sort_order"],
                    )
                )

        if payload.map_prompt is not None:
            proj.map_prompt = payload.map_prompt.strip()
        if payload.aspect_ratio is not None and not proj.zone_map_image_rel:
            proj.map_aspect_ratio = round(float(payload.aspect_ratio), 4)
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.flush()

        # Remap orphaned Persona home_zones in REPLACE mode
        valid_zone_keys = {vz["zone_key"] for vz in validated_zones}
        if payload.mode == "REPLACE" and validated_zones:
            fallback_zone_key = validated_zones[0]["zone_key"]
            personas = session.exec(
                select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
            ).all()
            for per in personas:
                if (per.home_zone or "").strip() not in valid_zone_keys:
                    per.home_zone = fallback_zone_key
                    per.updated_at = _utcnow_iso()
                    session.add(per)

        recompute_checkpoint_zones(session, project_id)
        session.commit()

        final_zones = session.exec(
            select(UrbanSimZone)
            .where(UrbanSimZone.project_id == project_id)
            .order_by(UrbanSimZone.sort_order)
        ).all()
        personas = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
        ).all()
        counts_by_zone: dict[str, int] = {}
        for p in personas:
            zk = (p.home_zone or "").strip()
            if zk:
                counts_by_zone[zk] = counts_by_zone.get(zk, 0) + 1
        return {
            "success": True,
            "mode": payload.mode,
            "has_digital_map": project_has_digital_map(session, proj),
            "zones": [_serialize_zone(z, counts_by_zone.get(z.zone_key, 0)) for z in final_zones],
        }


@router.put("/projects/{project_id}/zones/layout")
async def save_zones_layout(project_id: str, payload: ZonesLayoutRequest):
    """Lưu đồng loạt tọa độ Polygon / Tâm / Màu của các Zone trong 1 transaction atomic."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zones_by_id = {
            z.id: z
            for z in session.exec(
                select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
            ).all()
        }
        # Validate ALL entries before mutating/committing (atomic rollback on any invalid item)
        prepared: list[tuple[UrbanSimZone, str | None, float | None, float | None, str | None]] = []
        for item in payload.zones:
            z = zones_by_id.get(item.id)
            if z is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Không tìm thấy Zone ID '{item.id}' trong dự án.",
                )
            next_poly_json = z.polygon_points_json
            next_cx = item.center_x_pct if item.center_x_pct is not None else z.center_x_pct
            next_cy = item.center_y_pct if item.center_y_pct is not None else z.center_y_pct
            if "polygon_points" in item.model_fields_set:
                if item.polygon_points is None:
                    next_poly_json = None
                else:
                    try:
                        norm_pts, auto_cx, auto_cy = validate_and_normalize_polygon(item.polygon_points)
                    except ValueError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail=f"Polygon của '{z.zone_key}' không hợp lệ: {exc}",
                        ) from exc
                    next_poly_json = json.dumps(norm_pts)
                    next_cx = auto_cx
                    next_cy = auto_cy
            next_color = (
                (item.fill_color.strip() or None)
                if item.fill_color is not None
                else z.fill_color
            )
            prepared.append((z, next_poly_json, next_cx, next_cy, next_color))

        for z, pjson, cx, cy, fcolor in prepared:
            z.polygon_points_json = pjson
            z.center_x_pct = cx
            z.center_y_pct = cy
            z.fill_color = fcolor
            session.add(z)
        proj.updated_at = _utcnow_iso()
        session.add(proj)
        session.flush()
        recompute_checkpoint_zones(session, project_id)
        session.commit()
        return {"success": True, "updated_count": len(prepared)}


@router.post("/projects/{project_id}/zones/generate-from-point")
async def generate_zone_from_point(project_id: str, payload: ZoneFromPointRequest):
    """Sinh bản nháp Polygon 1 khu vực từ 1 điểm tâm (center_x_pct, center_y_pct) + Prompt mô tả."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        result = await generate_zone_from_point_draft(
            session,
            proj,
            ws,
            center_x_pct=payload.center_x_pct,
            center_y_pct=payload.center_y_pct,
            prompt=payload.prompt,
        )
        return {"success": True, **result}


@router.get("/projects/{project_id}/checkpoints")
async def list_checkpoints(project_id: str):
    """Liệt kê toàn bộ Chốt/Pin (Checkpoints) của dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimCheckpoint)
            .where(UrbanSimCheckpoint.project_id == project_id)
            .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.name)  # type: ignore[arg-type]
        ).all()
        return {
            "success": True,
            "has_digital_map": project_has_digital_map(session, proj),
            "items": [_serialize_checkpoint(cp) for cp in rows],
        }


@router.post("/projects/{project_id}/checkpoints")
async def create_checkpoint(project_id: str, payload: CheckpointCreateRequest):
    """Tạo Chốt/Pin thủ công (chỉ cho phép khi đã có Bản đồ Số; trả 409 nếu chưa đủ điều kiện)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        _require_digital_map_or_409(session, proj)
        cp_key = normalize_map_key(payload.checkpoint_key or payload.name, prefix="CP")
        dup = session.exec(
            select(UrbanSimCheckpoint).where(
                UrbanSimCheckpoint.project_id == project_id,
                UrbanSimCheckpoint.checkpoint_key == cp_key,
            )
        ).first()
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Mã chốt '{cp_key}' đã tồn tại trong dự án.",
            )
        xp = round(max(0.5, min(99.5, float(payload.x_pct))), 2)
        yp = round(max(0.5, min(99.5, float(payload.y_pct))), 2)
        zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
        ).all()
        zkey = find_containing_zone_key(xp, yp, zones)
        cp = UrbanSimCheckpoint(
            project_id=project_id,
            checkpoint_key=cp_key,
            name=payload.name.strip(),
            x_pct=xp,
            y_pct=yp,
            icon_emoji=(payload.icon_emoji or "📍").strip()[:16] or "📍",
            description_md=(payload.description_md or "").strip(),
            zone_key=zkey,
            category=payload.category,
            sort_order=int(payload.sort_order),
        )
        session.add(cp)
        session.commit()
        session.refresh(cp)
        return {"success": True, "checkpoint": _serialize_checkpoint(cp)}


@router.put("/projects/{project_id}/checkpoints/layout")
async def save_checkpoints_layout(project_id: str, payload: CheckpointsLayoutRequest):
    """Cập nhật hàng loạt tọa độ kéo thả của các Chốt/Pin trong 1 transaction atomic."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
        ).all()
        cps_by_id = {
            cp.id: cp
            for cp in session.exec(
                select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project_id)
            ).all()
        }
        prepared: list[tuple[UrbanSimCheckpoint, float, float, str | None]] = []
        for item in payload.checkpoints:
            cp = cps_by_id.get(item.id)
            if cp is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Không tìm thấy Chốt ID '{item.id}' trong dự án.",
                )
            xp = round(max(0.5, min(99.5, float(item.x_pct))), 2)
            yp = round(max(0.5, min(99.5, float(item.y_pct))), 2)
            zkey = find_containing_zone_key(xp, yp, zones)
            prepared.append((cp, xp, yp, zkey))

        now_iso = _utcnow_iso()
        for cp, xp, yp, zkey in prepared:
            cp.x_pct = xp
            cp.y_pct = yp
            cp.zone_key = zkey
            cp.updated_at = now_iso
            session.add(cp)
        session.commit()
        return {"success": True, "updated_count": len(prepared)}


@router.post("/projects/{project_id}/checkpoints/generate")
async def generate_checkpoints(project_id: str, payload: CheckpointsGenerateRequest):
    """Dùng AI Prompt + ngữ cảnh Bản đồ Số sinh danh sách Chốt/Pin dự kiến."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        result = await generate_checkpoints_draft(
            session,
            proj,
            ws,
            prompt=payload.prompt,
            max_checkpoints=payload.max_checkpoints,
        )
        return {"success": True, **result}


@router.post("/projects/{project_id}/checkpoints/apply-batch")
async def apply_checkpoints_batch(project_id: str, payload: CheckpointsApplyBatchRequest):
    """Lưu hàng loạt Chốt/Pin idempotent theo (project_id, checkpoint_key) trong 1 transaction atomic."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        _require_digital_map_or_409(session, proj)
        zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
        ).all()
        existing_by_key = {
            cp.checkpoint_key: cp
            for cp in session.exec(
                select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project_id)
            ).all()
        }
        seen_keys: set[str] = set()
        now_iso = _utcnow_iso()
        saved: list[UrbanSimCheckpoint] = []
        for idx, item in enumerate(payload.checkpoints):
            cp_key = normalize_map_key(item.checkpoint_key or item.name, prefix=f"CP_{idx + 1}")
            if cp_key in seen_keys:
                continue
            seen_keys.add(cp_key)
            xp = round(max(0.5, min(99.5, float(item.x_pct))), 2)
            yp = round(max(0.5, min(99.5, float(item.y_pct))), 2)
            zkey = find_containing_zone_key(xp, yp, zones)
            existing_cp = existing_by_key.get(cp_key)
            if existing_cp is not None:
                existing_cp.name = item.name.strip()
                existing_cp.x_pct = xp
                existing_cp.y_pct = yp
                existing_cp.icon_emoji = (item.icon_emoji or "📍").strip()[:16] or "📍"
                existing_cp.description_md = (item.description_md or "").strip()
                existing_cp.zone_key = zkey
                existing_cp.category = item.category
                existing_cp.sort_order = int(item.sort_order or (idx + 1))
                existing_cp.updated_at = now_iso
                session.add(existing_cp)
                saved.append(existing_cp)
            else:
                cp = UrbanSimCheckpoint(
                    project_id=project_id,
                    checkpoint_key=cp_key,
                    name=item.name.strip(),
                    x_pct=xp,
                    y_pct=yp,
                    icon_emoji=(item.icon_emoji or "📍").strip()[:16] or "📍",
                    description_md=(item.description_md or "").strip(),
                    zone_key=zkey,
                    category=item.category,
                    sort_order=int(item.sort_order or (idx + 1)),
                )
                session.add(cp)
                existing_by_key[cp_key] = cp
                saved.append(cp)

        session.commit()
        for cp in saved:
            session.refresh(cp)
        return {
            "success": True,
            "items": [_serialize_checkpoint(cp) for cp in saved],
        }


@router.patch("/projects/{project_id}/checkpoints/{checkpoint_id}")
async def update_checkpoint(
    project_id: str, checkpoint_id: str, payload: CheckpointUpdateRequest
):
    """Cập nhật thông tin / tọa độ / emoji / mô tả Markdown của một Chốt/Pin."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cp = session.get(UrbanSimCheckpoint, checkpoint_id)
        if cp is None or cp.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Chốt/Pin.")
        if payload.checkpoint_key is not None:
            new_key = normalize_map_key(payload.checkpoint_key, prefix="CP")
            if new_key != cp.checkpoint_key:
                dup = session.exec(
                    select(UrbanSimCheckpoint).where(
                        UrbanSimCheckpoint.project_id == project_id,
                        UrbanSimCheckpoint.checkpoint_key == new_key,
                        UrbanSimCheckpoint.id != cp.id,
                    )
                ).first()
                if dup is not None:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Mã chốt '{new_key}' đã tồn tại.",
                    )
                cp.checkpoint_key = new_key
        if payload.name is not None:
            clean_name = payload.name.strip()
            if not clean_name:
                raise HTTPException(status_code=400, detail="Tên chốt không được để trống.")
            cp.name = clean_name
        coords_changed = False
        if payload.x_pct is not None:
            cp.x_pct = round(max(0.5, min(99.5, float(payload.x_pct))), 2)
            coords_changed = True
        if payload.y_pct is not None:
            cp.y_pct = round(max(0.5, min(99.5, float(payload.y_pct))), 2)
            coords_changed = True
        if coords_changed:
            zones = session.exec(
                select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
            ).all()
            cp.zone_key = find_containing_zone_key(cp.x_pct, cp.y_pct, zones)
        if payload.icon_emoji is not None:
            cp.icon_emoji = payload.icon_emoji.strip()[:16] or "📍"
        if payload.description_md is not None:
            cp.description_md = payload.description_md.strip()
        if payload.category is not None:
            cp.category = payload.category
        if payload.sort_order is not None:
            cp.sort_order = int(payload.sort_order)
        cp.updated_at = _utcnow_iso()
        session.add(cp)
        session.commit()
        session.refresh(cp)
        return {"success": True, "checkpoint": _serialize_checkpoint(cp)}


@router.delete("/projects/{project_id}/checkpoints/{checkpoint_id}")
async def delete_checkpoint(project_id: str, checkpoint_id: str):
    """Xóa một Chốt/Pin khỏi dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        cp = session.get(UrbanSimCheckpoint, checkpoint_id)
        if cp is None or cp.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Chốt/Pin.")
        session.delete(cp)
        session.commit()
        return {"success": True, "deleted_id": checkpoint_id}


# ==================== RUN LIFECYCLE ENDPOINTS ====================


@router.get("/projects/{project_id}/runs")
async def list_runs(project_id: str):
    """Liệt kê lịch sử các Run của dự án (tự đồng bộ metrics cho Run đang chạy)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    mgr = get_lifecycle_manager()
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        runs = session.exec(
            select(UrbanSimRun)
            .where(UrbanSimRun.project_id == project_id)
            .order_by(UrbanSimRun.run_number.desc())  # type: ignore[union-attr]
        ).all()
        changed = False
        for r in runs:
            if r.status in {"STARTING", "RUNNING", "PAUSING", "RESUMING"}:
                mgr._sync_run_metrics(session, r)
                changed = True
        if changed:
            session.commit()
        return {"success": True, "items": [_serialize_run(r) for r in runs]}


@router.post("/projects/{project_id}/runs/start")
async def start_run(project_id: str):
    """Biên dịch cấu hình DB hiện hành và khởi chạy Run mới."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    run = await get_lifecycle_manager().start_run(project_id)
    return {"success": True, "run": _serialize_run(run)}


@router.post("/projects/{project_id}/runs/{run_id}/pause")
async def pause_run(project_id: str, run_id: str):
    """Yêu cầu tạm dừng Run sạch tại ranh giới tick kế tiếp (tạo STOP_REQUESTED)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    run = await get_lifecycle_manager().pause_run(project_id, run_id)
    return {"success": True, "run": _serialize_run(run)}


@router.post("/projects/{project_id}/runs/{run_id}/resume")
async def resume_run(project_id: str, run_id: str):
    """Tiếp tục chạy lại từ checkpoint đã dừng của Run."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    run = await get_lifecycle_manager().resume_run(project_id, run_id)
    return {"success": True, "run": _serialize_run(run)}


@router.post("/projects/{project_id}/runs/restart")
async def restart_run(project_id: str):
    """Áp dụng cấu hình DB mới nhất và tạo Run mới hoàn toàn."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    run = await get_lifecycle_manager().restart_run(project_id)
    return {"success": True, "run": _serialize_run(run)}


@router.delete("/projects/{project_id}/runs/{run_id}")
async def delete_run(project_id: str, run_id: str):
    """Xóa Run và toàn bộ thư mục artifacts/screenshots trên ổ đĩa."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    await get_lifecycle_manager().delete_run(project_id, run_id)
    return {"success": True, "deleted_id": run_id}


# ==================== LIVE TELEMETRY, EVENTS, COST & SCREENSHOTS ====================


def _require_run_and_dir(
    session: Session, ws: Path, project_id: str, run_id: str
) -> tuple[UrbanSimProject, UrbanSimRun, Path]:
    proj = _require_project(session, project_id)
    run = session.get(UrbanSimRun, run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy Run.")
    run_dir = resolve_urban_sim_run_dir(ws, run.run_dir)
    return proj, run, run_dir


def _parse_iso_preserving_tz(raw: str | None) -> datetime | None:
    """Parse ISO timestamp while preserving its original timezone offset."""
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _classify_sim_time_period(dt: datetime) -> dict[str, Any]:
    """Classify simulation hour into Vietnamese time-of-day band and day/night state."""
    h = int(dt.hour)
    if 6 <= h < 9:
        band, band_vi, period_vi, is_day = "MORNING_RUSH", "Sáng · Cao điểm", "Sáng", True
    elif 9 <= h < 12:
        band, band_vi, period_vi, is_day = "MORNING_WORK", "Sáng · Hành chính", "Sáng", True
    elif 12 <= h < 14:
        band, band_vi, period_vi, is_day = "NOON_REST", "Trưa · Nghỉ trưa", "Trưa", True
    elif 14 <= h < 17:
        band, band_vi, period_vi, is_day = "AFTERNOON_OPS", "Chiều · Hành chính", "Chiều", True
    elif 17 <= h < 18:
        band, band_vi, period_vi, is_day = "EVENING_RUSH", "Chiều tối · Cao điểm", "Chiều tối", True
    elif 18 <= h < 21:
        band, band_vi, period_vi, is_day = "EVENING_RUSH", "Tối · Cao điểm", "Tối", False
    else:
        band, band_vi, period_vi, is_day = "QUIET_NIGHT", "Đêm · Yên tĩnh", "Đêm", False
    return {
        "time_band": band,
        "time_band_label_vi": band_vi,
        "period_vi": period_vi,
        "is_daytime": is_day,
        "day_night_label_vi": "Ban ngày" if is_day else "Ban đêm",
    }


def _extract_run_sim_clock(
    run_dir: Path, project: UrbanSimProject, run: UrbanSimRun
) -> dict[str, Any]:
    """Build current simulation clock & day/night metadata from SOCIETY_STEP.json and steps.yaml."""
    start_raw = str(project.start_time_iso or "").strip() or None
    tick_seconds = int(project.tick_seconds or 900)

    steps_path = run_dir / "init" / "steps.yaml"
    if steps_path.is_file() and not steps_path.is_symlink():
        try:
            parsed = yaml.safe_load(steps_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                if parsed.get("start_t"):
                    start_raw = str(parsed["start_t"]).strip()
                raw_steps = parsed.get("steps")
                if isinstance(raw_steps, list):
                    for item in raw_steps:
                        if isinstance(item, dict) and item.get("type") == "run" and item.get("tick"):
                            tick_seconds = max(1, int(item["tick"]))
                            break
        except Exception:
            pass

    step_meta_path = run_dir / SOCIETY_STEP_JSON
    step_meta = _read_json_file(step_meta_path)
    current_raw = str(step_meta.get("current_time") or "").strip() or None
    step_tick_override = int(step_meta.get("current_tick_seconds") or 0)
    if step_tick_override > 0:
        tick_seconds = step_tick_override
    tick_mode = str(step_meta.get("tick_mode") or "fixed")

    tick_started_dt: datetime | None = None
    if step_meta_path.is_file():
        try:
            tick_started_dt = datetime.fromtimestamp(step_meta_path.stat().st_mtime, tz=UTC)
        except OSError:
            tick_started_dt = None
    if tick_started_dt is None:
        tick_started_dt = (
            _parse_iso_preserving_tz(run.started_at)
            or _parse_iso_preserving_tz(run.created_at)
            or datetime.now(UTC)
        )

    est_wall_sec = 45.0 if bool(run.pilot_mode) else 90.0
    started_dt_wall = _parse_iso_preserving_tz(run.started_at)
    if int(run.step_count or 0) >= 1 and started_dt_wall is not None:
        try:
            avg_wall = (
                tick_started_dt.astimezone(UTC) - started_dt_wall.astimezone(UTC)
            ).total_seconds() / max(1, int(run.step_count))
            if avg_wall > 5.0:
                est_wall_sec = max(25.0, min(240.0, round(avg_wall, 1)))
        except Exception:
            pass

    start_dt = _parse_iso_preserving_tz(start_raw)
    current_dt = _parse_iso_preserving_tz(current_raw)
    if current_dt is None and start_dt is not None:
        current_dt = start_dt + timedelta(seconds=max(0, int(run.step_count or 0)) * tick_seconds)
        current_raw = current_dt.isoformat()

    end_raw: str | None = None
    if start_dt is not None and int(run.total_steps or 0) > 0:
        end_raw = (start_dt + timedelta(seconds=int(run.total_steps) * tick_seconds)).isoformat()

    elapsed_seconds = max(0, int(run.step_count or 0) * tick_seconds)
    if start_dt is not None and current_dt is not None:
        elapsed_seconds = max(0, int(round((current_dt - start_dt).total_seconds())))
        day_index = max(1, (current_dt.date() - start_dt.date()).days + 1)
    else:
        day_index = (elapsed_seconds // 86400) + 1
    proj_sim_days = int(getattr(project, "sim_days", 1) or 1)
    total_sim_days = max(
        day_index,
        proj_sim_days,
        (
            max(1, ((int(run.total_steps) * tick_seconds - 1) // 86400) + 1)
            if int(run.total_steps or 0) > 0
            else 1
        ),
    )

    period_info = (
        _classify_sim_time_period(current_dt)
        if current_dt is not None
        else {
            "time_band": None,
            "time_band_label_vi": None,
            "period_vi": None,
            "is_daytime": None,
            "day_night_label_vi": None,
        }
    )

    return {
        "current_sim_time": current_raw,
        "start_sim_time": start_dt.isoformat() if start_dt is not None else start_raw,
        "end_sim_time": end_raw,
        "tick_seconds": tick_seconds,
        "tick_mode": tick_mode,
        "fractal_signal_reason": str(step_meta.get("fractal_signal_reason") or ""),
        "drainage_steps_executed": int(step_meta.get("drainage_steps_executed") or 0),
        "pending_drainage_items": (
            step_meta.get("pending_drainage_items")
            if isinstance(step_meta.get("pending_drainage_items"), dict)
            else {}
        ),
        "tick_history": (
            list(step_meta.get("tick_history") or [])[-20:]
            if isinstance(step_meta.get("tick_history"), list)
            else []
        ),
        "elapsed_seconds": elapsed_seconds,
        "tick_started_at": tick_started_dt.isoformat(),
        "estimated_tick_wall_seconds": est_wall_sec,
        "day_index": day_index,
        "total_sim_days": total_sim_days,
        **period_info,
    }


def _read_tail_jsonl_last(path: Path, max_bytes: int = 32768) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            lines = fh.read().decode("utf-8", errors="replace").splitlines()
        for ln in reversed(lines):
            s = ln.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    except OSError:
        return None
    return None


def _read_tail_jsonl_items(path: Path, limit: int = 4, max_bytes: int = 49152) -> list[dict[str, Any]]:
    if not path.is_file() or path.is_symlink():
        return []
    out: list[dict[str, Any]] = []
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            lines = fh.read().decode("utf-8", errors="replace").splitlines()
        for ln in reversed(lines):
            s = ln.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    out.append(obj)
                    if len(out) >= limit:
                        break
            except ValueError:
                continue
    except OSError:
        return []
    return list(reversed(out))


def _clean_live_snippet(raw: Any, limit: int = 180) -> str:
    txt = " ".join(str(raw or "").strip().split())
    if not txt:
        return ""
    for marker in ('({"status"', '{"status"', '{"observe_'):
        idx = txt.find(marker)
        if idx >= 18:
            txt = txt[:idx].rstrip(" :(,-")
            break
    return txt if len(txt) <= limit else txt[: limit - 1].rstrip() + "…"


def _read_agent_workspace_summary(run_dir: Path, agent_id: int) -> dict[str, Any]:
    """Read lightweight cognitive/workspace counters & latest G1-G4 mind state for one agent."""
    out: dict[str, Any] = {
        "episodes_count": 0,
        "todos_total": 0,
        "todos_completed": 0,
        "notes_count": 0,
        "identity_l0_traits": [],
        "identity_l1_summary": "",
        "inner_thought": None,
        "thought_source": None,
        "active_llm_role": None,
        "active_llm_model": None,
        "chosen_impulse": None,
        "emotion_tag": None,
        "patience_remaining": None,
        "contradiction_triggered": None,
        "behavioral_lane": None,
        "stress_history": [],
        "last_friction_reason": None,
        "attention_narrowed": False,
        "routine_disrupted": False,
        "routine_disruption_reason": None,
        "reflection_flash": None,
        "l2_currently": None,
        "l2_concerns": [],
        "recalled_memories": [],
    }
    agent_root = (run_dir / "agents" / f"agent_{int(agent_id):04d}").resolve()
    try:
        agent_root.relative_to(run_dir.resolve())
    except ValueError:
        return out
    if not agent_root.is_dir() or agent_root.is_symlink():
        return out

    aj_path = agent_root / "AGENT.json"
    if aj_path.is_file() and not aj_path.is_symlink():
        aj = _read_json_file(aj_path)
        prof = aj.get("profile") if isinstance(aj.get("profile"), dict) else {}
        spec = prof.get("identity_spec") if isinstance(prof.get("identity_spec"), dict) else {}
        l0 = spec.get("l0") if isinstance(spec.get("l0"), dict) else {}
        raw_traits = l0.get("core_traits") or spec.get("innate_traits") or spec.get("innate") or []
        if isinstance(raw_traits, list):
            out["identity_l0_traits"] = [str(x).strip() for x in raw_traits if str(x).strip()][:5]
        l1 = spec.get("l1") if isinstance(spec.get("l1"), dict) else {}
        out["identity_l1_summary"] = _clean_live_snippet(
            l1.get("life_texture") or spec.get("learned_background") or prof.get("description") or "",
            200,
        )

    ep_path = agent_root / "memory" / "episodes.jsonl"
    last_eps: list[dict[str, Any]] = []
    if ep_path.is_file() and not ep_path.is_symlink():
        try:
            raw_ep = ep_path.read_bytes()[: 2 * 1024 * 1024].decode("utf-8", errors="replace")
            ep_lines = [ln for ln in raw_ep.splitlines() if ln.strip()]
            out["episodes_count"] = len(ep_lines)
            for ln in ep_lines[-4:]:
                try:
                    ep_obj = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(ep_obj, dict):
                    last_eps.append(
                        {
                            "id": str(ep_obj.get("id") or ""),
                            "type": str(ep_obj.get("type") or "observation"),
                            "source": str(ep_obj.get("source") or ""),
                            "importance": ep_obj.get("importance"),
                            "text": _clean_live_snippet(ep_obj.get("text"), 180),
                        }
                    )
        except OSError:
            pass

    todo_path = agent_root / "TODO.json"
    if todo_path.is_file() and not todo_path.is_symlink():
        try:
            raw_todo = todo_path.read_bytes()[: 512 * 1024].decode("utf-8", errors="replace")
            todo_data = json.loads(raw_todo)
            raw_todos = todo_data.get("todos") if isinstance(todo_data, dict) else None
            if isinstance(raw_todos, list):
                valid_todos = [t for t in raw_todos if isinstance(t, dict)]
                out["todos_total"] = len(valid_todos)
                out["todos_completed"] = sum(
                    1
                    for t in valid_todos
                    if str(t.get("status") or "").strip().lower() in {"completed", "done"}
                )
        except (OSError, ValueError):
            pass

    notes_dir = agent_root / "notes"
    if notes_dir.is_dir() and not notes_dir.is_symlink():
        note_exts = {".md", ".txt", ".json", ".yaml", ".yml", ""}
        count = 0
        try:
            for fp in notes_dir.rglob("*"):
                if count >= 50:
                    break
                if fp.is_symlink() or not fp.is_file():
                    continue
                if fp.suffix.lower() in note_exts:
                    count += 1
        except OSError:
            pass
        out["notes_count"] = count

    # Lightweight G1-G4 mind state
    l2_path = agent_root / "state" / "identity_l2.json"
    if l2_path.is_file() and not l2_path.is_symlink():
        l2 = _read_json_file(l2_path)
        if l2:
            out["l2_currently"] = _clean_live_snippet(l2.get("currently"), 200) or None
            out["l2_concerns"] = [
                _clean_live_snippet(c, 120)
                for c in (l2.get("active_concerns") or [])[:3]
                if str(c).strip()
            ]

    pulse = _read_tail_jsonl_last(agent_root / "state" / "mind_pulses.jsonl")
    att_last = _read_tail_jsonl_last(agent_root / "state" / "attention_events.jsonl")
    dis_last = _read_tail_jsonl_last(agent_root / "state" / "routine_disruptions.jsonl")
    ref_items = _read_tail_jsonl_items(agent_root / "memory" / "reflections.jsonl", limit=3)
    hs_file = _read_json_file(agent_root / "state" / "human_state.json")
    if isinstance(hs_file, dict):
        raw_hist = hs_file.get("stress_history")
        if isinstance(raw_hist, list) and raw_hist:
            out["stress_history"] = [pt for pt in raw_hist[-16:] if isinstance(pt, dict)]
        if hs_file.get("last_friction_reason"):
            out["last_friction_reason"] = _clean_live_snippet(
                hs_file.get("last_friction_reason"), 160
            ) or None

    if att_last and bool(att_last.get("attention_narrowed")):
        out["attention_narrowed"] = True
    if dis_last and bool(dis_last.get("disrupted")):
        out["routine_disrupted"] = True
        out["routine_disruption_reason"] = _clean_live_snippet(
            dis_last.get("reason_vi") or dis_last.get("trigger") or "", 180
        ) or None

    if ref_items:
        best_rf = max(ref_items, key=lambda r: (int(r.get("depth") or 1), str(r.get("sim_time") or "")))
        out["reflection_flash"] = {
            "id": str(best_rf.get("id") or ""),
            "depth": int(best_rf.get("depth") or 1),
            "kind": str(best_rf.get("kind") or ""),
            "text": _clean_live_snippet(best_rf.get("text"), 220),
            "evidence_refs": [str(x) for x in (best_rf.get("evidence_refs") or [])[:4]],
            "step_index": int(best_rf.get("step_index") or 0) or None,
        }

    if pulse:
        stance_txt = _clean_live_snippet(pulse.get("behavioral_stance"), 220)
        if stance_txt:
            out["inner_thought"] = stance_txt
            out["thought_source"] = "gpu_stance"
        out["active_llm_role"] = str(pulse.get("llm_role") or "") or None
        out["active_llm_model"] = str(pulse.get("llm_model") or "") or None
        out["chosen_impulse"] = str(pulse.get("chosen_impulse") or "") or None
        out["emotion_tag"] = str(pulse.get("emotion_tag") or "") or None
        if pulse.get("patience_remaining") is not None:
            try:
                out["patience_remaining"] = float(pulse["patience_remaining"])
            except (TypeError, ValueError):
                pass
        if pulse.get("contradiction_triggered"):
            out["contradiction_triggered"] = _clean_live_snippet(
                pulse.get("contradiction_triggered"), 180
            ) or None
        out["behavioral_lane"] = str(pulse.get("behavioral_lane") or "") or None
        if pulse.get("attention_narrowed"):
            out["attention_narrowed"] = True
        if pulse.get("routine_disrupted"):
            out["routine_disrupted"] = True
            if pulse.get("routine_disruption_reason"):
                out["routine_disruption_reason"] = _clean_live_snippet(
                    pulse.get("routine_disruption_reason"), 180
                )
        if isinstance(pulse.get("recalled_memories"), list) and pulse["recalled_memories"]:
            out["recalled_memories"] = pulse["recalled_memories"][:4]

    if not out["recalled_memories"] and last_eps:
        out["recalled_memories"] = last_eps
    if not out["inner_thought"]:
        if out["reflection_flash"] and out["reflection_flash"].get("text"):
            out["inner_thought"] = out["reflection_flash"]["text"]
            out["thought_source"] = "reflection"
        elif last_eps and last_eps[-1].get("text"):
            out["inner_thought"] = last_eps[-1]["text"]
            out["thought_source"] = "whisper" if last_eps[-1].get("source") == "whisper_intervention" else "episode"

    return out


def _build_live_scientific_truth(
    run_dir: Path,
    llm_raw: dict[str, Any],
    latest_whisper_by_agent: dict[int, dict[str, Any]],
    whispers_total: int,
) -> dict[str, Any]:
    audit_obj = _read_json_file(run_dir / "scientific_audit_g3.json")
    dmr = audit_obj.get("dual_model_routing") if isinstance(audit_obj.get("dual_model_routing"), dict) else {}
    da = audit_obj.get("distortion_audit") if isinstance(audit_obj.get("distortion_audit"), dict) else {}
    sd = audit_obj.get("say_do_gap") if isinstance(audit_obj.get("say_do_gap"), dict) else {}

    m_by_role = dmr.get("models_by_role") if isinstance(dmr.get("models_by_role"), dict) else {}
    cpu_models = sorted(str(k) for k in (m_by_role.get("default") or {}).keys() if k)
    gpu_models = sorted(str(k) for k in (m_by_role.get("behavior") or {}).keys() if k)
    if not cpu_models and not gpu_models and isinstance(llm_raw, dict):
        by_model = llm_raw.get("by_model") if isinstance(llm_raw.get("by_model"), dict) else {}
        cpu_models = sorted(str(k) for k in by_model.keys() if k)

    say_do_gaps = sum(
        1
        for p in (sd.get("pairs") or [])
        if isinstance(p, dict) and str(p.get("status") or "").upper() in {"CONTEXTUAL_FRICTION", "EMPTY_PROMISE"}
    )
    return {
        "calibration_label": str(audit_obj.get("calibration_label") or "UNVERIFIED_EXPLORATORY"),
        "calibration_disclaimer": str(
            audit_obj.get("calibration_disclaimer") or "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"
        ),
        "dual_model_active": bool(dmr.get("dual_model_active") or gpu_models),
        "cpu_models": cpu_models,
        "gpu_models": gpu_models,
        "default_spans": int(dmr.get("default_spans") or 0),
        "behavior_spans": int(dmr.get("behavior_spans") or 0),
        "distortion_score": float(da["overall_distortion_score"]) if da.get("overall_distortion_score") is not None else None,
        "distortion_critical_count": int(da["critical_count"]) if da.get("critical_count") is not None else None,
        "say_do_adherence_rate": float(sd["behavioral_adherence_rate"]) if sd.get("behavioral_adherence_rate") is not None else None,
        "say_do_gap_count": say_do_gaps,
        "whispers_count": whispers_total,
        "whispers_agents_count": len(latest_whisper_by_agent),
    }


@router.get("/projects/{project_id}/runs/{run_id}/map-image")
async def get_run_map_image(project_id: str, run_id: str):
    """Phục vụ ảnh 2D snapshot của chính Run (bảo toàn lịch sử bất biến, fallback dự án cho Run cũ)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, _run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        snap = _read_json_file(run_dir / "init" / "digital_map_snapshot.json")
        snap_fname = str(snap.get("snapshot_image_filename") or "").strip()
        if snap_fname:
            snap_path = resolve_under_root(run_dir, "init", Path(snap_fname).name)
            if snap_path.is_file():
                return FileResponse(
                    snap_path,
                    headers={
                        "X-Content-Type-Options": "nosniff",
                        "Cache-Control": "private, max-age=3600",
                    },
                )
        if proj.zone_map_image_rel:
            img_path = resolve_urban_sim_map_image(ws, proj.zone_map_image_rel)
            if img_path.is_file():
                return FileResponse(
                    img_path,
                    headers={"X-Content-Type-Options": "nosniff"},
                )
        raise HTTPException(status_code=404, detail="Run này không có ảnh mặt bằng 2D.")


@router.get("/projects/{project_id}/runs/{run_id}/state")
async def get_run_state(
    project_id: str,
    run_id: str,
    since_seq: int | None = Query(None, ge=0),
):
    """Trạng thái tổng hợp thời gian thực của Run (Snapshot Bản đồ Số + Live Movement Overlay + KPIs + Delta Incremental)."""
    delta_incremental = since_seq is not None and since_seq > 0
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    mgr = get_lifecycle_manager()
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        mgr._sync_run_metrics(session, run)
        if session.is_modified(run):
            session.commit()
            session.refresh(run)

        personas = (
            []
            if delta_incremental
            else list(
                session.exec(
                    select(UrbanSimPersona)
                    .where(UrbanSimPersona.project_id == project_id)
                    .order_by(UrbanSimPersona.agent_id)
                ).all()
            )
        )
        sim_clock = _extract_run_sim_clock(run_dir, proj, run)
        run_payload = _serialize_run(run)
        run_payload["execution_phase"] = derive_execution_phase(
            run_dir, run.status, int(run.step_count), int(run.total_steps)
        )
        run_payload["current_sim_time"] = sim_clock.get("current_sim_time")

        snap = _read_json_file(run_dir / "init" / "digital_map_snapshot.json")
        has_snapshot = isinstance(snap, dict) and isinstance(snap.get("zones"), list)
        if has_snapshot:
            db_zones_for_stamps = session.exec(
                select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
            ).all()
            stamp_by_zkey = {
                dz.zone_key: {"id": dz.id, **_zone_stamp_fields(project_id, dz)}
                for dz in db_zones_for_stamps
            }
            zones_source: list[dict[str, Any]] = []
            for raw_z in snap.get("zones", []):
                if not isinstance(raw_z, dict):
                    continue
                zc = dict(raw_z)
                st_fields = stamp_by_zkey.get(str(zc.get("zone_key") or ""))
                if st_fields:
                    zc.update(st_fields)
                zones_source.append(zc)
            checkpoints_source: list[dict[str, Any]] = (
                []
                if delta_incremental
                else [dict(cp) for cp in (snap.get("checkpoints") or []) if isinstance(cp, dict)]
            )
            snap_fname = str(snap.get("snapshot_image_filename") or "").strip()
            has_map_img = bool(
                snap_fname and (run_dir / "init" / Path(snap_fname).name).is_file()
            )
            map_version = int(snap.get("map_image_version") or 0)
            digital_map_meta = {
                "has_digital_map": bool(snap.get("has_digital_map")),
                "map_prompt": str(snap.get("map_prompt") or ""),
                "map_width": snap.get("map_width"),
                "map_height": snap.get("map_height"),
                "map_aspect_ratio": float(snap.get("map_aspect_ratio") or 1.6),
                "map_width_m": float(
                    snap.get("map_width_m")
                    or getattr(proj, "map_width_m", None)
                    or 300.0
                ),
                "map_width_m_is_default": (
                    snap.get("map_width_m") in (None, 300.0)
                    and getattr(proj, "map_width_m", None) in (None, 300.0)
                ),
                "map_image_version": map_version,
                "has_map_image": has_map_img,
                "image_url": (
                    f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/map-image?v={map_version}"
                    if has_map_img
                    else None
                ),
            }
        else:
            db_zones = session.exec(
                select(UrbanSimZone)
                .where(UrbanSimZone.project_id == project_id)
                .order_by(UrbanSimZone.sort_order)
            ).all()
            db_cps = (
                []
                if delta_incremental
                else session.exec(
                    select(UrbanSimCheckpoint)
                    .where(UrbanSimCheckpoint.project_id == project_id)
                    .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.name)  # type: ignore[arg-type]
                ).all()
            )
            zones_source = [
                {
                    "id": z.id,
                    "zone_key": z.zone_key,
                    "name": z.name,
                    "zone_type": z.zone_type,
                    "description": z.description,
                    "center_x_pct": getattr(z, "center_x_pct", None),
                    "center_y_pct": getattr(z, "center_y_pct", None),
                    "polygon_points": parse_polygon_json(getattr(z, "polygon_points_json", None)),
                    "fill_color": getattr(z, "fill_color", None),
                    **_zone_stamp_fields(project_id, z),
                }
                for z in db_zones
            ]
            checkpoints_source = [
                {
                    "id": cp.id,
                    "checkpoint_key": cp.checkpoint_key,
                    "name": cp.name,
                    "x_pct": round(float(cp.x_pct), 2),
                    "y_pct": round(float(cp.y_pct), 2),
                    "icon_emoji": cp.icon_emoji or "📍",
                    "description_md": cp.description_md or "",
                    "zone_key": cp.zone_key,
                    "category": cp.category or "general",
                }
                for cp in db_cps
            ]
            has_map_img = bool(proj.zone_map_image_rel)
            map_version = int(getattr(proj, "map_image_version", 0) or 0)
            digital_map_meta = {
                "has_digital_map": has_map_img or any(bool(z.get("polygon_points")) for z in zones_source),
                "map_prompt": getattr(proj, "map_prompt", None) or "",
                "map_width": getattr(proj, "map_width", None),
                "map_height": getattr(proj, "map_height", None),
                "map_aspect_ratio": float(getattr(proj, "map_aspect_ratio", None) or 1.6),
                "map_width_m": float(getattr(proj, "map_width_m", None) or 300.0),
                "map_width_m_is_default": getattr(proj, "map_width_m", None) in (None, 300.0),
                "map_image_version": map_version,
                "has_map_image": has_map_img,
                "image_url": (
                    f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/map-image?v={map_version}"
                    if has_map_img
                    else None
                ),
            }

        atlas_cfg = session.get(UrbanSimAtlasConfig, project_id)
        web_profile = resolve_project_web_app_profile(proj, atlas_cfg)
        proj_meta = {
            "id": proj.id,
            "name": proj.name,
            "web_app_name": web_profile.app_name,
            "web_app_enabled": bool(web_profile.enabled),
            "has_zone_map_image": digital_map_meta["has_map_image"],
            "has_digital_map": digital_map_meta["has_digital_map"],
            "max_cost_usd_per_run": float(proj.max_cost_usd_per_run),
        }

    env_states = load_registered_env_states(run_dir)
    comm_state = env_states.get("UrbanCommAndIncidentEnv") or _read_json_file(
        run_dir / "env" / "UrbanCommAndIncidentEnv" / "state" / "ENV_STATE.json"
    )
    web_state = (
        env_states.get("WebAppBrowserEnv")
        or _read_json_file(run_dir / "env" / "WebAppBrowserEnv" / "state" / "ENV_STATE.json")
        or env_states.get("DemegoWebPortalEnv")
        or _read_json_file(run_dir / "env" / "DemegoWebPortalEnv" / "state" / "ENV_STATE.json")
    )
    atlas_state = env_states.get("EvidenceAtlasSupportEnv") or _read_json_file(
        run_dir / "env" / "EvidenceAtlasSupportEnv" / "state" / "ENV_STATE.json"
    )
    human_state_env = env_states.get("HumanStateEnv") or _read_json_file(
        run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json"
    )
    human_states_map = (
        human_state_env.get("states")
        if isinstance(human_state_env.get("states"), dict)
        else {}
    )
    social_env_state = env_states.get("SocialFabricEnv") or _read_json_file(
        run_dir / "env" / "SocialFabricEnv" / "state" / "ENV_STATE.json"
    )
    household_env_state = env_states.get("HouseholdEconomyEnv") or _read_json_file(
        run_dir / "env" / "HouseholdEconomyEnv" / "state" / "ENV_STATE.json"
    )
    hh_by_id = (
        household_env_state.get("households")
        if isinstance(household_env_state.get("households"), dict)
        else {}
    )
    wallets_by_hh = (
        household_env_state.get("wallets")
        if isinstance(household_env_state.get("wallets"), dict)
        else {}
    )
    agent_to_hh = (
        household_env_state.get("agent_to_hh")
        if isinstance(household_env_state.get("agent_to_hh"), dict)
        else {}
    )
    persona_name_map = {int(p.agent_id): str(p.full_name) for p in personas}
    raw_rels_map = social_env_state.get("relationships") if isinstance(social_env_state.get("relationships"), dict) else {}
    trust_edges_all: list[dict[str, Any]] = []
    trust_values: list[float] = []
    broken_promises_total = 0
    for src_k, edges_list in raw_rels_map.items():
        if not isinstance(edges_list, list):
            continue
        try:
            src_id = int(src_k)
        except (TypeError, ValueError):
            continue
        for edge in edges_list:
            if not isinstance(edge, dict) or edge.get("target_agent_id") is None:
                continue
            dst_id = int(edge["target_agent_id"])
            t_score = float(edge.get("trust_score") if edge.get("trust_score") is not None else edge.get("strength", 0.5))
            warmth = float(edge.get("emotional_warmth") if edge.get("emotional_warmth") is not None else 0.0)
            bp_cnt = int(edge.get("broken_promise_count") or 0)
            inter_cnt = int(edge.get("interaction_count") or 0)
            trust_values.append(t_score)
            broken_promises_total += bp_cnt
            trust_edges_all.append(
                {
                    "src_id": src_id,
                    "src_name": persona_name_map.get(src_id, f"#{src_id}"),
                    "dst_id": dst_id,
                    "dst_name": persona_name_map.get(dst_id, f"#{dst_id}"),
                    "relation": str(edge.get("relation") or "acquaintance"),
                    "trust_score": round(t_score, 3),
                    "emotional_warmth": round(warmth, 3),
                    "broken_promise_count": bp_cnt,
                    "interaction_count": inter_cnt,
                    "last_sentiment": str(edge.get("last_sentiment") or "neutral"),
                }
            )
    trust_edges_all.sort(
        key=lambda e: (
            -int(e["broken_promise_count"]),
            -int(e["interaction_count"]),
            -float(e["trust_score"]),
        )
    )

    raw_info_items = social_env_state.get("info_items") if isinstance(social_env_state.get("info_items"), dict) else {}
    chains_by_root: dict[str, list[dict[str, Any]]] = {}
    for item in raw_info_items.values():
        if not isinstance(item, dict):
            continue
        rid = str(item.get("root_item_id") or item.get("item_id") or "")
        if rid:
            chains_by_root.setdefault(rid, []).append(item)
    rumor_traces: list[dict[str, Any]] = []
    for rid, hops in chains_by_root.items():
        if not any(int(h.get("hop_count") or 0) >= 1 for h in hops):
            continue
        hops_sorted = sorted(hops, key=lambda h: (int(h.get("hop_count") or 0), str(h.get("item_id") or "")))
        max_drift = max(float(h.get("drift_score") or 0.0) for h in hops_sorted)
        rumor_traces.append(
            {
                "root_item_id": rid,
                "topic": str(hops_sorted[0].get("topic") or "Tin tức nội khu"),
                "original_content": str(hops_sorted[0].get("original_content") or hops_sorted[0].get("content") or "")[:220],
                "max_hop": max(int(h.get("hop_count") or 0) for h in hops_sorted),
                "max_drift_score": round(max_drift, 3),
                "hops": [
                    {
                        "item_id": str(h.get("item_id") or ""),
                        "hop_count": int(h.get("hop_count") or 0),
                        "channel": str(h.get("source_channel") or ""),
                        "content": str(h.get("content") or "")[:220],
                        "credibility": round(float(h.get("credibility") or 0.8), 3),
                        "drift_score": round(float(h.get("drift_score") or 0.0), 3),
                        "drift_markers": list(h.get("drift_markers") or []),
                    }
                    for h in hops_sorted[:8]
                ],
            }
        )
    rumor_traces.sort(key=lambda t: (-float(t["max_drift_score"]), -int(t["max_hop"])))

    social_summary = {
        "total_information_items": len(raw_info_items),
        "total_group_posts": sum(len(v) for v in (social_env_state.get("group_posts") or {}).values() if isinstance(v, list)) if isinstance(social_env_state.get("group_posts"), dict) else 0,
        "total_direct_social_messages": sum(len(v) for v in (social_env_state.get("direct_messages") or {}).values() if isinstance(v, list)) if isinstance(social_env_state.get("direct_messages"), dict) else 0,
        "total_households": len(hh_by_id),
        "evacuating_households": sum(1 for h in hh_by_id.values() if isinstance(h, dict) and h.get("evacuation_status") == "EVACUATING"),
        "avg_trust_score": round(sum(trust_values) / len(trust_values), 3) if trust_values else 0.0,
        "broken_promises_total": int(broken_promises_total),
        "rumor_drift_count": int(social_env_state.get("rumor_drift_count") or 0),
        "mundane_chats_count": int(social_env_state.get("mundane_chats_count") or 0),
        "emotional_contagion_events": int(social_env_state.get("emotional_contagion_count") or 0),
        "trust_edges": trust_edges_all[:30],
        "rumor_traces": rumor_traces[:8],
    }
    llm_raw = _read_json_file(run_dir / LLM_STATS_JSON)
    cost_info = compute_run_cost(llm_raw)

    agent_zones = comm_state.get("agent_zones") or {}
    agent_positions = comm_state.get("agent_positions") or {}
    spatial_active_segments = (
        (comm_state.get("spatial_engine") or {}).get("active_segments")
        if isinstance(comm_state.get("spatial_engine"), dict)
        else {}
    ) or {}
    last_move_seq = int(comm_state.get("last_move_event_seq") or 0)
    mailboxes = comm_state.get("mailboxes") if isinstance(comm_state.get("mailboxes"), dict) else {}
    incidents_map = comm_state.get("incidents") or {}
    incidents = sorted(
        [v for v in incidents_map.values() if isinstance(v, dict)],
        key=lambda x: str(x.get("incident_id") or ""),
        reverse=True,
    )
    last_urls = web_state.get("last_urls") or {}
    actions_cnt = web_state.get("actions_count") or {}
    blocked_cnt = web_state.get("blocked_count") or {}
    bot_sessions = atlas_state.get("bot_sessions") or {}
    asks_cnt = atlas_state.get("total_asks_by_agent") or {}

    # Compute zone centers deterministically for fallback when zone lacks center_x/center_y
    z_centers: dict[str, tuple[float, float]] = {}
    z_cols = max(1, math.ceil(math.sqrt(max(1, len(zones_source)))))
    for z_idx, z_item in enumerate(zones_source):
        zkey = str(z_item.get("zone_key") or "")
        zx = z_item.get("center_x_pct")
        zy = z_item.get("center_y_pct")
        poly = z_item.get("polygon_points")
        if (zx is None or zy is None) and isinstance(poly, list) and len(poly) >= 3:
            try:
                pts = [(float(pt[0]), float(pt[1])) for pt in poly]
                zx = sum(pt[0] for pt in pts) / len(pts)
                zy = sum(pt[1] for pt in pts) / len(pts)
            except (TypeError, ValueError, IndexError):
                zx, zy = None, None
        if zx is None or zy is None:
            ri, ci = divmod(z_idx, z_cols)
            zx = 14.0 + (ci + 0.5) * (72.0 / z_cols)
            zy = 16.0 + (ri + 0.5) * (68.0 / max(1, math.ceil(len(zones_source) / z_cols)))
        zx_r = round(float(zx), 2)
        zy_r = round(float(zy), 2)
        z_item["center_x_pct"] = zx_r
        z_item["center_y_pct"] = zy_r
        if zkey:
            z_centers[zkey] = (zx_r, zy_r)

    events_path = run_dir / "urban_events.jsonl"
    idx_snap = GLOBAL_EVENTS_INDEX.snapshot(
        events_path,
        z_centers=z_centers,
        last_move_seq=last_move_seq,
    )
    stream_counts = {s: int(idx_snap["stream_counts"].get(s, 0)) for s in STANDARD_STREAMS}
    for k_st, v_st in idx_snap["stream_counts"].items():
        if k_st not in stream_counts:
            stream_counts[k_st] = int(v_st)
    latest_seq = int(idx_snap["latest_seq"])
    per_agent_events = idx_snap["per_agent_events"]
    agent_trails = idx_snap["agent_trails"]
    recent_movements = idx_snap["recent_movements"]
    recent_comm_arcs = idx_snap.get("recent_comm_arcs") or []
    live_move_overlay = idx_snap["live_move_overlay"]
    agent_last_seq = idx_snap["agent_last_seq"]

    from agentsociety2.society.whisper import list_whisper_events

    whispers_all = list_whisper_events(run_dir)
    latest_whisper_by_agent: dict[int, dict[str, Any]] = {}
    for w_rec in whispers_all:
        if isinstance(w_rec, dict) and w_rec.get("agent_id") is not None:
            latest_whisper_by_agent[int(w_rec["agent_id"])] = {
                "whisper_id": str(w_rec.get("whisper_id") or ""),
                "thought": str(w_rec.get("thought") or "")[:240],
                "branch_label": w_rec.get("branch_label"),
                "poignancy": float(w_rec.get("poignancy") or 0.85),
                "step_count": int(w_rec.get("step_count") or 0),
            }
    scientific_truth = _build_live_scientific_truth(
        run_dir, llm_raw, latest_whisper_by_agent, len(whispers_all)
    )

    incidents_related_by_agent: dict[int, int] = {}
    incidents_open_by_agent: dict[int, int] = {}
    for inc in incidents:
        is_open = str(inc.get("status") or "").upper() != "RESOLVED"
        seen_aids: set[int] = set()
        for key in ("reporter_id", "assigned_to_id"):
            val = inc.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                seen_aids.add(val)
        for aid_val in seen_aids:
            incidents_related_by_agent[aid_val] = incidents_related_by_agent.get(aid_val, 0) + 1
            if is_open:
                incidents_open_by_agent[aid_val] = incidents_open_by_agent.get(aid_val, 0) + 1

    screenshots_dir = run_dir / "artifacts" / "screenshots"
    changed_aids = (
        {aid for aid, s_val in agent_last_seq.items() if s_val > since_seq}
        if since_seq is not None
        else set()
    )
    if delta_incremental:
        if changed_aids:
            with Session(engine) as s_delta:
                personas_for_snapshot = list(
                    s_delta.exec(
                        select(UrbanSimPersona)
                        .where(
                            UrbanSimPersona.project_id == project_id,
                            col(UrbanSimPersona.agent_id).in_(sorted(changed_aids)),
                        )
                        .order_by(UrbanSimPersona.agent_id)
                    ).all()
                )
        else:
            personas_for_snapshot = []
    else:
        personas_for_snapshot = personas
    standby_act_raw = _read_json_file(run_dir / "state" / "standby_activations.json")
    standby_agents_state: dict[str, dict[str, Any]] = (
        dict(standby_act_raw.get("agents") or {})
        if isinstance(standby_act_raw, dict) and isinstance(standby_act_raw.get("agents"), dict)
        else {}
    )
    agent_statuses: list[dict[str, Any]] = []
    for p in personas_for_snapshot:
        aid_int = int(p.agent_id)
        aid_str = str(aid_int)
        latest_shot = screenshots_dir / f"agent_{aid_str}_latest.jpg"
        latest_meta_path = screenshots_dir / f"agent_{aid_str}_latest.meta.json"
        meta_details: dict[str, Any] = {}
        if latest_meta_path.is_file():
            loaded_meta = _read_json_file(latest_meta_path)
            if isinstance(loaded_meta, dict) and loaded_meta.get("latest_image_status"):
                meta_details["capture_status"] = loaded_meta.get("latest_image_status")
            elif isinstance(loaded_meta, dict) and loaded_meta.get("capture_status"):
                meta_details["capture_status"] = loaded_meta.get("capture_status")
        latest_status, latest_bytes = classify_screenshot_file(
            screenshots_dir,
            latest_shot.name if latest_shot.is_file() else None,
            meta_details,
        )

        ev_stats = per_agent_events.get(aid_int) or {}
        web_cnt = int(actions_cnt.get(aid_str) or 0) or int(ev_stats.get("web_events") or 0)
        atlas_cnt = int(asks_cnt.get(aid_str) or 0) or int(ev_stats.get("atlas_events") or 0)
        comm_cnt = int(ev_stats.get("comm_events") or 0)
        inc_action_cnt = int(ev_stats.get("incident_events") or 0)
        total_actions_cnt = web_cnt + atlas_cnt + comm_cnt + inc_action_cnt

        raw_inbox = mailboxes.get(aid_str)
        inbox_msgs = [m for m in raw_inbox if isinstance(m, dict)] if isinstance(raw_inbox, list) else []
        unread_cnt = sum(1 for m in inbox_msgs if not m.get("read"))
        ws_summary = _read_agent_workspace_summary(run_dir, aid_int)
        last_ev = ev_stats.get("last_event") if isinstance(ev_stats.get("last_event"), dict) else {}

        pos_state = agent_positions.get(aid_str) if isinstance(agent_positions.get(aid_str), dict) else {}
        cur_zone = str(agent_zones.get(aid_str) or p.home_zone)
        fb_x, fb_y = z_centers.get(cur_zone, (50.0, 50.0))
        cur_x = round(float(pos_state.get("x_pct")), 2) if pos_state.get("x_pct") is not None else fb_x
        cur_y = round(float(pos_state.get("y_pct")), 2) if pos_state.get("y_pct") is not None else fb_y
        cur_cp_key = pos_state.get("checkpoint_key")
        cur_cp_name = pos_state.get("checkpoint_name")
        cur_activity = str(pos_state.get("activity") or "")
        mv_status = str(pos_state.get("movement_status") or "idle")

        active_seg = (
            dict(spatial_active_segments[aid_str])
            if isinstance(spatial_active_segments.get(aid_str), dict)
            else None
        )

        # Live mid-tick overlay from urban_events.jsonl (events strictly newer than last_move_event_seq)
        if aid_int in live_move_overlay:
            _, ov = live_move_overlay[aid_int]
            if ov.get("zone_key"):
                cur_zone = str(ov["zone_key"])
            cur_x = float(ov["x_pct"])
            cur_y = float(ov["y_pct"])
            cur_cp_key = ov.get("checkpoint_key")
            cur_cp_name = ov.get("checkpoint_name")
            cur_activity = str(ov.get("activity") or "")
            mv_status = str(ov.get("movement_status") or "moving")
            if isinstance(ov.get("polyline"), list) and len(ov["polyline"]) >= 2:
                active_seg = {
                    "polyline": ov["polyline"],
                    "depart_sim": ov.get("depart_sim"),
                    "arrive_sim": ov.get("arrive_sim"),
                    "eta_seconds": ov.get("eta_seconds"),
                    "distance_m": ov.get("distance_m"),
                    "speed_mps": ov.get("speed_mps"),
                    "purpose": ov.get("purpose"),
                    "destination_zone": ov.get("zone_key"),
                    "destination_checkpoint_key": ov.get("checkpoint_key"),
                    "destination_checkpoint_name": ov.get("checkpoint_name"),
                    "in_transit": bool(ov.get("in_transit", False)),
                }

        trail_list = list(agent_trails.get(aid_int) or [])
        raw_hs = human_states_map.get(aid_str)
        hs_snapshot = dict(raw_hs) if isinstance(raw_hs, dict) else None
        if hs_snapshot is not None:
            env_hist = (
                (human_state_env.get("stress_history") or {}).get(aid_str)
                if isinstance(human_state_env, dict) and isinstance(human_state_env.get("stress_history"), dict)
                else None
            )
            hs_snapshot["stress_history"] = (
                [pt for pt in env_hist[-16:] if isinstance(pt, dict)]
                if isinstance(env_hist, list) and env_hist
                else ws_summary["stress_history"]
            )
            if not hs_snapshot.get("last_friction_reason") and ws_summary["last_friction_reason"]:
                hs_snapshot["last_friction_reason"] = ws_summary["last_friction_reason"]
        life_state_val = str((hs_snapshot or {}).get("life_state") or "ACTIVE")
        if life_state_val == "DECEASED":
            life_state_val = "HOSPITALIZED"

        hh_id_val = agent_to_hh.get(aid_str)
        hh_obj = hh_by_id.get(hh_id_val) if hh_id_val else None
        hh_wallet = wallets_by_hh.get(hh_id_val) if hh_id_val else None

        agent_statuses.append(
            {
                "agent_id": p.agent_id,
                "full_name": p.full_name,
                "role_code": p.role_code,
                "role_title": p.role_title,
                "department": p.department,
                "group_type": p.group_type,
                "avatar_icon": (getattr(p, "avatar_icon", None) or "").strip()
                or resolve_default_persona_icon(p.role_code, p.group_type, p.full_name),
                "software_access_enabled": bool(p.software_access_enabled),
                "current_zone": cur_zone,
                "current_x_pct": cur_x,
                "current_y_pct": cur_y,
                "current_checkpoint_key": cur_cp_key,
                "current_checkpoint_name": cur_cp_name,
                "current_activity": cur_activity,
                "movement_status": mv_status,
                "life_state": life_state_val,
                "human_state": hs_snapshot,
                "household_id": hh_id_val,
                "dependents_count": len(hh_obj.get("dependents") or []) if isinstance(hh_obj, dict) else 0,
                "wallet_balance_vnd": hh_wallet.get("balance_vnd") if isinstance(hh_wallet, dict) else None,
                "evacuation_status": hh_obj.get("evacuation_status") if isinstance(hh_obj, dict) else None,
                "active_segment": active_seg,
                "recent_trail": trail_list,
                "current_url": str(last_urls.get(aid_str) or ""),
                "web_actions_count": web_cnt,
                "blocked_actions_count": int(blocked_cnt.get(aid_str) or 0),
                "atlas_asks_count": atlas_cnt,
                "bot_session_id": bot_sessions.get(aid_str),
                "latest_screenshot": latest_shot.name if latest_shot.is_file() else None,
                "latest_screenshot_status": latest_status,
                "latest_screenshot_bytes": latest_bytes,
                "total_actions_count": total_actions_cnt,
                "comm_actions_count": comm_cnt,
                "incident_actions_count": inc_action_cnt,
                "web_failed_count": int(ev_stats.get("web_fail") or 0),
                "atlas_failed_count": int(ev_stats.get("atlas_fail") or 0),
                "unread_messages_count": unread_cnt,
                "received_messages_count": len(inbox_msgs),
                "incidents_related_count": incidents_related_by_agent.get(aid_int, 0),
                "incidents_open_count": incidents_open_by_agent.get(aid_int, 0),
                "episodes_count": ws_summary["episodes_count"],
                "todos_total": ws_summary["todos_total"],
                "todos_completed": ws_summary["todos_completed"],
                "notes_count": ws_summary["notes_count"],
                "identity_l0_traits": ws_summary["identity_l0_traits"],
                "identity_l1_summary": ws_summary["identity_l1_summary"],
                "inner_thought": (
                    latest_whisper_by_agent[aid_int]["thought"]
                    if (
                        not ws_summary["inner_thought"]
                        and aid_int in latest_whisper_by_agent
                    )
                    else ws_summary["inner_thought"]
                ),
                "thought_source": (
                    "whisper"
                    if (
                        not ws_summary["thought_source"]
                        and aid_int in latest_whisper_by_agent
                    )
                    else ws_summary["thought_source"]
                ),
                "active_llm_role": ws_summary["active_llm_role"],
                "active_llm_model": ws_summary["active_llm_model"],
                "chosen_impulse": ws_summary["chosen_impulse"],
                "emotion_tag": ws_summary["emotion_tag"],
                "patience_remaining": ws_summary["patience_remaining"],
                "contradiction_triggered": ws_summary["contradiction_triggered"],
                "behavioral_lane": ws_summary["behavioral_lane"],
                "attention_narrowed": ws_summary["attention_narrowed"],
                "routine_disrupted": ws_summary["routine_disrupted"],
                "routine_disruption_reason": ws_summary["routine_disruption_reason"],
                "reflection_flash": ws_summary["reflection_flash"],
                "whisper_flash": latest_whisper_by_agent.get(aid_int),
                "l2_currently": ws_summary["l2_currently"],
                "l2_concerns": ws_summary["l2_concerns"],
                "recalled_memories": ws_summary["recalled_memories"],
                "last_action": last_ev.get("action") or None,
                "last_action_stream": last_ev.get("stream") or None,
                "last_action_summary": last_ev.get("summary") or None,
                "last_action_sim_time": last_ev.get("sim_time") or None,
                "last_action_ok": last_ev.get("ok") if "ok" in last_ev else None,
                "activation_mode": getattr(p, "activation_mode", "always_active") or "always_active",
                "lifecycle_status": (
                    str((standby_agents_state.get(aid_str) or {}).get("status") or "DORMANT_STANDBY")
                    if (
                        str(getattr(p, "activation_mode", "always_active") or "").lower() == "standby_reserve"
                        or str(p.group_type or "").upper() == "EMERGENCY_STANDBY"
                    )
                    else "ACTIVE"
                ),
            }
        )

    non_dormant_statuses = [
        ag for ag in agent_statuses if str(ag.get("lifecycle_status") or "ACTIVE") != "DORMANT_STANDBY"
    ]
    standby_statuses = [
        ag
        for ag in agent_statuses
        if str(ag.get("activation_mode") or "") == "standby_reserve"
        or str(ag.get("group_type") or "").upper() == "EMERGENCY_STANDBY"
    ]
    active_total = int(run.active_agent_count or len(non_dormant_statuses) or len(personas))
    sim_clock["agents_completed_in_tick"] = (
        0
        if delta_incremental
        else min(
            active_total,
            sum(
                1
                for ag in non_dormant_statuses
                if int(ag.get("episodes_count") or 0) > int(run.step_count or 0)
            ),
        )
    )
    sim_clock["active_agent_count"] = active_total

    zone_cards: list[dict[str, Any]] = []
    checkpoint_cards: list[dict[str, Any]] = []
    if not delta_incremental:
        for z in zones_source:
            zkey = str(z.get("zone_key") or "")
            agents_here = [
                {
                    "agent_id": a["agent_id"],
                    "full_name": a["full_name"],
                    "role_title": a["role_title"],
                    "group_type": a["group_type"],
                }
                for a in non_dormant_statuses
                if a["current_zone"] == zkey
            ]
            open_inc_here = [
                inc
                for inc in incidents
                if inc.get("zone_key") == zkey and inc.get("status") != "RESOLVED"
            ]
            zone_cards.append(
                {
                    "id": z.get("id"),
                    "zone_key": zkey,
                    "name": z.get("name", zkey),
                    "zone_type": z.get("zone_type", "OTHER"),
                    "description": z.get("description", ""),
                    "center_x_pct": z.get("center_x_pct"),
                    "center_y_pct": z.get("center_y_pct"),
                    "polygon_points": z.get("polygon_points"),
                    "fill_color": z.get("fill_color"),
                    "stamp_image_url": z.get("stamp_image_url"),
                    "stamp_angle_urls": z.get("stamp_angle_urls"),
                    "stamp_scale": z.get("stamp_scale"),
                    "stamp_anchor_x": z.get("stamp_anchor_x"),
                    "stamp_anchor_y": z.get("stamp_anchor_y"),
                    "stamp_source": z.get("stamp_source"),
                    "stamp_model": z.get("stamp_model"),
                    "stamp_version": z.get("stamp_version"),
                    "model_3d_spec": z.get("model_3d_spec"),
                    "model_3d_glb_url": z.get("model_3d_glb_url"),
                    "model_3d_source": z.get("model_3d_source"),
                    "model_3d_model": z.get("model_3d_model"),
                    "model_3d_version": z.get("model_3d_version"),
                    "open_incident_count": len(open_inc_here),
                    "agents_here": agents_here,
                    "open_incidents": open_inc_here,
                }
            )

        for cp in checkpoints_source:
            cpkey = str(cp.get("checkpoint_key") or "")
            cp_agents = [
                {
                    "agent_id": a["agent_id"],
                    "full_name": a["full_name"],
                    "role_title": a["role_title"],
                    "group_type": a["group_type"],
                    "current_activity": a["current_activity"],
                    "movement_status": a["movement_status"],
                }
                for a in non_dormant_statuses
                if a.get("current_checkpoint_key") == cpkey
            ]
            checkpoint_cards.append(
                {
                    "id": cp.get("id"),
                    "checkpoint_key": cpkey,
                    "name": cp.get("name", cpkey),
                    "x_pct": cp.get("x_pct"),
                    "y_pct": cp.get("y_pct"),
                    "icon_emoji": cp.get("icon_emoji") or "📍",
                    "description_md": cp.get("description_md") or "",
                    "zone_key": cp.get("zone_key"),
                    "category": cp.get("category") or "general",
                    "agents_here": cp_agents,
                }
            )

    hazards_snap = _read_json_file(run_dir / "state" / "world_hazards.json")
    commands_list = list_event_commands(run_dir)
    world_events_payload = {
        "active_events": hazards_snap.get("active_events") or [],
        "zone_hazards": hazards_snap.get("zone_hazards") or {},
        "blocked_zones": hazards_snap.get("blocked_zones") or [],
        "closed_checkpoints": hazards_snap.get("closed_checkpoints") or [],
        "official_warnings": hazards_snap.get("official_warnings") or [],
        "overlap_capped_zones": hazards_snap.get("overlap_capped_zones") or [],
        "pending_commands": [c for c in commands_list if str(c.get("status") or "").upper() == "PENDING"],
        "applied_commands": [c for c in commands_list if str(c.get("status") or "").upper() == "APPLIED"],
    }

    physical_assets_snap = _read_json_file(run_dir / "state" / "physical_assets_state.json") or None

    standby_summary = {
        "total_standby": len(standby_statuses),
        "dormant_count": sum(1 for a in standby_statuses if a.get("lifecycle_status") == "DORMANT_STANDBY"),
        "dispatched_count": sum(1 for a in standby_statuses if a.get("lifecycle_status") == "DISPATCHED"),
        "on_scene_count": sum(1 for a in standby_statuses if a.get("lifecycle_status") == "ON_SCENE"),
        "standing_down_count": sum(1 for a in standby_statuses if a.get("lifecycle_status") == "STANDING_DOWN"),
    }

    if since_seq is not None:
        # Always include standby agents whose lifecycle_status is non-dormant so delta mode never misses dispatch transitions
        standby_active_aids = {
            int(a["agent_id"]) for a in standby_statuses if a.get("lifecycle_status") != "DORMANT_STANDBY"
        }
        delta_agents = (
            agent_statuses
            if delta_incremental
            else [a for a in agent_statuses if int(a["agent_id"]) in (changed_aids | standby_active_aids)]
        )
        delta_moves = [m for m in recent_movements if int(m.get("seq") or 0) > since_seq]
        return {
            "success": True,
            "delta_mode": True,
            "delta_since_seq": since_seq,
            "run": run_payload,
            "sim_clock": sim_clock,
            "cost": cost_info,
            "stream_counts": stream_counts,
            "latest_seq": latest_seq,
            "env_states": env_states,
            "social_summary": social_summary,
            "scientific_truth": scientific_truth,
            "world_events": world_events_payload,
            "physical_assets": physical_assets_snap,
            "standby_summary": standby_summary,
            "zones": [] if delta_incremental else zone_cards,
            "checkpoints": [] if delta_incremental else checkpoint_cards,
            "agent_statuses": delta_agents,
            "recent_movements": delta_moves,
            "recent_comm_arcs": recent_comm_arcs,
            "incidents": incidents,
        }

    return {
        "success": True,
        "delta_mode": False,
        "project": proj_meta,
        "digital_map": digital_map_meta,
        "run": run_payload,
        "sim_clock": sim_clock,
        "cost": cost_info,
        "stream_counts": stream_counts,
        "latest_seq": latest_seq,
        "env_states": env_states,
        "social_summary": social_summary,
        "scientific_truth": scientific_truth,
        "world_events": world_events_payload,
        "physical_assets": physical_assets_snap,
        "standby_summary": standby_summary,
        "zones": zone_cards,
        "checkpoints": checkpoint_cards,
        "agent_statuses": agent_statuses,
        "recent_movements": recent_movements,
        "recent_comm_arcs": recent_comm_arcs,
        "incidents": incidents,
    }


@router.get("/projects/{project_id}/runs/{run_id}/events")
async def get_run_events(
    project_id: str,
    run_id: str,
    since_seq: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    stream: str = Query("ALL"),
    agent_id: int | None = Query(None),
):
    """Đọc luồng sự kiện phân tách (COMM/WEB/ATLAS/INCIDENT) dạng incremental cursor `since_seq`."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)

    events_path = run_dir / "urban_events.jsonl"
    if not events_path.is_file():
        return {"success": True, "items": [], "latest_seq": since_seq, "has_more": False}

    stream_norm = stream.strip().upper()
    matched: list[dict[str, Any]] = []
    file_latest_seq = since_seq
    with open(events_path, "r", encoding="utf-8") as fh:
        for line in fh:
            raw = line.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            seq_val = int(ev.get("seq") or 0)
            if seq_val > file_latest_seq:
                file_latest_seq = seq_val
            if seq_val <= since_seq:
                continue
            if stream_norm and stream_norm != "ALL" and str(ev.get("stream") or "").upper() != stream_norm:
                continue
            if agent_id is not None and ev.get("agent_id") != agent_id:
                continue
            matched.append(ev)

    sliced = matched[:limit]
    has_more = len(matched) > limit
    returned_seq = int(sliced[-1]["seq"]) if sliced else file_latest_seq
    screenshots_dir = run_dir / "artifacts" / "screenshots"
    for ev in sliced:
        if str(ev.get("stream") or "").upper() == "WEB" and ev.get("screenshot_file"):
            st_status, st_bytes = classify_screenshot_file(
                screenshots_dir,
                ev.get("screenshot_file"),
                ev.get("details") if isinstance(ev.get("details"), dict) else None,
            )
            if st_status is not None:
                ev["screenshot_status"] = st_status
            if st_bytes is not None:
                ev["screenshot_bytes"] = st_bytes
    return {
        "success": True,
        "items": sliced,
        "latest_seq": returned_seq if has_more else file_latest_seq,
        "has_more": has_more,
    }


def _extract_atlas_qa_items(
    events_path: Path, agent_id: int | None = None
) -> list[dict[str, Any]]:
    """Đọc toàn bộ sự kiện luồng ATLAS từ ``urban_events.jsonl`` theo thứ tự ``seq`` tăng dần."""
    if not events_path.is_file():
        return []
    raw_events: list[dict[str, Any]] = []
    with open(events_path, "r", encoding="utf-8") as fh:
        for line in fh:
            raw = line.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if str(ev.get("stream") or "").upper() != "ATLAS":
                continue
            if agent_id is not None and ev.get("agent_id") != agent_id:
                continue
            raw_events.append(ev)

    raw_events.sort(key=lambda item: int(item.get("seq") or 0))
    items: list[dict[str, Any]] = []
    for idx, ev in enumerate(raw_events, start=1):
        details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
        ok = bool(ev.get("ok"))
        question = str(details.get("question") or ev.get("summary") or "").strip()
        answer_markdown = str(details.get("answer") or "") if ok else ""
        error_text = (
            ""
            if ok
            else str(details.get("error") or details.get("answer") or ev.get("summary") or "")
        )
        items.append(
            {
                "index": idx,
                "seq": int(ev.get("seq") or 0),
                "sim_time": ev.get("sim_time"),
                "wall_time": ev.get("wall_time"),
                "agent_id": ev.get("agent_id"),
                "agent_name": str(ev.get("agent_name") or ""),
                "role_title": str(ev.get("role_title") or ""),
                "action": str(ev.get("action") or "ask_atlas_support"),
                "ok": ok,
                "bot_session_id": details.get("bot_session_id") or "",
                "assistant_message_id": details.get("assistant_message_id") or "",
                "route_hint": details.get("route_hint") or "",
                "mcp_used": bool(details.get("mcp_used")),
                "question": question,
                "answer_markdown": answer_markdown,
                "error": error_text,
                "evaluation_target": details.get("evaluation_target"),
            }
        )
    return items


def _render_atlas_qa_markdown(
    *,
    project_name: str,
    run: UrbanSimRun,
    items: list[dict[str, Any]],
    summary: dict[str, Any],
    exported_at: str,
    agent_id: int | None,
) -> str:
    """Kết xuất toàn bộ nội dung Hỏi Đáp CSKH thành tài liệu Markdown giữ nguyên Mermaid/bảng."""
    filter_label = f"Tác nhân #{agent_id}" if agent_id is not None else "Tất cả tác nhân"
    lines: list[str] = [
        f"# Hỏi Đáp CSKH — {project_name} (Run #{int(run.run_number)})",
        "",
        f"- **Run ID:** `{run.id}`",
        f"- **Trạng thái:** {run.status}",
        f"- **Tiến độ bước:** {int(run.step_count)} / {int(run.total_steps)}",
        f"- **Thời điểm xuất:** {exported_at}",
        f"- **Phạm vi lọc:** {filter_label}",
        (
            f"- **Tổng hợp:** {summary['total']} lượt "
            f"({summary['succeeded']} thành công, {summary['failed']} lỗi, "
            f"{summary['unique_agents']} tác nhân)"
        ),
        "",
    ]

    if not items:
        lines.append("_Chưa ghi nhận lượt hỏi đáp CSKH nào._")
        return "\n".join(lines) + "\n"

    for item in items:
        lines.extend(
            [
                "---",
                "",
                f"## {item['index']}. #{item['seq']} — {item['agent_name']}",
                "",
            ]
        )
        if item.get("role_title"):
            lines.append(f"- **Vai trò:** {item['role_title']}")
        if item.get("sim_time"):
            lines.append(f"- **Thời gian mô phỏng:** {item['sim_time']}")
        if item.get("wall_time"):
            lines.append(f"- **Thời gian thực:** {item['wall_time']}")
        if item.get("route_hint"):
            lines.append(f"- **Màn hình QLTN:** `{item['route_hint']}`")
        if item.get("bot_session_id"):
            lines.append(f"- **Session:** `{item['bot_session_id']}`")
        if item.get("assistant_message_id"):
            lines.append(f"- **Message ID:** `{item['assistant_message_id']}`")
        lines.append(f"- **Trạng thái:** {'Thành công' if item['ok'] else 'Lỗi'}")
        lines.extend(["", "### Câu hỏi", "", item["question"] or "_(Trống)_", ""])

        if item["ok"]:
            lines.extend(
                [
                    "### Trả lời CSKH",
                    "",
                    item["answer_markdown"].rstrip() if item["answer_markdown"] else "_(Không có nội dung)_",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    "### Lỗi phản hồi",
                    "",
                    item["error"].rstrip() if item["error"] else "_(Không rõ lỗi)_",
                    "",
                ]
            )

    return "\n".join(lines).rstrip() + "\n"


@router.get("/projects/{project_id}/runs/{run_id}/atlas-qa/export")
async def export_run_atlas_qa(
    project_id: str,
    run_id: str,
    format: Literal["markdown", "json"] = Query("markdown"),
    agent_id: int | None = Query(None),
):
    """Xuất toàn bộ nội dung Hỏi Đáp CSKH của Run ra file Markdown (.md) hoặc JSON (.json)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        project_name = proj.name
        run_meta = {
            "id": run.id,
            "run_number": int(run.run_number),
            "status": run.status,
            "step_count": int(run.step_count),
            "total_steps": int(run.total_steps),
            "pilot_mode": bool(run.pilot_mode),
            "router_type": run.router_type,
        }
        proj_meta = {"id": proj.id, "name": proj.name}

    items = _extract_atlas_qa_items(run_dir / "urban_events.jsonl", agent_id=agent_id)
    succeeded = sum(1 for item in items if item["ok"])
    failed = len(items) - succeeded
    unique_agents = len({item["agent_id"] for item in items if item.get("agent_id") is not None})
    summary = {
        "total": len(items),
        "succeeded": succeeded,
        "failed": failed,
        "unique_agents": unique_agents,
    }
    exported_at = _utcnow_iso()
    safe_run = re.sub(r"[^A-Za-z0-9_-]", "_", run_meta["id"])
    suffix = f"_agent_{agent_id}" if agent_id is not None else ""
    ext = "md" if format == "markdown" else "json"
    filename = f"cskh-qa-run-{run_meta['run_number']}-{safe_run}{suffix}.{ext}"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    }

    if format == "json":
        payload = {
            "exported_at": exported_at,
            "project": proj_meta,
            "run": run_meta,
            "filter": {"agent_id": agent_id},
            "summary": summary,
            "items": items,
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers=headers,
        )

    md_text = _render_atlas_qa_markdown(
        project_name=project_name,
        run=run,
        items=items,
        summary=summary,
        exported_at=exported_at,
        agent_id=agent_id,
    )
    return Response(
        content=md_text,
        media_type="text/markdown; charset=utf-8",
        headers=headers,
    )


@router.get("/projects/{project_id}/runs/{run_id}/agents/{agent_id}/timeline")
async def get_run_agent_timeline(project_id: str, run_id: str, agent_id: int):
    """Dòng lịch sử nhận thức, suy nghĩ, hành động và bằng chứng theo từng Persona."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        persona_row = session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .where(UrbanSimPersona.agent_id == agent_id)
        ).first()
        if persona_row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Không tìm thấy Persona agent_id={agent_id} trong dự án.",
            )
        persona_dict = {
            "agent_id": int(persona_row.agent_id),
            "full_name": persona_row.full_name,
            "role_code": persona_row.role_code,
            "role_title": persona_row.role_title,
            "department": persona_row.department,
            "group_type": persona_row.group_type,
            "home_zone": persona_row.home_zone,
            "software_access_enabled": bool(persona_row.software_access_enabled),
        }

    payload = await asyncio.to_thread(
        build_agent_timeline,
        run_dir=run_dir,
        persona=persona_dict,
    )
    return {"success": True, **payload}


@router.get("/projects/{project_id}/runs/{run_id}/llm-stats")
async def get_run_llm_stats(project_id: str, run_id: str):
    """Chi phí token USD/VND chi tiết theo từng Model (bao gồm Cache Hit Rate & Ngân sách)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        budget = float(proj.max_cost_usd_per_run or 0.0)

    llm_raw = _read_json_file(run_dir / LLM_STATS_JSON)
    cost = compute_run_cost(llm_raw)
    budget_pct = (
        round(min(100.0, (float(cost.get("cost_usd", 0.0)) / budget) * 100.0), 1)
        if budget > 0
        else 0.0
    )
    return {
        "success": True,
        "max_cost_usd_per_run": budget,
        "budget_pct": budget_pct,
        **cost,
    }


@router.get("/projects/{project_id}/runs/{run_id}/screenshots/{filename}")
async def get_run_screenshot(project_id: str, run_id: str, filename: str):
    """Stream ảnh chụp thao tác trình duyệt Playwright của nhân sự BQL (chặn path traversal)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)

    target = resolve_urban_sim_screenshot(run_dir, filename)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh chụp màn hình.")
    headers = {"X-Content-Type-Options": "nosniff"}
    if not target.name.endswith("_latest.jpg"):
        headers["Cache-Control"] = "private, max-age=3600"
    return FileResponse(
        target,
        headers=headers,
    )


@router.get("/projects/{project_id}/runs/{run_id}/playback")
async def get_run_playback(
    project_id: str,
    run_id: str,
    max_events: int = Query(5000, ge=100, le=20000),
):
    """Biên dịch dòng thời gian Cinema Replay đầy đủ (ticks theo t_ms UTC, Smart Pacing, PiP screenshots)."""
    import asyncio
    from agentsociety2.backend.services.urban_sim.playback import build_run_playback

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    mgr = get_lifecycle_manager()
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        mgr._sync_run_metrics(session, run)
        if session.is_modified(run):
            session.commit()
            session.refresh(run)

        atlas_cfg = session.get(UrbanSimAtlasConfig, project_id)
        web_profile = resolve_project_web_app_profile(proj, atlas_cfg)
        db_zones = list(
            session.exec(
                select(UrbanSimZone)
                .where(UrbanSimZone.project_id == project_id)
                .order_by(UrbanSimZone.sort_order)
            ).all()
        )
        db_cps = list(
            session.exec(
                select(UrbanSimCheckpoint)
                .where(UrbanSimCheckpoint.project_id == project_id)
                .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.name)  # type: ignore[arg-type]
            ).all()
        )
        db_personas = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        proj_zones_list = [
            {
                "id": z.id,
                "zone_key": z.zone_key,
                "name": z.name,
                "zone_type": z.zone_type,
                "center_x_pct": getattr(z, "center_x_pct", None),
                "center_y_pct": getattr(z, "center_y_pct", None),
                "polygon_points": parse_polygon_json(getattr(z, "polygon_points_json", None)),
                "fill_color": getattr(z, "fill_color", None),
                **_zone_stamp_fields(project_id, z),
            }
            for z in db_zones
        ]
        proj_cps_list = [
            {
                "id": cp.id,
                "checkpoint_key": cp.checkpoint_key,
                "name": cp.name,
                "x_pct": round(float(cp.x_pct), 2),
                "y_pct": round(float(cp.y_pct), 2),
                "icon_emoji": cp.icon_emoji or "📍",
                "zone_key": cp.zone_key,
                "category": cp.category or "general",
            }
            for cp in db_cps
        ]
        proj_pers_list = [
            {
                "agent_id": int(p.agent_id),
                "full_name": p.full_name,
                "role_code": p.role_code,
                "role_title": p.role_title,
                "group_type": p.group_type,
                "avatar_icon": getattr(p, "avatar_icon", None) or "",
                "home_zone": p.home_zone,
            }
            for p in db_personas
        ]
        has_map_img = bool(proj.zone_map_image_rel)
        proj_map_meta = {
            "has_digital_map": has_map_img or any(bool(z.get("polygon_points")) for z in proj_zones_list),
            "has_map_image": has_map_img,
            "map_image_version": int(getattr(proj, "map_image_version", 0) or 0),
            "map_aspect_ratio": float(getattr(proj, "map_aspect_ratio", None) or 1.6),
            "map_width_m": float(getattr(proj, "map_width_m", None) or 300.0),
        }
        kwargs = {
            "project_id": project_id,
            "run_id": run_id,
            "run_dir": run_dir,
            "run_step_count": int(run.step_count),
            "run_total_steps": int(run.total_steps),
            "run_status": str(run.status or ""),
            "project_name": str(proj.name or ""),
            "project_tick_seconds": int(proj.tick_seconds or 300),
            "project_start_time_iso": str(proj.start_time_iso or "2026-06-15T08:00:00+07:00"),
            "project_map_meta": proj_map_meta,
            "project_zones": proj_zones_list,
            "project_checkpoints": proj_cps_list,
            "project_personas": proj_pers_list,
            "project_web_app_name": str(web_profile.app_name or "Ứng dụng Web"),
            "project_web_app_enabled": bool(web_profile.enabled),
            "max_events": max_events,
        }

    try:
        data = await asyncio.to_thread(build_run_playback, **kwargs)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Thư mục dữ liệu Run không còn tồn tại.")
    return {"success": True, **data}


@router.post("/projects/{project_id}/runs/{run_id}/support-feedback")
async def send_support_feedback(
    project_id: str, run_id: str, payload: SupportFeedbackRequest
):
    """Gửi đánh giá LIKE/DISLIKE câu trả lời CSKH từ UI đồng bộ về EvidenceAtlas."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_run_and_dir(session, ws, project_id, run_id)
        cfg = session.get(UrbanSimAtlasConfig, project_id)
        if cfg is None or not (cfg.atlas_api_key_enc or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Chưa cấu hình EvidenceAtlas API Key trong dự án.",
            )
        try:
            atlas_url = validate_external_url(cfg.atlas_api_url).rstrip("/")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        api_key = decrypt_secret(cfg.atlas_api_key_enc, ws)

    endpoint = f"{atlas_url}/api/v1/project/agent-messages/feedback"
    req_body: dict[str, Any] = {
        "message_id": payload.message_id.strip(),
        "session_id": payload.session_id.strip(),
        "source_kind": "QA_BOT",
        "vote": payload.vote,
        "reason": payload.reason.strip(),
    }
    if payload.vote == "DISLIKE":
        req_body["category"] = payload.category

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                endpoint,
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json=req_body,
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=502, detail=f"Lỗi kết nối EvidenceAtlas: {exc}"
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"EvidenceAtlas feedback lỗi ({resp.status_code}): {resp.text[:300]}",
        )
    return {"success": True, "status_code": resp.status_code}


# ==================== BQL COMPETENCY EVALUATION & AI AUDITOR ====================


def _persona_rows_to_fallback_dicts(personas: list[UrbanSimPersona]) -> list[dict[str, Any]]:
    return [
        {
            "agent_id": int(p.agent_id),
            "full_name": p.full_name,
            "role_code": p.role_code,
            "role_title": p.role_title,
            "department": p.department,
            "group_type": p.group_type,
            "home_zone": p.home_zone,
            "software_access_enabled": bool(p.software_access_enabled),
        }
        for p in personas
    ]


@router.get("/rubric-default")
async def get_default_rubric():
    """Trả về chuẩn Rubric mặc định (MulberryLane / QLTN v2) làm Single Source of Truth cho Frontend."""
    return {
        "success": True,
        "rubric": DEFAULT_MULBERRYLANE_RUBRIC.model_dump(),
    }


@router.get("/projects/{project_id}/runs/{run_id}/competency")
async def get_run_competency(project_id: str, run_id: str):
    """Đánh giá năng lực sử dụng QLTN và tri thức BQL theo Miller's Pyramid + 4 trục khoa học."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        personas = session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
        rubric_json = getattr(proj, "competency_rubric_json", None)
        fallback = _persona_rows_to_fallback_dicts(list(personas))
        run_meta = {
            "id": run.id,
            "run_number": int(run.run_number),
            "status": run.status,
            "step_count": int(run.step_count),
            "total_steps": int(run.total_steps),
        }

    report = await asyncio.to_thread(
        evaluate_run_competency,
        run_dir=run_dir,
        project_rubric_json=rubric_json,
        fallback_personas=fallback,
    )
    return {"success": True, "data": {**report, "run": run_meta}}


class CompetencyAiAuditRequest(BaseModel):
    judge_llm_config_id: str = Field(..., min_length=1, max_length=128)


@router.post("/projects/{project_id}/runs/{run_id}/competency/ai-audit", status_code=202)
async def start_run_competency_ai_audit(
    project_id: str,
    run_id: str,
    payload: CompetencyAiAuditRequest,
):
    """Khởi chạy AI Auditor (G-Eval) bất đồng bộ theo yêu cầu cho 1 Run (khóa 409 nếu đang chạy)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        personas = session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
        fallback = _persona_rows_to_fallback_dicts(list(personas))
        run_meta = {
            "id": run.id,
            "run_number": int(run.run_number),
            "status": run.status,
            "step_count": int(run.step_count),
            "total_steps": int(run.total_steps),
        }
        status_payload = await get_competency_audit_manager().start_audit(
            run_id=run_id,
            run_dir=run_dir,
            run_meta=run_meta,
            judge_llm_config_id=payload.judge_llm_config_id,
            workspace_root=ws,
            session=session,
            project_rubric_json=getattr(proj, "competency_rubric_json", None),
            fallback_personas=fallback,
        )
    return {"success": True, "data": status_payload}


@router.get("/projects/{project_id}/runs/{run_id}/competency/ai-audit")
async def get_run_competency_ai_audit(
    project_id: str,
    run_id: str,
    version: int | None = Query(None, ge=1),
):
    """Đọc trạng thái và danh sách các phiên bản chẩn đoán AI Auditor (v{N}) của Run."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)

    audit_state = get_competency_audit_manager().get_audit_state(run_dir, version=version)
    return {"success": True, "data": audit_state}


@router.get("/projects/{project_id}/runs/{run_id}/competency/export")
async def export_run_competency(
    project_id: str,
    run_id: str,
    format: Literal["markdown", "json"] = Query("markdown"),
    audit_version: int | None = Query(None, ge=1),
):
    """Xuất báo cáo Đánh giá Năng lực BQL dạng Markdown (.md) hoặc JSON (.json) an toàn."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        personas = session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
        fallback = _persona_rows_to_fallback_dicts(list(personas))
        rubric_json = getattr(proj, "competency_rubric_json", None)
        proj_meta = {"id": proj.id, "name": proj.name}
        run_meta = {
            "id": run.id,
            "run_number": int(run.run_number),
            "status": run.status,
            "step_count": int(run.step_count),
            "total_steps": int(run.total_steps),
        }

    report = await asyncio.to_thread(
        evaluate_run_competency,
        run_dir=run_dir,
        project_rubric_json=rubric_json,
        fallback_personas=fallback,
    )
    audit_state = get_competency_audit_manager().get_audit_state(run_dir, version=audit_version)
    audit_result = audit_state.get("selected_result")

    safe_run = re.sub(r"[^A-Za-z0-9_-]", "_", run_meta["id"])
    ext = "md" if format == "markdown" else "json"
    filename = f"competency-run-{run_meta['run_number']}-{safe_run}.{ext}"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    }

    if format == "json":
        payload = {
            "exported_at": _utcnow_iso(),
            "project": proj_meta,
            "run": run_meta,
            "competency": report,
            "ai_audit": audit_result,
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers=headers,
        )

    md_text = render_competency_markdown(
        project_meta=proj_meta,
        run_meta=run_meta,
        report=report,
        audit_result=audit_result,
    )
    return Response(
        content=md_text,
        media_type="text/markdown; charset=utf-8",
        headers=headers,
    )


# ==================== EXTERNAL CONNECTORS REGISTRY (WAVE 4) ====================


class ConnectorUpsertRequest(BaseModel):
    connector_key: str | None = None
    name: str | None = None
    description: str | None = None
    connector_type: Literal["REST", "MCP", "FEED", "ATLAS_PRESET"] | None = None
    preset_id: str | None = None
    base_url: str | None = None
    allowed_hosts: list[str] | None = None
    auth_type: Literal["NONE", "API_KEY_HEADER", "BEARER", "BASIC"] | None = None
    auth_header_name: str | None = None
    auth_secret: str | None = None
    clear_secret: bool = False
    trust_level: Literal["TRUSTED_GUIDANCE", "UNTRUSTED"] | None = None
    cache_mode: Literal["live", "record", "replay", "frozen"] | None = None
    operations: list[dict[str, Any]] | None = None
    access_selector: dict[str, Any] | None = None
    mcp_manifest_hash: str | None = None
    feed_config: dict[str, Any] | None = None
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=240.0)
    max_concurrency: int | None = Field(default=None, ge=1, le=16)
    quota_per_min: int | None = Field(default=None, ge=1, le=5000)
    max_calls_per_sim_hour: int | None = Field(default=None, ge=1, le=120)
    max_response_bytes: int | None = Field(default=None, ge=1024, le=10_485_760)
    qa_protocol_mode: Literal["auto", "sync", "async_sse"] | None = None
    bypass_cache: bool | None = None
    enabled: bool | None = None


class ConnectorTestCallRequest(BaseModel):
    operation_name: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    persona_profile: dict[str, Any] = Field(default_factory=dict)
    mock_raw_response: Any = None
    sim_time_iso: str = ""


def _serialize_connector(row: UrbanSimConnector, ws: Path | None = None) -> dict[str, Any]:
    enc = str(row.auth_secret_enc or "").strip()
    masked = ""
    if enc and ws is not None:
        try:
            masked = mask_secret(decrypt_secret(enc, ws))
        except ValueError:
            masked = "••••••••"
    elif enc:
        masked = "••••••••"
    return {
        "id": row.id,
        "project_id": row.project_id,
        "connector_key": row.connector_key,
        "name": row.name,
        "description": row.description,
        "connector_type": row.connector_type,
        "preset_id": row.preset_id,
        "base_url": row.base_url,
        "allowed_hosts": _parse_conn_list(row.allowed_hosts_json),
        "auth_type": row.auth_type,
        "auth_header_name": row.auth_header_name,
        "has_secret": bool(enc),
        "secret_masked": masked,
        "trust_level": row.trust_level,
        "cache_mode": row.cache_mode,
        "operations": _parse_conn_list(row.operations_json),
        "access_selector": _parse_conn_dict(row.access_selector_json),
        "mcp_manifest_hash": row.mcp_manifest_hash,
        "feed_config": _parse_conn_dict(row.feed_config_json) if row.feed_config_json else None,
        "timeout_seconds": float(row.timeout_seconds),
        "max_concurrency": int(row.max_concurrency),
        "quota_per_min": int(row.quota_per_min),
        "max_calls_per_sim_hour": int(row.max_calls_per_sim_hour),
        "max_response_bytes": int(row.max_response_bytes),
        "qa_protocol_mode": (
            str(getattr(row, "qa_protocol_mode", "auto") or "auto").strip().lower()
            if str(getattr(row, "qa_protocol_mode", "auto") or "auto").strip().lower() in {"auto", "sync", "async_sse"}
            else "auto"
        ),
        "bypass_cache": bool(getattr(row, "bypass_cache", False)),
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _validate_and_normalize_connector_payload(
    *,
    base_url: str,
    allowed_hosts: list[str] | None,
    auth_header_name: str,
    operations: list[dict[str, Any]],
    access_selector: dict[str, Any] | None,
    feed_config: dict[str, Any] | None,
) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any], dict[str, Any] | None]:
    norm_hosts = [str(h).strip().lower() for h in (allowed_hosts or []) if str(h).strip()]
    allow_local_global = os.getenv("URBAN_SIM_ALLOW_LOCAL_URLS", "").strip() == "1"
    from urllib.parse import urlparse as _urlparse

    parsed_url = _urlparse(str(base_url or "").strip())
    host_lower = (parsed_url.hostname or "").strip().lower()
    effective_allow_local = bool(allow_local_global and norm_hosts and host_lower in norm_hosts)
    try:
        clean_url = validate_external_url(
            base_url,
            allow_local=effective_allow_local,
            allowed_hosts=norm_hosts or None,
            fail_closed_dns=False,
        ).rstrip("/")
        validate_no_crlf("auth_header_name", auth_header_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    validated_ops: list[dict[str, Any]] = []
    seen_op_names: set[str] = set()
    for raw_op in operations:
        try:
            op_spec = ConnectorOperationSpec.model_validate(raw_op)
            validate_operation_templates(op_spec)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Cấu hình operation không hợp lệ: {exc}") from exc
        if op_spec.op_name in seen_op_names:
            raise HTTPException(status_code=400, detail=f"Trùng tên operation '{op_spec.op_name}'.")
        seen_op_names.add(op_spec.op_name)
        validated_ops.append(op_spec.model_dump())

    try:
        sel_obj = ConnectorAccessSelector.model_validate(access_selector or {})
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"access_selector không hợp lệ: {exc}") from exc

    feed_obj = None
    if feed_config is not None:
        try:
            feed_obj = ConnectorFeedConfig.model_validate(feed_config).model_dump()
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"feed_config không hợp lệ: {exc}") from exc

    return clean_url, norm_hosts, validated_ops, sel_obj.model_dump(), feed_obj


@router.get("/projects/{project_id}/connectors/presets")
async def get_connector_presets(project_id: str):
    """Danh mục mẫu Connector dựng sẵn (EvidenceAtlas, RagFlow, REST, MCP, Giá vàng, Mua sắm)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
    return {"success": True, "presets": list_connector_presets()}


@router.get("/projects/{project_id}/connectors")
async def list_project_connectors(project_id: str):
    """Liệt kê toàn bộ Connector bên ngoài của dự án (không trả plaintext secret)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimConnector)
            .where(UrbanSimConnector.project_id == project_id)
            .order_by(UrbanSimConnector.connector_key)
        ).all()
        return {"success": True, "items": [_serialize_connector(r, ws) for r in rows]}


@router.post("/projects/{project_id}/connectors")
async def create_project_connector(project_id: str, payload: ConnectorUpsertRequest):
    """Tạo mới Connector bên ngoài (kiểm tra SSTI/CRLF/JMESPath và mã hóa secret Fernet)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    preset = get_connector_preset(payload.preset_id) if payload.preset_id else None

    raw_key = payload.connector_key or (preset.get("connector_key") if preset else "")
    try:
        ckey = normalize_connector_key(raw_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    name = str(payload.name or (preset.get("name") if preset else ckey)).strip()
    base_url = str(payload.base_url or (preset.get("base_url") if preset else "")).strip()
    if not base_url:
        raise HTTPException(status_code=400, detail="base_url không được để trống.")

    allowed_hosts = payload.allowed_hosts if payload.allowed_hosts is not None else (preset.get("allowed_hosts") if preset else [])
    auth_type = payload.auth_type or (preset.get("auth_type") if preset else "NONE")
    auth_header = str(payload.auth_header_name or (preset.get("auth_header_name") if preset else "X-API-KEY")).strip()
    ops = payload.operations if payload.operations is not None else (preset.get("operations") if preset else [])
    sel = payload.access_selector if payload.access_selector is not None else (preset.get("access_selector") if preset else {})
    feed = payload.feed_config if payload.feed_config is not None else (preset.get("feed_config") if preset else None)

    clean_url, norm_hosts, validated_ops, sel_dict, feed_dict = _validate_and_normalize_connector_payload(
        base_url=base_url,
        allowed_hosts=allowed_hosts,
        auth_header_name=auth_header,
        operations=ops,
        access_selector=sel,
        feed_config=feed,
    )

    secret_enc = None
    if payload.auth_secret and not _is_mask_placeholder(payload.auth_secret):
        secret_enc = encrypt_secret(payload.auth_secret.strip(), ws)

    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        dup = session.exec(
            select(UrbanSimConnector).where(
                UrbanSimConnector.project_id == project_id,
                UrbanSimConnector.connector_key == ckey,
            )
        ).first()
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Connector với khóa '{ckey}' đã tồn tại trong dự án.",
            )
        now = _utcnow_iso()
        row = UrbanSimConnector(
            project_id=project_id,
            connector_key=ckey,
            name=name,
            description=str(payload.description if payload.description is not None else (preset.get("description") if preset else "")),
            connector_type=str(payload.connector_type or (preset.get("connector_type") if preset else "REST")),
            preset_id=payload.preset_id,
            base_url=clean_url,
            allowed_hosts_json=json.dumps(norm_hosts, ensure_ascii=False),
            auth_type=auth_type,
            auth_header_name=auth_header,
            auth_secret_enc=secret_enc,
            trust_level=str(payload.trust_level or (preset.get("trust_level") if preset else "UNTRUSTED")),
            cache_mode=str(payload.cache_mode or (preset.get("cache_mode") if preset else "live")),
            operations_json=json.dumps(validated_ops, ensure_ascii=False),
            access_selector_json=json.dumps(sel_dict, ensure_ascii=False),
            mcp_manifest_hash=payload.mcp_manifest_hash,
            feed_config_json=json.dumps(feed_dict, ensure_ascii=False) if feed_dict is not None else None,
            timeout_seconds=float(payload.timeout_seconds if payload.timeout_seconds is not None else (preset.get("timeout_seconds") if preset else 30.0)),
            max_concurrency=int(payload.max_concurrency if payload.max_concurrency is not None else (preset.get("max_concurrency") if preset else 3)),
            quota_per_min=int(payload.quota_per_min if payload.quota_per_min is not None else (preset.get("quota_per_min") if preset else 25)),
            max_calls_per_sim_hour=int(payload.max_calls_per_sim_hour if payload.max_calls_per_sim_hour is not None else (preset.get("max_calls_per_sim_hour") if preset else 12)),
            max_response_bytes=int(payload.max_response_bytes if payload.max_response_bytes is not None else (preset.get("max_response_bytes") if preset else 2_097_152)),
            qa_protocol_mode=str(payload.qa_protocol_mode if payload.qa_protocol_mode is not None else (preset.get("qa_protocol_mode") if preset else "auto")),
            bypass_cache=bool(payload.bypass_cache if payload.bypass_cache is not None else (preset.get("bypass_cache") if preset else False)),
            enabled=bool(payload.enabled if payload.enabled is not None else True),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "connector": _serialize_connector(row, ws)}


@router.patch("/projects/{project_id}/connectors/{connector_id}")
async def update_project_connector(
    project_id: str, connector_id: str, payload: ConnectorUpsertRequest
):
    """Cập nhật cấu hình Connector bên ngoài."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        row = session.get(UrbanSimConnector, connector_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Connector.")

        if payload.connector_key is not None:
            try:
                new_key = normalize_connector_key(payload.connector_key)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if new_key != row.connector_key:
                dup = session.exec(
                    select(UrbanSimConnector).where(
                        UrbanSimConnector.project_id == project_id,
                        UrbanSimConnector.connector_key == new_key,
                        UrbanSimConnector.id != row.id,
                    )
                ).first()
                if dup is not None:
                    raise HTTPException(status_code=409, detail=f"Khóa '{new_key}' đã tồn tại.")
                row.connector_key = new_key

        next_base_url = str(payload.base_url if payload.base_url is not None else row.base_url).strip()
        next_hosts = (
            payload.allowed_hosts
            if payload.allowed_hosts is not None
            else _parse_conn_list(row.allowed_hosts_json)
        )
        next_auth_hdr = str(
            payload.auth_header_name if payload.auth_header_name is not None else row.auth_header_name
        ).strip()
        next_ops = (
            payload.operations if payload.operations is not None else _parse_conn_list(row.operations_json)
        )
        next_sel = (
            payload.access_selector
            if payload.access_selector is not None
            else _parse_conn_dict(row.access_selector_json)
        )
        next_feed = (
            payload.feed_config
            if "feed_config" in payload.model_fields_set
            else (_parse_conn_dict(row.feed_config_json) if row.feed_config_json else None)
        )

        clean_url, norm_hosts, validated_ops, sel_dict, feed_dict = _validate_and_normalize_connector_payload(
            base_url=next_base_url,
            allowed_hosts=next_hosts,
            auth_header_name=next_auth_hdr,
            operations=next_ops,
            access_selector=next_sel,
            feed_config=next_feed,
        )

        if payload.name is not None:
            row.name = payload.name.strip() or row.name
        if payload.description is not None:
            row.description = payload.description.strip()
        if payload.connector_type is not None:
            row.connector_type = payload.connector_type
        if payload.auth_type is not None:
            row.auth_type = payload.auth_type
        row.base_url = clean_url
        row.allowed_hosts_json = json.dumps(norm_hosts, ensure_ascii=False)
        row.auth_header_name = next_auth_hdr
        if payload.clear_secret:
            row.auth_secret_enc = None
        elif payload.auth_secret and not _is_mask_placeholder(payload.auth_secret):
            row.auth_secret_enc = encrypt_secret(payload.auth_secret.strip(), ws)
        if payload.trust_level is not None:
            row.trust_level = payload.trust_level
        if payload.cache_mode is not None:
            row.cache_mode = payload.cache_mode
        row.operations_json = json.dumps(validated_ops, ensure_ascii=False)
        row.access_selector_json = json.dumps(sel_dict, ensure_ascii=False)
        if "mcp_manifest_hash" in payload.model_fields_set:
            row.mcp_manifest_hash = payload.mcp_manifest_hash
        row.feed_config_json = json.dumps(feed_dict, ensure_ascii=False) if feed_dict is not None else None
        if payload.timeout_seconds is not None:
            row.timeout_seconds = float(payload.timeout_seconds)
        if payload.max_concurrency is not None:
            row.max_concurrency = int(payload.max_concurrency)
        if payload.quota_per_min is not None:
            row.quota_per_min = int(payload.quota_per_min)
        if payload.max_calls_per_sim_hour is not None:
            row.max_calls_per_sim_hour = int(payload.max_calls_per_sim_hour)
        if payload.max_response_bytes is not None:
            row.max_response_bytes = int(payload.max_response_bytes)
        if payload.qa_protocol_mode is not None:
            row.qa_protocol_mode = str(payload.qa_protocol_mode)
        if payload.bypass_cache is not None:
            row.bypass_cache = bool(payload.bypass_cache)
        if payload.enabled is not None:
            row.enabled = bool(payload.enabled)
        row.updated_at = _utcnow_iso()
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "connector": _serialize_connector(row, ws)}


@router.delete("/projects/{project_id}/connectors/{connector_id}")
async def delete_project_connector(project_id: str, connector_id: str):
    """Xóa Connector bên ngoài khỏi dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        row = session.get(UrbanSimConnector, connector_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Connector.")
        session.delete(row)
        session.commit()
        return {"success": True, "deleted_id": connector_id}


@router.post("/projects/{project_id}/connectors/migrate-atlas")
async def migrate_atlas_to_connector(project_id: str):
    """Chuyển cấu hình EvidenceAtlas v2 hiện có của dự án sang preset Connector ``evidence_atlas``."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        if atlas is None:
            raise HTTPException(status_code=404, detail="Dự án chưa có cấu hình EvidenceAtlas.")
        preset_dict = build_atlas_connector_dict_from_legacy(atlas)
        existing = session.exec(
            select(UrbanSimConnector).where(
                UrbanSimConnector.project_id == project_id,
                UrbanSimConnector.connector_key == "evidence_atlas",
            )
        ).first()
        now = _utcnow_iso()
        if existing is not None:
            existing.base_url = preset_dict["base_url"]
            existing.enabled = bool(preset_dict["enabled"])
            existing.quota_per_min = int(preset_dict["quota_per_min"])
            existing.max_calls_per_sim_hour = int(preset_dict["max_calls_per_sim_hour"])
            existing.max_concurrency = int(preset_dict["max_concurrency"])
            existing.timeout_seconds = float(preset_dict["timeout_seconds"])
            existing.qa_protocol_mode = str(preset_dict.get("qa_protocol_mode") or "auto")
            existing.bypass_cache = bool(preset_dict.get("bypass_cache", False))
            existing.operations_json = json.dumps(preset_dict["operations"], ensure_ascii=False)
            if atlas.atlas_api_key_enc:
                existing.auth_secret_enc = atlas.atlas_api_key_enc
            existing.updated_at = now
            session.add(existing)
            row = existing
        else:
            row = UrbanSimConnector(
                project_id=project_id,
                connector_key="evidence_atlas",
                name=preset_dict["name"],
                description=preset_dict["description"],
                connector_type="ATLAS_PRESET",
                preset_id="evidence_atlas",
                base_url=preset_dict["base_url"],
                allowed_hosts_json="[]",
                auth_type=preset_dict["auth_type"],
                auth_header_name=preset_dict["auth_header_name"],
                auth_secret_enc=atlas.atlas_api_key_enc,
                trust_level="TRUSTED_GUIDANCE",
                cache_mode="live",
                operations_json=json.dumps(preset_dict["operations"], ensure_ascii=False),
                access_selector_json=json.dumps(preset_dict["access_selector"], ensure_ascii=False),
                timeout_seconds=float(preset_dict["timeout_seconds"]),
                max_concurrency=int(preset_dict["max_concurrency"]),
                quota_per_min=int(preset_dict["quota_per_min"]),
                max_calls_per_sim_hour=int(preset_dict["max_calls_per_sim_hour"]),
                max_response_bytes=int(preset_dict["max_response_bytes"]),
                qa_protocol_mode=str(preset_dict.get("qa_protocol_mode") or "auto"),
                bypass_cache=bool(preset_dict.get("bypass_cache", False)),
                enabled=bool(preset_dict["enabled"]),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "connector": _serialize_connector(row, ws)}


@router.post("/projects/{project_id}/connectors/{connector_id}/test-call")
async def test_call_connector(
    project_id: str,
    connector_id: str,
    payload: ConnectorTestCallRequest,
):
    """Thử gọi 3 lớp (Raw đã ẩn secret → Mapped tất định → Persona-Voice); MAPPING_ERROR không gọi Translator."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        row = session.get(UrbanSimConnector, connector_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Connector.")
        ops = [
            ConnectorOperationSpec.model_validate(item)
            for item in _parse_conn_list(row.operations_json)
            if isinstance(item, dict)
        ]
        op: ConnectorOperationSpec | None = None
        if not payload.operation_name and len(ops) == 1:
            op = ops[0]
        else:
            op = next((o for o in ops if o.op_name == payload.operation_name), None)
        if op is None:
            raise HTTPException(
                status_code=400,
                detail=f"Không tìm thấy operation '{payload.operation_name or '(trống)'}' trong Connector.",
            )
        secret_plain = decrypt_secret(row.auth_secret_enc, ws) if row.auth_secret_enc else ""
        allowed_hosts = [str(h).strip() for h in _parse_conn_list(row.allowed_hosts_json) if str(h).strip()]
        feed_cfg = _parse_conn_dict(row.feed_config_json) if row.feed_config_json else None
        conn_type = row.connector_type
        base_url = row.base_url
        auth_type = row.auth_type
        auth_header = row.auth_header_name
        timeout_sec = float(row.timeout_seconds or 30.0)
        max_bytes = int(row.max_response_bytes or 2_097_152)
        ckey = row.connector_key

    secrets_list = [secret_plain] if secret_plain else []
    sim_iso = payload.sim_time_iso.strip() or _utcnow_iso()
    status_code = 200
    as_of = sim_iso

    if payload.mock_raw_response is not None:
        raw_payload = payload.mock_raw_response
    elif conn_type == "FEED" and feed_cfg is not None:
        raw_payload = await resolve_feed_payload(
            connector_key=ckey,
            feed_config=feed_cfg,
            sim_time_iso=sim_iso,
            snapshot_store={},
        )
        as_of = str(raw_payload.get("as_of") or sim_iso)
    else:
        try:
            req_spec = render_request_spec(
                op,
                base_url=base_url,
                args=payload.args,
                persona=payload.persona_profile,
                sim_time=sim_iso,
            )
            http_res = await execute_connector_http(
                method=req_spec["method"],
                url=req_spec["url"],
                headers=req_spec["headers"],
                params=req_spec["params"],
                json_body=req_spec["json_body"],
                text_body=req_spec["text_body"],
                auth_type=auth_type,
                auth_header_name=auth_header,
                auth_secret=secret_plain,
                allowed_hosts=allowed_hosts,
                timeout_seconds=timeout_sec,
                max_response_bytes=max_bytes,
            )
            status_code = int(http_res["status_code"])
            raw_payload = (
                http_res["body_json"]
                if http_res["body_json"] is not None
                else {"text": http_res["body_text"]}
            )
        except Exception as exc:
            return {
                "success": True,
                "ok": False,
                "status_code": 502,
                "error": redact_secrets(str(exc), secrets_list),
                "raw": None,
                "mapped": None,
                "mapping_error": False,
                "missing_fields": [],
                "persona_voice": None,
                "translator_invoked": False,
                "translator_mode_used": "NONE",
                "numeric_preserved": True,
                "fallback_used": False,
                "fallback_reason": None,
                "as_of": as_of,
                "redacted": True,
            }

    raw_redacted = redact_secrets(raw_payload, secrets_list)
    mapped_res = map_response_deterministic(
        raw_payload,
        op.response_mapping,
        op.required_fields,
    )
    if not mapped_res["ok"]:
        return {
            "success": True,
            "ok": False,
            "code": "MAPPING_ERROR",
            "status_code": status_code,
            "error": mapped_res["error"],
            "raw": raw_redacted,
            "mapped": redact_secrets(mapped_res["mapped"], secrets_list),
            "mapping_error": True,
            "missing_fields": mapped_res["missing_fields"],
            "persona_voice": None,
            "translator_invoked": False,
            "translator_mode_used": "NONE",
            "numeric_preserved": False,
            "fallback_used": False,
            "fallback_reason": None,
            "as_of": as_of,
            "redacted": True,
        }

    mapped_clean = redact_secrets(mapped_res["mapped"], secrets_list)
    translator_invoked = op.translator_mode != "NONE"
    trans_res = await async_translate_mapped_response(
        mapped_clean,
        payload.persona_profile,
        mode=op.translator_mode,
        template_str=op.translator_template,
    )
    return {
        "success": True,
        "ok": True,
        "status_code": status_code,
        "raw": raw_redacted,
        "mapped": mapped_clean,
        "mapping_error": False,
        "missing_fields": [],
        "persona_voice": redact_secrets(trans_res.get("text"), secrets_list),
        "translator_invoked": translator_invoked,
        "translator_mode_used": trans_res.get("mode_used"),
        "numeric_preserved": bool(trans_res.get("numeric_preserved")),
        "fallback_used": bool(trans_res.get("fallback_used")),
        "fallback_reason": trans_res.get("fallback_reason"),
        "as_of": as_of,
        "redacted": True,
    }


# ==================== WAVE 5: WORLD EVENT STUDIO & RESEARCH LAB ====================


class ExperimentVariantSpec(BaseModel):
    variant_key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    enable_emergency_skills: bool = False
    disable_portal_env: bool | None = None
    connector_cache_mode_override: Literal["live", "record", "replay", "frozen"] | None = None
    humanity_overrides: dict[str, Any] = Field(default_factory=dict)
    whisper_thought: str | None = None
    whisper_target_selector: dict[str, Any] | None = None
    whisper_poignancy: float = Field(0.85, ge=0.0, le=1.0)
    policy_notice: str | None = None
    auto_run_dashboard_ids: list[str] = Field(default_factory=list)


class ExperimentBatchCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    max_parallel_k: int = Field(2, ge=1, le=4)
    seeds: list[int] = Field(default_factory=lambda: [42, 43, 44, 45, 46], min_length=1, max_length=20)
    variants: list[ExperimentVariantSpec] = Field(default_factory=list, min_length=1, max_length=8)
    reproducibility_mode: Literal["STATISTICAL", "REPLAY_STRICT"] = "STATISTICAL"
    disable_portal_env: bool = False
    portal_account_pools: list[dict[str, Any]] = Field(default_factory=list)


def _serialize_event_template(row: UrbanSimEventTemplate) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "template_key": row.template_key,
        "name": row.name,
        "category": row.category,
        "description": row.description,
        "severity_default": float(row.severity_default),
        "phases": _parse_json_list(row.phases_json),
        "standby_roster": _parse_json_list(getattr(row, "standby_roster_json", "[]") or "[]"),
        "is_builtin": bool(row.is_builtin),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _serialize_event_schedule(row: UrbanSimEventSchedule) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "template_key": row.template_key,
        "name": row.name,
        "trigger_mode": row.trigger_mode,
        "start_offset_minutes": int(row.start_offset_minutes),
        "poisson_rate_per_day": float(row.poisson_rate_per_day),
        "target_zones": [str(x) for x in _parse_json_list(row.target_zones_json)],
        "target_checkpoints": [str(x) for x in _parse_json_list(row.target_checkpoints_json)],
        "severity_override": row.severity_override,
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _serialize_batch(session: Session, batch: UrbanSimExperimentBatch) -> dict[str, Any]:
    runs = session.exec(
        select(UrbanSimRun)
        .where(UrbanSimRun.experiment_batch_id == batch.id)
        .order_by(UrbanSimRun.run_number)
    ).all()
    return {
        "id": batch.id,
        "project_id": batch.project_id,
        "name": batch.name,
        "description": batch.description,
        "status": batch.status,
        "max_parallel_k": int(batch.max_parallel_k),
        "effective_parallel_k": int(batch.effective_parallel_k),
        "admission_reason": batch.admission_reason,
        "variants": _parse_json_list(batch.variants_json),
        "seeds": [int(s) for s in _parse_json_list(batch.seeds_json)],
        "reproducibility_mode": batch.reproducibility_mode,
        "calibration_label": batch.calibration_label,
        "disable_portal_env": bool(batch.disable_portal_env),
        "runs": [_serialize_run(r) for r in runs],
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
        "started_at": batch.started_at,
        "ended_at": batch.ended_at,
    }


@router.get("/projects/{project_id}/event-templates")
async def list_event_templates(project_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        ensure_default_event_templates(session, project_id)
        rows = session.exec(
            select(UrbanSimEventTemplate)
            .where(UrbanSimEventTemplate.project_id == project_id)
            .order_by(UrbanSimEventTemplate.template_key)
        ).all()
        return {"success": True, "templates": [_serialize_event_template(r) for r in rows]}


@router.post("/projects/{project_id}/event-templates")
async def create_event_template(project_id: str, payload: EventTemplatePayload):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        tkey = normalize_connector_key(payload.template_key)
        exists = session.exec(
            select(UrbanSimEventTemplate).where(
                UrbanSimEventTemplate.project_id == project_id,
                UrbanSimEventTemplate.template_key == tkey,
            )
        ).first()
        if exists is not None:
            raise HTTPException(status_code=409, detail=f"Mẫu sự kiện '{tkey}' đã tồn tại.")
        row = UrbanSimEventTemplate(
            project_id=project_id,
            template_key=tkey,
            name=payload.name.strip(),
            category=payload.category.strip() or "hazard",
            description=payload.description.strip(),
            severity_default=float(payload.severity_default),
            phases_json=json.dumps([p.model_dump() for p in payload.phases], ensure_ascii=False),
            standby_roster_json=json.dumps([u.model_dump() for u in (payload.standby_roster or [])], ensure_ascii=False),
            is_builtin=False,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "template": _serialize_event_template(row)}


@router.put("/projects/{project_id}/event-templates/{template_id}")
async def update_event_template(project_id: str, template_id: str, payload: EventTemplatePayload):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        row = session.get(UrbanSimEventTemplate, template_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy mẫu sự kiện.")
        row.name = payload.name.strip()
        row.category = payload.category.strip() or row.category
        row.description = payload.description.strip()
        row.severity_default = float(payload.severity_default)
        row.phases_json = json.dumps([p.model_dump() for p in payload.phases], ensure_ascii=False)
        row.standby_roster_json = json.dumps([u.model_dump() for u in (payload.standby_roster or [])], ensure_ascii=False)
        row.updated_at = _utcnow_iso()
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "template": _serialize_event_template(row)}


@router.post("/projects/{project_id}/event-templates/{template_id}/sync-standby")
async def sync_event_template_standby(project_id: str, template_id: str):
    """Idempotently sync standby responders & emergency vehicles declared on an EventTemplate into the project."""
    from agentsociety2.backend.services.urban_sim.world_events import (
        sync_event_template_standby_to_project,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        row = session.get(UrbanSimEventTemplate, template_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy mẫu sự kiện.")
        result = sync_event_template_standby_to_project(session, project_id, row)
        session.commit()
        return {"success": True, **result}


@router.delete("/projects/{project_id}/event-templates/{template_id}")
async def delete_event_template(project_id: str, template_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        row = session.get(UrbanSimEventTemplate, template_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy mẫu sự kiện.")
        session.delete(row)
        session.commit()
        return {"success": True}


@router.get("/projects/{project_id}/event-schedules")
async def list_event_schedules(project_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimEventSchedule)
            .where(UrbanSimEventSchedule.project_id == project_id)
            .order_by(UrbanSimEventSchedule.start_offset_minutes)
        ).all()
        return {"success": True, "schedules": [_serialize_event_schedule(r) for r in rows]}


@router.post("/projects/{project_id}/event-schedules")
async def create_event_schedule(project_id: str, payload: EventSchedulePayload):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        ensure_default_event_templates(session, project_id)
        row = UrbanSimEventSchedule(
            project_id=project_id,
            template_key=payload.template_key.strip(),
            name=payload.name.strip(),
            trigger_mode=str(payload.trigger_mode or "SCHEDULED").upper(),
            start_offset_minutes=int(payload.start_offset_minutes),
            poisson_rate_per_day=float(payload.poisson_rate_per_day),
            target_zones_json=json.dumps(payload.target_zones, ensure_ascii=False),
            target_checkpoints_json=json.dumps(payload.target_checkpoints, ensure_ascii=False),
            severity_override=payload.severity_override,
            enabled=bool(payload.enabled),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "schedule": _serialize_event_schedule(row)}


@router.put("/projects/{project_id}/event-schedules/{schedule_id}")
async def update_event_schedule(project_id: str, schedule_id: str, payload: EventSchedulePayload):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        row = session.get(UrbanSimEventSchedule, schedule_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy lịch sự kiện.")
        row.template_key = payload.template_key.strip()
        row.name = payload.name.strip()
        row.trigger_mode = str(payload.trigger_mode or "SCHEDULED").upper()
        row.start_offset_minutes = int(payload.start_offset_minutes)
        row.poisson_rate_per_day = float(payload.poisson_rate_per_day)
        row.target_zones_json = json.dumps(payload.target_zones, ensure_ascii=False)
        row.target_checkpoints_json = json.dumps(payload.target_checkpoints, ensure_ascii=False)
        row.severity_override = payload.severity_override
        row.enabled = bool(payload.enabled)
        row.updated_at = _utcnow_iso()
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"success": True, "schedule": _serialize_event_schedule(row)}


@router.delete("/projects/{project_id}/event-schedules/{schedule_id}")
async def delete_event_schedule(project_id: str, schedule_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        row = session.get(UrbanSimEventSchedule, schedule_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy lịch sự kiện.")
        session.delete(row)
        session.commit()
        return {"success": True}


@router.post("/projects/{project_id}/events/dry-run")
async def dry_run_event_schedule(project_id: str, payload: DryRunRequest):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        ensure_default_event_templates(session, project_id)
        tpls = session.exec(
            select(UrbanSimEventTemplate).where(UrbanSimEventTemplate.project_id == project_id)
        ).all()
        schs = session.exec(
            select(UrbanSimEventSchedule).where(UrbanSimEventSchedule.project_id == project_id)
        ).all()
        zones = session.exec(
            select(UrbanSimZone).where(UrbanSimZone.project_id == project_id).order_by(UrbanSimZone.sort_order)
        ).all()
        tpl_map = {
            r.template_key: _serialize_event_template(r)
            for r in tpls
        }
        sch_list = [_serialize_event_schedule(r) for r in schs]
        default_z = zones[0].zone_key if zones else "LOBBY_MAIN"
        result = simulate_event_schedule_dry_run(
            templates_by_key=tpl_map,
            schedules=sch_list,
            default_zone_key=default_z,
            run_seed=int(payload.run_seed),
            sim_days=int(payload.sim_days),
        )
        return {"success": True, **result}


@router.post("/projects/{project_id}/runs/{run_id}/events/inject")
async def inject_run_world_event(project_id: str, run_id: str, payload: EventInjectCommandPayload):
    """Idempotent runtime event injection during RUNNING, PAUSING or PAUSED (DEC-V3-11)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _proj, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        allowed = {"CREATED", "STARTING", "RUNNING", "PAUSING", "PAUSED"}
        if str(run.status or "").upper() not in allowed:
            raise HTTPException(
                status_code=409,
                detail=f"Không thể bơm sự kiện khi Run đang ở trạng thái '{run.status}'.",
            )
    cmd_rec, is_dup = enqueue_event_command(run_dir, payload.model_dump())
    return {
        "success": True,
        "duplicate": is_dup,
        "command": cmd_rec,
    }


@router.get("/projects/{project_id}/runs/{run_id}/events/commands")
async def get_run_event_commands(project_id: str, run_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
    cmds = list_event_commands(run_dir)
    return {"success": True, "commands": cmds}


@router.get("/projects/{project_id}/runs/{run_id}/reproducibility")
async def get_run_reproducibility(project_id: str, run_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        run = session.get(UrbanSimRun, run_id)
        if run is None or run.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Run.")
        run_dir = resolve_urban_sim_run_dir(ws, run.run_dir)
        info = evaluate_run_reproducibility(run_dir)
        run.reproducibility_label = info.get("label")
        run.canonical_events_hash = info.get("canonical_events_hash")
        session.add(run)
        session.commit()
        return {"success": True, "run_id": run.id, **info}


@router.get("/projects/{project_id}/experiment-batches")
async def list_experiment_batches(project_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        batches = session.exec(
            select(UrbanSimExperimentBatch)
            .where(UrbanSimExperimentBatch.project_id == project_id)
            .order_by(UrbanSimExperimentBatch.created_at.desc())  # type: ignore[union-attr]
        ).all()
        return {"success": True, "batches": [_serialize_batch(session, b) for b in batches]}


@router.post("/projects/{project_id}/experiment-batches")
async def create_experiment_batch(project_id: str, payload: ExperimentBatchCreateRequest):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        personas = session.exec(
            select(UrbanSimPersona).where(
                UrbanSimPersona.project_id == project_id,
                UrbanSimPersona.is_active == True,  # noqa: E712
            )
        ).all()
        software_ids = [p.agent_id for p in personas if p.software_access_enabled]
        connectors = list(
            session.exec(
                select(UrbanSimConnector).where(UrbanSimConnector.project_id == project_id)
            ).all()
        )
        atlas = session.get(UrbanSimAtlasConfig, project_id)
        web_profile = resolve_project_web_app_profile(proj, atlas)
        ov_modes = {v.connector_cache_mode_override for v in payload.variants if v.connector_cache_mode_override}
        ov_mode = next(iter(ov_modes)) if len(ov_modes) == 1 else None
        all_disable_portal = payload.disable_portal_env or all(
            bool(v.disable_portal_env) for v in payload.variants
        )
        admission = evaluate_batch_admission(
            connectors=connectors,
            atlas=atlas,
            software_ids=software_ids,
            requested_parallel_k=int(payload.max_parallel_k),
            disable_portal_env=all_disable_portal,
            web_app_enabled=bool(web_profile.enabled),
            connector_cache_mode_override=ov_mode,
            portal_account_pools=payload.portal_account_pools,
        )
        batch = UrbanSimExperimentBatch(
            project_id=project_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            status="CREATED",
            max_parallel_k=int(payload.max_parallel_k),
            effective_parallel_k=int(admission["effective_parallel_k"]),
            admission_reason=str(admission["reason"]),
            variants_json=json.dumps([v.model_dump() for v in payload.variants], ensure_ascii=False),
            seeds_json=json.dumps([int(s) for s in payload.seeds], ensure_ascii=False),
            reproducibility_mode=payload.reproducibility_mode,
            disable_portal_env=bool(all_disable_portal),
            portal_account_pools_json=json.dumps(payload.portal_account_pools, ensure_ascii=False),
        )
        session.add(batch)
        session.commit()
        session.refresh(batch)
        return {
            "success": True,
            "admission": admission,
            "batch": _serialize_batch(session, batch),
        }


@router.get("/projects/{project_id}/experiment-batches/{batch_id}")
async def get_experiment_batch_endpoint(project_id: str, batch_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        batch = session.get(UrbanSimExperimentBatch, batch_id)
        if batch is None or batch.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Batch thí nghiệm.")
        return {"success": True, "batch": _serialize_batch(session, batch)}


@router.delete("/projects/{project_id}/experiment-batches/{batch_id}")
async def delete_experiment_batch_endpoint(project_id: str, batch_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        batch = session.get(UrbanSimExperimentBatch, batch_id)
        if batch is None or batch.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Batch thí nghiệm.")
        if str(batch.status or "").upper() == "RUNNING":
            raise HTTPException(status_code=409, detail="Không thể xóa Batch đang chạy. Hãy Dừng Batch trước.")
        session.delete(batch)
        session.commit()
        return {"success": True}


@router.post("/projects/{project_id}/experiment-batches/{batch_id}/start")
async def start_experiment_batch_endpoint(project_id: str, batch_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    mgr = get_lifecycle_manager()
    batch = await mgr.start_experiment_batch(project_id, batch_id)
    engine = get_engine(ws)
    with Session(engine) as session:
        fresh = session.get(UrbanSimExperimentBatch, batch.id)
        return {"success": True, "batch": _serialize_batch(session, fresh or batch)}


@router.post("/projects/{project_id}/experiment-batches/{batch_id}/cancel")
async def cancel_experiment_batch_endpoint(project_id: str, batch_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    mgr = get_lifecycle_manager()
    batch = await mgr.cancel_experiment_batch(project_id, batch_id)
    engine = get_engine(ws)
    with Session(engine) as session:
        fresh = session.get(UrbanSimExperimentBatch, batch.id)
        return {"success": True, "batch": _serialize_batch(session, fresh or batch)}


@router.get("/projects/{project_id}/experiment-batches/{batch_id}/report")
async def get_experiment_batch_report(project_id: str, batch_id: str):
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        batch = session.get(UrbanSimExperimentBatch, batch_id)
        if batch is None or batch.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Batch thí nghiệm.")
        report = build_batch_statistical_report(session, batch)
        return {"success": True, "report": report}


def _discover_charter_benchmarks_dir() -> Path | None:
    """Dò thư mục chứa kết quả benchmark Humanity Charter (G0/G1/G2/G3)."""
    candidates = [
        Path("/workspace/benchmarks/humanity_charter"),
        Path(__file__).resolve().parents[4] / "benchmarks" / "humanity_charter",
        Path("/app/packages/agentsociety2/benchmarks/humanity_charter"),
    ]
    for cand in candidates:
        if (
            (cand / "gate_g3" / "g3_ablation_and_audit_report.json").is_file()
            or (cand / "gate_g2" / "g2_verification_report.json").is_file()
            or (cand / "gate_g1" / "g1_verification_report.json").is_file()
            or (cand / "baseline_g0" / "baseline_report.json").is_file()
        ):
            return cand
    return candidates[1] if candidates[1].is_dir() else None


def _resolve_charter_artifact_path(rel_path: str) -> Path | None:
    """Tìm từng tệp artifact Hiến pháp theo thứ tự ưu tiên workspace -> repo -> container."""
    candidates = [
        Path("/workspace/benchmarks/humanity_charter") / rel_path,
        Path(__file__).resolve().parents[4] / "benchmarks" / "humanity_charter" / rel_path,
        Path("/app/packages/agentsociety2/benchmarks/humanity_charter") / rel_path,
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


class MemoryRecallTestRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    mode: Literal["hybrid_3d", "compare_both"] = "compare_both"
    limit: int = Field(5, ge=1, le=20)


@router.post("/projects/{project_id}/runs/{run_id}/agents/{agent_id}/memory-recall-test")
async def test_agent_memory_recall_endpoint(
    project_id: str,
    run_id: str,
    agent_id: int,
    payload: MemoryRecallTestRequest,
):
    """Thử truy vấn trí nhớ 3 chiều (G2) & đối chiếu kiểu tìm chữ cũ (G0) chỉ-đọc trên Web UI."""
    from agentsociety2.agent.memory import AgentMemoryStore
    from agentsociety2.agent.memory_retrieval import HybridMemoryRetriever, _parse_sim_dt
    from agentsociety2.agent.reflection import ReflectionStore

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)

    agent_dir = (run_dir / "agents" / f"agent_{int(agent_id):04d}").resolve()
    if not agent_dir.is_dir():
        raise HTTPException(
            status_code=404,
            detail=f"Không tìm thấy dữ liệu workspace cho nhân vật #{agent_id} trong phiên chạy này.",
        )

    store = AgentMemoryStore(agent_dir, agent_id=int(agent_id))
    rstore = ReflectionStore(agent_dir)
    candidates: list[dict[str, Any]] = [
        {**ep, "_source_kind": "episode"} for ep in store.iter_episodes()
    ]
    for rn in rstore.active_nodes():
        rec = rn.model_dump(mode="json")
        rec["_source_kind"] = "reflection"
        rec["time"] = rn.sim_time
        candidates.append(rec)

    parsed_times = [
        _parse_sim_dt(c.get("time") or c.get("sim_time"))
        for c in candidates
    ]
    valid_times = [dt for dt in parsed_times if dt is not None]
    ref_time = max(valid_times) if valid_times else None

    retriever = HybridMemoryRetriever(agent_dir)
    scored_3d, mode_3d = await retriever.aretrieve(
        payload.query.strip(),
        candidates,
        sim_time=ref_time,
        limit=int(payload.limit),
        last_accessed_map=store.get_last_accessed_map(),
    )

    def _serialize_item(it: Any) -> dict[str, Any]:
        return {
            "item_id": it.item_id,
            "source_kind": it.source_kind,
            "type": it.type,
            "step_index": it.step_index,
            "sim_time": it.sim_time,
            "text": it.text,
            "recency_score": it.recency_score,
            "relevance_score": it.relevance_score,
            "importance_score": it.importance_score,
            "final_score": it.final_score,
            "retrieval_mode": it.retrieval_mode,
            "depth": it.depth,
            "evidence_steps": it.evidence_steps,
        }

    substring_results: list[dict[str, Any]] = []
    if payload.mode == "compare_both":
        scored_sub, _ = await retriever.aretrieve(
            payload.query.strip(),
            candidates,
            sim_time=ref_time,
            limit=int(payload.limit),
            retrieval_mode_override="substring",
        )
        substring_results = [_serialize_item(it) for it in scored_sub]

    return {
        "success": True,
        "query": payload.query.strip(),
        "candidates_count": len(candidates),
        "retrieval_mode": mode_3d,
        "hybrid_3d_results": [_serialize_item(it) for it in scored_3d],
        "substring_results": substring_results,
    }


@router.get("/projects/{project_id}/personas/grounding-samples")
async def get_persona_grounding_samples(project_id: str):
    """Trả về 3 mẫu phỏng vấn minh họa cho PO thử trực tiếp chế độ Nạp Phỏng vấn (INV-H07)."""
    from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
        SAMPLE_INTERVIEW_TRANSCRIPTS_VI,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
    return {"success": True, "items": SAMPLE_INTERVIEW_TRANSCRIPTS_VI}


@router.post("/projects/{project_id}/personas/grounding-enrich")
async def enrich_personas_grounding_endpoint(project_id: str, payload: GroundingEnrichRequest):
    """Làm giàu Bản sắc 3 lớp (L0/L1/L2) hoặc nạp phỏng vấn phi danh hóa cho Persona (Gate G1)."""
    from agentsociety2.agent.persona_grounding import ground_persona
    from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
        build_g1_identity_for_mulberrylane_persona,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        if payload.mode == "interview_import":
            if not (payload.consent_id or "").strip():
                raise HTTPException(
                    status_code=400,
                    detail="Thiếu mã đồng thuận (consent_id) — bắt buộc phải có trước khi nạp dữ liệu phỏng vấn (INV-H07).",
                )
            target_row = (
                next((r for r in rows if r.id == payload.persona_id), None)
                if payload.persona_id
                else (rows[0] if rows else None)
            )
            if payload.persona_id and target_row is None:
                raise HTTPException(status_code=404, detail="Không tìm thấy Persona mục tiêu.")
            traits = _parse_json_dict(getattr(target_row, "profile_traits_json", None)) if target_row else {}
            psych = parse_persona_psych(getattr(target_row, "persona_psych_json", None)) if target_row else None
            base_meta = {
                "agent_id": int(target_row.agent_id) if target_row else 1,
                "full_name": target_row.full_name if target_row else "Nhân vật phỏng vấn",
                "role_code": target_row.role_code if target_row else "RESIDENT",
                "role_title": target_row.role_title if target_row else "Cư dân",
                "group_type": target_row.group_type if target_row else "RESIDENT",
                "home_zone": target_row.home_zone if target_row else "LOBBY_MAIN",
                "age": traits.get("age"),
                "occupation": traits.get("occupation"),
                "background_story": traits.get("background_story"),
            }
            try:
                spec, audit_meta = ground_persona(
                    "interview_import",
                    base_meta=base_meta,
                    raw_interview_text=payload.raw_interview_text,
                    consent_id=payload.consent_id,
                    seed=int(payload.seed),
                    existing_psych=psych,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            saved_persona = None
            if payload.apply_immediately and target_row is not None:
                target_row.identity_spec_json = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False)
                target_row.updated_at = _utcnow_iso()
                session.add(target_row)
                session.commit()
                session.refresh(target_row)
                saved_persona = _serialize_persona(target_row)

            return {
                "success": True,
                "mode": "interview_import",
                "calibration_label": spec.l1.calibration_label,
                "identity_spec": spec.model_dump(mode="json"),
                "audit": audit_meta,
                "applied": bool(saved_persona is not None),
                "persona": saved_persona,
            }

        target_ids = {str(x) for x in payload.persona_ids} if payload.persona_ids else None
        selected = [r for r in rows if target_ids is None or r.id in target_ids]
        updated_count = 0
        skipped_count = 0
        for row in selected:
            if not payload.overwrite_existing and (getattr(row, "identity_spec_json", None) or "").strip():
                skipped_count += 1
                continue
            traits = _parse_json_dict(getattr(row, "profile_traits_json", None))
            psych = parse_persona_psych(getattr(row, "persona_psych_json", None))
            if payload.mode == "exploratory_enriched":
                spec = build_g1_identity_for_mulberrylane_persona(
                    agent_id=int(row.agent_id),
                    full_name=row.full_name,
                    role_code=row.role_code,
                    role_title=row.role_title,
                    group_type=row.group_type,
                    home_zone=row.home_zone,
                    background_story=str(traits.get("background_story") or ""),
                    age=traits.get("age"),
                    occupation=str(traits.get("occupation") or ""),
                    existing_psych=psych,
                    seed=int(payload.seed),
                )
            else:
                spec, _ = ground_persona(
                    payload.mode,
                    base_meta={
                        "agent_id": int(row.agent_id),
                        "full_name": row.full_name,
                        "role_code": row.role_code,
                        "role_title": row.role_title,
                        "group_type": row.group_type,
                        "home_zone": row.home_zone,
                        "age": traits.get("age"),
                        "occupation": traits.get("occupation"),
                        "background_story": traits.get("background_story"),
                    },
                    survey_priors=payload.survey_priors or {"cohort_label": "Khảo sát cư dân & BQL MulberryLane"},
                    seed=int(payload.seed),
                    existing_psych=psych,
                )
            row.identity_spec_json = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False)
            row.updated_at = _utcnow_iso()
            session.add(row)
            updated_count += 1
        session.commit()
        for row in selected:
            session.refresh(row)
        return {
            "success": True,
            "mode": payload.mode,
            "calibration_label": "UNVERIFIED_EXPLORATORY",
            "updated_count": updated_count,
            "skipped_count": skipped_count,
            "personas": [_serialize_persona(r) for r in selected],
        }


@router.get("/projects/{project_id}/humanity-charter/scorecard")
async def get_humanity_charter_scorecard(project_id: str):
    """Trả bảng điểm đối chiếu G0 ↔ G1 ↔ G2 ↔ G3 theo chuẩn PO-First Web UI (INV-H08)."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        runs = list(
            session.exec(
                select(UrbanSimRun)
                .where(UrbanSimRun.project_id == project_id)
                .order_by(UrbanSimRun.run_number.desc())  # type: ignore[union-attr]
            ).all()
        )
        batches = list(
            session.exec(
                select(UrbanSimExperimentBatch)
                .where(UrbanSimExperimentBatch.project_id == project_id)
                .order_by(UrbanSimExperimentBatch.created_at.desc())  # type: ignore[union-attr]
            ).all()
        )
        demo_run = next(
            (r for r in runs if str(getattr(r, "variant_key", "") or "") == "g1_humanity_demo"),
            next((r for r in runs if r.status == "COMPLETED"), runs[0] if runs else None),
        )
        g2_demo_run = next(
            (r for r in runs if str(getattr(r, "variant_key", "") or "") == "g2_humanity_demo"),
            None,
        )
        g3_demo_run = next(
            (r for r in runs if str(getattr(r, "variant_key", "") or "") == "g3_say_do_demo"),
            None,
        )
        g4_demo_run = next(
            (r for r in runs if str(getattr(r, "variant_key", "") or "") == "g4_dual_model_showcase"),
            None,
        )
        g3_demo_batch = next(
            (
                b
                for b in batches
                if b.id == "batch_g3_reliability_demo" or "g3" in str(b.name or "").lower()
            ),
            batches[0] if batches else None,
        )

    g0_p = _resolve_charter_artifact_path("baseline_g0/baseline_report.json")
    g1_p = _resolve_charter_artifact_path("gate_g1/g1_verification_report.json")
    g2_p = _resolve_charter_artifact_path("gate_g2/g2_verification_report.json")
    g3_p = _resolve_charter_artifact_path("gate_g3/g3_ablation_and_audit_report.json")
    g4_p = _resolve_charter_artifact_path("gate_g4/final_charter_attestation.json")
    h3_p = _resolve_charter_artifact_path("gate_h3/h3_verification_report.json")

    g0_data = _read_json_file(g0_p) if g0_p else {}
    g1_data = _read_json_file(g1_p) if g1_p else {}
    g2_data = _read_json_file(g2_p) if g2_p else {}
    g3_data = _read_json_file(g3_p) if g3_p else {}
    g4_data = _read_json_file(g4_p) if g4_p else {}
    h3_data = _read_json_file(h3_p) if h3_p else {}

    g0_a = ((g0_data.get("suites") or {}).get("A") or {}).get("runs") or []
    g0_a0 = g0_a[0].get("metrics") if g0_a else {}
    g0_b = ((g0_data.get("suites") or {}).get("B") or {}).get("runs") or []
    g0_b0 = g0_b[0].get("metrics") if g0_b else {}

    g0_entropy = float((g0_a0.get("action_entropy") or {}).get("population_entropy") or 0.626)
    g0_jaccard = float((g0_a0.get("cross_agent_variance") or {}).get("text_mean_bigram_jaccard") or 0.843)
    g0_cache = float((g0_a0.get("prompt_cache") or {}).get("cache_hit_ratio") or 0.507)
    g0_b_distinct = float((g0_b0.get("cross_agent_variance") or {}).get("text_distinct_2") or 0.307)

    has_g1 = bool(g1_data and g1_data.get("gate") == "G1")
    g1_gates = g1_data.get("gate_checks") if isinstance(g1_data.get("gate_checks"), dict) else {}
    g1_metrics = g1_data.get("metrics") if isinstance(g1_data.get("metrics"), dict) else {}
    g1_cost = float((g1_data.get("budget_summary") or {}).get("total_spent_usd") or 0.0)
    g0_cost = float((g0_data.get("budget_summary") or {}).get("total_spent_usd") or 0.57)

    comparisons = [
        {
            "key": "diversity",
            "title": "Độ đa dạng lời nói & hành động",
            "before_label": f"Mốc G0: Lặp câu {g0_jaccard * 100:.1f}% · Entropy {g0_entropy:.2f}",
            "after_label": (
                f"Sau G1: Lặp câu {float(g1_metrics.get('suite_a_bigram_jaccard', 0.0)) * 100:.1f}% · "
                f"Entropy {float(g1_metrics.get('suite_a_entropy', 0.0)):.2f} "
                f"(+{float(g1_metrics.get('entropy_lift_pct', 0.0)):.1f}%)"
                if has_g1
                else "Chưa chạy đợt kiểm chứng G1"
            ),
            "target_label_vi": "Mục tiêu: Đa dạng hành vi ↑≥25% & Khác biệt giữa các nhân vật ↑≥30%",
            "passed": bool(g1_gates.get("diversity_and_variance_passed")) if has_g1 else None,
            "summary_vi": str(
                g1_metrics.get("diversity_summary_vi")
                or f"G0 trước đây có độ đa dạng từ vựng nền {g0_b_distinct:.2f} và lặp cụm từ {g0_jaccard * 100:.1f}%."
            ),
        },
        {
            "key": "epistemic_ab",
            "title": "Bất đối xứng Tri thức (Người Mới vs. Kỳ Cựu)",
            "before_label": "Mốc G0: Ai cũng coi như 0/10 giống nhau, không có bản đồ biết/chưa biết",
            "after_label": (
                f"Sau G1: Người Mới hỏi hỗ trợ {float(g1_metrics.get('novice_help_rate', 0.0)) * 100:.0f}% vs. "
                f"Kỳ Cựu {float(g1_metrics.get('experienced_help_rate', 0.0)) * 100:.0f}% "
                f"(p={float(g1_metrics.get('ab_p_value', 1.0)):.4f})"
                if has_g1
                else "Chưa chạy đối chứng A/B Người Mới vs. Kỳ Cựu"
            ),
            "target_label_vi": "Mục tiêu: Người Mới chủ động hỏi nhiều hơn rõ rệt (p < 0,05) & tự làm được sau khi học",
            "passed": bool(g1_gates.get("epistemic_ab_passed")) if has_g1 else None,
            "summary_vi": str(
                g1_metrics.get("epistemic_summary_vi")
                or "Đo trực tiếp trên cùng nhóm BQL MulberryLane khi bật chế độ Người Mới vs. Kỳ Cựu."
            ),
        },
        {
            "key": "l2_evolution",
            "title": "Tiến hóa tâm thế theo ngày (Lớp 2)",
            "before_label": "Mốc G0: Hồ sơ phẳng đứng yên từ đầu tới cuối phiên chạy",
            "after_label": (
                f"Sau G1: {float(g1_metrics.get('l2_grounded_agents_pct', 0.0)):.0f}% nhân vật tiến hóa L2 có căn cứ "
                f"(Bịa chuyện: {float(g1_metrics.get('l2_hallucination_rate_pct', 0.0)):.1f}%)"
                if has_g1
                else "Chưa chạy đợt kiểm chứng nhiều ngày G1"
            ),
            "target_label_vi": "Mục tiêu: ≥90% nhân vật đổi tâm thế đúng sự kiện thật (<5% bịa chuyện)",
            "passed": bool(g1_gates.get("l2_evolution_passed")) if has_g1 else None,
            "summary_vi": str(
                g1_metrics.get("l2_summary_vi")
                or "Mỗi khi chuyển ngày mới, tâm thế Lớp 2 tự cập nhật và gắn nút dẫn về đúng bước sự kiện gốc."
            ),
        },
        {
            "key": "open_world_and_cost",
            "title": "Ổn định Thành phố Mở, Tái lập & Chi phí",
            "before_label": f"Mốc G0: Cache Hit {g0_cache * 100:.1f}% · Tổng chi ${g0_cost:.2f}",
            "after_label": (
                f"Sau G1: Cache Hit {float(g1_metrics.get('g1_cache_hit_ratio', 0.0)) * 100:.1f}% · "
                f"Tổng chi ${g1_cost:.2f} / $5.00"
                if has_g1
                else "Sẵn sàng kiểm chứng trong trần $5.00 USD"
            ),
            "target_label_vi": "Mục tiêu: Không sụt bộ nhớ đệm >5%, giữ tái lập chuẩn tắc & năng lực Thành phố Mở",
            "passed": bool(g1_gates.get("cache_and_non_regression_passed")) if has_g1 else None,
            "summary_vi": str(
                g1_metrics.get("stability_summary_vi")
                or "Tất cả thông tin bản sắc 3 lớp chỉ đặt trong thẻ nhân vật, giữ nguyên toàn bộ bộ nhớ đệm hệ thống."
            ),
        },
    ]

    has_g2 = bool(g2_data and g2_data.get("gate") == "G2")
    g2_gates = g2_data.get("gate_checks") if isinstance(g2_data.get("gate_checks"), dict) else {}
    g2_metrics = g2_data.get("metrics") if isinstance(g2_data.get("metrics"), dict) else {}
    g2_cost = float((g2_data.get("budget_summary") or {}).get("total_spent_usd") or 0.0)

    g2_comparisons = [
        {
            "key": "semantic_memory_50",
            "title": "Tìm ký ức hiểu theo ý nghĩa (50 câu hỏi chuẩn)",
            "before_label": (
                f"Mốc G0/G1 (Tìm chữ cũ): Câu đồng nghĩa trúng "
                f"{float(g2_metrics.get('g0_semantic_recall_at_5', 0.0)) * 100:.0f}% · MRR {float(g2_metrics.get('g0_overall_mrr', 0.5)):.2f}"
            ),
            "after_label": (
                f"Sau G2 (3 chiều + Embedding): Câu đồng nghĩa trúng "
                f"{float(g2_metrics.get('g2_semantic_recall_at_5', 0.0)) * 100:.1f}% · "
                f"MRR {float(g2_metrics.get('g2_overall_mrr', 0.0)):.2f} (+{float(g2_metrics.get('mrr_lift', 0.0)):.2f})"
                if has_g2
                else "Chưa chạy kiểm chứng 50 câu hỏi trí nhớ G2"
            ),
            "target_label_vi": "Mục tiêu: Câu hỏi đồng nghĩa đạt ≥ 80% & thứ hạng MRR tăng ≥ +0,35",
            "passed": bool(g2_gates.get("golden_queries_passed")) if has_g2 else None,
            "summary_vi": str(
                g2_metrics.get("semantic_summary_vi")
                or "Kết hợp ngữ nghĩa embedding tiếng Việt, độ gần đây theo giờ giả lập và độ quan trọng có điều biến tâm–sinh lý."
            ),
        },
        {
            "key": "closed_loop_learning",
            "title": "Giảm hỏi lặp CSKH & giảm loay hoay trên phần mềm",
            "before_label": (
                f"Nhánh G1 đối chứng: Hỏi lặp CSKH {float(g2_metrics.get('g1_repeat_cskh_rate', 0.0)) * 100:.0f}% · "
                f"Tỷ lệ đi nhầm Web {float(g2_metrics.get('g1_lostness_rate', 0.0)) * 100:.0f}%"
                if has_g2
                else "Nhánh G1 đối chứng: Chỉ nhìn 8 mẩu gần nhất, dễ hỏi lại câu hôm qua"
            ),
            "after_label": (
                f"Sau G2: Giảm hỏi lặp {float(g2_metrics.get('repeat_cskh_drop_pct', 0.0)):.1f}% · "
                f"Giảm loay hoay Web {float(g2_metrics.get('lostness_drop_pct', 0.0)):.1f}%"
                if has_g2
                else "Chưa chạy đối chứng học khép kín nhiều ngày G2"
            ),
            "target_label_vi": "Mục tiêu: Giảm hỏi lặp CSKH ≥ 60% & giảm loay hoay bấm nhầm màn hình ≥ 25%",
            "passed": bool(g2_gates.get("closed_loop_learning_passed")) if has_g2 else None,
            "summary_vi": str(
                g2_metrics.get("learning_summary_vi")
                or "Khi ngày hôm sau gặp lại tình huống tương tự diễn đạt khác, nhân vật tự gọi đúng bài học CSKH hôm trước và mở thẳng màn hình cần xử lý."
            ),
        },
        {
            "key": "reflection_integrity",
            "title": "Toàn vẹn Cây Suy Ngẫm & Bài học Phân tầng",
            "before_label": "Mốc G0/G1: Chỉ có tóm tắt phẳng, chưa nối chuỗi suy ngẫm nhiều tầng",
            "after_label": (
                f"Sau G2: {float(g2_metrics.get('reflection_evidence_valid_pct', 0.0)):.0f}% dẫn chứng thật · "
                f"Độ sâu tự nhiên tối đa: Tầng {int(g2_metrics.get('max_reflection_depth', 0))}"
                if has_g2
                else "Chưa chạy kiểm chứng cây suy ngẫm G2"
            ),
            "target_label_vi": "Mục tiêu: 100% suy ngẫm có dẫn chứng gốc thật (0% bịa) & hình thành tự nhiên tầng ≥ 2",
            "passed": bool(g2_gates.get("reflection_integrity_passed")) if has_g2 else None,
            "summary_vi": str(
                g2_metrics.get("reflection_summary_vi")
                or "Mọi đúc kết đều khóa cứng bằng chứng bước gốc; biết củng cố hoặc gắn nhãn Đã đổi quan điểm khi có sự kiện phủ định."
            ),
        },
        {
            "key": "g2_cost_and_replay",
            "title": "Kỷ luật Chi phí, Cache & Độ ổn định Tái lập",
            "before_label": f"Nhánh G1 đối chứng: Cache Hit {float(g2_metrics.get('g1_arm_cache_hit_ratio', g1_metrics.get('g1_cache_hit_ratio', 0.50))) * 100:.1f}%",
            "after_label": (
                f"Sau G2: Lượt AI/bước {float(g2_metrics.get('llm_calls_increase_pct', 0.0)):+.1f}% · "
                f"USD/bước {float(g2_metrics.get('usd_per_step_increase_pct', 0.0)):+.1f}% · Tổng chi ${g2_cost:.2f}"
                if has_g2
                else "Sẵn sàng kiểm chứng trong trần $5.00 USD"
            ),
            "target_label_vi": "Mục tiêu: Lượt AI ≤ +25%, chi phí/bước ≤ +20%, tái lập 100% & Cache không sụt > 5%",
            "passed": bool(g2_gates.get("cost_and_stability_passed")) if has_g2 else None,
            "summary_vi": str(
                g2_metrics.get("stability_summary_vi")
                or "Nhờ cache vector trên đĩa và gộp batch phản tư, chi phí chỉ nhích rất nhẹ trong khi giữ 100% tái lập chuẩn tắc."
            ),
        },
    ]

    has_g3 = bool(g3_data and g3_data.get("gate") == "G3")
    g3_gates = g3_data.get("gate_checks") if isinstance(g3_data.get("gate_checks"), dict) else {}
    g3_metrics = g3_data.get("metrics") if isinstance(g3_data.get("metrics"), dict) else {}
    g3_cost = float((g3_data.get("budget_summary") or {}).get("total_spent_usd") or 0.0)
    g3_ablation_rows = g3_data.get("ablation_rows") if isinstance(g3_data.get("ablation_rows"), list) else []

    g3_comparisons = [
        {
            "key": "distortion_8_modes",
            "title": "Hiệu chuẩn Bộ Kiểm Toán 8 Dạng Méo Mó",
            "before_label": "Trước G3: Chưa có thước đo định lượng 8 dạng sai lệch phân phối",
            "after_label": (
                f"Sau G3: Phát hiện {int(g3_metrics.get('synthetic_detected_count', 8))}/8 lỗi tiêm nhân tạo · "
                f"Báo nhầm {float(g3_metrics.get('synthetic_fp_rate_pct', 0.0)):.1f}%"
                if has_g3
                else "Chưa chạy hiệu chuẩn 8 dạng méo mó G3"
            ),
            "target_label_vi": "Mục tiêu: Bắt chính xác 8/8 dạng méo mó (<5% báo nhầm, 0 lỗi công thức scipy/numpy)",
            "passed": bool(g3_gates.get("synthetic_8_modes_passed")) if has_g3 else None,
            "summary_vi": str(
                g3_metrics.get("distortion_summary_vi")
                or "Tự động kiểm toán 8 dạng sai lệch chuẩn từ nghiên cứu 1,000 People cho mọi phiên chạy."
            ),
        },
        {
            "key": "say_do_gap_open_world",
            "title": "Kiểm toán Khoảng cách Nói–Làm (Say–Do Gap)",
            "before_label": "Trước G3: Chưa ghép cặp tự động phát ngôn với thao tác WebApp/CSKH",
            "after_label": (
                f"Sau G3: Độ phủ trích xuất {float(g3_metrics.get('say_do_coverage_pct', 0.0)):.0f}% · "
                f"Nói đi đôi với Làm {float(g3_metrics.get('say_do_adherence_pct', 0.0)):.1f}%"
                if has_g3
                else "Chưa chạy kiểm toán Say–Do Gap trên Thành phố Mở"
            ),
            "target_label_vi": "Mục tiêu: Phủ 100% cặp cam kết ↔ thao tác WebApp/CSKH/Kinh tế không sót log",
            "passed": bool(g3_gates.get("say_do_coverage_passed")) if has_g3 else None,
            "summary_vi": str(
                g3_metrics.get("say_do_summary_vi")
                or "Phân biệt rạch ròi giữa Nói đi đôi với làm, Lệch do ngữ cảnh/lỗi UI và Hứa suông."
            ),
        },
        {
            "key": "reliability_tvd_convergent",
            "title": "Độ Tin Cậy Đa Lượt, TVD & Hội Tụ / Phân Kỳ",
            "before_label": "Trước G3: Dễ tin nhầm 1 lần chạy ngẫu nhiên cho cả tình huống rẽ nhánh",
            "after_label": (
                f"Sau G3: Kiểm định TVD đa Suite ({int(g3_metrics.get('reliability_total_runs', 0))} lượt) · "
                f"Suite A TVD={float(g3_metrics.get('suite_a_tvd', 0.0)):.3f}"
                if has_g3
                else "Chưa chạy kiểm định đa lượt TVD trên 3 Golden Suites"
            ),
            "target_label_vi": "Mục tiêu: Gắn chuẩn TVD, phân loại Hội tụ vs Phân kỳ + Bản đồ nhánh tương lai",
            "passed": bool(g3_gates.get("reliability_integration_passed")) if has_g3 else None,
            "summary_vi": str(
                g3_metrics.get("reliability_summary_vi")
                or "Khi kịch bản Phân kỳ, giao diện tự bật cảnh báo đỏ không dùng 1 lượt chạy đơn lẻ."
            ),
        },
        {
            "key": "ablation_inv_h04",
            "title": "Cắt Bỏ Chứng Minh Giá Trị 4 Trụ Cột G1+G2 (INV-H04)",
            "before_label": "Trước G3: Chưa có kiểm định p-value khi tháo rời từng cơ chế đã xây",
            "after_label": (
                f"Sau G3: {int(g3_metrics.get('ablation_pillars_significant', 0))}/"
                f"{int(g3_metrics.get('ablation_pillars_tested', 4))} trụ cột đạt p < 0.05 · Tổng chi ${g3_cost:.2f}"
                if has_g3
                else "Chưa chạy ma trận Cắt bỏ 4 trụ cột G1+G2"
            ),
            "target_label_vi": "Mục tiêu: 4/4 trụ cột G1+G2 tạo khác biệt thống kê thật (p < 0,05, không trang trí)",
            "passed": bool(g3_gates.get("ablation_4_pillars_passed")) if has_g3 else None,
            "summary_vi": str(
                g3_metrics.get("ablation_summary_vi")
                or "Tự động tháo rời Bản sắc 3 lớp, Bản đồ Tri thức, Trí nhớ 3 chiều và Phản tư để chứng minh giá trị thực."
            ),
        },
    ]

    has_g4 = bool(g4_data and g4_data.get("gate") == "G4")
    g4_gates = g4_data.get("gate_checks") if isinstance(g4_data.get("gate_checks"), dict) else {}
    g4_metrics = g4_data.get("metrics") if isinstance(g4_data.get("metrics"), dict) else {}
    g4_cost = float((g4_data.get("budget_summary") or {}).get("total_spent_usd") or 0.0)
    g4_comparisons = g4_data.get("g4_comparisons") if isinstance(g4_data.get("g4_comparisons"), list) else []
    if not g4_comparisons:
        g4_comparisons = [
            {
                "key": "cpu_gpu_split",
                "title": "Tách tuyến CPU (Công cụ) ↔ GPU (Hành vi) (INV-H06)",
                "before_label": "Trước G4 (G3): Mọi thao tác & suy nghĩ chạy chung 1 tuyến default",
                "after_label": (
                    f"Sau G4: CPU={int(g4_metrics.get('cpu_react_default_pct', 100))}% ReAct · "
                    f"GPU={int(g4_metrics.get('behavior_spans_count', 0))} spans · Sụt công việc {float(g4_metrics.get('task_success_drop_pct', 0.0)):.1f}%"
                    if has_g4
                    else "Chưa chạy đối chứng CPU vs. GPU Hành vi G4"
                ),
                "target_label_vi": "Mục tiêu: Sụt thành công WebApp/CSKH ≤ 3% · Tách đúng llm_role",
                "passed": bool(g4_gates.get("cpu_gpu_separation_passed")) if has_g4 else None,
                "summary_vi": "Gọi API/WebApp giữ nguyên ở CPU mặc định; thế đứng tâm lý, khảo sát và phản tư chuyển sang GPU Hành vi.",
            },
            {
                "key": "anti_rlhf_realism",
                "title": "Chống RLHF Ngoan Quá Mức & Hội chứng Isabella",
                "before_label": "Trước G4: Gật đầu/kiên nhẫn quá mức trong áp lực xã hội",
                "after_label": (
                    f"Sau G4: Phản đối/từ chối {float(g4_metrics.get('social_refusal_rate_g4', 0.0))*100:.1f}% · "
                    f"Giảm méo mó {float(g4_metrics.get('distortion_reduction_pct', 0.0)):.1f}%"
                    if has_g4
                    else "Chưa chạy kiểm định Anti-RLHF Guard"
                ),
                "target_label_vi": "Mục tiêu: Từ chối ≥ 15% dưới áp lực · Không mắc Hội chứng Isabella (>90%)",
                "passed": bool(g4_gates.get("anti_rlhf_realism_passed")) if has_g4 else None,
                "summary_vi": "Bắt tự động mọi dấu hiệu ngoan ngoãn vô điều kiện hoặc kiên nhẫn 100% trước lỗi giao diện.",
            },
            {
                "key": "whisper_and_interview",
                "title": "Phòng Lab Phản thực tế: Whisper & Phỏng vấn 0-Byte (INV-H07)",
                "before_label": "Trước G4: Hỏi trực tiếp làm thay đổi trí nhớ gốc nhân vật",
                "after_label": (
                    f"Sau G4: Whisper tạo phân nhánh {float(g4_metrics.get('whisper_divergence_rate', 0.0))*100:.1f}% · "
                    f"Phỏng vấn 10 câu 0 byte SHA-256 = {bool(g4_metrics.get('interview_zero_mutation_verified'))}"
                    if has_g4
                    else "Chưa chạy kiểm chứng Whisper & Interview 0-byte"
                ),
                "target_label_vi": "Mục tiêu: SHA-256 trước == sau qua 10 câu hỏi liên tiếp",
                "passed": bool(g4_gates.get("whisper_interview_passed")) if has_g4 else None,
                "summary_vi": "Gieo suy nghĩ kín đáo để so nhánh tương lai và phỏng vấn nội tâm không làm bẩn ký ức gốc.",
            },
            {
                "key": "empirical_calibration_gate",
                "title": "Cổng Chứng nhận Hiệu chỉnh Người thật (CALIBRATED_EMPIRICAL)",
                "before_label": "Trước G4: Mọi báo cáo luôn bị khóa ở UNVERIFIED_EXPLORATORY",
                "after_label": (
                    f"Sau G4: Thiếu consent bị chặn · Holdout Survey TVD={float(g4_metrics.get('survey_holdout_tvd', 1.0)):.3f} · Tổng chi ${g4_cost:.2f}"
                    if has_g4
                    else "Chưa chạy Cổng Hiệu chỉnh Thực nghiệm G4"
                ),
                "target_label_vi": "Mục tiêu: Thiếu đồng thuận → Từ chối; Đạt Holdout TVD < 0,20 & ≥ 80% Trần người thật",
                "passed": bool(g4_gates.get("empirical_gate_passed")) if has_g4 else None,
                "summary_vi": "Chỉ cấp nhãn CALIBRATED_EMPIRICAL khi có đủ consent_id, ẩn danh và vượt qua tập Holdout mù.",
            },
        ]

    # Check if any project-level empirical calibration promoted this project cleanly
    cal_file = _ws_root() / "benchmarks" / "humanity_charter" / "gate_g4" / "project_calibrations" / f"{project_id}.json"
    project_cal_records: list[dict[str, Any]] = []
    if cal_file.is_file():
        raw_cal = _read_json_file(cal_file)
        if isinstance(raw_cal, list):
            project_cal_records = [x for x in raw_cal if isinstance(x, dict)]
    has_promoted_cal = any(bool(r.get("promoted")) and r.get("calibration_label") == "CALIBRATED_EMPIRICAL" for r in project_cal_records)

    return {
        "success": True,
        "charter_version": "V1.1",
        "calibration_label": str(
            ("CALIBRATED_EMPIRICAL" if has_promoted_cal else None)
            or (g4_data.get("calibration_label") if has_g4 else None)
            or (g3_data.get("calibration_label") if has_g3 else None)
            or (g2_data.get("calibration_label") if has_g2 else None)
            or g1_data.get("calibration_label")
            or "UNVERIFIED_EXPLORATORY"
        ),
        "gates": {
            "G0": {"status": "PASSED", "spent_usd": round(g0_cost, 4)},
            "G1": {
                "status": ("PASSED" if g1_data.get("exit_gate_passed") else "NEEDS_TUNING") if has_g1 else "PENDING",
                "spent_usd": round(g1_cost, 4),
                "max_budget_usd": 5.0,
                "generated_at": g1_data.get("generated_at"),
            },
            "G2": {
                "status": ("PASSED" if g2_data.get("exit_gate_passed") else "NEEDS_TUNING") if has_g2 else "PENDING",
                "spent_usd": round(g2_cost, 4),
                "max_budget_usd": 5.0,
                "generated_at": g2_data.get("generated_at"),
            },
            "G3": {
                "status": ("PASSED" if g3_data.get("exit_gate_passed") else "NEEDS_TUNING") if has_g3 else "PENDING",
                "spent_usd": round(g3_cost, 4),
                "max_budget_usd": 5.0,
                "generated_at": g3_data.get("generated_at"),
            },
            "G4": {
                "status": ("PASSED" if g4_data.get("exit_gate_passed") else "NEEDS_TUNING") if has_g4 else "PENDING",
                "spent_usd": round(g4_cost, 4),
                "max_budget_usd": 5.0,
                "generated_at": g4_data.get("generated_at"),
            },
        },
        "comparisons": comparisons,
        "g2_comparisons": g2_comparisons,
        "g3_comparisons": g3_comparisons,
        "g4_comparisons": g4_comparisons,
        "g3_ablation_rows": g3_ablation_rows,
        "g3_synthetic_validation": g3_data.get("synthetic_validation") if has_g3 else None,
        "g3_reliability_suites": g3_data.get("reliability_suites") if has_g3 else [],
        "g4_cpu_gpu_summary": g4_data.get("cpu_gpu_summary") if has_g4 else None,
        "g4_whisper_demo": g4_data.get("whisper_demo") if has_g4 else None,
        "g4_interview_proof": g4_data.get("interview_proof") if has_g4 else None,
        "g4_holdout_domains": g4_data.get("holdout_domains") if has_g4 else [],
        "g4_amendments": g4_data.get("amendments") if has_g4 else [],
        "g4_lora_pipeline_status": g4_data.get("lora_pipeline_status") if has_g4 else None,
        "g4_project_calibrations": project_cal_records,
        "h3_report": h3_data if isinstance(h3_data, dict) and h3_data else None,
        "h3_ablation_rows": (
            ((h3_data.get("exp2_true_ablation") or {}).get("rows") or [])
            if isinstance(h3_data, dict)
            else []
        ),
        "h3_behavioral_domains": (
            ((h3_data.get("exp1_behavioral_debiasing") or {}).get("domains") or [])
            if isinstance(h3_data, dict)
            else []
        ),
        "voice_samples": g1_data.get("voice_samples") or [],
        "g2_query_examples": g2_data.get("query_examples") or [],
        "demo_run_id": demo_run.id if demo_run is not None else None,
        "demo_run_number": int(demo_run.run_number) if demo_run is not None else None,
        "g2_demo_run_id": g2_demo_run.id if g2_demo_run is not None else None,
        "g2_demo_run_number": int(g2_demo_run.run_number) if g2_demo_run is not None else None,
        "g3_demo_run_id": g3_demo_run.id if g3_demo_run is not None else None,
        "g3_demo_run_number": int(g3_demo_run.run_number) if g3_demo_run is not None else None,
        "g4_demo_run_id": g4_demo_run.id if g4_demo_run is not None else None,
        "g4_demo_run_number": int(g4_demo_run.run_number) if g4_demo_run is not None else None,
        "g3_demo_batch_id": g3_demo_batch.id if g3_demo_batch is not None else None,
    }


@router.get("/projects/{project_id}/humanity-charter/g3-report.html")
async def get_humanity_charter_g3_html_report(project_id: str):
    """Trả Báo cáo Kiểm toán & Cắt bỏ G3 tự chứa dạng HTML cho PO xem/lưu trực tiếp."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)

    html_path = _resolve_charter_artifact_path("gate_g3/g3_ablation_and_audit_report.html")
    if html_path is not None:
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    json_path = _resolve_charter_artifact_path("gate_g3/g3_ablation_and_audit_report.json")
    if json_path is not None:
        from agentsociety2.evaluation.ablation import render_g3_html_report

        return HTMLResponse(content=render_g3_html_report(_read_json_file(json_path)))
    raise HTTPException(status_code=404, detail="Chưa có báo cáo kiểm toán Gate G3.")


@router.get("/projects/{project_id}/humanity-charter/g4-report.html")
async def get_humanity_charter_g4_html_report(project_id: str):
    """Trả Chứng thư Hiến pháp Cuối cùng Gate G4 tự chứa dạng HTML cho PO xem/lưu trực tiếp."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)

    html_path = _resolve_charter_artifact_path("gate_g4/final_charter_attestation.html")
    if html_path is not None:
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))
    raise HTTPException(status_code=404, detail="Chưa có Chứng thư Hiến pháp Gate G4.")


class RunWhisperRequest(BaseModel):
    thought: str = Field(..., min_length=2, max_length=1500)
    target_agent_ids: list[int] | None = None
    poignancy: float = Field(0.85, ge=0.0, le=1.0)
    branch_label: str | None = Field(None, max_length=120)


@router.post("/projects/{project_id}/runs/{run_id}/whisper")
async def send_run_whisper(
    project_id: str,
    run_id: str,
    payload: RunWhisperRequest,
):
    """Gieo suy nghĩ nội tâm phản thực tế (Whisper) vào 1 hoặc nhiều nhân vật của Run (Gate G4)."""
    from agentsociety2.society.whisper import (
        WhisperDispatchSummary,
        apply_whisper_to_agent_workspace,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)

    agents_root = run_dir / "agents"
    if not agents_root.is_dir():
        raise HTTPException(status_code=404, detail="Phiên chạy chưa có thư mục nhân vật.")
    available_ids = sorted(
        int(p.name.split("_")[-1])
        for p in agents_root.iterdir()
        if p.is_dir() and p.name.startswith("agent_") and p.name.split("_")[-1].isdigit()
    )
    target_ids = (
        [int(i) for i in payload.target_agent_ids]
        if payload.target_agent_ids
        else available_ids
    )
    missing = [i for i in target_ids if i not in set(available_ids)]
    if missing:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy agent_id={missing} trong Run")

    step_meta = _read_json_file(run_dir / "SOCIETY_STEP.json")
    hazards_meta = _read_json_file(run_dir / "state" / "world_hazards.json")
    last_ev_sim_time = ""
    ev_path = run_dir / "urban_events.jsonl"
    if ev_path.is_file():
        try:
            with ev_path.open("rb") as fh:
                fh.seek(0, 2)
                fsize = fh.tell()
                fh.seek(max(0, fsize - 8192))
                tail_lines = fh.read().decode("utf-8", errors="replace").splitlines()
            for raw_ln in reversed(tail_lines):
                s_ln = raw_ln.strip()
                if not s_ln:
                    continue
                try:
                    ev_obj = json.loads(s_ln)
                except ValueError:
                    continue
                if isinstance(ev_obj, dict) and str(ev_obj.get("sim_time") or "").strip():
                    last_ev_sim_time = str(ev_obj["sim_time"]).strip()
                    break
        except OSError:
            pass
    eff_sim_time = (
        str(
            hazards_meta.get("sim_time")
            or step_meta.get("sim_time")
            or step_meta.get("current_t")
            or step_meta.get("t")
            or last_ev_sim_time
            or run.started_at
            or ""
        ).strip()
        or None
    )
    eff_step = int(step_meta.get("step_count") or hazards_meta.get("step_idx") or run.step_count or 0)
    records = [
        apply_whisper_to_agent_workspace(
            run_dir,
            aid,
            payload.thought,
            poignancy=payload.poignancy,
            sim_time=eff_sim_time,
            step_count=eff_step,
            branch_label=payload.branch_label,
        )
        for aid in target_ids
    ]
    from agentsociety2.backend.services.urban_sim.playback import evict_playback_cache

    evict_playback_cache(run_dir)
    summary = WhisperDispatchSummary(
        thought=payload.thought,
        poignancy=payload.poignancy,
        branch_label=payload.branch_label,
        target_agent_ids=target_ids,
        records=records,
    )
    return {"success": True, **summary.model_dump(mode="json")}


@router.get("/projects/{project_id}/runs/{run_id}/whispers")
async def list_run_whispers(project_id: str, run_id: str):
    """Liệt kê lịch sử các suy nghĩ thì thầm (Whisper) đã tiêm vào Run."""
    from agentsociety2.society.whisper import list_whisper_events

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
    events = list_whisper_events(run_dir)
    return {"success": True, "whispers": list(reversed(events))}


class RunInterviewRequest(BaseModel):
    questions: list[str] = Field(..., min_length=1, max_length=12)
    top_k_memories: int = Field(30, ge=1, le=30)


@router.post("/projects/{project_id}/runs/{run_id}/agents/{agent_id}/interview")
async def interview_run_agent_endpoint(
    project_id: str,
    run_id: str,
    agent_id: int,
    payload: RunInterviewRequest,
):
    """Phỏng vấn nội tâm Chỉ đọc (0-byte mutation verified by SHA-256) một nhân vật trong Run."""
    from agentsociety2.backend.services.platform_resources import (
        resolve_behavior_llm_env_override,
        resolve_llm_env_override,
    )
    from agentsociety2.config.config import get_llm_connection, is_behavior_llm_configured
    from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings
    from agentsociety2.society.interview import interview_agent_readonly

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        _, _run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        beh_env = resolve_behavior_llm_env_override(
            session, getattr(proj, "behavior_llm_config_id", None), ws
        )
        def_env = resolve_llm_env_override(session, proj.llm_config_id, ws)

    llm_role = "default"
    if beh_env:
        base_url = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_BASE") or get_llm_connection("behavior")[0]
        api_key = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_KEY") or get_llm_connection("default")[1] or ""
        model_name = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_MODEL") or get_llm_connection("behavior")[2]
        api_type = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_TYPE") or "openai"
        thinking = ThinkingSettings(policy=beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_THINKING") or "off")
        llm_role = "behavior"
        client = LLMClient(
            model_name=model_name,
            base_url=base_url,
            api_key=api_key,
            model_type="behavior",
            thinking=thinking,
            api_type=api_type,
        )
    elif bool(getattr(proj, "enable_dual_model_behavior", True)) and is_behavior_llm_configured():
        base_url, api_key, model_name = get_llm_connection("behavior")
        llm_role = "behavior"
        client = LLMClient(
            model_name=model_name,
            base_url=base_url,
            api_key=api_key or "",
            model_type="behavior",
            thinking=ThinkingSettings(policy="off"),
            api_type="openai",
        )
    elif def_env:
        base_url = def_env.get("AGENTSOCIETY_LLM_API_BASE") or get_llm_connection("default")[0]
        api_key = def_env.get("AGENTSOCIETY_LLM_API_KEY") or get_llm_connection("default")[1] or ""
        model_name = def_env.get("AGENTSOCIETY_LLM_MODEL") or get_llm_connection("default")[2]
        api_type = def_env.get("AGENTSOCIETY_LLM_API_TYPE") or "openai"
        thinking = ThinkingSettings(policy=def_env.get("AGENTSOCIETY_LLM_THINKING") or "off")
        llm_role = "default"
        client = LLMClient(
            model_name=model_name,
            base_url=base_url,
            api_key=api_key,
            model_type="default",
            thinking=thinking,
            api_type=api_type,
        )
    else:
        client = None
        model_name = None

    try:
        res = await interview_agent_readonly(
            run_dir,
            int(agent_id),
            payload.questions,
            readonly=True,
            top_k_memories=payload.top_k_memories,
            llm_client=client,
            model_name=model_name,
            llm_role=llm_role,
            verify_zero_mutation=True,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if client is None:
            raise HTTPException(status_code=500, detail=f"Lỗi phỏng vấn chỉ đọc: {exc}") from exc
        logger.warning(
            "Project LLM connection failed during read-only interview (%s); falling back to .env runtime connection.",
            exc,
        )
        fallback_role = (
            "behavior"
            if bool(getattr(proj, "enable_dual_model_behavior", True)) and is_behavior_llm_configured()
            else "default"
        )
        try:
            res = await interview_agent_readonly(
                run_dir,
                int(agent_id),
                payload.questions,
                readonly=True,
                top_k_memories=payload.top_k_memories,
                llm_client=None,
                model_name=None,
                llm_role=fallback_role,
                verify_zero_mutation=True,
            )
        except FileNotFoundError as fallback_exc:
            raise HTTPException(status_code=404, detail=str(fallback_exc)) from fallback_exc
        except Exception as fallback_exc:
            raise HTTPException(
                status_code=500,
                detail=f"Lỗi phỏng vấn chỉ đọc (kể cả fallback .env): {fallback_exc}",
            ) from fallback_exc

    return {"success": True, **res.model_dump(mode="json")}


@router.get("/projects/{project_id}/empirical-calibration/packs")
async def list_project_empirical_packs(project_id: str):
    """Liệt kê các gói Ground Truth người thật chuẩn công khai & lịch sử thẩm định dự án."""
    from agentsociety2.evaluation.empirical_calibration import list_empirical_packs_summary

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)

    cal_file = ws / "benchmarks" / "humanity_charter" / "gate_g4" / "project_calibrations" / f"{project_id}.json"
    history = _read_json_file(cal_file) if cal_file.is_file() else []
    if not isinstance(history, list):
        history = []
    return {
        "success": True,
        "packs": list_empirical_packs_summary(),
        "history": history,
    }


class EmpiricalCalibrationEvaluateRequest(BaseModel):
    run_id: str | None = None
    pack_id: str | None = None
    custom_pack: dict[str, Any] | None = None
    sim_values: list[float] | None = None
    source_mode: Literal["manual", "run_research_dashboard", "run_scientific_features"] = "manual"
    dashboard_id: str | None = None
    metric_key: str = "overall_frustration_pct"


class TestRetestCeilingRequest(BaseModel):
    wave1: list[float] = Field(..., min_length=3)
    wave2: list[float] = Field(..., min_length=3)
    scale_min: float = 0.0
    scale_max: float = 1.0
    seed: int = 42


class GuidedInterviewRequest(BaseModel):
    persona_id: str | None = None
    consent_id: str
    modules: dict[str, str] = Field(default_factory=dict)
    scrub_apartment_codes: bool = False
    has_holdout_answers: bool = False
    apply_immediately: bool = False


class RealHumanBatchImportRequest(BaseModel):
    format: Literal["csv", "jsonl"] = "csv"
    raw_content: str
    default_consent_id: str | None = None
    scrub_apartment_codes: bool = False
    apply_immediately: bool = False
    seed: int = 42


class BehaviorLogImportRequest(BaseModel):
    persona_id: str | None = None
    raw_jsonl: str
    apply_immediately: bool = False


@router.get("/projects/{project_id}/grounding-studio/templates")
async def get_grounding_studio_templates_endpoint(project_id: str):
    """Trả về khung phỏng vấn 6 mô-đun, CSV 5 người thật mẫu, log thao tác thật GUM và dữ liệu Test–Retest mẫu."""
    from agentsociety2.backend.services.urban_sim.human_grounding_studio import (
        get_grounding_studio_templates,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
    return {"success": True, **get_grounding_studio_templates()}


@router.post("/projects/{project_id}/grounding-studio/guided-interview")
async def run_guided_interview_grounding_endpoint(
    project_id: str,
    payload: GuidedInterviewRequest,
):
    """Chưng cất Phỏng vấn sâu 6 Mô-đun, ẩn danh PII & chấm điểm Grounding Quality Score (Wave H4)."""
    from agentsociety2.agent.persona_grounding import (
        GUIDED_INTERVIEW_MODULES_VI,
        compose_guided_interview_text,
        compute_grounding_quality_score,
        ground_persona,
    )

    if not str(payload.consent_id or "").strip():
        raise HTTPException(status_code=400, detail="Bắt buộc nhập mã đồng thuận consent_id (INV-H07).")

    composed, filled = compose_guided_interview_text(payload.modules)
    if len(composed) < 20:
        raise HTTPException(status_code=400, detail="Vui lòng điền ít nhất 1 mô-đun phỏng vấn có nội dung (>= 20 ký tự).")

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        target = (
            next((r for r in rows if r.id == payload.persona_id), None)
            if payload.persona_id
            else (rows[0] if rows else None)
        )
        if payload.persona_id and target is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy Persona mục tiêu.")
        base_meta = (
            {
                "agent_id": int(target.agent_id),
                "full_name": target.full_name,
                "role_code": target.role_code,
                "role_title": target.role_title,
                "group_type": target.group_type,
                "home_zone": target.home_zone,
            }
            if target is not None
            else {"agent_id": 1, "full_name": "Nhân vật phỏng vấn", "role_code": "RESIDENT"}
        )
        try:
            spec, audit = ground_persona(
                "interview_import",
                base_meta=base_meta,
                raw_interview_text=composed,
                consent_id=payload.consent_id.strip(),
                scrub_apartment_codes=bool(payload.scrub_apartment_codes),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        quality = compute_grounding_quality_score(
            consent_id=payload.consent_id.strip(),
            redaction_counts=audit.get("redaction_counts"),
            redacted_text=str(audit.get("redacted_preview") or ""),
            modules_filled=filled,
            total_modules=len(GUIDED_INTERVIEW_MODULES_VI),
            has_behavior_logs=False,
            has_holdout_answers=bool(payload.has_holdout_answers),
        )
        applied = False
        if payload.apply_immediately and target is not None:
            target.identity_spec_json = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False)
            target.updated_at = _utcnow_iso()
            session.add(target)
            session.commit()
            applied = True

    return {
        "success": True,
        "applied": applied,
        "persona_id": target.id if target is not None else None,
        "calibration_label": spec.l1.calibration_label,
        "audit": audit,
        "quality": quality,
        "identity_spec": spec.model_dump(mode="json"),
    }


@router.post("/projects/{project_id}/grounding-studio/batch-import")
async def run_real_human_batch_import_endpoint(
    project_id: str,
    payload: RealHumanBatchImportRequest,
):
    """Nạp hàng loạt hồ sơ người thật từ CSV/JSONL (Dry-run xem trước kiểm toán PII & chất lượng, hoặc Áp dụng lưu)."""
    from agentsociety2.backend.services.urban_sim.human_grounding_studio import (
        parse_real_human_batch_payload,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        by_aid = {
            int(r.agent_id): {
                "id": r.id,
                "agent_id": int(r.agent_id),
                "full_name": r.full_name,
                "role_code": r.role_code,
                "role_title": r.role_title,
                "group_type": r.group_type,
                "home_zone": r.home_zone,
            }
            for r in rows
        }
        by_role: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r.role_code and r.role_code not in by_role:
                by_role[r.role_code] = by_aid[int(r.agent_id)]

        try:
            parsed = parse_real_human_batch_payload(
                payload.raw_content,
                fmt=payload.format,
                personas_by_agent_id=by_aid,
                personas_by_role_code=by_role,
                default_consent_id=payload.default_consent_id,
                scrub_apartment_codes=bool(payload.scrub_apartment_codes),
                seed=int(payload.seed),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        applied_count = 0
        if payload.apply_immediately:
            by_db_id = {r.id: r for r in rows}
            for item in parsed.get("items") or []:
                if not item.get("ok"):
                    continue
                db_id = item.get("matched_persona_db_id")
                row_obj = by_db_id.get(db_id) if db_id else None
                if row_obj is not None and isinstance(item.get("identity_spec"), dict):
                    row_obj.identity_spec_json = json.dumps(item["identity_spec"], ensure_ascii=False)
                    row_obj.updated_at = _utcnow_iso()
                    session.add(row_obj)
                    applied_count += 1
            if applied_count > 0:
                session.commit()

    return {
        "success": True,
        "applied": bool(payload.apply_immediately),
        "applied_count": applied_count,
        **parsed,
    }


@router.post("/projects/{project_id}/grounding-studio/behavior-log-import")
async def run_behavior_log_import_endpoint(
    project_id: str,
    payload: BehaviorLogImportRequest,
):
    """Trích xuất ngưỡng ma sát & bản đồ màn hình từ nhật ký thao tác thật (Observed Computer-Use Log · GUM-style)."""
    from agentsociety2.agent.identity import PersonIdentitySpec
    from agentsociety2.agent.persona_grounding import (
        apply_observed_behavior_to_identity_spec,
        extract_observed_behavior_profile,
        ground_persona,
    )

    events: list[dict[str, Any]] = []
    for idx, ln in enumerate(str(payload.raw_jsonl or "").splitlines(), start=1):
        s = ln.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Dòng JSONL #{idx} không hợp lệ: {exc}") from exc
        if isinstance(obj, dict):
            events.append(obj)
    if not events:
        raise HTTPException(status_code=400, detail="Không có sự kiện log thao tác hợp lệ nào.")

    profile = extract_observed_behavior_profile(events)

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimPersona)
                .where(UrbanSimPersona.project_id == project_id)
                .order_by(UrbanSimPersona.agent_id)
            ).all()
        )
        target = (
            next((r for r in rows if r.id == payload.persona_id), None)
            if payload.persona_id
            else (rows[0] if rows else None)
        )
        if payload.persona_id and target is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy Persona mục tiêu.")

        spec_obj: PersonIdentitySpec | None = None
        if target is not None and getattr(target, "identity_spec_json", None):
            try:
                spec_obj = PersonIdentitySpec.model_validate(json.loads(target.identity_spec_json))
            except Exception:
                spec_obj = None
        if spec_obj is None:
            base_meta = (
                {
                    "agent_id": int(target.agent_id),
                    "full_name": target.full_name,
                    "role_code": target.role_code,
                    "role_title": target.role_title,
                    "group_type": target.group_type,
                    "home_zone": target.home_zone,
                }
                if target is not None
                else {"agent_id": 1, "full_name": "Nhân vật"}
            )
            spec_obj, _ = ground_persona("exploratory_enriched", base_meta=base_meta)

        spec_obj = apply_observed_behavior_to_identity_spec(spec_obj, profile)
        applied = False
        if payload.apply_immediately and target is not None:
            target.identity_spec_json = json.dumps(spec_obj.model_dump(mode="json"), ensure_ascii=False)
            target.updated_at = _utcnow_iso()
            session.add(target)
            session.commit()
            applied = True

    return {
        "success": True,
        "applied": applied,
        "persona_id": target.id if target is not None else None,
        "behavior_profile": profile,
        "updated_friction_thresholds": spec_obj.l1.friction_thresholds.model_dump(mode="json"),
        "updated_epistemic_seed": spec_obj.initial_epistemic_seed,
    }


@router.post("/projects/{project_id}/empirical-calibration/test-retest-ceiling")
async def compute_project_test_retest_ceiling(
    project_id: str,
    payload: TestRetestCeilingRequest,
):
    """Tính Trần Tự Nhất Quán Con Người (Human Test–Retest Ceiling) từ dữ liệu 2 vòng khảo sát thật."""
    from agentsociety2.evaluation.empirical_calibration import (
        compute_human_test_retest_ceiling,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
    try:
        res = compute_human_test_retest_ceiling(
            payload.wave1,
            payload.wave2,
            scale_min=payload.scale_min,
            scale_max=payload.scale_max,
            seed=payload.seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "result": res}


@router.get("/projects/{project_id}/counterfactual/compare-runs")
async def compare_two_runs_counterfactual_endpoint(
    project_id: str,
    control_run_id: str = Query(..., min_length=1),
    treatment_run_id: str = Query(..., min_length=1),
):
    """Đối chiếu phản thực tế nhanh giữa 2 Run bất kỳ (Control A vs Counterfactual B) nối Multi-Dashboard H3.5."""
    from agentsociety2.backend.services.urban_sim.experiments_lab import (
        compare_two_runs_counterfactual,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        _, run_a, dir_a = _require_run_and_dir(session, ws, project_id, control_run_id)
        _, run_b, dir_b = _require_run_and_dir(session, ws, project_id, treatment_run_id)
        comparison = compare_two_runs_counterfactual(
            control_run_dir=dir_a,
            treatment_run_dir=dir_b,
            control_run=run_a,
            treatment_run=run_b,
        )
    return {"success": True, "comparison": comparison}


@router.post("/projects/{project_id}/empirical-calibration/evaluate")
async def evaluate_project_empirical_calibration(
    project_id: str,
    payload: EmpiricalCalibrationEvaluateRequest,
):
    """Chạy Cổng Hiệu chỉnh Người thật (UNVERIFIED_EXPLORATORY → CALIBRATED_EMPIRICAL)."""
    from agentsociety2.backend.services.urban_sim.human_grounding_studio import (
        extract_sim_values_from_run_source,
    )
    from agentsociety2.evaluation.distortion_audit import _extract_agent_features_from_run
    from agentsociety2.evaluation.empirical_calibration import (
        EmpiricalGroundTruthPack,
        evaluate_empirical_calibration,
        get_empirical_pack,
    )
    from agentsociety2.skills.analysis.harness.attestation import (
        validate_empirical_calibration_attestation,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        resolved_run_id = str(payload.run_id or "").strip()
        run_dir: Path | None = None
        if resolved_run_id:
            _, _run, run_dir = _require_run_and_dir(session, ws, project_id, resolved_run_id)

    if payload.custom_pack is not None:
        try:
            pack_obj: EmpiricalGroundTruthPack = EmpiricalGroundTruthPack.model_validate(
                payload.custom_pack
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Gói Ground Truth không hợp lệ: {exc}") from exc
    elif payload.pack_id:
        try:
            pack_obj = get_empirical_pack(payload.pack_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    else:
        raise HTTPException(status_code=400, detail="Cần chọn pack_id hoặc cung cấp custom_pack")

    source_meta: dict[str, Any] = {"source_mode": payload.source_mode}
    values = list(payload.sim_values or [])
    if payload.source_mode in {"run_research_dashboard", "run_scientific_features"}:
        if run_dir is None:
            raise HTTPException(status_code=400, detail="Cần chọn run_id khi rút phân phối trực tiếp từ phiên chạy.")
        try:
            extracted = extract_sim_values_from_run_source(
                run_dir,
                source_mode=payload.source_mode,
                dashboard_id=payload.dashboard_id,
                metric_key=payload.metric_key,
            )
            values = extracted["values"]
            source_meta = extracted["source_meta"]
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif not values and run_dir is not None:
        feats = _extract_agent_features_from_run(run_dir)
        values = [float(x) for x in (feats.get("values") or [])]
        source_meta = {"source_mode": "run_auto_features", "run_id": resolved_run_id, "sample_n": len(values)}

    res = evaluate_empirical_calibration(
        values,
        pack_obj,
        run_id=resolved_run_id or f"manual_{project_id}",
        source_meta=source_meta,
    )
    res_dict = res.model_dump(mode="json")
    att_errors = validate_empirical_calibration_attestation(res_dict)
    if att_errors:
        res_dict["promoted"] = False
        res_dict["calibration_label"] = "UNVERIFIED_EXPLORATORY"
        res_dict["denial_reasons_vi"] = list(res_dict.get("denial_reasons_vi") or []) + att_errors

    cal_file = ws / "benchmarks" / "humanity_charter" / "gate_g4" / "project_calibrations" / f"{project_id}.json"
    cal_file.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if cal_file.is_file():
        raw_prev = _read_json_file(cal_file)
        if isinstance(raw_prev, list):
            existing = [x for x in raw_prev if isinstance(x, dict)]
    existing.insert(0, {**res_dict, "evaluated_at": _utcnow_iso()})
    cal_file.write_text(
        json.dumps(existing[:20], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return {"success": True, "result": res_dict}


@router.get("/projects/{project_id}/runs/{run_id}/scientific-audit")
async def get_run_scientific_audit(
    project_id: str,
    run_id: str,
    refresh: bool = Query(default=False),
):
    """Trả kết quả Kiểm toán Khoa học G3 (8 dạng méo mó + Say–Do Gap) cho 1 phiên chạy."""
    from agentsociety2.backend.services.urban_sim.experiments_lab import (
        build_run_scientific_audit,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        payload = build_run_scientific_audit(run_dir, run=run, force_refresh=refresh)
        return {"success": True, **payload}


@router.get("/projects/{project_id}/runs/{run_id}/scientific-audit/report.html")
async def get_run_scientific_audit_html(
    project_id: str,
    run_id: str,
    refresh: bool = Query(default=False),
):
    """Trả báo cáo HTML tự chứa (8 Dạng Méo Mó + Say–Do Gap) cho 1 phiên chạy."""
    from agentsociety2.backend.services.urban_sim.experiments_lab import (
        build_run_scientific_audit,
        render_run_scientific_audit_html,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, run, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        payload = build_run_scientific_audit(run_dir, run=run, force_refresh=refresh)
        return HTMLResponse(content=render_run_scientific_audit_html(payload))


def _load_project_persona_dicts(session: Session, project_id: str) -> list[dict[str, Any]]:
    rows = list(
        session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
    )
    return [
        {
            "id": p.id,
            "agent_id": int(p.agent_id),
            "full_name": p.full_name,
            "role_code": p.role_code,
            "role_title": p.role_title,
            "department": p.department,
            "group_type": p.group_type,
            "home_zone": p.home_zone,
            "software_access_enabled": bool(p.software_access_enabled),
            "is_active": bool(p.is_active),
        }
        for p in rows
    ]


@router.get("/research-dashboard-templates")
async def list_research_dashboard_templates():
    """Trả danh sách mẫu Bộ Dashboard Nghiên cứu chuẩn hóa theo từng nhóm đối tượng."""
    return {"success": True, "templates": get_research_dashboard_templates()}


@router.get("/projects/{project_id}/research-dashboards")
async def list_project_research_dashboards(project_id: str):
    """Liệt kê toàn bộ các Bộ Dashboard nghiên cứu đã thiết lập cho dự án kèm preview đối tượng khớp."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        personas = _load_project_persona_dicts(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimResearchDashboard)
                .where(UrbanSimResearchDashboard.project_id == project_id)
                .order_by(UrbanSimResearchDashboard.sort_order, UrbanSimResearchDashboard.created_at)
            ).all()
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            d = dashboard_row_to_dict(row)
            sel = ResearchTargetSelector.model_validate(d.get("target_selector") or {})
            matched = resolve_target_personas(personas, sel)
            d["matched_count"] = len(matched)
            d["matched_agent_ids"] = [int(m["agent_id"]) for m in matched]
            d["matched_preview_names"] = [
                f"#{m['agent_id']} {m['full_name']}" for m in matched[:8]
            ]
            items.append(d)
        return {"success": True, "dashboards": items, "total_active_personas": sum(1 for p in personas if p.get("is_active", True))}


@router.post("/projects/{project_id}/research-dashboards", status_code=201)
async def create_project_research_dashboard(
    project_id: str,
    payload: ResearchDashboardConfigPayload,
):
    """Tạo một Bộ Dashboard & Bảng hỏi Nghiên cứu độc lập mới với tập đối tượng chọn riêng."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        personas = _load_project_persona_dicts(session, project_id)
        row = UrbanSimResearchDashboard(
            project_id=project_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            research_topic=payload.research_topic.strip(),
            enabled=payload.enabled,
            auto_run_post_simulation=payload.auto_run_post_simulation,
            tone_mode=payload.tone_mode,
            target_selector_json=payload.target_selector.model_dump_json(),
            activity_categories_json=json.dumps(
                [c.model_dump() for c in payload.activity_categories], ensure_ascii=False
            ),
            questions_json=json.dumps(
                [q.model_dump() for q in payload.questions], ensure_ascii=False
            ),
            sort_order=int(payload.sort_order or 0),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        d = dashboard_row_to_dict(row)
        matched = resolve_target_personas(personas, payload.target_selector)
        d["matched_count"] = len(matched)
        d["matched_agent_ids"] = [int(m["agent_id"]) for m in matched]
        return {"success": True, "dashboard": d}


@router.put("/projects/{project_id}/research-dashboards/{dashboard_id}")
async def update_project_research_dashboard(
    project_id: str,
    dashboard_id: str,
    payload: ResearchDashboardConfigPayload,
):
    """Cập nhật cấu hình, đối tượng chọn hoặc câu hỏi của 1 Bộ Dashboard."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        row = session.get(UrbanSimResearchDashboard, dashboard_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Bộ Dashboard nghiên cứu.")
        row.name = payload.name.strip()
        row.description = payload.description.strip()
        row.research_topic = payload.research_topic.strip()
        row.enabled = payload.enabled
        row.auto_run_post_simulation = payload.auto_run_post_simulation
        row.tone_mode = payload.tone_mode
        row.target_selector_json = payload.target_selector.model_dump_json()
        row.activity_categories_json = json.dumps(
            [c.model_dump() for c in payload.activity_categories], ensure_ascii=False
        )
        row.questions_json = json.dumps(
            [q.model_dump() for q in payload.questions], ensure_ascii=False
        )
        row.sort_order = int(payload.sort_order or 0)
        row.updated_at = _utcnow_iso()
        session.add(row)
        session.commit()
        session.refresh(row)
        personas = _load_project_persona_dicts(session, project_id)
        d = dashboard_row_to_dict(row)
        matched = resolve_target_personas(personas, payload.target_selector)
        d["matched_count"] = len(matched)
        d["matched_agent_ids"] = [int(m["agent_id"]) for m in matched]
        return {"success": True, "dashboard": d}


@router.delete("/projects/{project_id}/research-dashboards/{dashboard_id}")
async def delete_project_research_dashboard(project_id: str, dashboard_id: str):
    """Xóa một Bộ Dashboard nghiên cứu khỏi dự án."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        row = session.get(UrbanSimResearchDashboard, dashboard_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Bộ Dashboard nghiên cứu.")
        session.delete(row)
        session.commit()
        return {"success": True, "deleted_id": dashboard_id}


@router.get("/projects/{project_id}/runs/{run_id}/research-dashboards")
async def get_run_research_dashboards(project_id: str, run_id: str):
    """Trả toàn bộ các Bộ Dashboard của dự án kèm kết quả đã chạy & cảm xúc live theo từng tập đối tượng."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        personas = _load_project_persona_dicts(session, project_id)
        rows = list(
            session.exec(
                select(UrbanSimResearchDashboard)
                .where(UrbanSimResearchDashboard.project_id == project_id)
                .order_by(UrbanSimResearchDashboard.sort_order, UrbanSimResearchDashboard.created_at)
            ).all()
        )
        entries: list[dict[str, Any]] = []
        for row in rows:
            d = dashboard_row_to_dict(row)
            sel = ResearchTargetSelector.model_validate(d.get("target_selector") or {})
            matched = resolve_target_personas(personas, sel)
            target_ids = [int(m["agent_id"]) for m in matched]
            saved = load_saved_dashboard_result(run_dir, d["id"])
            live_act = compute_live_activity_sentiments(
                run_dir, target_ids, d.get("activity_categories") or []
            )
            entries.append(
                {
                    "dashboard": {
                        **d,
                        "matched_count": len(matched),
                        "matched_agent_ids": target_ids,
                        "matched_preview_names": [f"#{m['agent_id']} {m['full_name']}" for m in matched[:8]],
                    },
                    "result": saved,
                    "live_activity_sentiments": {
                        "total_pulses": live_act.get("total_pulses", 0),
                        "categories": live_act.get("categories", []),
                    },
                }
            )
        return {"success": True, "dashboards": entries}


@router.post("/projects/{project_id}/runs/{run_id}/research-dashboards/{dashboard_id}/run")
async def run_research_dashboard_on_run(
    project_id: str,
    run_id: str,
    dashboard_id: str,
):
    """Chạy hoặc làm mới ngay 1 Bộ Dashboard trên phiên chạy đã hoàn tất (Chỉ đọc 0-byte INV-H07)."""
    from agentsociety2.backend.services.platform_resources import (
        resolve_behavior_llm_env_override,
        resolve_llm_env_override,
    )
    from agentsociety2.backend.services.urban_sim.research_dashboards import (
        resolve_dashboard_interview_clients,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        proj = _require_project(session, project_id)
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        row = session.get(UrbanSimResearchDashboard, dashboard_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy Bộ Dashboard nghiên cứu.")
        dash_dict = dashboard_row_to_dict(row)
        personas = _load_project_persona_dicts(session, project_id)
        sel = ResearchTargetSelector.model_validate(dash_dict.get("target_selector") or {})
        matched = resolve_target_personas(personas, sel)
        if not matched:
            raise HTTPException(
                status_code=400,
                detail="Bộ lọc đối tượng của Dashboard hiện khớp 0 nhân vật. Hãy chỉnh sửa tập đối tượng trước khi chạy.",
            )
        beh_env = resolve_behavior_llm_env_override(
            session, getattr(proj, "behavior_llm_config_id", None), ws
        )
        def_env = resolve_llm_env_override(session, proj.llm_config_id, ws)
        enable_dual = bool(getattr(proj, "enable_dual_model_behavior", True))

    client, model_name, llm_role, fallback_client, fallback_model = resolve_dashboard_interview_clients(
        beh_env=beh_env,
        def_env=def_env,
        enable_dual=enable_dual,
    )

    result = await execute_research_dashboard_for_run(
        run_dir,
        dash_dict,
        matched,
        llm_client=client,
        model_name=model_name,
        llm_role=llm_role,
        fallback_llm_client=fallback_client,
        fallback_model_name=fallback_model,
    )
    return {"success": True, "result": result}


@router.get("/projects/{project_id}/runs/{run_id}/research-dashboards/{dashboard_id}/export")
async def export_run_research_dashboard(
    project_id: str,
    run_id: str,
    dashboard_id: str,
    format: Literal["csv", "json"] = Query(default="csv"),
):
    """Xuất CSV (UTF-8 BOM) hoặc JSON kết quả 1 Bộ Dashboard của Run."""
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        saved = load_saved_dashboard_result(run_dir, dashboard_id)
        if saved is None:
            raise HTTPException(
                status_code=404,
                detail="Chưa có kết quả đã chạy cho Bộ Dashboard này trong Run. Hãy bấm 'Chạy Dashboard' trước khi xuất.",
            )
        if format == "json":
            return Response(
                content=json.dumps(saved, ensure_ascii=False, indent=2),
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="{run_id}_{dashboard_id}.json"'
                },
            )
        csv_text = render_research_dashboard_csv(saved)
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{run_id}_{dashboard_id}.csv"'
            },
        )


# ==================== PHASE 1: DOMAIN PACKS, PHYSICAL ASSETS & VEHICLE FLEET (WI-03) ====================


class ApplyDomainPackRequest(BaseModel):
    pack_key: str = Field(..., min_length=1, max_length=120)
    replace_existing: bool = False


class PlacedAssetCreateRequest(BaseModel):
    asset_code: str | None = Field(None, max_length=120)
    asset_key: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=200)
    category: Literal["portable_tool", "infrastructure", "vehicle", "cosmetic_prop"] = "portable_tool"
    icon_emoji: str = "📦"
    zone_key: str = Field(..., min_length=1, max_length=120)
    x_pct: float = Field(50.0, ge=0.0, le=100.0)
    y_pct: float = Field(50.0, ge=0.0, le=100.0)
    floor: int = 0
    status: Literal["AVAILABLE", "CHECKED_OUT", "DEPLOYED", "IN_USE", "BROKEN", "MAINTENANCE"] = "AVAILABLE"
    durability: float = Field(100.0, ge=0.0, le=1000.0)
    queue_capacity: int = Field(0, ge=0, le=500)
    properties: dict[str, Any] = Field(default_factory=dict)


class PlacedAssetUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    zone_key: str | None = Field(None, min_length=1, max_length=120)
    x_pct: float | None = Field(None, ge=0.0, le=100.0)
    y_pct: float | None = Field(None, ge=0.0, le=100.0)
    floor: int | None = None
    status: Literal["AVAILABLE", "CHECKED_OUT", "DEPLOYED", "IN_USE", "BROKEN", "MAINTENANCE"] | None = None
    durability: float | None = Field(None, ge=0.0, le=1000.0)
    queue_capacity: int | None = Field(None, ge=0, le=500)
    properties: dict[str, Any] | None = None


class VehicleCreateRequest(BaseModel):
    vehicle_code: str | None = Field(None, max_length=120)
    asset_key: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=200)
    vehicle_type: Literal["motorbike", "car", "service_ev", "emergency", "utility"] = "service_ev"
    icon_emoji: str = "🚗"
    zone_key: str = Field(..., min_length=1, max_length=120)
    x_pct: float = Field(50.0, ge=0.0, le=100.0)
    y_pct: float = Field(50.0, ge=0.0, le=100.0)
    floor: int = 0
    speed_mps: float = Field(6.0, ge=0.5, le=50.0)
    capacity: int = Field(2, ge=1, le=60)
    fuel_or_battery_pct: float = Field(100.0, ge=0.0, le=100.0)
    status: Literal["PARKED", "IN_USE", "BROKEN", "MAINTENANCE"] = "PARKED"
    properties: dict[str, Any] = Field(default_factory=dict)


class VehicleUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    zone_key: str | None = Field(None, min_length=1, max_length=120)
    x_pct: float | None = Field(None, ge=0.0, le=100.0)
    y_pct: float | None = Field(None, ge=0.0, le=100.0)
    floor: int | None = None
    speed_mps: float | None = Field(None, ge=0.5, le=50.0)
    capacity: int | None = Field(None, ge=1, le=60)
    fuel_or_battery_pct: float | None = Field(None, ge=0.0, le=100.0)
    status: Literal["PARKED", "IN_USE", "BROKEN", "MAINTENANCE"] | None = None
    properties: dict[str, Any] | None = None


def _serialize_placed_asset(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "asset_code": row.asset_code,
        "asset_key": row.asset_key,
        "name": row.name,
        "category": row.category,
        "icon_emoji": row.icon_emoji,
        "zone_key": row.zone_key,
        "x_pct": float(row.x_pct),
        "y_pct": float(row.y_pct),
        "floor": int(row.floor),
        "status": row.status,
        "durability": float(row.durability),
        "queue_capacity": int(row.queue_capacity),
        "holder_agent_id": row.holder_agent_id,
        "properties": _parse_json_dict(row.properties_json),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _serialize_vehicle(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "vehicle_code": row.vehicle_code,
        "asset_key": row.asset_key,
        "name": row.name,
        "vehicle_type": row.vehicle_type,
        "icon_emoji": row.icon_emoji,
        "zone_key": row.zone_key,
        "x_pct": float(row.x_pct),
        "y_pct": float(row.y_pct),
        "floor": int(row.floor),
        "speed_mps": float(row.speed_mps),
        "capacity": int(row.capacity),
        "fuel_or_battery_pct": float(row.fuel_or_battery_pct),
        "status": row.status,
        "driver_agent_id": row.driver_agent_id,
        "properties": _parse_json_dict(row.properties_json),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("/domain-packs")
async def get_domain_packs():
    """Liệt kê tất cả Business Domain Packs và thư viện vật thể vật lý kèm theo."""
    from agentsociety2.backend.services.urban_sim.domain_packs import list_domain_packs

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        items = list_domain_packs(session)
        return {"success": True, "items": items}


@router.post("/domain-packs")
async def create_custom_domain_pack(manifest: dict[str, Any]):
    """Đăng ký mới hoặc cập nhật một Business Domain Pack tùy chỉnh."""
    from agentsociety2.backend.services.urban_sim.domain_packs import register_custom_domain_pack

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        try:
            pack = register_custom_domain_pack(session, manifest)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Manifest Domain Pack không hợp lệ: {exc}") from exc
        return {"success": True, "pack": pack}


@router.post("/projects/{project_id}/domain-pack/apply")
async def apply_project_domain_pack(project_id: str, payload: ApplyDomainPackRequest):
    """Áp dụng Business Domain Pack (vật thể + đội xe mặc định) vào dự án."""
    from agentsociety2.backend.services.urban_sim.domain_packs import apply_domain_pack_to_project

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        try:
            summary = apply_domain_pack_to_project(
                session,
                project,
                payload.pack_key.strip(),
                replace_existing=bool(payload.replace_existing),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        session.commit()
        return {"success": True, "result": summary}


@router.get("/projects/{project_id}/assets")
async def list_project_assets(project_id: str):
    """Liệt kê các vật thể/dụng cụ/hạ tầng vật lý đã đặt trên bản đồ dự án."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPlacedAsset

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimPlacedAsset)
            .where(UrbanSimPlacedAsset.project_id == project_id)
            .order_by(UrbanSimPlacedAsset.category, UrbanSimPlacedAsset.asset_code)
        ).all()
        return {"success": True, "items": [_serialize_placed_asset(r) for r in rows]}


@router.post("/projects/{project_id}/assets")
async def create_project_asset(project_id: str, payload: PlacedAssetCreateRequest):
    """Đặt mới một vật thể/công cụ/hạ tầng lên bản đồ 2D của dự án."""
    import uuid as _uuid
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPlacedAsset

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        acode = (payload.asset_code or "").strip() or f"AST-{payload.asset_key[:8].upper()}-{_uuid.uuid4().hex[:4].upper()}"
        dup = session.exec(
            select(UrbanSimPlacedAsset).where(
                UrbanSimPlacedAsset.project_id == project_id,
                UrbanSimPlacedAsset.asset_code == acode,
            )
        ).first()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Mã vật thể '{acode}' đã tồn tại trong dự án.")
        row = UrbanSimPlacedAsset(
            project_id=project_id,
            asset_code=acode,
            asset_key=payload.asset_key.strip(),
            name=payload.name.strip(),
            category=payload.category,
            icon_emoji=payload.icon_emoji.strip() or "📦",
            zone_key=payload.zone_key.strip(),
            x_pct=round(float(payload.x_pct), 2),
            y_pct=round(float(payload.y_pct), 2),
            floor=int(payload.floor),
            status=payload.status,
            durability=float(payload.durability),
            queue_capacity=int(payload.queue_capacity),
            properties_json=json.dumps(payload.properties or {}, ensure_ascii=False),
        )
        session.add(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        session.refresh(row)
        return {"success": True, "asset": _serialize_placed_asset(row)}


@router.put("/projects/{project_id}/assets/{asset_id}")
async def update_project_asset(project_id: str, asset_id: str, payload: PlacedAssetUpdateRequest):
    """Cập nhật vị trí (x_pct, y_pct, floor, zone_key) hoặc thuộc tính vật thể trên bản đồ."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPlacedAsset

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        row = session.get(UrbanSimPlacedAsset, asset_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy vật thể.")
        if payload.name is not None:
            row.name = payload.name.strip()
        if payload.zone_key is not None:
            row.zone_key = payload.zone_key.strip()
        if payload.x_pct is not None:
            row.x_pct = round(float(payload.x_pct), 2)
        if payload.y_pct is not None:
            row.y_pct = round(float(payload.y_pct), 2)
        if payload.floor is not None:
            row.floor = int(payload.floor)
        if payload.status is not None:
            row.status = payload.status
        if payload.durability is not None:
            row.durability = float(payload.durability)
        if payload.queue_capacity is not None:
            row.queue_capacity = int(payload.queue_capacity)
        if payload.properties is not None:
            row.properties_json = json.dumps(payload.properties, ensure_ascii=False)
        row.updated_at = _utcnow_iso()
        session.add(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        session.refresh(row)
        return {"success": True, "asset": _serialize_placed_asset(row)}


@router.delete("/projects/{project_id}/assets/{asset_id}")
async def delete_project_asset(project_id: str, asset_id: str):
    """Xóa một vật thể khỏi bản đồ dự án."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPlacedAsset

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        row = session.get(UrbanSimPlacedAsset, asset_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy vật thể.")
        session.delete(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        return {"success": True, "deleted_id": asset_id}


@router.get("/projects/{project_id}/vehicles")
async def list_project_vehicles(project_id: str):
    """Liệt kê đội phương tiện đã đặt trong dự án."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimVehicleFleet

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        rows = session.exec(
            select(UrbanSimVehicleFleet)
            .where(UrbanSimVehicleFleet.project_id == project_id)
            .order_by(UrbanSimVehicleFleet.vehicle_code)
        ).all()
        return {"success": True, "items": [_serialize_vehicle(r) for r in rows]}


@router.post("/projects/{project_id}/vehicles")
async def create_project_vehicle(project_id: str, payload: VehicleCreateRequest):
    """Thêm mới một phương tiện vào bản đồ dự án."""
    import uuid as _uuid
    from agentsociety2.backend.services.urban_sim.db import UrbanSimVehicleFleet

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        vcode = (payload.vehicle_code or "").strip() or f"VEH-{payload.vehicle_type[:6].upper()}-{_uuid.uuid4().hex[:4].upper()}"
        dup = session.exec(
            select(UrbanSimVehicleFleet).where(
                UrbanSimVehicleFleet.project_id == project_id,
                UrbanSimVehicleFleet.vehicle_code == vcode,
            )
        ).first()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Mã phương tiện '{vcode}' đã tồn tại trong dự án.")
        row = UrbanSimVehicleFleet(
            project_id=project_id,
            vehicle_code=vcode,
            asset_key=payload.asset_key.strip(),
            name=payload.name.strip(),
            vehicle_type=payload.vehicle_type,
            icon_emoji=payload.icon_emoji.strip() or "🚗",
            zone_key=payload.zone_key.strip(),
            x_pct=round(float(payload.x_pct), 2),
            y_pct=round(float(payload.y_pct), 2),
            floor=int(payload.floor),
            speed_mps=float(payload.speed_mps),
            capacity=int(payload.capacity),
            fuel_or_battery_pct=float(payload.fuel_or_battery_pct),
            status=payload.status,
            properties_json=json.dumps(payload.properties or {}, ensure_ascii=False),
        )
        session.add(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        session.refresh(row)
        return {"success": True, "vehicle": _serialize_vehicle(row)}


@router.put("/projects/{project_id}/vehicles/{vehicle_id}")
async def update_project_vehicle(project_id: str, vehicle_id: str, payload: VehicleUpdateRequest):
    """Cập nhật vị trí hoặc thuộc tính phương tiện trên bản đồ."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimVehicleFleet

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        row = session.get(UrbanSimVehicleFleet, vehicle_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy phương tiện.")
        if payload.name is not None:
            row.name = payload.name.strip()
        if payload.zone_key is not None:
            row.zone_key = payload.zone_key.strip()
        if payload.x_pct is not None:
            row.x_pct = round(float(payload.x_pct), 2)
        if payload.y_pct is not None:
            row.y_pct = round(float(payload.y_pct), 2)
        if payload.floor is not None:
            row.floor = int(payload.floor)
        if payload.speed_mps is not None:
            row.speed_mps = float(payload.speed_mps)
        if payload.capacity is not None:
            row.capacity = int(payload.capacity)
        if payload.fuel_or_battery_pct is not None:
            row.fuel_or_battery_pct = float(payload.fuel_or_battery_pct)
        if payload.status is not None:
            row.status = payload.status
        if payload.properties is not None:
            row.properties_json = json.dumps(payload.properties, ensure_ascii=False)
        row.updated_at = _utcnow_iso()
        session.add(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        session.refresh(row)
        return {"success": True, "vehicle": _serialize_vehicle(row)}


@router.delete("/projects/{project_id}/vehicles/{vehicle_id}")
async def delete_project_vehicle(project_id: str, vehicle_id: str):
    """Xóa một phương tiện khỏi dự án."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimVehicleFleet

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        project = _require_project(session, project_id)
        row = session.get(UrbanSimVehicleFleet, vehicle_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy phương tiện.")
        session.delete(row)
        project.blueprint_version = int(getattr(project, "blueprint_version", 1) or 1) + 1
        project.updated_at = _utcnow_iso()
        session.add(project)
        session.commit()
        return {"success": True, "deleted_id": vehicle_id}


# ==================== PHASE 2: 5-GATE SHOCK VERIFICATION & PROGRESSIVE LAB MEMORY (WI-05) ====================


class VerifyShockRequest(BaseModel):
    baseline_run_id: str | None = None
    inject_step: int = Field(1, ge=0, le=10000)
    k_bootstrap: int = Field(10, ge=10, le=500)


class LabMemoryIngestRequest(BaseModel):
    content: str = Field(..., min_length=2, max_length=4000)
    source_type: Literal["ai_synthetic", "run_extraction", "user_note"] = "user_note"
    persona_agent_id: int | None = None
    role_code: str | None = None
    topic: str = Field("general", max_length=80)


class LabMemoryGenerateRequest(BaseModel):
    seed: int = Field(42, ge=0, le=2_147_483_647)
    count: int = Field(6, ge=1, le=20)


@router.post("/projects/{project_id}/runs/{run_id}/verify-shock")
async def verify_run_shock(project_id: str, run_id: str, payload: VerifyShockRequest | None = None):
    """Chạy bộ kiểm chứng 5 cổng sau tiêm sự kiện (readonly=True, 0-byte mutation, INV-H05/H06/H07)."""
    from agentsociety2.evaluation.shock_verification import verify_shock_run

    req = payload or VerifyShockRequest()
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        base_dir = None
        if req.baseline_run_id:
            _, _, base_dir = _require_run_and_dir(session, ws, project_id, req.baseline_run_id)
    report = verify_shock_run(
        run_dir,
        baseline_run_dir=base_dir,
        inject_step=int(req.inject_step),
        k_bootstrap=int(req.k_bootstrap),
    )
    return {"success": True, "report": report}


@router.get("/projects/{project_id}/lab-memory")
async def get_project_lab_memory(project_id: str, limit: int = Query(100, ge=1, le=500)):
    """Liệt kê Bộ nhớ Phòng Lab tích lũy (luôn gắn nhãn UNVERIFIED_EXPLORATORY, LRU/quota 500 bản ghi)."""
    from agentsociety2.backend.services.urban_sim.progressive_lab_memory import list_lab_memory

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        data = list_lab_memory(session, project_id, limit=limit)
        return {"success": True, **data}


@router.post("/projects/{project_id}/lab-memory/ingest")
async def ingest_project_lab_memory(project_id: str, payload: LabMemoryIngestRequest):
    """Nạp ghi chú/quan sát vận hành mới vào Bộ nhớ Phòng Lab (tự ẩn danh PII, ép nhãn UNVERIFIED_EXPLORATORY)."""
    from agentsociety2.backend.services.urban_sim.progressive_lab_memory import ingest_lab_memory_note

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        try:
            res = ingest_lab_memory_note(
                session,
                project_id,
                content=payload.content,
                source_type=payload.source_type,
                persona_agent_id=payload.persona_agent_id,
                role_code=payload.role_code,
                topic=payload.topic,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        session.commit()
        return {"success": True, **res}


@router.post("/projects/{project_id}/lab-memory/generate")
async def generate_project_lab_memory(project_id: str, payload: LabMemoryGenerateRequest | None = None):
    """AI chủ động sinh dữ liệu phòng lab tổng hợp theo ngữ cảnh dự án (luôn gắn UNVERIFIED_EXPLORATORY)."""
    from agentsociety2.backend.services.urban_sim.progressive_lab_memory import generate_synthetic_lab_records

    req = payload or LabMemoryGenerateRequest()
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        res = generate_synthetic_lab_records(session, project_id, seed=req.seed, count=req.count)
        session.commit()
        return {"success": True, **res}


@router.post("/projects/{project_id}/lab-memory/extract-run/{run_id}")
async def extract_project_lab_memory_from_run(project_id: str, run_id: str):
    """Đúc kết tự động mẫu hành vi từ 1 Run đã chạy vào Bộ nhớ Phòng Lab (readonly=True)."""
    from agentsociety2.backend.services.urban_sim.progressive_lab_memory import extract_lab_patterns_from_run

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        _, _, run_dir = _require_run_and_dir(session, ws, project_id, run_id)
        res = extract_lab_patterns_from_run(session, project_id, run_dir)
        session.commit()
        return {"success": True, **res}


@router.delete("/projects/{project_id}/lab-memory/{record_id}")
async def delete_project_lab_memory_record(project_id: str, record_id: str):
    """Xóa một bản ghi khỏi Bộ nhớ Phòng Lab."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimLabMemoryRecord

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        _require_project(session, project_id)
        row = session.get(UrbanSimLabMemoryRecord, record_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi Bộ nhớ Phòng Lab.")
        session.delete(row)
        session.commit()
        return {"success": True, "deleted_id": record_id}


# ==================== PHASE 3 (WI-07): SCENARIO BLUEPRINT V2, .ASPACK.ZIP & AI MULTIMODAL CO-SETUP ====================


class StudioAiDraftRequest(BaseModel):
    prompt: str = ""
    image_base64: str | None = None
    image_filename: str | None = None
    csv_text: str | None = None
    csv_filename: str | None = None
    extra_filenames: list[str] = Field(default_factory=list)
    target_scopes: list[str] = Field(default_factory=lambda: ["zones", "assets", "personas", "events"])


class StudioApplyDiffRequest(BaseModel):
    expected_version: int = Field(..., ge=1)
    draft_blueprint: dict[str, Any]
    reason: str = "studio_apply"
    merge_mode: str = "merge"


class StudioUndoRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)


@router.get("/projects/{project_id}/blueprint")
async def get_project_blueprint(project_id: str):
    """Đọc ScenarioBlueprint v2 SSOT (0 bí mật *_enc) + danh sách Undo Snapshots."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import (
        build_scenario_blueprint_v2,
        list_undo_snapshots,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        bp = build_scenario_blueprint_v2(session, project_id, strip_pii=True)
        snaps = list_undo_snapshots(session, project_id)
        return {
            "success": True,
            "blueprint_version": bp["blueprint_version"],
            "blueprint": bp,
            "snapshots": snaps,
        }


@router.get("/projects/{project_id}/blueprint/export")
async def export_project_aspack(project_id: str):
    """Xuất gói ScenarioBlueprint v2 (.aspack.zip) tẩy sạch 100% *_enc & PII kèm SHA-256 manifest (FND-03)."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import export_aspack_zip_bytes

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        zip_bytes, manifest = export_aspack_zip_bytes(session, project_id)
    slug = str(manifest.get("project_slug") or project_id)
    ver = int(manifest.get("blueprint_version") or 1)
    fname = f"{slug}-v{ver}.aspack.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Aspack-Sha256": str(manifest.get("sha256") or ""),
        },
    )


@router.post("/projects/{project_id}/blueprint/import")
async def import_project_aspack(
    project_id: str,
    file: UploadFile = File(...),
    expected_version: int | None = Query(default=None, ge=1),
    merge_mode: str = Query(default="replace"),
):
    """Nhập .aspack.zip an toàn qua staging dir + path_security + SHA-256 + 1 SQLite transaction (FND-03)."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import import_aspack_zip_atomic

    ws = _ws_root()
    init_urban_sim_db(ws)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Tệp .aspack.zip rỗng.")
    engine = get_engine(ws)
    with Session(engine) as session:
        res = import_aspack_zip_atomic(
            session,
            project_id,
            raw,
            workspace_root=ws,
            expected_version=expected_version,
            merge_mode=merge_mode if merge_mode in {"replace", "merge"} else "replace",
        )
        session.commit()
        return {"success": True, **res}


@router.post("/projects/{project_id}/studio/ai-draft")
async def generate_studio_ai_draft(project_id: str, payload: StudioAiDraftRequest):
    """AI Multimodal Co-Setup v1 (chỉ Ảnh + Văn bản + CSV theo DEC-05) -> Staging Draft + Visual Diff Trước/Sau."""
    from agentsociety2.backend.services.urban_sim.ai_multimodal_cosetup import (
        generate_multimodal_cosetup_draft,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        res = generate_multimodal_cosetup_draft(
            session,
            project_id,
            prompt=payload.prompt,
            image_base64=payload.image_base64,
            image_filename=payload.image_filename,
            csv_text=payload.csv_text,
            csv_filename=payload.csv_filename,
            extra_filenames=payload.extra_filenames,
            target_scopes=payload.target_scopes,
        )
        return {"success": True, **res}


@router.post("/projects/{project_id}/studio/apply-diff")
async def apply_studio_blueprint_diff(project_id: str, payload: StudioApplyDiffRequest):
    """Áp dụng Staging Draft vào Dự án với Optimistic Lock blueprint_version (409 nếu xung đột) + Undo Snapshot."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import (
        apply_blueprint_draft_atomic,
    )

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        res = apply_blueprint_draft_atomic(
            session,
            project_id,
            payload.draft_blueprint,
            expected_version=payload.expected_version,
            reason=payload.reason,
            merge_mode=payload.merge_mode if payload.merge_mode in {"replace", "merge"} else "merge",
        )
        session.commit()
        return {"success": True, **res}


@router.get("/projects/{project_id}/studio/snapshots")
async def list_project_studio_snapshots(project_id: str):
    """Liệt kê lịch sử Undo Snapshots của Scenario Studio."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import list_undo_snapshots

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        items = list_undo_snapshots(session, project_id)
        return {"success": True, "items": items}


@router.post("/projects/{project_id}/studio/undo/{snapshot_id}")
async def undo_project_studio_snapshot(
    project_id: str,
    snapshot_id: str,
    payload: StudioUndoRequest | None = None,
):
    """Hoàn tác nguyên tử ScenarioBlueprint v2 về một bản lưu Undo trước đó."""
    from agentsociety2.backend.services.urban_sim.scenario_blueprint import undo_to_snapshot_atomic

    req = payload or StudioUndoRequest()
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        res = undo_to_snapshot_atomic(
            session,
            project_id,
            snapshot_id,
            expected_version=req.expected_version,
        )
        session.commit()
        return {"success": True, **res}


# =============================================================================
# Phase 4 (WI-10): Simulation State Stream WebSocket & Ephemeral Pairing Tokens (FND-04)
# =============================================================================


class PairingTokenIssueRequest(BaseModel):
    role: Literal["kiosk_readonly", "presenter_remote"] = "kiosk_readonly"
    ttl_seconds: int = Field(default=900, ge=30, le=7200)
    label: str = Field(default="", max_length=120)


class PairingTokenLockRequest(BaseModel):
    locked: bool = True


@router.post("/projects/{project_id}/runs/{run_id}/stream/pairing-tokens")
async def issue_stream_pairing_token(
    project_id: str,
    run_id: str,
    payload: PairingTokenIssueRequest,
):
    """Phát hành ephemeral signed pairing token (TTL, Lock, Revoke, RBAC FND-04) cho Kiosk / Presenter Remote."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    with Session(engine) as session:
        run = session.get(UrbanSimRun, run_id)
        if run is None or run.project_id != project_id:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy lượt chạy '{run_id}'.")

    issued = GLOBAL_PAIRING_MANAGER.issue_token(
        project_id=project_id,
        run_id=run_id,
        role=payload.role,
        ttl_seconds=payload.ttl_seconds,
        label=payload.label,
    )
    return {"success": True, "pairing": issued}


@router.get("/projects/{project_id}/runs/{run_id}/stream/pairing-tokens")
async def list_stream_pairing_tokens(project_id: str, run_id: str):
    """Liệt kê danh sách ephemeral pairing tokens (không trả lại chữ ký bí mật)."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    return {
        "success": True,
        "items": GLOBAL_PAIRING_MANAGER.list_tokens(project_id, run_id),
    }


@router.post("/projects/{project_id}/runs/{run_id}/stream/pairing-tokens/{token_id}/lock")
async def lock_stream_pairing_token(
    project_id: str,
    run_id: str,
    token_id: str,
    payload: PairingTokenLockRequest | None = None,
):
    """Khóa / mở khóa ephemeral pairing token cho đúng 1 thiết bị đang ghép đôi."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    rec = GLOBAL_PAIRING_MANAGER.lock_token(token_id, locked=(payload.locked if payload else True))
    if rec is None or rec["project_id"] != project_id or rec["run_id"] != run_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy pairing token.")
    return {"success": True, "pairing": rec}


@router.post("/projects/{project_id}/runs/{run_id}/stream/pairing-tokens/{token_id}/revoke")
async def revoke_stream_pairing_token(project_id: str, run_id: str, token_id: str):
    """Thu hồi tức thì ephemeral pairing token (FND-04)."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    rec = GLOBAL_PAIRING_MANAGER.revoke_token(token_id)
    if rec is None or rec["project_id"] != project_id or rec["run_id"] != run_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy pairing token.")
    return {"success": True, "pairing": rec}


@router.websocket("/projects/{project_id}/runs/{run_id}/stream")
async def stream_urban_sim_run_state(
    websocket: WebSocket,
    project_id: str,
    run_id: str,
    token: str | None = Query(default=None),
    hz: float = Query(default=10.0, ge=1.0, le=20.0),
):
    """WebSocket State Stream (10-20Hz O(Delta)) + RBAC Remote Control (FND-04, WI-10)."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import (
        GLOBAL_PAIRING_MANAGER,
        GLOBAL_SHOWROOM_HUB,
        BoundedFrameQueue,
        build_state_stream_snapshot,
        compute_state_delta,
    )
    from agentsociety2.backend.services.urban_sim.showroom_director import GLOBAL_SHOWROOM_DIRECTOR

    client_id = f"ws_{uuid.uuid4().hex[:10]}"
    pairing_rec = None
    effective_role = "kiosk_readonly"

    if token:
        ok, reason, rec = GLOBAL_PAIRING_MANAGER.verify_token(
            token,
            project_id=project_id,
            run_id=run_id,
            client_id=client_id,
        )
        if not ok or rec is None:
            await websocket.close(code=4401 if reason in {"TOKEN_EXPIRED", "INVALID_SIGNATURE"} else 4403, reason=reason)
            return
        pairing_rec = rec
        effective_role = rec.role

    ws_root = _ws_root()
    init_urban_sim_db(ws_root)
    engine = get_engine(ws_root)

    try:
        with Session(engine) as session:
            initial_snap = build_state_stream_snapshot(session, ws_root, project_id, run_id)
    except ValueError as exc:
        await websocket.close(code=4404, reason=str(exc))
        return

    await websocket.accept()
    initial_snap["client_role"] = effective_role
    active_ov = GLOBAL_SHOWROOM_DIRECTOR.get_active_overlay(project_id, run_id)
    if active_ov is not None:
        initial_snap["showroom_overlay"] = active_ov
    await websocket.send_json(initial_snap)

    interval = 1.0 / max(1.0, min(20.0, float(hz)))
    prev_snap = initial_snap
    frame_queue = BoundedFrameQueue(maxlen=4)
    stop_event = asyncio.Event()
    hub_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
    running_loop = asyncio.get_running_loop()
    GLOBAL_SHOWROOM_HUB.subscribe(project_id, run_id, running_loop, hub_queue)

    async def _hub_loop() -> None:
        while not stop_event.is_set():
            try:
                bmsg = await asyncio.wait_for(hub_queue.get(), timeout=0.5)
                await websocket.send_json(bmsg)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                stop_event.set()
                break
            except Exception:
                continue

    async def _push_loop() -> None:
        nonlocal prev_snap
        last_ping = asyncio.get_running_loop().time()
        while not stop_event.is_set():
            await asyncio.sleep(interval)
            if stop_event.is_set():
                break
            try:
                with Session(engine) as session:
                    curr_snap = build_state_stream_snapshot(session, ws_root, project_id, run_id)
                delta = compute_state_delta(prev_snap, curr_snap)
                if delta is not None:
                    prev_snap = curr_snap
                    frame_queue.push(delta)
                    out = frame_queue.pop()
                    if out is not None:
                        await websocket.send_json(out)
                else:
                    now_t = asyncio.get_running_loop().time()
                    if now_t - last_ping >= 5.0:
                        last_ping = now_t
                        await websocket.send_json(
                            {
                                "type": "heartbeat",
                                "seq": prev_snap.get("seq", 0),
                                "client_role": effective_role,
                                "dropped_frames": frame_queue.dropped_count,
                            }
                        )
            except (WebSocketDisconnect, RuntimeError):
                stop_event.set()
                break
            except Exception:
                # Non-fatal poll hiccup: keep stream alive
                continue

    push_task = asyncio.create_task(_push_loop())
    hub_task = asyncio.create_task(_hub_loop())
    try:
        while not stop_event.is_set():
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "").lower()
            if mtype == "ping":
                await websocket.send_json({"type": "pong", "client_role": effective_role})
            elif mtype == "request_snapshot":
                with Session(engine) as session:
                    snap = build_state_stream_snapshot(session, ws_root, project_id, run_id)
                snap["client_role"] = effective_role
                prev_snap = snap
                await websocket.send_json(snap)
            elif mtype == "remote_command":
                allowed, err_code = GLOBAL_PAIRING_MANAGER.check_write_permission(pairing_rec)
                if not allowed:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "code": err_code,
                            "detail": (
                                "Kiosk chỉ đọc không được gửi lệnh điều khiển (FND-04)."
                                if err_code == "FORBIDDEN_READONLY"
                                else "Vượt giới hạn tốc độ lệnh điều khiển (rate-limit)."
                            ),
                        }
                    )
                    continue
                action = str(msg.get("action") or "camera_preset")
                cmd_payload = msg.get("payload") or {}
                GLOBAL_SHOWROOM_HUB.broadcast(
                    project_id,
                    run_id,
                    {
                        "type": "showroom_directive",
                        "action": action,
                        "payload": cmd_payload,
                        "from_client": client_id,
                    },
                )
                await websocket.send_json(
                    {
                        "type": "control_ack",
                        "action": action,
                        "payload": cmd_payload,
                        "client_role": effective_role,
                        "accepted": True,
                    }
                )
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        stop_event.set()
        GLOBAL_SHOWROOM_HUB.unsubscribe(project_id, run_id, hub_queue)
        push_task.cancel()
        hub_task.cancel()
        for t in (push_task, hub_task):
            try:
                await t
            except asyncio.CancelledError:
                pass


# =============================================================================
# Phase 5 (WI-11): Showroom Pre-Baked Branching, Hybrid Live-Shock (<1.5s) & Pairing Exchange
# =============================================================================


class PairingCodeExchangeRequest(BaseModel):
    pairing_code: str = Field(..., min_length=4, max_length=12)


class ShowroomLiveShockRequest(BaseModel):
    shock_kind: Literal["flood", "fire", "power_water_outage", "broken_asset"] = "flood"
    label: str = Field(default="Sự cố trực tiếp Showroom", max_length=140)
    target_zone: str = Field(default="SEC_CONTROL", max_length=80)
    severity: float = Field(default=0.85, ge=0.1, le=1.0)
    asset_code: str | None = Field(default=None, max_length=80)
    token: str | None = Field(default=None)


class ShowroomBranchActivateRequest(BaseModel):
    token: str | None = Field(default=None)


def _require_presenter_remote_token(
    *,
    project_id: str,
    run_id: str,
    header_token: str | None,
    body_token: str | None = None,
) -> None:
    """Enforce FND-04: Showroom write endpoints strictly require presenter_remote token + rate limit."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    raw_token = (header_token or body_token or "").strip()
    if not raw_token:
        raise HTTPException(
            status_code=403,
            detail="FORBIDDEN_READONLY: Kiosk chỉ đọc không được gửi lệnh ghi Showroom (cần Presenter Remote token).",
        )
    ok, reason, rec = GLOBAL_PAIRING_MANAGER.verify_token(
        raw_token,
        project_id=project_id,
        run_id=run_id,
    )
    if not ok or rec is None:
        code = 401 if reason in {"TOKEN_EXPIRED", "INVALID_SIGNATURE", "INVALID_TOKEN_FORMAT"} else 403
        raise HTTPException(status_code=code, detail=f"{reason}: Token ghép đôi không hợp lệ hoặc đã thu hồi.")
    w_ok, w_err = GLOBAL_PAIRING_MANAGER.check_write_permission(rec)
    if not w_ok:
        if w_err == "RATE_LIMITED":
            raise HTTPException(
                status_code=429,
                detail="RATE_LIMITED: Vượt giới hạn tốc độ tiêm sự cố Showroom (tối đa 6 lệnh / 10 giây).",
            )
        raise HTTPException(
            status_code=403,
            detail=f"{w_err}: Vai trò Kiosk chỉ đọc không có quyền kích hoạt sự cố (FND-04).",
        )


@router.post("/projects/{project_id}/runs/{run_id}/stream/pairing-tokens/exchange")
async def exchange_stream_pairing_code(
    project_id: str,
    run_id: str,
    payload: PairingCodeExchangeRequest,
):
    """Đổi mã ghép đôi 6 ký tự trên iPad/điện thoại lấy signed ephemeral token (FND-04)."""
    from agentsociety2.backend.services.urban_sim.state_stream_protocol import GLOBAL_PAIRING_MANAGER

    ok, reason, data = GLOBAL_PAIRING_MANAGER.exchange_pairing_code(
        project_id=project_id,
        run_id=run_id,
        pairing_code=payload.pairing_code,
    )
    if not ok or data is None:
        code = 401 if reason == "TOKEN_EXPIRED" else 403 if reason in {"TOKEN_REVOKED", "TOKEN_LOCKED"} else 404
        raise HTTPException(status_code=code, detail=f"{reason}: Không thể ghép đôi bằng mã này.")
    return {"success": True, "pairing": data}


@router.get("/projects/{project_id}/runs/{run_id}/showroom/branches")
async def list_showroom_branches(project_id: str, run_id: str):
    """Liệt kê danh sách nhánh kịch bản Pre-Baked Cinema & trạng thái overlay hiện tại của Showroom."""
    from agentsociety2.backend.services.urban_sim.showroom_director import GLOBAL_SHOWROOM_DIRECTOR

    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    try:
        with Session(engine) as session:
            data = GLOBAL_SHOWROOM_DIRECTOR.list_or_build_prebaked_branches(session, ws, project_id, run_id)
        return {"success": True, **data}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/runs/{run_id}/showroom/branches/{branch_id}/activate")
async def activate_showroom_branch(
    project_id: str,
    run_id: str,
    branch_id: str,
    payload: ShowroomBranchActivateRequest | None = None,
    x_showroom_token: str | None = Header(default=None),
):
    """Chuyển tức thì sang một nhánh kịch bản Pre-Baked (yêu cầu Presenter Remote token FND-04)."""
    from agentsociety2.backend.services.urban_sim.showroom_director import GLOBAL_SHOWROOM_DIRECTOR

    _require_presenter_remote_token(
        project_id=project_id,
        run_id=run_id,
        header_token=x_showroom_token,
        body_token=payload.token if payload else None,
    )
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    try:
        with Session(engine) as session:
            res = GLOBAL_SHOWROOM_DIRECTOR.activate_prebaked_branch(session, ws, project_id, run_id, branch_id)
        return {"success": True, "overlay": res}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/runs/{run_id}/showroom/live-shock")
async def trigger_showroom_live_shock(
    project_id: str,
    run_id: str,
    payload: ShowroomLiveShockRequest,
    x_showroom_token: str | None = Header(default=None),
):
    """Tiêm Hybrid Live-Shock trực tiếp từ iPad Remote (VFX <= 200ms, phản xạ <= 1.5s, RBAC 403 & Rate-limit 429)."""
    from agentsociety2.backend.services.urban_sim.showroom_director import GLOBAL_SHOWROOM_DIRECTOR

    _require_presenter_remote_token(
        project_id=project_id,
        run_id=run_id,
        header_token=x_showroom_token,
        body_token=payload.token,
    )
    ws = _ws_root()
    init_urban_sim_db(ws)
    engine = get_engine(ws)
    try:
        with Session(engine) as session:
            res = GLOBAL_SHOWROOM_DIRECTOR.trigger_hybrid_live_shock(
                session,
                ws,
                project_id,
                run_id,
                shock_kind=payload.shock_kind,
                label=payload.label,
                target_zone=payload.target_zone,
                severity=payload.severity,
                asset_code=payload.asset_code,
            )
        return {"success": True, "overlay": res}
    except PermissionError as exc:
        raise HTTPException(status_code=429, detail=f"{exc!s}: Đã chạm trần ngân sách trình diễn Live-Shock.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/runs/{run_id}/showroom/reset")
async def reset_showroom_overlay(
    project_id: str,
    run_id: str,
    payload: ShowroomBranchActivateRequest | None = None,
    x_showroom_token: str | None = Header(default=None),
):
    """Xóa overlay sự cố trình diễn Showroom và đưa Kiosk về trạng thái gốc."""
    from agentsociety2.backend.services.urban_sim.showroom_director import GLOBAL_SHOWROOM_DIRECTOR

    _require_presenter_remote_token(
        project_id=project_id,
        run_id=run_id,
        header_token=x_showroom_token,
        body_token=payload.token if payload else None,
    )
    res = GLOBAL_SHOWROOM_DIRECTOR.reset_showroom_overlay(project_id, run_id)
    return {"success": True, **res}







