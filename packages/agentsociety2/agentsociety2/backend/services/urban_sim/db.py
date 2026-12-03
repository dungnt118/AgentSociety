"""SQLite/SQLModel schema & session management for Dynamic Urban Simulation."""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterator

from sqlalchemy import UniqueConstraint, event, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

_DB_LOCK = threading.Lock()
_ENGINE_CACHE: dict[str, object] = {}


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class UrbanSimProject(SQLModel, table=True):
    __tablename__ = "urban_sim_projects"

    id: str = Field(default_factory=lambda: _new_id("proj"), primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    description: str = ""
    default_portal_url: str = ""
    web_app_profile_json: str | None = None
    router_type: str = "react"  # "react" | "codegen"
    num_steps: int = 8
    tick_seconds: int = 900
    start_time_iso: str = "2026-06-15T08:00:00+07:00"
    max_react_turns: int = 6
    max_cost_usd_per_run: float = 5.0
    pilot_mode: bool = True
    zone_map_image_rel: str | None = None
    map_prompt: str | None = None
    map_width: int | None = None
    map_height: int | None = None
    map_aspect_ratio: float | None = None
    map_image_version: int = 0
    map_image_updated_at: str | None = None
    llm_config_id: str | None = None
    behavior_llm_config_id: str | None = None
    stamp_llm_config_id: str | None = None
    stamp_model_override: str | None = None
    enable_dual_model_behavior: bool = True
    behavioral_realism_mode: str = "authentic"  # "authentic" | "strict_qa"
    enable_sociological_debrief: bool = True
    enable_pre_shift_intention_survey: bool = True
    enable_competency_prepost_quiz: bool = False
    competency_rubric_json: str | None = None
    map_width_m: float = 300.0
    adaptive_tick_enabled: bool = False
    fractal_drainage_steps: int = 2
    humanity_mechanics_json: str | None = None
    sim_days: int = 1
    enable_emergency_skills: bool = False
    domain_pack_key: str | None = None
    enable_physical_assets: bool = True
    blueprint_version: int = 1
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


def resolve_default_persona_icon(
    role_code: str = "",
    group_type: str = "BQL",
    full_name: str = "",
) -> str:
    """Return a readable default emoji icon matching the persona's role or resident profile."""
    rc = (role_code or "").strip().upper()
    gt = (group_type or "BQL").strip().upper()
    name_low = (full_name or "").strip().lower()
    if gt == "EMERGENCY_STANDBY":
        if any(tok in rc for tok in ("FIRE", "PCCC")) or "cứu hỏa" in name_low or "pccc" in name_low:
            return "🧑‍🚒"
        if any(tok in rc for tok in ("MED", "DOC", "EMS", "NURSE")) or "bác sĩ" in name_low or "y tế" in name_low:
            return "👨‍⚕️"
        if any(tok in rc for tok in ("RESCUE", "CUU_HO")):
            return "🦺"
        if any(tok in rc for tok in ("POL", "CONG_AN", "ANTT")):
            return "👮"
        return "🚨"
    if gt == "RESIDENT":
        if any(tok in name_low for tok in ("bà ", "chị ", "cô ", "nữ")):
            return "👩"
        if any(tok in name_low for tok in ("ông ", "anh ", "chú ", "nam")):
            return "👨"
        return "🧑"
    role_map = {
        "BQL_DIRECTOR": "👔",
        "BQL_ASSISTANT": "📋",
        "BQL_RECEPTIONIST": "🛎️",
        "SEC_LEAD": "🛡️",
        "SEC_STAFF": "👮",
        "ENG_LEAD": "👷",
        "ENG_STAFF": "🔧",
        "BQL_ACCOUNTANT": "🧮",
        "CLEAN_STAFF": "🧹",
        "HOUSEKEEPING": "🧹",
    }
    if rc in role_map:
        return role_map[rc]
    if "SEC" in rc or "AN_NINH" in rc:
        return "👮"
    if "ENG" in rc or "TECH" in rc or "KY_THUAT" in rc:
        return "🔧"
    if "ACCOUNT" in rc or "KE_TOAN" in rc:
        return "🧮"
    if "RECEPT" in rc or "LE_TAN" in rc:
        return "🛎️"
    return "🧑‍💼"


class UrbanSimPersona(SQLModel, table=True):
    __tablename__ = "urban_sim_personas"

    id: str = Field(default_factory=lambda: _new_id("per"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    agent_id: int = Field(index=True)
    full_name: str
    role_code: str = Field(index=True)
    role_title: str
    department: str
    group_type: str = "BQL"  # "BQL" | "RESIDENT" | "EMERGENCY_STANDBY"
    activation_mode: str = "always_active"  # "always_active" | "standby_reserve"
    bound_event_templates_json: str = "[]"
    assigned_vehicle_key: str | None = None
    software_access_enabled: bool = True
    is_pilot_member: bool = False
    is_active: bool = True
    home_zone: str = "LOBBY_MAIN"
    avatar_icon: str | None = None
    domain_knowledge_prompt: str = ""
    initial_tasks_json: str = "[]"
    portal_url: str | None = None
    login_username: str | None = None
    login_password_enc: str | None = None
    default_activated_skill_ids_json: str | None = None
    disabled_skill_ids_json: str | None = None
    profile_traits_json: str | None = None
    persona_psych_json: str | None = None
    social_household_json: str | None = None
    identity_spec_json: str | None = None
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimAtlasConfig(SQLModel, table=True):
    __tablename__ = "urban_sim_atlas_configs"

    project_id: str = Field(foreign_key="urban_sim_projects.id", primary_key=True)
    enabled: bool = True
    atlas_api_url: str = "https://atlas.demego.vn"
    atlas_api_key_enc: str | None = None
    actor_persona: str = "END_USER"
    source_mode: str = "FEDERATED_AUTO"
    attach_screenshot_on_ask: bool = False
    quota_per_min: int = 25
    max_asks_per_tick: int = 2
    max_concurrency: int = 3
    timeout_seconds: float = 150.0
    qa_protocol_mode: str = "auto"  # "auto" | "sync" | "async_sse"
    bypass_cache: bool = False
    guardrail_mode: str = "SAFE_WRITE"  # "SAFE_WRITE" | "READ_ONLY" | "FULL_RBAC"
    record_prefix: str = "[SIM-BQL]"
    blocked_keywords_json: str = (
        '["xóa tất cả", "xóa hàng loạt", "xóa vĩnh viễn", "khóa tài khoản", '
        '"đổi mật khẩu", "chốt sổ", "bulk delete", "delete all", "close period"]'
    )
    last_verified_at: str | None = None
    last_verified_project_id: str | None = None
    last_verified_project_name: str | None = None
    last_verified_scopes_json: str = "[]"
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimConnector(SQLModel, table=True):
    """Cấu hình kênh kết nối bên ngoài tổng quát (REST / MCP / FEED / ATLAS_PRESET)."""

    __tablename__ = "urban_sim_connectors"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "connector_key",
            name="uq_urban_sim_connectors_project_key",
        ),
    )

    id: str = Field(default_factory=lambda: _new_id("conn"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    connector_key: str = Field(index=True)
    name: str
    description: str = ""
    connector_type: str = "REST"  # "REST" | "MCP" | "FEED" | "ATLAS_PRESET"
    preset_id: str | None = None
    base_url: str
    allowed_hosts_json: str = "[]"
    auth_type: str = "NONE"  # "NONE" | "API_KEY_HEADER" | "BEARER" | "BASIC"
    auth_header_name: str = "X-API-KEY"
    auth_secret_enc: str | None = None
    trust_level: str = "UNTRUSTED"  # "TRUSTED_GUIDANCE" | "UNTRUSTED"
    cache_mode: str = "live"  # "live" | "record" | "replay" | "frozen"
    operations_json: str = "[]"
    access_selector_json: str = "{}"
    mcp_manifest_hash: str | None = None
    feed_config_json: str | None = None
    timeout_seconds: float = 30.0
    max_concurrency: int = 3
    quota_per_min: int = 25
    max_calls_per_sim_hour: int = 12
    max_response_bytes: int = 2_097_152
    qa_protocol_mode: str = "auto"  # "auto" | "sync" | "async_sse"
    bypass_cache: bool = False
    enabled: bool = True
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimZone(SQLModel, table=True):
    __tablename__ = "urban_sim_zones"

    id: str = Field(default_factory=lambda: _new_id("zone"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    zone_key: str = Field(index=True)
    name: str
    zone_type: str = "OFFICE"  # "LOBBY" | "OFFICE" | "TECHNICAL" | "SECURITY" | "TOWER" | "UTILITY" | "PARKING" | "COMMERCIAL" | "OTHER"
    description: str = ""
    ambient_signals: str = ""
    sort_order: int = 0
    center_x_pct: float | None = None
    center_y_pct: float | None = None
    polygon_points_json: str | None = None
    fill_color: str | None = None
    stamp_image_rel: str | None = None
    stamp_scale: float = 1.0
    stamp_anchor_x: float = 0.5
    stamp_anchor_y: float = 0.85
    stamp_source: str | None = None
    stamp_prompt: str | None = None
    stamp_model: str | None = None
    stamp_version: int = 0
    stamp_angle_images_json: str | None = None
    model_3d_spec_json: str | None = None
    model_3d_glb_rel: str | None = None
    model_3d_source: str | None = None
    model_3d_model: str | None = None
    model_3d_version: int = 0


class UrbanSimCheckpoint(SQLModel, table=True):
    __tablename__ = "urban_sim_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "checkpoint_key",
            name="uq_urban_sim_checkpoints_project_key",
        ),
    )

    id: str = Field(default_factory=lambda: _new_id("cp"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    checkpoint_key: str = Field(index=True)
    name: str
    x_pct: float
    y_pct: float
    icon_emoji: str = "📍"
    description_md: str = ""
    zone_key: str | None = Field(default=None, index=True)
    category: str = "general"  # "security" | "facility" | "amenity" | "service" | "general"
    sort_order: int = 0
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimRun(SQLModel, table=True):
    __tablename__ = "urban_sim_runs"

    id: str = Field(default_factory=lambda: _new_id("run"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    run_number: int = 1
    run_dir: str
    status: str = "CREATED"
    pause_reason: str | None = None
    pid: int | None = None
    step_count: int = 0
    total_steps: int = 0
    active_agent_count: int = 0
    pilot_mode: bool = True
    router_type: str = "react"
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    error_message: str | None = None
    experiment_batch_id: str | None = Field(default=None, index=True)
    variant_key: str | None = None
    run_seed: int | None = None
    reproducibility_label: str | None = None
    canonical_events_hash: str | None = None
    started_at: str | None = None
    paused_at: str | None = None
    ended_at: str | None = None
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimEventTemplate(SQLModel, table=True):
    __tablename__ = "urban_sim_event_templates"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "template_key",
            name="uq_urban_sim_event_templates_project_key",
        ),
    )

    id: str = Field(default_factory=lambda: _new_id("evtpl"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    template_key: str = Field(index=True)
    name: str
    category: str = "hazard"
    description: str = ""
    severity_default: float = 0.7
    phases_json: str = "[]"
    standby_roster_json: str = "[]"
    is_builtin: bool = False
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimEventSchedule(SQLModel, table=True):
    __tablename__ = "urban_sim_event_schedules"

    id: str = Field(default_factory=lambda: _new_id("evsch"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    template_key: str = Field(index=True)
    name: str
    trigger_mode: str = "SCHEDULED"  # SCHEDULED | POISSON | MANUAL_ONLY
    start_offset_minutes: int = 30
    poisson_rate_per_day: float = 0.0
    target_zones_json: str = "[]"
    target_checkpoints_json: str = "[]"
    severity_override: float | None = None
    enabled: bool = True
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimExperimentBatch(SQLModel, table=True):
    __tablename__ = "urban_sim_experiment_batches"

    id: str = Field(default_factory=lambda: _new_id("batch"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    name: str
    description: str = ""
    status: str = "CREATED"  # CREATED | RUNNING | COMPLETED | CANCELLED | FAILED
    max_parallel_k: int = 2
    effective_parallel_k: int = 1
    admission_reason: str = ""
    variants_json: str = "[]"
    seeds_json: str = "[42, 43, 44, 45, 46]"
    reproducibility_mode: str = "STATISTICAL"  # STATISTICAL | REPLAY_STRICT
    calibration_label: str = "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"
    disable_portal_env: bool = False
    portal_account_pools_json: str = "[]"
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)
    started_at: str | None = None
    ended_at: str | None = None


class UrbanSimResearchDashboard(SQLModel, table=True):
    """Cấu hình Bộ Dashboard & Bảng hỏi Nghiên cứu Tùy biến theo Tập Đối tượng (Wave H3.5)."""

    __tablename__ = "urban_sim_research_dashboards"

    id: str = Field(default_factory=lambda: _new_id("rdash"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    name: str
    description: str = ""
    research_topic: str = ""
    enabled: bool = True
    auto_run_post_simulation: bool = True
    tone_mode: str = "candid_unfiltered"  # "candid_unfiltered" | "balanced_professional"
    target_selector_json: str = '{"mode": "custom_agents", "agent_ids": []}'
    activity_categories_json: str = "[]"
    questions_json: str = "[]"
    sort_order: int = 0
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimDomainPack(SQLModel, table=True):
    __tablename__ = "urban_sim_domain_packs"

    id: str = Field(default_factory=lambda: _new_id("pack"), primary_key=True)
    pack_key: str = Field(index=True, unique=True)
    name: str
    industry: str = "Quản lý Vận hành Đô thị"
    version: str = "1.0.0"
    description: str = ""
    is_builtin: bool = False
    manifest_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimAssetDefinition(SQLModel, table=True):
    __tablename__ = "urban_sim_asset_definitions"
    __table_args__ = (
        UniqueConstraint("pack_key", "asset_key", name="uq_urban_sim_asset_defs_pack_key"),
    )

    id: str = Field(default_factory=lambda: _new_id("adef"), primary_key=True)
    pack_key: str = Field(index=True)
    asset_key: str = Field(index=True)
    name: str
    category: str = "portable_tool"  # "portable_tool" | "infrastructure" | "vehicle" | "cosmetic_prop"
    icon_emoji: str = "📦"
    description: str = ""
    portable: bool = False
    required_roles_json: str = "[]"
    queue_capacity: int = 0
    service_duration_s: int = 60
    travel_mode: str | None = None
    speed_mps: float | None = None
    max_durability: float = 100.0
    properties_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimPlacedAsset(SQLModel, table=True):
    __tablename__ = "urban_sim_placed_assets"
    __table_args__ = (
        UniqueConstraint("project_id", "asset_code", name="uq_urban_sim_placed_assets_project_code"),
    )

    id: str = Field(default_factory=lambda: _new_id("ast"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    asset_code: str = Field(index=True)
    asset_key: str = Field(index=True)
    name: str
    category: str = "portable_tool"
    icon_emoji: str = "📦"
    zone_key: str = Field(index=True)
    x_pct: float = 50.0
    y_pct: float = 50.0
    floor: int = 0
    status: str = "AVAILABLE"  # "AVAILABLE" | "CHECKED_OUT" | "DEPLOYED" | "IN_USE" | "BROKEN" | "MAINTENANCE"
    durability: float = 100.0
    queue_capacity: int = 0
    holder_agent_id: int | None = None
    properties_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimVehicleFleet(SQLModel, table=True):
    __tablename__ = "urban_sim_vehicle_fleet"
    __table_args__ = (
        UniqueConstraint("project_id", "vehicle_code", name="uq_urban_sim_vehicle_fleet_project_code"),
    )

    id: str = Field(default_factory=lambda: _new_id("veh"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    vehicle_code: str = Field(index=True)
    asset_key: str = Field(index=True)
    name: str
    vehicle_type: str = "service_ev"  # "motorbike" | "car" | "service_ev" | "emergency" | "utility"
    vehicle_subtype: str = "general"  # "fire_truck" | "ambulance" | "rescue_van" | "police_car" | "general"
    standby_only: bool = False
    bound_event_templates_json: str = "[]"
    icon_emoji: str = "🚗"
    zone_key: str = Field(index=True)
    x_pct: float = 50.0
    y_pct: float = 50.0
    floor: int = 0
    speed_mps: float = 6.0
    capacity: int = 2
    fuel_or_battery_pct: float = 100.0
    status: str = "PARKED"  # "PARKED" | "IN_USE" | "BROKEN" | "MAINTENANCE"
    driver_agent_id: int | None = None
    properties_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class UrbanSimLabMemoryRecord(SQLModel, table=True):
    __tablename__ = "urban_sim_lab_memory"

    id: str = Field(default_factory=lambda: _new_id("lmem"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    source_type: str = "user_note"  # "ai_synthetic" | "run_extraction" | "user_note"
    persona_agent_id: int | None = None
    role_code: str | None = None
    topic: str = "general"
    content: str
    calibration_label: str = "UNVERIFIED_EXPLORATORY"
    pii_redactions_json: str = "{}"
    metadata_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso, index=True)


class UrbanSimBlueprintSnapshot(SQLModel, table=True):
    __tablename__ = "urban_sim_blueprint_snapshots"

    id: str = Field(default_factory=lambda: _new_id("bpsnap"), primary_key=True)
    project_id: str = Field(foreign_key="urban_sim_projects.id", index=True)
    blueprint_version: int = 1
    reason: str = "auto_snapshot"
    snapshot_json: str = "{}"
    created_at: str = Field(default_factory=_utcnow_iso, index=True)


def resolve_db_path(workspace_root: Path | None = None) -> Path:
    if workspace_root is not None:
        base = Path(workspace_root).resolve()
    else:
        raw = os.getenv("WORKSPACE_PATH", "").strip() or "/workspace"
        base = Path(raw).expanduser().resolve()
    db_dir = base / ".agentsociety"
    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir / "urban_sim.db"


def _ensure_urban_sim_migrations(engine) -> None:
    """Idempotent SQLite schema migration for ``urban_sim_projects``, ``urban_sim_zones`` & ``urban_sim_checkpoints``."""
    with Session(engine) as session:
        cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_projects)")).all()
        }
        changed = False
        if cols:
            project_migrations = [
                ("llm_config_id", "ALTER TABLE urban_sim_projects ADD COLUMN llm_config_id TEXT"),
                (
                    "behavior_llm_config_id",
                    "ALTER TABLE urban_sim_projects ADD COLUMN behavior_llm_config_id TEXT",
                ),
                (
                    "enable_dual_model_behavior",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_dual_model_behavior INTEGER NOT NULL DEFAULT 1",
                ),
                (
                    "behavioral_realism_mode",
                    "ALTER TABLE urban_sim_projects ADD COLUMN behavioral_realism_mode TEXT NOT NULL DEFAULT 'authentic'",
                ),
                (
                    "enable_competency_prepost_quiz",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_competency_prepost_quiz INTEGER NOT NULL DEFAULT 0",
                ),
                (
                    "enable_sociological_debrief",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_sociological_debrief INTEGER NOT NULL DEFAULT 1",
                ),
                (
                    "enable_pre_shift_intention_survey",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_pre_shift_intention_survey INTEGER NOT NULL DEFAULT 1",
                ),
                (
                    "competency_rubric_json",
                    "ALTER TABLE urban_sim_projects ADD COLUMN competency_rubric_json TEXT",
                ),
                ("map_prompt", "ALTER TABLE urban_sim_projects ADD COLUMN map_prompt TEXT"),
                ("map_width", "ALTER TABLE urban_sim_projects ADD COLUMN map_width INTEGER"),
                ("map_height", "ALTER TABLE urban_sim_projects ADD COLUMN map_height INTEGER"),
                ("map_aspect_ratio", "ALTER TABLE urban_sim_projects ADD COLUMN map_aspect_ratio REAL"),
                (
                    "map_width_m",
                    "ALTER TABLE urban_sim_projects ADD COLUMN map_width_m REAL NOT NULL DEFAULT 300.0",
                ),
                (
                    "adaptive_tick_enabled",
                    "ALTER TABLE urban_sim_projects ADD COLUMN adaptive_tick_enabled INTEGER NOT NULL DEFAULT 0",
                ),
                (
                    "fractal_drainage_steps",
                    "ALTER TABLE urban_sim_projects ADD COLUMN fractal_drainage_steps INTEGER NOT NULL DEFAULT 2",
                ),
                (
                    "humanity_mechanics_json",
                    "ALTER TABLE urban_sim_projects ADD COLUMN humanity_mechanics_json TEXT",
                ),
                (
                    "sim_days",
                    "ALTER TABLE urban_sim_projects ADD COLUMN sim_days INTEGER NOT NULL DEFAULT 1",
                ),
                (
                    "enable_emergency_skills",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_emergency_skills INTEGER NOT NULL DEFAULT 0",
                ),
                (
                    "map_image_version",
                    "ALTER TABLE urban_sim_projects ADD COLUMN map_image_version INTEGER NOT NULL DEFAULT 0",
                ),
                (
                    "map_image_updated_at",
                    "ALTER TABLE urban_sim_projects ADD COLUMN map_image_updated_at TEXT",
                ),
                (
                    "web_app_profile_json",
                    "ALTER TABLE urban_sim_projects ADD COLUMN web_app_profile_json TEXT",
                ),
                (
                    "stamp_llm_config_id",
                    "ALTER TABLE urban_sim_projects ADD COLUMN stamp_llm_config_id TEXT",
                ),
                (
                    "stamp_model_override",
                    "ALTER TABLE urban_sim_projects ADD COLUMN stamp_model_override TEXT",
                ),
                (
                    "domain_pack_key",
                    "ALTER TABLE urban_sim_projects ADD COLUMN domain_pack_key TEXT",
                ),
                (
                    "enable_physical_assets",
                    "ALTER TABLE urban_sim_projects ADD COLUMN enable_physical_assets INTEGER NOT NULL DEFAULT 1",
                ),
                (
                    "blueprint_version",
                    "ALTER TABLE urban_sim_projects ADD COLUMN blueprint_version INTEGER NOT NULL DEFAULT 1",
                ),
            ]
            for col_name, ddl in project_migrations:
                if col_name not in cols:
                    session.exec(text(ddl))
                    changed = True

        # Backfill WebAppProfile SSOT for existing projects when web_app_profile_json is NULL
        from agentsociety2.backend.services.urban_sim.web_app_presets import (
            resolve_project_web_app_profile,
        )

        existing_projects = session.exec(select(UrbanSimProject)).all()
        for proj_row in existing_projects:
            if not (getattr(proj_row, "web_app_profile_json", None) or "").strip():
                atlas_row = session.get(UrbanSimAtlasConfig, proj_row.id)
                profile_obj = resolve_project_web_app_profile(proj_row, atlas_row)
                proj_row.web_app_profile_json = profile_obj.model_dump_json()
                session.add(proj_row)
                changed = True

        zone_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_zones)")).all()
        }
        if zone_cols:
            zone_migrations = [
                (
                    "ambient_signals",
                    "ALTER TABLE urban_sim_zones ADD COLUMN ambient_signals TEXT NOT NULL DEFAULT ''",
                ),
                ("center_x_pct", "ALTER TABLE urban_sim_zones ADD COLUMN center_x_pct REAL"),
                ("center_y_pct", "ALTER TABLE urban_sim_zones ADD COLUMN center_y_pct REAL"),
                (
                    "polygon_points_json",
                    "ALTER TABLE urban_sim_zones ADD COLUMN polygon_points_json TEXT",
                ),
                ("fill_color", "ALTER TABLE urban_sim_zones ADD COLUMN fill_color TEXT"),
                ("stamp_image_rel", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_image_rel TEXT"),
                ("stamp_scale", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_scale REAL NOT NULL DEFAULT 1.0"),
                ("stamp_anchor_x", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_anchor_x REAL NOT NULL DEFAULT 0.5"),
                ("stamp_anchor_y", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_anchor_y REAL NOT NULL DEFAULT 0.85"),
                ("stamp_source", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_source TEXT"),
                ("stamp_prompt", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_prompt TEXT"),
                ("stamp_model", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_model TEXT"),
                ("stamp_version", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_version INTEGER NOT NULL DEFAULT 0"),
                ("stamp_angle_images_json", "ALTER TABLE urban_sim_zones ADD COLUMN stamp_angle_images_json TEXT"),
                ("model_3d_spec_json", "ALTER TABLE urban_sim_zones ADD COLUMN model_3d_spec_json TEXT"),
                ("model_3d_glb_rel", "ALTER TABLE urban_sim_zones ADD COLUMN model_3d_glb_rel TEXT"),
                ("model_3d_source", "ALTER TABLE urban_sim_zones ADD COLUMN model_3d_source TEXT"),
                ("model_3d_model", "ALTER TABLE urban_sim_zones ADD COLUMN model_3d_model TEXT"),
                ("model_3d_version", "ALTER TABLE urban_sim_zones ADD COLUMN model_3d_version INTEGER NOT NULL DEFAULT 0"),
            ]
            for col_name, ddl in zone_migrations:
                if col_name not in zone_cols:
                    session.exec(text(ddl))
                    changed = True

        persona_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_personas)")).all()
        }
        if persona_cols:
            persona_migrations = [
                (
                    "default_activated_skill_ids_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN default_activated_skill_ids_json TEXT",
                ),
                (
                    "disabled_skill_ids_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN disabled_skill_ids_json TEXT",
                ),
                (
                    "profile_traits_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN profile_traits_json TEXT",
                ),
                (
                    "avatar_icon",
                    "ALTER TABLE urban_sim_personas ADD COLUMN avatar_icon TEXT",
                ),
                (
                    "persona_psych_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN persona_psych_json TEXT",
                ),
                (
                    "social_household_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN social_household_json TEXT",
                ),
                (
                    "identity_spec_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN identity_spec_json TEXT",
                ),
                (
                    "activation_mode",
                    "ALTER TABLE urban_sim_personas ADD COLUMN activation_mode TEXT NOT NULL DEFAULT 'always_active'",
                ),
                (
                    "bound_event_templates_json",
                    "ALTER TABLE urban_sim_personas ADD COLUMN bound_event_templates_json TEXT NOT NULL DEFAULT '[]'",
                ),
                (
                    "assigned_vehicle_key",
                    "ALTER TABLE urban_sim_personas ADD COLUMN assigned_vehicle_key TEXT",
                ),
            ]
            for col_name, ddl in persona_migrations:
                if col_name not in persona_cols:
                    session.exec(text(ddl))
                    changed = True

        cp_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_checkpoints)")).all()
        }
        if cp_cols:
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_checkpoints_project_key "
                    "ON urban_sim_checkpoints(project_id, checkpoint_key)"
                )
            )
            changed = True

        atlas_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_atlas_configs)")).all()
        }
        if atlas_cols:
            atlas_migrations = [
                (
                    "max_concurrency",
                    "ALTER TABLE urban_sim_atlas_configs ADD COLUMN max_concurrency INTEGER NOT NULL DEFAULT 3",
                ),
                (
                    "timeout_seconds",
                    "ALTER TABLE urban_sim_atlas_configs ADD COLUMN timeout_seconds REAL NOT NULL DEFAULT 150.0",
                ),
                (
                    "qa_protocol_mode",
                    "ALTER TABLE urban_sim_atlas_configs ADD COLUMN qa_protocol_mode TEXT NOT NULL DEFAULT 'auto'",
                ),
                (
                    "bypass_cache",
                    "ALTER TABLE urban_sim_atlas_configs ADD COLUMN bypass_cache INTEGER NOT NULL DEFAULT 0",
                ),
            ]
            for col_name, ddl in atlas_migrations:
                if col_name not in atlas_cols:
                    session.exec(text(ddl))
                    changed = True

        conn_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_connectors)")).all()
        }
        if conn_cols:
            conn_migrations = [
                (
                    "qa_protocol_mode",
                    "ALTER TABLE urban_sim_connectors ADD COLUMN qa_protocol_mode TEXT NOT NULL DEFAULT 'auto'",
                ),
                (
                    "bypass_cache",
                    "ALTER TABLE urban_sim_connectors ADD COLUMN bypass_cache INTEGER NOT NULL DEFAULT 0",
                ),
            ]
            for col_name, ddl in conn_migrations:
                if col_name not in conn_cols:
                    session.exec(text(ddl))
                    changed = True
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_connectors_project_key "
                    "ON urban_sim_connectors(project_id, connector_key)"
                )
            )
            changed = True

        run_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_runs)")).all()
        }
        if run_cols:
            run_migrations = [
                ("experiment_batch_id", "ALTER TABLE urban_sim_runs ADD COLUMN experiment_batch_id TEXT"),
                ("variant_key", "ALTER TABLE urban_sim_runs ADD COLUMN variant_key TEXT"),
                ("run_seed", "ALTER TABLE urban_sim_runs ADD COLUMN run_seed INTEGER"),
                ("reproducibility_label", "ALTER TABLE urban_sim_runs ADD COLUMN reproducibility_label TEXT"),
                ("canonical_events_hash", "ALTER TABLE urban_sim_runs ADD COLUMN canonical_events_hash TEXT"),
            ]
            for col_name, ddl in run_migrations:
                if col_name not in run_cols:
                    session.exec(text(ddl))
                    changed = True

        evtpl_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_event_templates)")).all()
        }
        if evtpl_cols:
            if "standby_roster_json" not in evtpl_cols:
                session.exec(
                    text(
                        "ALTER TABLE urban_sim_event_templates "
                        "ADD COLUMN standby_roster_json TEXT NOT NULL DEFAULT '[]'"
                    )
                )
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_event_templates_project_key "
                    "ON urban_sim_event_templates(project_id, template_key)"
                )
            )
            changed = True

        # Idempotent unique indexes for Phase 1 Physical Assets & Domain Packs (FND-06)
        adef_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_asset_definitions)")).all()
        }
        if adef_cols:
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_asset_defs_pack_key "
                    "ON urban_sim_asset_definitions(pack_key, asset_key)"
                )
            )
            changed = True

        past_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_placed_assets)")).all()
        }
        if past_cols:
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_placed_assets_project_code "
                    "ON urban_sim_placed_assets(project_id, asset_code)"
                )
            )
            changed = True

        veh_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_vehicle_fleet)")).all()
        }
        if veh_cols:
            veh_migrations = [
                (
                    "vehicle_subtype",
                    "ALTER TABLE urban_sim_vehicle_fleet ADD COLUMN vehicle_subtype TEXT NOT NULL DEFAULT 'general'",
                ),
                (
                    "standby_only",
                    "ALTER TABLE urban_sim_vehicle_fleet ADD COLUMN standby_only INTEGER NOT NULL DEFAULT 0",
                ),
                (
                    "bound_event_templates_json",
                    "ALTER TABLE urban_sim_vehicle_fleet ADD COLUMN bound_event_templates_json TEXT NOT NULL DEFAULT '[]'",
                ),
            ]
            for col_name, ddl in veh_migrations:
                if col_name not in veh_cols:
                    session.exec(text(ddl))
                    changed = True
            session.exec(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_urban_sim_vehicle_fleet_project_code "
                    "ON urban_sim_vehicle_fleet(project_id, vehicle_code)"
                )
            )
            changed = True

        lmem_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_lab_memory)")).all()
        }
        if lmem_cols:
            session.exec(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_urban_sim_lab_memory_project_created "
                    "ON urban_sim_lab_memory(project_id, created_at)"
                )
            )
            changed = True

        bpsnap_cols = {
            row[1]
            for row in session.exec(text("PRAGMA table_info(urban_sim_blueprint_snapshots)")).all()
        }
        if bpsnap_cols:
            session.exec(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_urban_sim_bp_snapshots_project_ver "
                    "ON urban_sim_blueprint_snapshots(project_id, blueprint_version)"
                )
            )
            changed = True

        # Seed built-in Business Domain Packs idempotently
        if adef_cols:
            from agentsociety2.backend.services.urban_sim.domain_packs import (
                apply_domain_pack_to_project,
                ensure_builtin_domain_packs,
            )

            if ensure_builtin_domain_packs(session):
                changed = True

        # Idempotently backfill MulberryLane default zone signals & digital map geometry when missing
        if zone_cols:
            ml_proj = session.exec(
                select(UrbanSimProject).where(UrbanSimProject.slug == "mulberrylane")
            ).first()
            if ml_proj is not None:
                from agentsociety2.backend.services.urban_sim.seed_mulberrylane import (
                    MULBERRYLANE_ZONES,
                    backfill_mulberrylane_digital_map,
                )

                ml_zones = session.exec(
                    select(UrbanSimZone).where(UrbanSimZone.project_id == ml_proj.id)
                ).all()
                if ml_zones and all(not (mz.ambient_signals or "").strip() for mz in ml_zones):
                    sig_by_key = {item[0]: item[5] for item in MULBERRYLANE_ZONES if len(item) > 5}
                    for mz in ml_zones:
                        if mz.zone_key in sig_by_key:
                            mz.ambient_signals = sig_by_key[mz.zone_key]
                            session.add(mz)
                    changed = True

                if backfill_mulberrylane_digital_map(session, ml_proj):
                    changed = True

                from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
                    backfill_mulberrylane_identity_specs,
                )

                if backfill_mulberrylane_identity_specs(session, ml_proj.id) > 0:
                    changed = True

                existing_rdash = session.exec(
                    select(UrbanSimResearchDashboard.id).where(
                        UrbanSimResearchDashboard.project_id == ml_proj.id
                    )
                ).first()
                if existing_rdash is None:
                    from agentsociety2.backend.services.urban_sim.research_dashboards import (
                        get_research_dashboard_templates,
                    )

                    tpls = get_research_dashboard_templates()
                    for idx, tpl in enumerate(
                        [t for t in tpls if t.get("template_id") in {"tpl_bql_software_experience", "tpl_resident_pulse"}]
                    ):
                        session.add(
                            UrbanSimResearchDashboard(
                                project_id=ml_proj.id,
                                name=str(tpl["name"]),
                                description=str(tpl.get("description") or ""),
                                research_topic=str(tpl.get("research_topic") or ""),
                                enabled=True,
                                auto_run_post_simulation=True,
                                tone_mode=str(tpl.get("tone_mode") or "candid_unfiltered"),
                                target_selector_json=json.dumps(tpl["target_selector"], ensure_ascii=False),
                                activity_categories_json=json.dumps(tpl["activity_categories"], ensure_ascii=False),
                                questions_json=json.dumps(tpl["questions"], ensure_ascii=False),
                                sort_order=idx,
                            )
                        )
                    changed = True

                # Idempotently backfill urban_residential_ops_v1 physical assets onto MulberryLane
                if past_cols and veh_cols:
                    has_assets = session.exec(
                        select(UrbanSimPlacedAsset.id).where(
                            UrbanSimPlacedAsset.project_id == ml_proj.id
                        )
                    ).first()
                    has_vehicles = session.exec(
                        select(UrbanSimVehicleFleet.id).where(
                            UrbanSimVehicleFleet.project_id == ml_proj.id
                        )
                    ).first()
                    if has_assets is None and has_vehicles is None:
                        from agentsociety2.backend.services.urban_sim.domain_packs import (
                            apply_domain_pack_to_project,
                        )

                        apply_domain_pack_to_project(
                            session,
                            ml_proj,
                            "urban_residential_ops_v1",
                            replace_existing=False,
                        )
                        changed = True

                # Rev-3: Idempotently backfill expanded residents (ID >= 23) & default standby rosters on MulberryLane
                try:
                    from agentsociety2.backend.services.urban_sim.seed_mulberrylane import (
                        backfill_mulberrylane_expanded_residents,
                    )
                    from agentsociety2.backend.services.urban_sim.world_events import (
                        backfill_default_event_standby_rosters,
                    )

                    if backfill_mulberrylane_expanded_residents(session, ml_proj) > 0:
                        changed = True
                    if backfill_default_event_standby_rosters(session, ml_proj.id, sync_initial_standby=True) > 0:
                        changed = True
                except Exception:
                    pass

        if changed:
            session.commit()


