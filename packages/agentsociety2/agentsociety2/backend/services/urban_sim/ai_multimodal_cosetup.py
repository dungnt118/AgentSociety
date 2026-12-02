"""AI Multimodal Co-Setup v1 (Image + Text + CSV ONLY per DEC-05) -> Staging ScenarioBlueprint v2 Draft & Visual Diff (Phase 3, WI-07)."""

from __future__ import annotations

import base64
import copy
import csv
import io
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session

from agentsociety2.backend.services.urban_sim.map_generator import (
    normalize_map_key,
    parse_image_dimensions,
    suggest_multimodal_lanes_and_assets,
)
from agentsociety2.backend.services.urban_sim.progressive_lab_memory import (
    scrub_lab_note_pii as scrub_pii_text,
)

CALIBRATION_UNVERIFIED = "UNVERIFIED_EXPLORATORY"
from agentsociety2.backend.services.urban_sim.scenario_blueprint import (
    build_scenario_blueprint_v2,
    compute_blueprint_diff,
)

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_CSV_EXTS = {".csv"}
BLOCKED_NON_V1_EXTS = {".pdf", ".dwg", ".dxf", ".mp3", ".wav", ".m4a", ".ogg", ".docx", ".xlsx"}


def validate_multimodal_filenames(
    image_filename: str | None = None,
    csv_filename: str | None = None,
    extra_filenames: list[str] | None = None,
) -> None:
    """Enforce DEC-05 (OPT-B): v1 strictly allows Image (PNG/JPG/WEBP) + Text + CSV only (rejects PDF/CAD/Audio)."""
    if image_filename:
        ext = Path(image_filename.strip()).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Định dạng tệp ảnh '{ext or image_filename}' không được hỗ trợ trong v1 (DEC-05). "
                    "AI Multimodal Co-Setup v1 chỉ hỗ trợ Ảnh (PNG/JPG/WEBP), Văn bản và CSV (không hỗ trợ PDF/CAD/Audio)."
                ),
            )
    if csv_filename:
        ext = Path(csv_filename.strip()).suffix.lower()
        if ext not in ALLOWED_CSV_EXTS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Định dạng bảng '{ext or csv_filename}' không được hỗ trợ trong v1 (DEC-05). "
                    "Vui lòng sử dụng tệp .csv chuẩn UTF-8."
                ),
            )
    for fn in extra_filenames or []:
        ext = Path(str(fn).strip()).suffix.lower()
        if ext in BLOCKED_NON_V1_EXTS or (ext and ext not in (ALLOWED_IMAGE_EXTS | ALLOWED_CSV_EXTS | {".txt", ".md"})):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Tệp '{fn}' ({ext}) nằm ngoài phạm vi AI Multimodal Co-Setup v1 (DEC-05: chỉ hỗ trợ Ảnh + Văn bản + CSV)."
                ),
            )


def _merge_redactions(acc: dict[str, int], delta: dict[str, int]) -> None:
    for k, v in delta.items():
        acc[k] = int(acc.get(k, 0)) + int(v)


