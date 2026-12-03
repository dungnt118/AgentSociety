"""Full Config Backup & Restore Round-Trip + Automatic SQLModel Schema-Drift Guard."""

from __future__ import annotations

import inspect
import json
import os
import struct
import tempfile
from pathlib import Path

os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, select

import agentsociety2.backend.services.platform_resources as platform_mod
import agentsociety2.backend.services.urban_sim.db as urban_db_mod
from agentsociety2.backend.app import app
from agentsociety2.backend.path_security import (
    resolve_urban_sim_3d_model,
    resolve_urban_sim_map_image,
    resolve_urban_sim_stamp_image,
)
from agentsociety2.backend.services.platform_resources import PlatformLLMConfig
from agentsociety2.backend.services.system_backup import VALID_BACKUP_SCOPES
from agentsociety2.backend.services.urban_sim.crypto import (
    decrypt_secret,
    encrypt_secret,
)
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAssetDefinition,
    UrbanSimAtlasConfig,
    UrbanSimBlueprintSnapshot,
    UrbanSimConnector,
    UrbanSimDomainPack,
    UrbanSimLabMemoryRecord,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimResearchDashboard,
    UrbanSimVehicleFleet,
    UrbanSimZone,
    get_engine,
)

EXCLUDED_RUNTIME_TABLES = {
    "urban_sim_runs",
    "urban_sim_experiment_batches",
    "platform_experiments",
}

COVERED_CONFIG_TABLES = {
    # Platform resources
    "platform_llm_configs",
    "platform_map_configs",
    "platform_agent_templates",
    "platform_agent_profiles",
    "platform_agent_configs",
    "platform_workflow_configs",
    "platform_surveys",
    # UrbanSim core + newly added 7 config tables
    "urban_sim_projects",
    "urban_sim_zones",
    "urban_sim_checkpoints",
    "urban_sim_personas",
    "urban_sim_atlas_configs",
    "urban_sim_connectors",
    "urban_sim_event_templates",
    "urban_sim_event_schedules",
    "urban_sim_domain_packs",
    "urban_sim_asset_definitions",
    "urban_sim_placed_assets",
    "urban_sim_vehicle_fleet",
    "urban_sim_research_dashboards",
    "urban_sim_lab_memory",
    "urban_sim_blueprint_snapshots",
}


def test_sqlmodel_schema_drift_guard() -> None:
    """Fail if any new non-runtime SQLModel table is added without backup coverage."""
    discovered: set[str] = set()
    for mod in (urban_db_mod, platform_mod):
        for _, obj in inspect.getmembers(mod, inspect.isclass):
            if obj is not SQLModel and issubclass(obj, SQLModel) and getattr(obj, "__tablename__", None):
                discovered.add(str(obj.__tablename__))

    unclassified = sorted(discovered - COVERED_CONFIG_TABLES - EXCLUDED_RUNTIME_TABLES)
    assert not unclassified, (
        f"Schema-Drift Guard FAILED: Unclassified SQLModel tables not covered by system_backup.py: {unclassified}"
    )
    assert len(VALID_BACKUP_SCOPES) == 15, f"Expected 15 backup scopes, got {len(VALID_BACKUP_SCOPES)}"
    print(
        f"[CHECK-A PASS] SQLModel Schema-Drift Guard: {len(discovered)} tables accounted for "
        f"({len(COVERED_CONFIG_TABLES)} backed up across {len(VALID_BACKUP_SCOPES)} scopes, "
        f"{len(EXCLUDED_RUNTIME_TABLES)} runtime tables excluded, 0 unclassified)."
    )


def _set_ws_env(ws: Path) -> None:
    os.environ["WORKSPACE_PATH"] = str(ws)
    os.environ["BACKEND_TOKEN"] = ""
    os.environ["AGENTSOCIETY_LLM_API_KEY"] = "sk-base-env-key"
    os.environ["AGENTSOCIETY_LLM_API_BASE"] = "https://api.openai.com/v1"
    os.environ.pop("URBAN_SIM_FERNET_KEY", None)
    os.environ["ADMIN_BACKUP_KEY"] = ""