def get_engine(workspace_root: Path | None = None):
    db_path = resolve_db_path(workspace_root)
    key = str(db_path)
    with _DB_LOCK:
        engine = _ENGINE_CACHE.get(key)
        if engine is None:
            engine = create_engine(
                f"sqlite:///{key}",
                echo=False,
                connect_args={"check_same_thread": False, "timeout": 15.0},
            )

            @event.listens_for(engine, "connect")
            def _set_sqlite_pragmas(dbapi_conn, _connection_record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL;")
                cur.execute("PRAGMA synchronous=NORMAL;")
                cur.execute("PRAGMA busy_timeout=15000;")
                cur.execute("PRAGMA foreign_keys=ON;")
                cur.close()

            SQLModel.metadata.create_all(engine)
            _ensure_urban_sim_migrations(engine)
            _ENGINE_CACHE[key] = engine
        return engine


def init_urban_sim_db(workspace_root: Path | None = None):
    # Ensure unified platform resource SQLModels are registered in SQLModel.metadata
    import agentsociety2.backend.services.platform_resources  # noqa: F401

    engine = get_engine(workspace_root)
    SQLModel.metadata.create_all(engine)
    _ensure_urban_sim_migrations(engine)
    with Session(engine) as session:
        session.exec(text("SELECT 1"))
    return engine


def get_session(workspace_root: Path | None = None) -> Iterator[Session]:
    engine = get_engine(workspace_root)
    with Session(engine) as session:
        yield session