def _parse_csv_entities(csv_text: str, pii_acc: dict[str, int]) -> dict[str, list[dict[str, Any]]]:
    """Parse flexible Vietnamese/English CSV rows into zones, personas, placed_assets, vehicles, and event_templates."""
    out: dict[str, list[dict[str, Any]]] = {
        "zones": [],
        "personas": [],
        "placed_assets": [],
        "vehicles": [],
        "event_templates": [],
    }
    cleaned_csv, red = scrub_pii_text(csv_text or "")
    _merge_redactions(pii_acc, red)
    if not cleaned_csv.strip():
        return out

    reader = csv.DictReader(io.StringIO(cleaned_csv.strip()))
    for idx, raw_row in enumerate(reader, start=1):
        if not raw_row:
            continue
        row = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw_row.items()}
        kind = (row.get("kind") or row.get("loai") or row.get("entity_type") or "").strip().lower()
        name = row.get("name") or row.get("ten") or row.get("full_name") or ""
        if not name and not kind:
            continue

        if kind in {"zone", "khu_vuc", "khu vực"}:
            zk = normalize_map_key(row.get("zone_key") or row.get("key") or name, prefix=f"ZONE_CSV_{idx}")
            cx = float(row.get("x_pct") or row.get("center_x_pct") or (20 + (idx * 17) % 65))
            cy = float(row.get("y_pct") or row.get("center_y_pct") or (20 + (idx * 19) % 65))
            out["zones"].append(
                {
                    "zone_key": zk,
                    "name": name or zk,
                    "zone_type": (row.get("zone_type") or row.get("type") or "UTILITY").upper(),
                    "description": row.get("description") or row.get("mo_ta") or f"Khu vực nhập từ CSV ({name}).",
                    "ambient_signals": row.get("ambient_signals") or "",
                    "sort_order": 50 + idx,
                    "center_x_pct": round(max(5.0, min(95.0, cx)), 2),
                    "center_y_pct": round(max(5.0, min(95.0, cy)), 2),
                    "polygon_points": [
                        [round(max(2.0, cx - 7), 2), round(max(2.0, cy - 6), 2)],
                        [round(min(98.0, cx + 7), 2), round(max(2.0, cy - 6), 2)],
                        [round(min(98.0, cx + 7), 2), round(min(98.0, cy + 6), 2)],
                        [round(max(2.0, cx - 7), 2), round(min(98.0, cy + 6), 2)],
                    ],
                    "fill_color": row.get("fill_color") or "#0ea5e9",
                }
            )
        elif kind in {"asset", "vat_the", "vật thể", "tool", "infrastructure"}:
            raw_ac = (row.get("asset_code") or row.get("code") or "").strip()
            if raw_ac:
                ac = re.sub(r"[^A-Z0-9_-]+", "_", raw_ac.upper()).strip("_") or f"AST-CSV-{idx}"
            else:
                ac = normalize_map_key(name, prefix=f"AST_CSV_{idx}")
            out["placed_assets"].append(
                {
                    "asset_code": ac,
                    "asset_key": (row.get("asset_key") or "custom_equipment").lower(),
                    "name": name or ac,
                    "category": (row.get("category") or "infrastructure").lower(),
                    "icon_emoji": row.get("icon_emoji") or "🛠️",
                    "zone_key": (row.get("zone_key") or row.get("zone") or "LOBBY_MAIN").upper(),
                    "x_pct": float(row.get("x_pct") or 50.0),
                    "y_pct": float(row.get("y_pct") or 50.0),
                    "floor": int(float(row.get("floor") or 0)),
                    "status": (row.get("status") or "AVAILABLE").upper(),
                    "durability": 100.0,
                    "queue_capacity": int(float(row.get("queue_capacity") or 2)),
                    "properties": {"source": "ai_multimodal_csv"},
                }
            )
        elif kind in {"vehicle", "phuong_tien", "phương tiện"}:
            raw_vc = (row.get("vehicle_code") or row.get("code") or "").strip()
            if raw_vc:
                vc = re.sub(r"[^A-Z0-9_-]+", "_", raw_vc.upper()).strip("_") or f"VEH-CSV-{idx}"
            else:
                vc = normalize_map_key(name, prefix=f"VEH_CSV_{idx}")
            out["vehicles"].append(
                {
                    "vehicle_code": vc,
                    "asset_key": (row.get("asset_key") or "service_ev").lower(),
                    "name": name or vc,
                    "vehicle_type": (row.get("vehicle_type") or "service_ev").lower(),
                    "icon_emoji": row.get("icon_emoji") or "🚐",
                    "zone_key": (row.get("zone_key") or row.get("zone") or "LOBBY_MAIN").upper(),
                    "x_pct": float(row.get("x_pct") or 40.0),
                    "y_pct": float(row.get("y_pct") or 70.0),
                    "floor": int(float(row.get("floor") or 0)),
                    "speed_mps": float(row.get("speed_mps") or 6.5),
                    "capacity": int(float(row.get("capacity") or 4)),
                    "fuel_or_battery_pct": 100.0,
                    "status": "PARKED",
                    "properties": {"source": "ai_multimodal_csv"},
                }
            )
        elif kind in {"event", "su_kien", "sự kiện"}:
            tk = normalize_map_key(row.get("template_key") or row.get("key") or name, prefix=f"EVT_CSV_{idx}").lower()
            out["event_templates"].append(
                {
                    "template_key": tk,
                    "name": name or tk,
                    "category": (row.get("category") or "hazard").lower(),
                    "description": row.get("description") or row.get("mo_ta") or f"Sự kiện đồng thiết lập từ CSV: {name}",
                    "severity_default": min(1.0, max(0.1, float(row.get("severity") or 0.75))),
                    "phases": [
                        {
                            "phase_name": "onset",
                            "duration_minutes": 10,
                            "hazard_level": 0.45,
                            "health_loss_per_hour": 0.04,
                            "stress_gain_per_hour": 0.16,
                            "fatigue_gain_per_hour": 0.08,
                            "block_zone": False,
                            "close_checkpoints": True,
                            "sensory_cue": f"Dấu hiệu ban đầu của sự cố {name or tk}.",
                        },
                        {
                            "phase_name": "peak",
                            "duration_minutes": 30,
                            "hazard_level": 0.8,
                            "health_loss_per_hour": 0.1,
                            "stress_gain_per_hour": 0.28,
                            "fatigue_gain_per_hour": 0.14,
                            "block_zone": True,
                            "close_checkpoints": True,
                            "sensory_cue": f"Đỉnh điểm sự cố {name or tk}, cần đội vận hành xử lý.",
                        },
                    ],
                }
            )
        else:
            # Default: persona row
            role_code = (row.get("role_code") or row.get("vai_tro") or "RESIDENT").upper()
            grp = "BQL" if (row.get("group_type") or "").upper() == "BQL" or any(
                k in role_code for k in ("BQL", "SEC", "ENG", "TECH", "MANAGER")
            ) else "RESIDENT"
            out["personas"].append(
                {
                    "agent_id": int(float(row["agent_id"])) if row.get("agent_id") else None,
                    "full_name": name or f"Nhân sự CSV #{idx}",
                    "role_code": role_code,
                    "role_title": row.get("role_title") or row.get("chuc_danh") or role_code,
                    "department": row.get("department") or row.get("phong_ban") or ("Ban Quản lý" if grp == "BQL" else "Cư dân"),
                    "group_type": grp,
                    "software_access_enabled": grp == "BQL",
                    "is_pilot_member": True,
                    "is_active": True,
                    "home_zone": (row.get("home_zone") or row.get("zone_key") or row.get("zone") or "LOBBY_MAIN").upper(),
                    "domain_knowledge_prompt": row.get("description") or row.get("mo_ta") or "",
                    "initial_tasks": [row["task"]] if row.get("task") else [],
                }
            )
    return out


