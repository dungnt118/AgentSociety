"""Phase 3 Verification Tests: ScenarioBlueprint v2 (.aspack.zip), Security/Atomicity, Optimistic Lock, Undo & AI Multimodal Co-Setup v1 (DEC-05, FND-03, FND-05)."""

from __future__ import annotations

import base64
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.ai_multimodal_cosetup import (
    generate_multimodal_cosetup_draft,
)
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimConnector,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProject,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.domain_packs import (
    apply_domain_pack_to_project,
    ensure_builtin_domain_packs,
)
from agentsociety2.backend.services.urban_sim.scenario_blueprint import (
    SCHEMA_VERSION,
    apply_blueprint_draft_atomic,
    export_aspack_zip_bytes,
    import_aspack_zip_atomic,
    list_undo_snapshots,
    undo_to_snapshot_atomic,
)


def _make_tiny_png_bytes(width: int = 32, height: int = 20) -> bytes:
    """Build a valid minimal PNG image in pure Python stdlib."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + ctype + data + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = b"".join(b"\x00" + b"\x20\x80\xc0" * width for _ in range(height))
    idat = zlib.compress(raw_scanlines)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _seed_project_with_secrets(session: Session) -> UrbanSimProject:
    ensure_builtin_domain_packs(session)
    proj = UrbanSimProject(
        slug="p3-blueprint-test",
        name="Dự án Kiểm thử Blueprint v2",
        description="Liên hệ BQL qua SĐT 0912345678 hoặc email bql@test-urban.vn, CCCD 001090123456.",
        enable_physical_assets=True,
    )
    session.add(proj)
    session.flush()
    session.add(
        UrbanSimZone(
            project_id=proj.id,
            zone_key="LOBBY_MAIN",
            name="Sảnh chính",
            zone_type="LOBBY",
            sort_order=1,
            center_x_pct=50.0,
            center_y_pct=50.0,
        )
    )
    session.add(
        UrbanSimPersona(
            project_id=proj.id,
            agent_id=1,
            full_name="Nguyễn Văn A",
            role_code="BQL_RECEPTIONIST",
            role_title="Lễ tân",
            department="BQL",
            group_type="BQL",
            software_access_enabled=True,
            home_zone="LOBBY_MAIN",
            login_username="letan_a",
            login_password_enc="FERNET_SUPER_SECRET_PASSWORD_123",
            domain_knowledge_prompt="SĐT nội bộ 0987654321",
        )
    )
    session.add(
        UrbanSimAtlasConfig(
            project_id=proj.id,
            enabled=True,
            atlas_api_url="https://atlas.demego.vn",
            atlas_api_key_enc="FERNET_ATLAS_KEY_999",
        )
    )
    session.add(
        UrbanSimConnector(
            project_id=proj.id,
            connector_key="erp_sync",
            name="ERP Sync",
            base_url="https://erp.example.com",
            auth_type="BEARER",
            auth_secret_enc="FERNET_CONNECTOR_SECRET_888",
        )
    )
    session.flush()
    apply_domain_pack_to_project(session, proj, "urban_residential_ops_v1", replace_existing=True)
    session.commit()
    session.refresh(proj)
    return proj


def test_tc07_aspack_export_strips_all_secrets_and_pii(tmp_path: Path):
    """FND-03 & INV-H07: .aspack.zip export must contain 0 *_enc fields, 0 raw secrets, 0 raw PII, and valid SHA-256."""
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = _seed_project_with_secrets(session)
        zip_bytes, manifest = export_aspack_zip_bytes(session, proj.id)

    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["secrets_stripped"] is True
    assert manifest["pii_scrubbed"] is True
    assert manifest["counts"]["placed_assets"] > 0

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert {"manifest.json", "blueprint.json"} <= names
        bp_text = zf.read("blueprint.json").decode("utf-8")

    # Zero encrypted or raw secret leaks
    for forbidden in (
        "login_password_enc",
        "atlas_api_key_enc",
        "auth_secret_enc",
        "FERNET_SUPER_SECRET_PASSWORD_123",
        "FERNET_ATLAS_KEY_999",
        "FERNET_CONNECTOR_SECRET_888",
        "0912345678",
        "0987654321",
        "bql@test-urban.vn",
        "001090123456",
    ):
        assert forbidden not in bp_text, f"Secret/PII leaked into .aspack.zip: {forbidden}"


def test_tc07_aspack_import_security_and_atomic_rollback(tmp_path: Path):
    """FND-03: Zip-slip & tampered SHA-256 must fail 400 with 0 DB mutations; valid .aspack.zip imports atomically."""
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = _seed_project_with_secrets(session)
        valid_zip, _manifest = export_aspack_zip_bytes(session, proj.id)
        orig_ver = proj.blueprint_version

        # 1. Zip-slip attack -> 400
        slip_buf = io.BytesIO()
        with zipfile.ZipFile(slip_buf, "w") as zf:
            zf.writestr("../escape.txt", b"evil")
        with pytest.raises(HTTPException) as exc_slip:
            import_aspack_zip_atomic(session, proj.id, slip_buf.getvalue(), workspace_root=tmp_path)
        assert exc_slip.value.status_code == 400

        # 2. Tampered SHA-256 checksum -> 400 and DB untouched
        tampered_buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(valid_zip), "r") as zin, zipfile.ZipFile(tampered_buf, "w") as zout:
            m = json.loads(zin.read("manifest.json").decode("utf-8"))
            m["sha256"] = "0" * 64
            zout.writestr("manifest.json", json.dumps(m))
            zout.writestr("blueprint.json", zin.read("blueprint.json"))
        with pytest.raises(HTTPException) as exc_sha:
            import_aspack_zip_atomic(session, proj.id, tampered_buf.getvalue(), workspace_root=tmp_path)
        assert exc_sha.value.status_code == 400
        session.refresh(proj)
        assert proj.blueprint_version == orig_ver

        # 3. Valid .aspack.zip import -> atomic commit, version bumped, existing persona secret preserved!
        res = import_aspack_zip_atomic(session, proj.id, valid_zip, workspace_root=tmp_path, expected_version=orig_ver)
        session.commit()
        assert res["blueprint_version"] == orig_ver + 1
        assert len(res["verified_sha256"]) == 64
        p1 = session.exec(
            select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id, UrbanSimPersona.agent_id == 1)
        ).first()
        assert p1 is not None and p1.login_password_enc == "FERNET_SUPER_SECRET_PASSWORD_123"


def test_tc08_optimistic_lock_conflict_and_undo_snapshot(tmp_path: Path):
    """FND-05: Stale blueprint_version returns 409; Apply creates Undo snapshot; Undo restores prior state."""
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = _seed_project_with_secrets(session)
        draft_res = generate_multimodal_cosetup_draft(
            session,
            proj.id,
            prompt="Bổ sung khu vực Trạm Bơm PCCC mới.",
            csv_text="kind,name,zone_key,asset_code,x_pct,y_pct,floor\nzone,Trạm Bơm PCCC,PUMP_PCCC,,75,25,0\nasset,Máy bơm dự phòng,PUMP_PCCC,AST-PUMP-99,76,26,0\n",
            csv_filename="setup.csv",
        )
        assert draft_res["diff"]["summary"]["total_added"] >= 2

        initial_ver = int(proj.blueprint_version)

        # Stale version -> 409 Conflict
        with pytest.raises(HTTPException) as exc_409:
            apply_blueprint_draft_atomic(
                session,
                proj.id,
                draft_res["draft_blueprint"],
                expected_version=999,
            )
        assert exc_409.value.status_code == 409

        # Valid apply initial_ver -> initial_ver + 1
        applied = apply_blueprint_draft_atomic(
            session,
            proj.id,
            draft_res["draft_blueprint"],
            expected_version=initial_ver,
            reason="test_apply",
        )
        session.commit()
        assert applied["blueprint_version"] == initial_ver + 1
        snap_id = applied["snapshot_id"]
        assert session.exec(
            select(UrbanSimPlacedAsset).where(
                UrbanSimPlacedAsset.project_id == proj.id, UrbanSimPlacedAsset.asset_code == "AST-PUMP-99"
            )
        ).first() is not None

        snaps = list_undo_snapshots(session, proj.id)
        assert any(s["id"] == snap_id for s in snaps)

        # Undo back to initial snapshot -> AST-PUMP-99 removed atomically, version becomes initial_ver + 2
        undone = undo_to_snapshot_atomic(session, proj.id, snap_id, expected_version=initial_ver + 1)
        session.commit()
        assert undone["blueprint_version"] == initial_ver + 2
        assert session.exec(
            select(UrbanSimPlacedAsset).where(
                UrbanSimPlacedAsset.project_id == proj.id, UrbanSimPlacedAsset.asset_code == "AST-PUMP-99"
            )
        ).first() is None


def test_tc08_ai_multimodal_cosetup_dec05_mime_gate_and_diff(tmp_path: Path):
    """DEC-05: Image + Text + CSV succeeds with PII scrub & UNVERIFIED_EXPLORATORY; PDF/CAD/Audio rejected 400."""
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = _seed_project_with_secrets(session)

        # Blocked non-v1 formats (PDF / DWG / MP3) -> 400
        for bad_name in ("floorplan.pdf", "cad_layout.dwg", "meeting.mp3"):
            with pytest.raises(HTTPException) as exc_bad:
                generate_multimodal_cosetup_draft(
                    session,
                    proj.id,
                    prompt="Test unsupported file",
                    extra_filenames=[bad_name],
                )
            assert exc_bad.value.status_code == 400

        # Valid Image PNG + SOP Text with PII + CSV
        png_b64 = base64.b64encode(_make_tiny_png_bytes(64, 40)).decode("ascii")
        res = generate_multimodal_cosetup_draft(
            session,
            proj.id,
            prompt="Thêm khu vực Sân Đỗ Xe Điện liên hệ 0912345678 hoặc ops@mulberrylane.vn.",
            image_base64=f"data:image/png;base64,{png_b64}",
            image_filename="site_plan.png",
            csv_text=(
                "kind,name,role_code,zone_key,asset_code,x_pct,y_pct,floor\n"
                "zone,Sân Đỗ Xe Điện,,EV_YARD,,80,75,0\n"
                "asset,Trụ Sạc Nhanh EV-09,,EV_YARD,AST-EV-09,81,76,0\n"
                "persona,Trần Kỹ Thuật,ENG_STAFF,EV_YARD,,,,\n"
            ),
            csv_filename="ev_setup.csv",
        )
        assert res["calibration_label"] == "UNVERIFIED_EXPLORATORY"
        assert res["input_summary"]["has_image"] is True
        assert res["input_summary"]["image_meta"]["width"] == 64
        assert res["pii_redactions"]["phone"] >= 1
        assert res["pii_redactions"]["email"] >= 1
        assert res["diff"]["summary"]["has_changes"] is True
        assert res["diff"]["summary"]["total_added"] >= 3
        assert len(res["lanes_preview"]) > 0
