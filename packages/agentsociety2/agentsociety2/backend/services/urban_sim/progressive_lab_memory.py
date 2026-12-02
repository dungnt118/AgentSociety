"""Progressive Lab Grounding Memory with LRU Quota (500/project) & Cascade Delete (Phase 2, WI-05, FND-08, INV-H05, INV-H07)."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimLabMemoryRecord,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimZone,
)

MAX_LAB_MEMORY_PER_PROJECT = 500
FORCED_LAB_CALIBRATION_LABEL = "UNVERIFIED_EXPLORATORY"

_PHONE_RE = re.compile(r"\b(?:\+?84|0)(?:\d[\s.-]?){8,10}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CCCD_RE = re.compile(r"\b\d{12}\b")


def scrub_lab_note_pii(text: str) -> tuple[str, dict[str, int]]:
    """Scrub Vietnamese phone numbers, emails and 12-digit IDs before persisting lab memory (INV-H07)."""
    raw = str(text or "").strip()
    counts = {"phone": 0, "email": 0, "id_number": 0}

    def _sub_email(m: re.Match[str]) -> str:
        counts["email"] += 1
        return "[REDACTED_EMAIL]"

    def _sub_cccd(m: re.Match[str]) -> str:
        counts["id_number"] += 1
        return "[REDACTED_ID]"

    def _sub_phone(m: re.Match[str]) -> str:
        counts["phone"] += 1
        return "[REDACTED_PHONE]"

    cleaned = _EMAIL_RE.sub(_sub_email, raw)
    cleaned = _CCCD_RE.sub(_sub_cccd, cleaned)
    cleaned = _PHONE_RE.sub(_sub_phone, cleaned)
    return cleaned, counts


def enforce_lab_memory_quota(
    session: Session,
    project_id: str,
    *,
    max_records: int = MAX_LAB_MEMORY_PER_PROJECT,
) -> int:
    """Evict oldest LRU records when project lab memory exceeds quota (FND-08)."""
    cap = max(1, int(max_records))
    rows = session.exec(
        select(UrbanSimLabMemoryRecord)
        .where(UrbanSimLabMemoryRecord.project_id == project_id)
        .order_by(UrbanSimLabMemoryRecord.created_at, UrbanSimLabMemoryRecord.id)
    ).all()
    excess = len(rows) - cap
    if excess <= 0:
        return 0
    for old_row in rows[:excess]:
        session.delete(old_row)
    session.flush()
    return excess


def purge_project_lab_memory(session: Session, project_id: str) -> int:
    """Cascade delete all lab memory records for a project (FND-08)."""
    rows = session.exec(
        select(UrbanSimLabMemoryRecord).where(UrbanSimLabMemoryRecord.project_id == project_id)
    ).all()
    cnt = len(rows)
    for r in rows:
        session.delete(r)
    session.flush()
    return cnt


def _serialize_lab_record(row: UrbanSimLabMemoryRecord) -> dict[str, Any]:
    try:
        redactions = json.loads(row.pii_redactions_json or "{}")
    except ValueError:
        redactions = {}
    try:
        meta = json.loads(row.metadata_json or "{}")
    except ValueError:
        meta = {}
    return {
        "id": row.id,
        "project_id": row.project_id,
        "source_type": row.source_type,
        "persona_agent_id": row.persona_agent_id,
        "role_code": row.role_code,
        "topic": row.topic,
        "content": row.content,
        "calibration_label": FORCED_LAB_CALIBRATION_LABEL,
        "pii_redactions": redactions if isinstance(redactions, dict) else {},
        "metadata": meta if isinstance(meta, dict) else {},
        "created_at": row.created_at,
    }


def list_lab_memory(
    session: Session,
    project_id: str,
    *,
    limit: int = 100,
) -> dict[str, Any]:
    all_rows = session.exec(
        select(UrbanSimLabMemoryRecord)
        .where(UrbanSimLabMemoryRecord.project_id == project_id)
        .order_by(UrbanSimLabMemoryRecord.created_at.desc(), UrbanSimLabMemoryRecord.id.desc())
    ).all()
    capped = all_rows[: max(1, min(500, int(limit)))]
    return {
        "items": [_serialize_lab_record(r) for r in capped],
        "total_count": len(all_rows),
        "max_quota": MAX_LAB_MEMORY_PER_PROJECT,
        "calibration_label": FORCED_LAB_CALIBRATION_LABEL,
    }


def ingest_lab_memory_note(
    session: Session,
    project_id: str,
    *,
    content: str,
    source_type: str = "user_note",
    persona_agent_id: int | None = None,
    role_code: str | None = None,
    topic: str = "general",
    metadata: dict[str, Any] | None = None,
    max_records: int = MAX_LAB_MEMORY_PER_PROJECT,
) -> dict[str, Any]:
    """Scrub PII, force UNVERIFIED_EXPLORATORY label (INV-H05), insert & enforce LRU quota (FND-08)."""
    cleaned, redactions = scrub_lab_note_pii(content)
    if not cleaned:
        raise ValueError("Nội dung ghi chú phòng lab không được để trống.")
    src = source_type if source_type in {"ai_synthetic", "run_extraction", "user_note"} else "user_note"
    rec = UrbanSimLabMemoryRecord(
        project_id=project_id,
        source_type=src,
        persona_agent_id=int(persona_agent_id) if persona_agent_id is not None else None,
        role_code=(role_code or "").strip().upper() or None,
        topic=(topic or "general").strip()[:80],
        content=cleaned[:2000],
        calibration_label=FORCED_LAB_CALIBRATION_LABEL,
        pii_redactions_json=json.dumps(redactions, ensure_ascii=False),
        metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
    )
    session.add(rec)
    session.flush()
    evicted = enforce_lab_memory_quota(session, project_id, max_records=max_records)
    return {"record": _serialize_lab_record(rec), "evicted_count": evicted}


def generate_synthetic_lab_records(
    session: Session,
    project_id: str,
    *,
    seed: int = 42,
    count: int = 6,
    max_records: int = MAX_LAB_MEMORY_PER_PROJECT,
) -> dict[str, Any]:
    """Deterministically generate synthetic Vietnamese urban-ops lab grounding records (zero hardcode, INV-H05)."""
    zones = session.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)).all()
    personas = session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)).all()
    assets = session.exec(select(UrbanSimPlacedAsset).where(UrbanSimPlacedAsset.project_id == project_id)).all()

    rng = random.Random(int(seed))
    zone_names = [f"{z.name} ({z.zone_key})" for z in zones] or ["Khu vực trung tâm (MAIN)"]
    asset_names = [f"{a.name} [{a.asset_code}]" for a in assets] or ["Hạ tầng vận hành chung"]
    persona_pool = personas or []

    templates = [
        ("peak_hour_queue", "Giờ cao điểm 07:30–08:30 tại {zone}: lưu lượng chờ quanh {asset} tăng mạnh, nhóm cư dân có độ nhạy cảm cao thường phản ánh sớm sau 2 lượt chờ."),
        ("tool_readiness", "Quy trình kỹ thuật tại {zone}: khi {asset} phát sinh cảnh báo, nhân sự phải kiểm tra và mượn đúng công cụ trước khi xác nhận hoàn tất sự vụ."),
        ("communication_delay", "Tương tác vận hành tại {zone}: nếu không có thông báo loa/bảng tin chính thức sau 15 phút xảy ra sự cố, tin đồn lan giữa các cư dân trong cùng tầng nhanh hơn qua nhóm chat."),
        ("escalation_habit", "Thói quen phản ánh của {persona}: ưu tiên nhắn trực tiếp đầu mối tiếp nhận khi gặp lỗi lặp lại 2 lần liên tiếp tại {zone}."),
        ("shift_handover", "Bàn giao ca vận hành liên quan tới {asset}: cần ghi nhận rõ độ bền và trạng thái đang sử dụng để tránh tranh chấp công cụ đầu ca."),
        ("evacuation_compliance", "Phản ứng sơ tán phòng lab tại {zone}: người cao tuổi di chuyển chậm hơn ~30% và thường tìm kiểm chứng từ hàng xóm quen biết trước khi rời khỏi khu vực."),
    ]

    n = max(1, min(20, int(count)))
    created: list[dict[str, Any]] = []
    total_evicted = 0
    for i in range(n):
        topic, tpl = templates[i % len(templates)]
        z_lbl = rng.choice(zone_names)
        a_lbl = rng.choice(asset_names)
        p_obj = rng.choice(persona_pool) if persona_pool else None
        p_lbl = f"{p_obj.full_name} ({p_obj.role_title})" if p_obj else "Cư dân / Nhân sự vận hành"
        text = tpl.format(zone=z_lbl, asset=a_lbl, persona=p_lbl)
        res = ingest_lab_memory_note(
            session,
            project_id,
            content=text,
            source_type="ai_synthetic",
            persona_agent_id=p_obj.agent_id if p_obj else None,
            role_code=p_obj.role_code if p_obj else None,
            topic=topic,
            metadata={"seed": int(seed), "generator": "progressive_lab_synthetic_v1"},
            max_records=max_records,
        )
        created.append(res["record"])
        total_evicted += int(res["evicted_count"])

    return {
        "created_count": len(created),
        "evicted_count": total_evicted,
        "calibration_label": FORCED_LAB_CALIBRATION_LABEL,
        "records": created,
    }


def extract_lab_patterns_from_run(
    session: Session,
    project_id: str,
    run_dir: Path,
    *,
    max_records: int = MAX_LAB_MEMORY_PER_PROJECT,
) -> dict[str, Any]:
    """Read-only extraction of behavioral patterns from a completed run's urban_events.jsonl (INV-H07)."""
    events_path = Path(run_dir) / "urban_events.jsonl"
    if not events_path.is_file():
        return {"extracted_count": 0, "evicted_count": 0, "calibration_label": FORCED_LAB_CALIBRATION_LABEL, "records": []}

    stream_counts: dict[str, int] = {}
    tool_blocks = 0
    queue_stress_events = 0
    world_shocks = 0
    for raw in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if not s:
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        st = str(ev.get("stream") or "").upper()
        stream_counts[st] = stream_counts.get(st, 0) + 1
        act = str(ev.get("action") or "")
        det = ev.get("details") if isinstance(ev.get("details"), dict) else {}
        if det.get("code") == "MISSING_REQUIRED_TOOL":
            tool_blocks += 1
        if act == "asset_queue_wait_stress":
            queue_stress_events += 1
        if act in {"world_event_injected", "world_event_started", "world_event_domino_triggered"}:
            world_shocks += 1

    summary_text = (
        f"Đúc kết tự động từ phiên chạy {Path(run_dir).name}: "
        f"{world_shocks} sự kiện thế giới, {tool_blocks} lần chặn thiếu công cụ (INV-P01), "
        f"{queue_stress_events} sự kiện căng thẳng xếp hàng, phân bố stream={stream_counts}."
    )
    res = ingest_lab_memory_note(
        session,
        project_id,
        content=summary_text,
        source_type="run_extraction",
        topic="run_behavioral_pattern",
        metadata={"run_dir_name": Path(run_dir).name, "stream_counts": stream_counts},
        max_records=max_records,
    )
    return {
        "extracted_count": 1,
        "evicted_count": res["evicted_count"],
        "calibration_label": FORCED_LAB_CALIBRATION_LABEL,
        "records": [res["record"]],
    }