def test_full_config_fresh_docker_roundtrip_all_columns_tables_assets_and_preserve_id(
    tmp_path: Path | None = None,
) -> None:
    cleanup_ctx = tempfile.TemporaryDirectory(prefix="agentsociety-bak-rt-") if tmp_path is None else None
    root_dir = Path(cleanup_ctx.name) if cleanup_ctx is not None else tmp_path
    assert root_dir is not None
    try:
        src_ws = root_dir / "src_ws"
        dst_ws = root_dir / "dst_ws"
        src_ws.mkdir(parents=True, exist_ok=True)
        dst_ws.mkdir(parents=True, exist_ok=True)

        # 1. Seed Workspace A with EVERY config table, ALL 26 newly-covered columns, 4 secret groups & binary assets
        _set_ws_env(src_ws)
        png_map = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00@\x00\x00\x00@\x08\x02\x00\x00\x00" + b"\x01" * 16
        png_stamp_0 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00 \x00\x00\x00 \x08\x06\x00\x00\x00" + b"\x02" * 16
        png_stamp_90 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00 \x00\x00\x00 \x08\x06\x00\x00\x00" + b"\x03" * 16
        png_stamp_180 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00 \x00\x00\x00 \x08\x06\x00\x00\x00" + b"\x04" * 16
        png_stamp_270 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00 \x00\x00\x00 \x08\x06\x00\x00\x00" + b"\x05" * 16
        glb_bytes = b"glTF" + struct.pack("<II", 2, 20) + b"\x00" * 8

        with TestClient(app, base_url="http://127.0.0.1:8001") as client:
            inv = client.get("/api/v1/system-backup/inventory")
            assert inv.status_code == 200
            assert len(inv.json()["data"]["scopes"]) == 15

            # Create 2 LLM configs (Main + Behavior/Stamp)
            llm_main_resp = client.post(
                "/api/llm-configs",
                json={
                    "name": "Main Planner LLM",
                    "description": "Main LLM",
                    "config": [
                        {
                            "provider": "openai",
                            "model": "gpt-5.2",
                            "base_url": "https://api.openai.com/v1",
                            "api_key": "sk-main-llm-secret-111",
                        }
                    ],
                },
            )
            assert llm_main_resp.status_code == 200
            llm_main_id = llm_main_resp.json()["data"]["id"]

            llm_beh_resp = client.post(
                "/api/llm-configs",
                json={
                    "name": "Fast Behavior & Stamp LLM",
                    "description": "Behavior LLM",
                    "config": [
                        {
                            "provider": "openai",
                            "model": "gpt-4o-mini",
                            "base_url": "https://api.openai.com/v1",
                            "api_key": "sk-behavior-llm-secret-222",
                        }
                    ],
                },
            )
            assert llm_beh_resp.status_code == 200
            llm_beh_id = llm_beh_resp.json()["data"]["id"]

        # Populate all 26 new columns + 7 new tables + binary assets directly on Source DB
        src_engine = get_engine(src_ws)
        with Session(src_engine) as session:
            proj = session.exec(
                select(UrbanSimProject).where(UrbanSimProject.slug == "mulberrylane")
            ).first()
            assert proj is not None
            orig_proj_id = proj.id

            proj.llm_config_id = llm_main_id
            proj.behavior_llm_config_id = llm_beh_id
            proj.stamp_llm_config_id = llm_beh_id
            proj.stamp_model_override = "gemini-2.5-flash-image"
            proj.enable_dual_model_behavior = False
            proj.behavioral_realism_mode = "strict_qa"
            proj.enable_pre_shift_intention_survey = False
            proj.fractal_drainage_steps = 5
            proj.humanity_mechanics_json = json.dumps({"fatigue_rate": 0.42, "empathy": True})
            proj.domain_pack_key = "custom_urban_pack"
            proj.enable_physical_assets = False
            proj.blueprint_version = 7
            proj.zone_map_image_rel = "mulberry_base_map.png"
            map_path = resolve_urban_sim_map_image(src_ws, "mulberry_base_map.png")
            map_path.parent.mkdir(parents=True, exist_ok=True)
            map_path.write_bytes(png_map)
            session.add(proj)

            zone = session.exec(
                select(UrbanSimZone).where(UrbanSimZone.project_id == orig_proj_id)
            ).first()
            assert zone is not None
            target_zone_key = zone.zone_key
            zone.stamp_image_rel = "zone_stamp_0.png"
            zone.stamp_scale = 1.45
            zone.stamp_anchor_x = 0.42
            zone.stamp_anchor_y = 0.91
            zone.stamp_source = "ai_raster"
            zone.stamp_prompt = "Isometric luxury lobby pavilion"
            zone.stamp_model = "gpt-image-1"
            zone.stamp_version = 4
            zone.stamp_angle_images_json = json.dumps(
                {"90": "zone_stamp_90.png", "180": "zone_stamp_180.png", "270": "zone_stamp_270.png"}
            )
            zone.model_3d_spec_json = json.dumps({"archetype": "lobby_pavilion", "floors": 2})
            zone.model_3d_glb_rel = "lobby_tower_3d.glb"
            zone.model_3d_source = "uploaded_glb"
            zone.model_3d_model = "meshy-v4"
            zone.model_3d_version = 3
            session.add(zone)

            for fname, payload in [
                ("zone_stamp_0.png", png_stamp_0),
                ("zone_stamp_90.png", png_stamp_90),
                ("zone_stamp_180.png", png_stamp_180),
                ("zone_stamp_270.png", png_stamp_270),
            ]:
                sp = resolve_urban_sim_stamp_image(src_ws, fname)
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_bytes(payload)
            gp = resolve_urban_sim_3d_model(src_ws, "lobby_tower_3d.glb")
            gp.parent.mkdir(parents=True, exist_ok=True)
            gp.write_bytes(glb_bytes)

            persona = session.exec(
                select(UrbanSimPersona).where(UrbanSimPersona.project_id == orig_proj_id)
            ).first()
            assert persona is not None
            target_agent_id = persona.agent_id
            persona.identity_spec_json = json.dumps({"persona_tier": "L3", "badge": "BQL-01"})
            persona.login_password_enc = encrypt_secret("PersonaSecretPass!2026", src_ws)
            session.add(persona)

            atlas = session.get(UrbanSimAtlasConfig, orig_proj_id)
            assert atlas is not None
            atlas.enabled = True
            atlas.atlas_api_url = "https://atlas.demego.vn"
            atlas.atlas_api_key_enc = encrypt_secret("da_atlas_secret_999", src_ws)
            atlas.qa_protocol_mode = "async_sse"
            atlas.bypass_cache = True
            session.add(atlas)

            session.add(
                UrbanSimConnector(
                    project_id=orig_proj_id,
                    connector_key="custom_erp_rest",
                    name="ERP Billing REST",
                    connector_type="REST",
                    base_url="https://erp.example.com",
                    auth_type="API_KEY_HEADER",
                    auth_secret_enc=encrypt_secret("erp_secret_token_888", src_ws),
                    qa_protocol_mode="sync",
                    bypass_cache=True,
                    enabled=True,
                )
            )

            # Seed ALL 7 newly-covered config tables
            session.add(
                UrbanSimDomainPack(
                    pack_key="custom_urban_pack",
                    name="Custom Urban Ops Pack",
                    industry="Quản lý Chung cư Cao cấp",
                    version="2.1.0",
                    description="Custom pack test",
                    is_builtin=False,
                    manifest_json=json.dumps({"zones": ["LOBBY", "BASEMENT"]}),
                )
            )
            session.add(
                UrbanSimAssetDefinition(
                    pack_key="custom_urban_pack",
                    asset_key="walkie_talkie",
                    name="Bộ đàm bảo vệ",
                    category="portable_tool",
                    icon_emoji="📻",
                    portable=True,
                    required_roles_json='["SEC_STAFF"]',
                    queue_capacity=2,
                    service_duration_s=45,
                    max_durability=95.0,
                    properties_json='{"range_m": 500}',
                )
            )
            session.add(
                UrbanSimPlacedAsset(
                    project_id=orig_proj_id,
                    asset_code="AST-LOBBY-01",
                    asset_key="walkie_talkie",
                    name="Bộ đàm Sảnh chính #1",
                    category="portable_tool",
                    icon_emoji="📻",
                    zone_key=target_zone_key,
                    x_pct=25.5,
                    y_pct=60.2,
                    floor=1,
                    status="AVAILABLE",
                    durability=88.5,
                    queue_capacity=1,
                    properties_json='{"channel": 3}',
                )
            )
            session.add(
                UrbanSimVehicleFleet(
                    project_id=orig_proj_id,
                    vehicle_code="EV-PATROL-01",
                    asset_key="patrol_buggy",
                    name="Xe điện tuần tra #1",
                    vehicle_type="service_ev",
                    icon_emoji="🛺",
                    zone_key=target_zone_key,
                    x_pct=12.0,
                    y_pct=84.0,
                    floor=0,
                    speed_mps=7.5,
                    capacity=4,
                    fuel_or_battery_pct=92.0,
                    status="PARKED",
                    properties_json='{"plate": "ML-01"}',
                )
            )
            session.add(
                UrbanSimResearchDashboard(
                    id="rdash_custom_01",
                    project_id=orig_proj_id,
                    name="Khảo sát Hài lòng Cư dân Q4",
                    description="Đánh giá trải nghiệm sảnh & gửi xe",
                    research_topic="Chất lượng dịch vụ lễ tân",
                    enabled=True,
                    auto_run_post_simulation=False,
                    tone_mode="balanced_professional",
                    target_selector_json='{"mode": "group", "group_type": "RESIDENT"}',
                    activity_categories_json='["parking", "reception"]',
                    questions_json='[{"id": "q1", "text": "Bạn đánh giá lễ tân thế nào?"}]',
                    sort_order=2,
                )
            )
            session.add(
                UrbanSimLabMemoryRecord(
                    id="lmem_custom_01",
                    project_id=orig_proj_id,
                    source_type="user_note",
                    persona_agent_id=target_agent_id,
                    role_code="BQL_RECEPTIONIST",
                    topic="parking_policy",
                    content="Cư dân thường hỏi về thủ tục đăng ký thẻ xe tháng thứ 2.",
                    calibration_label="VERIFIED_FIELD_NOTE",
                    pii_redactions_json='{"masked": 0}',
                    metadata_json='{"source": "po_interview"}',
                )
            )
            session.add(
                UrbanSimBlueprintSnapshot(
                    id="bpsnap_custom_01",
                    project_id=orig_proj_id,
                    blueprint_version=7,
                    reason="pre_migration_checkpoint",
                    snapshot_json=json.dumps({"version": 7, "zones_count": 5}),
                )
            )
            session.commit()

        # Export Full Backup ZIP from Workspace A
        with TestClient(app, base_url="http://127.0.0.1:8001") as client:
            exp_resp = client.post(
                "/api/v1/system-backup/export",
                json={
                    "scopes": list(VALID_BACKUP_SCOPES),
                    "include_secrets": True,
                    "passphrase": "FullDockerPass!2026",
                    "notes": "Full Docker Migration Round-Trip",
                },
            )
            assert exp_resp.status_code == 200
            backup_zip = exp_resp.content

        # 2. Restore onto Brand-New Workspace B (different .fernet.key + freshly seeded random MulberryLane ID)
        _set_ws_env(dst_ws)
        with TestClient(app, base_url="http://127.0.0.1:8001") as client:
            # Verify preview with preserve_project_ids=true
            prev_resp = client.post(
                "/api/v1/system-backup/preview",
                files={"file": ("full-backup.zip", backup_zip, "application/zip")},
                data={
                    "mode": "MERGE_UPSERT",
                    "restore_secrets": "true",
                    "passphrase": "FullDockerPass!2026",
                    "preserve_project_ids": "true",
                },
            )
            assert prev_resp.status_code == 200
            prev_data = prev_resp.json()["data"]
            assert prev_data["can_apply"] is True
            assert prev_data["totals"]["secrets_to_restore"] >= 4

            # Execute restore with preserve_project_ids=true
            rest_resp = client.post(
                "/api/v1/system-backup/restore",
                files={"file": ("full-backup.zip", backup_zip, "application/zip")},
                data={
                    "mode": "MERGE_UPSERT",
                    "restore_secrets": "true",
                    "passphrase": "FullDockerPass!2026",
                    "create_snapshot": "true",
                    "preserve_project_ids": "true",
                },
            )
            assert rest_resp.status_code == 200
            rest_data = rest_resp.json()["data"]
            assert rest_data["success"] is True

        # 3. Verify 100% fidelity on Workspace B
        assert (src_ws / ".agentsociety" / ".fernet.key").read_bytes() != (
            dst_ws / ".agentsociety" / ".fernet.key"
        ).read_bytes()

        dst_engine = get_engine(dst_ws)
        with Session(dst_engine) as session:
            # Project ID preserved identically!
            dst_proj = session.get(UrbanSimProject, orig_proj_id)
            assert dst_proj is not None, f"preserve_project_ids=True failed: expected {orig_proj_id}"
            assert dst_proj.slug == "mulberrylane"

            # Verify LLM configs & all 3 LLM FK remaps
            dst_main_llm = session.exec(
                select(PlatformLLMConfig).where(PlatformLLMConfig.name == "Main Planner LLM")
            ).first()
            dst_beh_llm = session.exec(
                select(PlatformLLMConfig).where(PlatformLLMConfig.name == "Fast Behavior & Stamp LLM")
            ).first()
            assert dst_main_llm is not None and dst_beh_llm is not None
            assert dst_proj.llm_config_id == dst_main_llm.id
            assert dst_proj.behavior_llm_config_id == dst_beh_llm.id
            assert dst_proj.stamp_llm_config_id == dst_beh_llm.id
            assert decrypt_secret(json.loads(dst_main_llm.config_json)[0]["api_key_enc"], dst_ws) == "sk-main-llm-secret-111"
            assert decrypt_secret(json.loads(dst_beh_llm.config_json)[0]["api_key_enc"], dst_ws) == "sk-behavior-llm-secret-222"

            # Verify all 11 newly-covered UrbanSimProject columns
            assert dst_proj.stamp_model_override == "gemini-2.5-flash-image"
            assert dst_proj.enable_dual_model_behavior is False
            assert dst_proj.behavioral_realism_mode == "strict_qa"
            assert dst_proj.enable_pre_shift_intention_survey is False
            assert dst_proj.fractal_drainage_steps == 5
            assert json.loads(dst_proj.humanity_mechanics_json or "{}")["fatigue_rate"] == 0.42
            assert dst_proj.domain_pack_key == "custom_urban_pack"
            assert dst_proj.enable_physical_assets is False
            assert dst_proj.blueprint_version == 7

            # Verify all 14 newly-covered UrbanSimZone columns + binary assets on disk
            dst_zone = session.exec(
                select(UrbanSimZone).where(
                    UrbanSimZone.project_id == orig_proj_id,
                    UrbanSimZone.zone_key == target_zone_key,
                )
            ).first()
            assert dst_zone is not None
            dst_zone_id = dst_zone.id
            assert dst_zone.stamp_image_rel == "zone_stamp_0.png"
            assert dst_zone.stamp_scale == 1.45
            assert dst_zone.stamp_anchor_x == 0.42
            assert dst_zone.stamp_anchor_y == 0.91
            assert dst_zone.stamp_source == "ai_raster"
            assert dst_zone.stamp_prompt == "Isometric luxury lobby pavilion"
            assert dst_zone.stamp_model == "gpt-image-1"
            assert dst_zone.stamp_version == 4
            assert json.loads(dst_zone.stamp_angle_images_json or "{}") == {
                "90": "zone_stamp_90.png",
                "180": "zone_stamp_180.png",
                "270": "zone_stamp_270.png",
            }
            assert json.loads(dst_zone.model_3d_spec_json or "{}")["archetype"] == "lobby_pavilion"
            assert dst_zone.model_3d_glb_rel == "lobby_tower_3d.glb"
            assert dst_zone.model_3d_source == "uploaded_glb"
            assert dst_zone.model_3d_model == "meshy-v4"
            assert dst_zone.model_3d_version == 3

            assert resolve_urban_sim_stamp_image(dst_ws, "zone_stamp_0.png").read_bytes() == png_stamp_0
            assert resolve_urban_sim_stamp_image(dst_ws, "zone_stamp_90.png").read_bytes() == png_stamp_90
            assert resolve_urban_sim_stamp_image(dst_ws, "zone_stamp_180.png").read_bytes() == png_stamp_180
            assert resolve_urban_sim_stamp_image(dst_ws, "zone_stamp_270.png").read_bytes() == png_stamp_270
            assert resolve_urban_sim_3d_model(dst_ws, "lobby_tower_3d.glb").read_bytes() == glb_bytes

            # Verify Persona identity_spec_json + password re-encryption
            dst_per = session.exec(
                select(UrbanSimPersona).where(
                    UrbanSimPersona.project_id == orig_proj_id,
                    UrbanSimPersona.agent_id == target_agent_id,
                )
            ).first()
            assert dst_per is not None
            assert json.loads(dst_per.identity_spec_json or "{}")["badge"] == "BQL-01"
            assert decrypt_secret(dst_per.login_password_enc, dst_ws) == "PersonaSecretPass!2026"

            # Verify Atlas & Connector fields + secrets
            dst_atlas = session.get(UrbanSimAtlasConfig, orig_proj_id)
            assert dst_atlas is not None
            assert dst_atlas.qa_protocol_mode == "async_sse"
            assert dst_atlas.bypass_cache is True
            assert decrypt_secret(dst_atlas.atlas_api_key_enc, dst_ws) == "da_atlas_secret_999"

            dst_conn = session.exec(
                select(UrbanSimConnector).where(
                    UrbanSimConnector.project_id == orig_proj_id,
                    UrbanSimConnector.connector_key == "custom_erp_rest",
                )
            ).first()
            assert dst_conn is not None
            assert dst_conn.qa_protocol_mode == "sync"
            assert dst_conn.bypass_cache is True
            assert decrypt_secret(dst_conn.auth_secret_enc, dst_ws) == "erp_secret_token_888"

            # Verify ALL 7 newly-covered tables
            dp = session.exec(
                select(UrbanSimDomainPack).where(UrbanSimDomainPack.pack_key == "custom_urban_pack")
            ).first()
            assert dp is not None and dp.version == "2.1.0"

            ad = session.exec(
                select(UrbanSimAssetDefinition).where(
                    UrbanSimAssetDefinition.pack_key == "custom_urban_pack",
                    UrbanSimAssetDefinition.asset_key == "walkie_talkie",
                )
            ).first()
            assert ad is not None and ad.portable is True and ad.max_durability == 95.0

            pa = session.exec(
                select(UrbanSimPlacedAsset).where(
                    UrbanSimPlacedAsset.project_id == orig_proj_id,
                    UrbanSimPlacedAsset.asset_code == "AST-LOBBY-01",
                )
            ).first()
            assert pa is not None and pa.durability == 88.5 and pa.floor == 1

            vf = session.exec(
                select(UrbanSimVehicleFleet).where(
                    UrbanSimVehicleFleet.project_id == orig_proj_id,
                    UrbanSimVehicleFleet.vehicle_code == "EV-PATROL-01",
                )
            ).first()
            assert vf is not None and vf.capacity == 4 and vf.fuel_or_battery_pct == 92.0

            rd = session.get(UrbanSimResearchDashboard, "rdash_custom_01")
            assert rd is not None and rd.project_id == orig_proj_id and rd.tone_mode == "balanced_professional"

            lm = session.get(UrbanSimLabMemoryRecord, "lmem_custom_01")
            assert lm is not None and lm.project_id == orig_proj_id and lm.topic == "parking_policy"

            bp = session.get(UrbanSimBlueprintSnapshot, "bpsnap_custom_01")
            assert bp is not None and bp.project_id == orig_proj_id and bp.blueprint_version == 7

        # Verify HTTP serving of restored 2D map & multi-angle stamp images on Workspace B
        with TestClient(app, base_url="http://127.0.0.1:8001") as client:
            assert client.get(f"/api/v1/urban-sim/projects/{orig_proj_id}/zones/map-image").status_code == 200
            assert (
                client.get(f"/api/v1/urban-sim/projects/{orig_proj_id}/zones/{dst_zone_id}/stamp/image").content
                == png_stamp_0
            )
            for ang, expected_bytes in [("90", png_stamp_90), ("180", png_stamp_180), ("270", png_stamp_270)]:
                r_ang = client.get(
                    f"/api/v1/urban-sim/projects/{orig_proj_id}/zones/{dst_zone_id}/stamp/image?angle={ang}"
                )
                assert r_ang.status_code == 200
                assert r_ang.content == expected_bytes

        print(
            "[CHECK-B PASS] Fresh-Workspace Cross-Fernet-Key Round-Trip: 26 new columns, 7 new tables, "
            "4 secret groups, 2D map + 4-angle stamps + 3D .glb binary, and preserve_project_ids=True ALL passed 100%!"
        )
    finally:
        if cleanup_ctx is not None:
            cleanup_ctx.cleanup()


if __name__ == "__main__":
    test_sqlmodel_schema_drift_guard()
    test_full_config_fresh_docker_roundtrip_all_columns_tables_assets_and_preserve_id()
    print("[ALL PASS] AgentSociety Full Config Backup & Restore verification completed!")
