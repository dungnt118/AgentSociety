"""Tests for Rich Persona Grounding Privacy (INV-H05, INV-H07) & G1 API Endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentsociety2.agent.persona_grounding import (
    anonymize_interview_text,
    ground_persona,
)
from agentsociety2.backend.routers.urban_sim import (
    GroundingEnrichRequest,
    enrich_personas_grounding_endpoint,
    get_humanity_charter_scorecard,
    get_persona_grounding_samples,
)
from agentsociety2.backend.services.urban_sim.db import UrbanSimProject, get_engine, init_urban_sim_db
from agentsociety2.backend.services.urban_sim.seed_mulberrylane import ensure_mulberrylane_seed
from sqlmodel import Session, select


def test_interview_anonymization_and_consent_enforcement() -> None:
    """interview_import bắt buộc consent_id và che sạch SĐT/email/CCCD (INV-H07)."""
    with pytest.raises(ValueError, match="consent_id"):
        ground_persona(
            "interview_import",
            base_meta={"agent_id": 12, "full_name": "Cư dân A"},
            raw_interview_text="Tôi là cư dân A, SĐT 0912345678, không thích chờ đợi.",
            consent_id="",
        )

    raw = (
        "Tôi tên Minh, SĐT 0912345678, email minh.test@example.vn, CCCD 001090123456. "
        "Tôi nói là ủng hộ app, nhưng gặp lỗi hay chờ lâu là bỏ ngang xuống sảnh hỏi."
    )
    redacted, counts = anonymize_interview_text(raw)
    assert "0912345678" not in redacted
    assert "minh.test@example.vn" not in redacted
    assert "001090123456" not in redacted
    assert counts["phone"] == 1
    assert counts["email"] == 1
    assert counts["id_number"] == 1

    spec, audit = ground_persona(
        "interview_import",
        base_meta={"agent_id": 12, "full_name": "Cư dân A", "home_zone": "TOWER_A"},
        raw_interview_text=raw,
        consent_id="CONSENT-UNIT-01",
    )
    assert spec.l1.anonymized is True
    assert spec.l1.consent_id == "CONSENT-UNIT-01"
    assert spec.l1.calibration_label == "UNVERIFIED_EXPLORATORY"
    assert "0912345678" not in spec.l1.life_texture
    assert audit["anonymized"] is True


def test_exploratory_grounding_determinism_and_calibration_label() -> None:
    """Cùng seed sinh Bản sắc 3 lớp trùng khớp 100% và giữ UNVERIFIED_EXPLORATORY (INV-H03, INV-H05)."""
    meta = {
        "agent_id": 14,
        "full_name": "Chị Nguyễn Thị Linh",
        "role_code": "RESIDENT",
        "role_title": "Cư dân tầng cao",
        "group_type": "RESIDENT",
        "home_zone": "TOWER_C",
        "age": 34,
    }
    spec_1, _ = ground_persona("exploratory_enriched", base_meta=meta, seed=42)
    spec_2, _ = ground_persona("exploratory_enriched", base_meta=meta, seed=42)
    assert spec_1.model_dump(exclude={"l2": {"updated_at"}}) == spec_2.model_dump(exclude={"l2": {"updated_at"}})
    assert spec_1.l1.calibration_label == "UNVERIFIED_EXPLORATORY"


@pytest.mark.asyncio
async def test_urban_sim_g1_router_endpoints(tmp_path: Path, monkeypatch) -> None:
    """Kiểm tra trực tiếp các endpoint G1 mới (grounding-samples, grounding-enrich, scorecard)."""
    monkeypatch.setenv("AGENTSOCIETY_HOME", str(tmp_path))
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    init_urban_sim_db(tmp_path)
    ensure_mulberrylane_seed(tmp_path)

    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = session.exec(select(UrbanSimProject).where(UrbanSimProject.slug == "mulberrylane")).first()
        assert proj is not None
        proj_id = proj.id

    samples_res = await get_persona_grounding_samples(proj_id)
    assert samples_res["success"] is True
    assert len(samples_res["items"]) >= 3

    enrich_res = await enrich_personas_grounding_endpoint(
        proj_id,
        GroundingEnrichRequest(
            mode="interview_import",
            consent_id="CONSENT-API-01",
            raw_interview_text="Tôi là cư dân SĐT 0988776655, rất ngại app rắc rối nhưng kỹ tính chuyện hóa đơn.",
            apply_immediately=True,
        ),
    )
    assert enrich_res["success"] is True
    assert enrich_res["applied"] is True
    assert enrich_res["calibration_label"] == "UNVERIFIED_EXPLORATORY"
    assert "0988776655" not in enrich_res["audit"]["redacted_preview"]

    scorecard = await get_humanity_charter_scorecard(proj_id)
    assert scorecard["success"] is True
    assert scorecard["charter_version"] == "V1.1"
    assert len(scorecard["comparisons"]) == 4