def generate_multimodal_cosetup_draft(
    session: Session,
    project_id: str,
    *,
    prompt: str = "",
    image_base64: str | None = None,
    image_filename: str | None = None,
    csv_text: str | None = None,
    csv_filename: str | None = None,
    extra_filenames: list[str] | None = None,
    target_scopes: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a staging ScenarioBlueprint v2 draft + Visual Diff from Image + Text + CSV (DEC-05)."""
    validate_multimodal_filenames(
        image_filename=image_filename,
        csv_filename=csv_filename,
        extra_filenames=extra_filenames,
    )

    pii_acc: dict[str, int] = {"phone": 0, "email": 0, "id_number": 0}
    clean_prompt, p_red = scrub_pii_text(prompt or "")
    _merge_redactions(pii_acc, p_red)

    image_meta: dict[str, Any] | None = None
    if image_base64:
        b64_payload = image_base64.split(",", 1)[-1].strip()
        try:
            raw_img = base64.b64decode(b64_payload, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Dữ liệu ảnh base64 không hợp lệ.") from exc
        if len(raw_img) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Ảnh mặt bằng vượt quá giới hạn 10MB.")
        try:
            w, h = parse_image_dimensions(raw_img)
            image_meta = {
                "filename": image_filename or "uploaded_floorplan.png",
                "width": w,
                "height": h,
                "aspect_ratio": round(w / max(1, h), 3),
                "bytes": len(raw_img),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Ảnh mặt bằng không hợp lệ: {exc!s}") from exc

    scopes = {s.strip().lower() for s in (target_scopes or ["zones", "assets", "personas", "events"])}
    current_bp = build_scenario_blueprint_v2(session, project_id, strip_pii=True)
    draft_bp = copy.deepcopy(current_bp)

    if image_meta is not None:
        draft_bp["project"]["map_aspect_ratio"] = image_meta["aspect_ratio"]

    # 1. Merge CSV-parsed entities
    csv_entities = _parse_csv_entities(csv_text or "", pii_acc)
    existing_zkeys = {str(z["zone_key"]) for z in draft_bp["zones"]}
    if "zones" in scopes:
        for z in csv_entities["zones"]:
            if z["zone_key"] not in existing_zkeys:
                draft_bp["zones"].append(z)
                existing_zkeys.add(z["zone_key"])

    default_zone = next(iter(existing_zkeys), "LOBBY_MAIN")
    existing_acodes = {str(a["asset_code"]) for a in draft_bp["placed_assets"]}
    if "assets" in scopes:
        for a in csv_entities["placed_assets"]:
            if a["zone_key"] not in existing_zkeys:
                a["zone_key"] = default_zone
            if a["asset_code"] not in existing_acodes:
                draft_bp["placed_assets"].append(a)
                existing_acodes.add(a["asset_code"])

        existing_vcodes = {str(v["vehicle_code"]) for v in draft_bp["vehicles"]}
        for v in csv_entities["vehicles"]:
            if v["zone_key"] not in existing_zkeys:
                v["zone_key"] = default_zone
            if v["vehicle_code"] not in existing_vcodes:
                draft_bp["vehicles"].append(v)
                existing_vcodes.add(v["vehicle_code"])

    if "personas" in scopes:
        max_aid = max((int(p["agent_id"]) for p in draft_bp["personas"]), default=0)
        existing_names = {str(p["full_name"]).strip().lower() for p in draft_bp["personas"]}
        for p in csv_entities["personas"]:
            if str(p["full_name"]).strip().lower() in existing_names:
                continue
            if p.get("agent_id") is None:
                max_aid += 1
                p["agent_id"] = max_aid
            if p["home_zone"] not in existing_zkeys:
                p["home_zone"] = default_zone
            draft_bp["personas"].append(p)
            existing_names.add(str(p["full_name"]).strip().lower())

    existing_tkeys = {str(t["template_key"]) for t in draft_bp["event_templates"]}
    if "events" in scopes:
        for et in csv_entities["event_templates"]:
            if et["template_key"] not in existing_tkeys:
                draft_bp["event_templates"].append(et)
                existing_tkeys.add(et["template_key"])

    # 2. Extract structured additions from Vietnamese/English SOP prompt text
    if clean_prompt.strip():
        # Detect explicitly named zones like "khu vực <Tên>" or "phân khu <Tên>"
        if "zones" in scopes:
            for match in re.finditer(r"(?:khu vực|phân khu|sảnh|trạm)\s+([A-ZĐÀ-Ỹ0-9][\w\sÀ-ỹ-]{2,36})", clean_prompt, re.IGNORECASE):
                zname = match.group(1).strip(" .,;:")
                zk = normalize_map_key(zname, prefix="AI_ZONE")
                if zk not in existing_zkeys and len(zname) >= 3:
                    draft_bp["zones"].append(
                        {
                            "zone_key": zk,
                            "name": zname,
                            "zone_type": "UTILITY",
                            "description": f"Khu vực đồng thiết lập từ mô tả SOP: {clean_prompt[:180]}",
                            "ambient_signals": "Tín hiệu vận hành trích xuất từ SOP.",
                            "sort_order": len(draft_bp["zones"]) + 1,
                            "center_x_pct": 72.0,
                            "center_y_pct": 28.0,
                            "polygon_points": [[64.0, 20.0], [80.0, 20.0], [80.0, 36.0], [64.0, 36.0]],
                            "fill_color": "#14b8a6",
                        }
                    )
                    existing_zkeys.add(zk)
                    break

        # Suggest multimodal lanes + missing physical assets for current/new zones
        lane_info = suggest_multimodal_lanes_and_assets(
            draft_bp["zones"], draft_bp["checkpoints"], draft_bp["placed_assets"]
        )
        if "assets" in scopes:
            for sa in lane_info["suggested_assets"][:2]:
                if sa["asset_code"] not in existing_acodes:
                    draft_bp["placed_assets"].append(sa)
                    existing_acodes.add(sa["asset_code"])

        # Add a structured event template if prompt mentions an incident/SOP drill and none added yet
        if "events" in scopes and not csv_entities["event_templates"]:
            ev_key = f"ai_sop_drill_{len(draft_bp['event_templates']) + 1}"
            if ev_key not in existing_tkeys:
                draft_bp["event_templates"].append(
                    {
                        "template_key": ev_key,
                        "name": f"Kịch bản Sự cố từ SOP ({clean_prompt[:36].strip()}...)",
                        "category": "operational_drill",
                        "description": clean_prompt[:300],
                        "severity_default": 0.75,
                        "phases": [
                            {
                                "phase_name": "onset",
                                "duration_minutes": 10,
                                "hazard_level": 0.4,
                                "health_loss_per_hour": 0.03,
                                "stress_gain_per_hour": 0.16,
                                "fatigue_gain_per_hour": 0.06,
                                "block_zone": False,
                                "close_checkpoints": True,
                                "sensory_cue": "Phát hiện tín hiệu bất thường theo quy trình SOP.",
                            },
                            {
                                "phase_name": "peak",
                                "duration_minutes": 30,
                                "hazard_level": 0.8,
                                "health_loss_per_hour": 0.08,
                                "stress_gain_per_hour": 0.28,
                                "fatigue_gain_per_hour": 0.12,
                                "block_zone": True,
                                "close_checkpoints": True,
                                "sensory_cue": "Sự cố đạt đỉnh, yêu cầu phối hợp BQL & trang bị dụng cụ.",
                            },
                        ],
                    }
                )
                existing_tkeys.add(ev_key)
    else:
        lane_info = suggest_multimodal_lanes_and_assets(
            draft_bp["zones"], draft_bp["checkpoints"], draft_bp["placed_assets"]
        )

    diff = compute_blueprint_diff(current_bp, draft_bp)
    return {
        "base_blueprint_version": int(current_bp["blueprint_version"]),
        "calibration_label": CALIBRATION_UNVERIFIED,
        "synthesis_mode": "multimodal_structured_v1",
        "supported_modalities": ["image", "text", "csv"],
        "input_summary": {
            "has_prompt": bool(clean_prompt.strip()),
            "has_image": image_meta is not None,
            "image_meta": image_meta,
            "has_csv": bool((csv_text or "").strip()),
            "csv_filename": csv_filename,
        },
        "pii_redactions": pii_acc,
        "lanes_preview": lane_info["lanes"],
        "diff": diff,
        "draft_blueprint": draft_bp,
    }
