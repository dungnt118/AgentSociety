"""Optional Nấc 2B Landmark Stamp catalog, SVG sanitizer, and AI Raster/SVG generator."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from sqlmodel import Session

from agentsociety2.backend.path_security import resolve_urban_sim_stamp_image
from agentsociety2.backend.services.platform_resources import PlatformLLMConfig
from agentsociety2.backend.services.urban_sim.crypto import (
    decrypt_secret,
    validate_external_url,
)
from agentsociety2.backend.services.urban_sim.db import UrbanSimProject, UrbanSimZone
from agentsociety2.backend.services.urban_sim.map_generator import parse_image_dimensions
from agentsociety2.config.config import Config
from agentsociety2.config.llm_catalog import (
    DEFAULT_BEHAVIOR_LLM_MODEL,
    DEFAULT_LLM_MODEL,
    DEFAULT_LLM_PROVIDER,
    VERIFIED_MODEL_CATALOG,
    normalize_thinking_config,
    resolve_provider_api_type,
    resolve_provider_base_url,
)
from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings
from agentsociety2.logger import get_logger

logger = get_logger()

MAX_STAMP_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_REFERENCE_IMAGE_BYTES = 6 * 1024 * 1024
VALID_STAMP_ANGLES: tuple[int, ...] = (0, 90, 180, 270)
_SECONDARY_STAMP_ANGLES: tuple[str, ...] = ("90", "180", "270")
_RASTER_MODEL_RE = re.compile(
    r"(?:gpt-image|dall-e|imagen|flux|sdxl|recraft|ideogram|stable-diffusion|nano-banana|gemini-[a-z0-9._-]*image|-image\b)",
    re.IGNORECASE,
)
_REF_DATA_URL_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_ALLOWED_SVG_TAGS = {
    "svg",
    "g",
    "path",
    "rect",
    "circle",
    "ellipse",
    "polygon",
    "polyline",
    "line",
    "defs",
    "lineargradient",
    "radialgradient",
    "stop",
    "clippath",
    "mask",
}
_DANGEROUS_URI_RE = re.compile(r"(?:javascript:|vbscript:|https?:|//|data:)", re.IGNORECASE)
_SVG_EXTRACT_RE = re.compile(r"<svg\b[\s\S]*?</svg>", re.IGNORECASE)


def is_raster_image_model(model_id: str) -> bool:
    """Return True if model_id targets a dedicated raster image generation endpoint (/images/generations)."""
    return bool(_RASTER_MODEL_RE.search((model_id or "").strip()))


def parse_stamp_angle_map(raw_json: str | None) -> dict[str, str]:
    """Safely parse secondary rotation stamp map (keys '90', '180', '270')."""
    if not raw_json:
        return {}
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, str] = {}
    for k in _SECONDARY_STAMP_ANGLES:
        v = parsed.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    return out


def build_stamp_angle_urls(
    project_id: str,
    zone_id: str,
    primary_rel: str | None,
    angle_map: dict[str, str],
    version: int,
) -> dict[str, str]:
    """Build URL map keyed by '0', '90', '180', '270' for all available stamp angles."""
    out: dict[str, str] = {}
    base = f"/api/v1/urban-sim/projects/{project_id}/zones/{zone_id}/stamp/image"
    if (primary_rel or "").strip():
        out["0"] = f"{base}?v={version}"
    for k in _SECONDARY_STAMP_ANGLES:
        if angle_map.get(k):
            out[k] = f"{base}?angle={k}&v={version}"
    return out


def decode_reference_image_data_url(
    data_url: str,
) -> tuple[bytes, str, str, int, int, str]:
    """Decode and validate a base64 PNG/JPEG/WEBP reference photo without Pillow."""
    raw_str = (data_url or "").strip()
    m = _REF_DATA_URL_RE.match(raw_str)
    if not m:
        raise HTTPException(
            status_code=400,
            detail="Ảnh tham chiếu phải là chuỗi base64 PNG, JPG/JPEG hoặc WEBP hợp lệ (không nhận SVG/URL ngoài).",
        )
    declared = m.group(1).lower()
    b64_body = re.sub(r"\s+", "", m.group(2))
    try:
        raw_bytes = base64.b64decode(b64_body, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Dữ liệu base64 ảnh tham chiếu bị hỏng: {exc}") from exc

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Ảnh tham chiếu rỗng.")
    if len(raw_bytes) > MAX_REFERENCE_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Ảnh tham chiếu vượt quá giới hạn {MAX_REFERENCE_IMAGE_BYTES // (1024 * 1024)} MB.",
        )

    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif raw_bytes.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        ext = "webp"
    else:
        ext = "jpg" if declared == "jpeg" else declared

    try:
        w, h = parse_image_dimensions(raw_bytes, ext=ext)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Ảnh tham chiếu không hợp lệ: {exc}") from exc

    canon_mime = "image/jpeg" if ext == "jpg" else f"image/{ext}"
    canon_url = f"data:{canon_mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    return raw_bytes, ext, canon_mime, w, h, canon_url


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def _sanitize_svg_element(el: ET.Element, *, is_root: bool = False) -> ET.Element | None:
    tag = _strip_ns(el.tag)
    if tag not in _ALLOWED_SVG_TAGS:
        return None
    if not is_root and tag == "svg":
        return None

    clean_el = ET.Element(tag)
    for raw_k, raw_v in list(el.attrib.items()):
        k_local = _strip_ns(raw_k) if "}" in raw_k else raw_k
        k_low = k_local.lower()
        if k_low.startswith("on"):
            continue
        if k_low in {"href", "xlink:href"} and _DANGEROUS_URI_RE.search(raw_v or ""):
            continue
        if _DANGEROUS_URI_RE.search(raw_v or ""):
            continue
        if is_root and k_low == "xmlns":
            continue
        clean_el.set(k_local, raw_v)

    for child in list(el):
        sanitized_child = _sanitize_svg_element(child, is_root=False)
        if sanitized_child is not None:
            clean_el.append(sanitized_child)
    return clean_el


def sanitize_isometric_svg(raw_svg: str) -> str:
    """Sanitize SVG markup: strip scripts/external refs/handlers so Canvas2D stays origin-clean."""
    text = (raw_svg or "").strip()
    m = _SVG_EXTRACT_RE.search(text)
    if not m:
        raise ValueError("Không tìm thấy thẻ <svg>...</svg> hợp lệ trong dữ liệu.")
    svg_chunk = re.sub(r"<!DOCTYPE[^>]*>", "", m.group(0), flags=re.IGNORECASE)
    svg_chunk = re.sub(r"<\?xml[^>]*\?>", "", svg_chunk, flags=re.IGNORECASE)

    try:
        parsed = ET.fromstring(svg_chunk)
    except ET.ParseError as exc:
        raise ValueError(f"SVG không đúng cú pháp XML: {exc}") from exc

    clean_root = _sanitize_svg_element(parsed, is_root=True)
    if clean_root is None or len(list(clean_root)) == 0:
        raise ValueError("SVG rỗng hoặc chỉ chứa thẻ không an toàn.")

    clean_root.set("xmlns", "http://www.w3.org/2000/svg")
    vb = clean_root.get("viewBox") or clean_root.get("viewbox") or "0 0 256 256"
    parts = re.findall(r"-?\d+(?:\.\d+)?", vb)
    if len(parts) == 4:
        clean_root.set("viewBox", " ".join(parts))
    else:
        clean_root.set("viewBox", "0 0 256 256")
    clean_root.set("width", "256")
    clean_root.set("height", "256")
    return ET.tostring(clean_root, encoding="unicode")


@dataclass(frozen=True)
class StampPresetSpec:
    id: str
    label: str
    description: str
    zone_types: tuple[str, ...]
    recommended_scale: float
    anchor_x: float
    anchor_y: float
    svg: str


def _make_tower_svg(
    *,
    wall_sw: str,
    wall_se: str,
    roof: str,
    accent: str,
    win_sw: str,
    win_se: str,
    has_trees: bool = False,
) -> str:
    greenery = (
        '<circle cx="116" cy="54" r="9" fill="#4ade80" stroke="#14532d" stroke-width="1.6"/>'
        '<circle cx="140" cy="54" r="8" fill="#22c55e" stroke="#14532d" stroke-width="1.6"/>'
        if has_trees
        else '<polygon points="108,52 128,42 148,52 128,62" fill="#e2e8f0" stroke="#334155" stroke-width="1.6"/>'
        '<polygon points="108,52 128,62 128,72 108,62" fill="#cbd5e1" stroke="#334155" stroke-width="1.5"/>'
        '<polygon points="128,62 148,52 148,62 128,72" fill="#94a3b8" stroke="#334155" stroke-width="1.5"/>'
    )
    windows_sw = []
    windows_se = []
    for row in range(5):
        y0 = 86 + row * 24
        for col in range(3):
            x_sw = 68 + col * 19
            y_sw = y0 + col * 9.5
            windows_sw.append(
                f'<polygon points="{x_sw},{y_sw} {x_sw+12},{y_sw+6} {x_sw+12},{y_sw+19} {x_sw},{y_sw+13}" fill="{win_sw}" stroke="#1e293b" stroke-width="1.1"/>'
            )
            x_se = 136 + col * 19
            y_se = y0 + (2 - col) * 9.5
            windows_se.append(
                f'<polygon points="{x_se},{y_se+6} {x_se+12},{y_se} {x_se+12},{y_se+13} {x_se},{y_se+19}" fill="{win_se}" stroke="#1e293b" stroke-width="1.1"/>'
            )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
        '<polygon points="128,236 208,196 128,156 48,196" fill="rgba(15,23,42,0.14)"/>'
        f'<polygon points="56,74 128,110 128,230 56,194" fill="{wall_sw}" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
        f'<polygon points="128,110 200,74 200,194 128,230" fill="{wall_se}" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
        f'<polygon points="128,38 200,74 128,110 56,74" fill="{roof}" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
        f'<polygon points="56,74 128,110 128,119 56,83" fill="{accent}" stroke="#1e293b" stroke-width="1.5"/>'
        f'<polygon points="128,110 200,74 200,83 128,119" fill="{accent}" opacity="0.82" stroke="#1e293b" stroke-width="1.5"/>'
        + "".join(windows_sw)
        + "".join(windows_se)
        + '<polygon points="94,202 122,216 122,226 94,212" fill="#38bdf8" stroke="#1e293b" stroke-width="1.6"/>'
        '<polygon points="88,195 125,213 130,210 93,192" fill="#334155" stroke="#1e293b" stroke-width="1.4"/>'
        + greenery
        + "</svg>"
    )


BUILTIN_STAMP_PRESETS: list[StampPresetSpec] = [
    StampPresetSpec(
        id="tower_modern_glass",
        label="Tháp Kính Hiện đại",
        description="Tháp cao tầng mặt dựng kính xanh ngọc, mái hiên sảnh rộng chuẩn Simile 2:1.",
        zone_types=("TOWER",),
        recommended_scale=1.12,
        anchor_x=0.5,
        anchor_y=0.90,
        svg=_make_tower_svg(
            wall_sw="#f3efe6",
            wall_se="#ded7c8",
            roof="#faf7f0",
            accent="#0284c7",
            win_sw="#7dd3fc",
            win_se="#38bdf8",
            has_trees=False,
        ),
    ),
    StampPresetSpec(
        id="tower_terracotta_balcony",
        label="Tháp Vườn Ban công",
        description="Chung cư tường kem nhấn tím/terracotta kèm vườn cây xanh trên sân thượng.",
        zone_types=("TOWER",),
        recommended_scale=1.12,
        anchor_x=0.5,
        anchor_y=0.90,
        svg=_make_tower_svg(
            wall_sw="#f8f1e7",
            wall_se="#e4d6c5",
            roof="#fdf9f3",
            accent="#7c3aed",
            win_sw="#bae6fd",
            win_se="#60a5fa",
            has_trees=True,
        ),
    ),
    StampPresetSpec(
        id="lobby_grand_canopy",
        label="Sảnh Lễ tân Mái Vòm",
        description="Khối sảnh đón sang trọng có vách kính lớn, mái đón đồng và chậu cây cảnh.",
        zone_types=("LOBBY", "COMMERCIAL"),
        recommended_scale=1.08,
        anchor_x=0.5,
        anchor_y=0.88,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,232 218,187 128,142 38,187" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="44,132 128,174 128,224 44,182" fill="#f6ede0" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,174 212,132 212,182 128,224" fill="#e2d4c1" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,90 212,132 128,174 44,132" fill="#faf3e8" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,104 188,134 128,164 68,134" fill="#bae6fd" stroke="#0284c7" stroke-width="1.8"/>'
            '<polygon points="58,152 118,182 118,214 58,184" fill="#7dd3fc" stroke="#1e293b" stroke-width="1.8"/>'
            '<polygon points="52,162 122,197 132,192 62,157" fill="#b45309" stroke="#1e293b" stroke-width="1.6"/>'
            '<circle cx="52" cy="186" r="7" fill="#22c55e" stroke="#14532d" stroke-width="1.5"/>'
            '<circle cx="122" cy="221" r="7" fill="#22c55e" stroke="#14532d" stroke-width="1.5"/>'
            '</svg>'
        ),
    ),
    StampPresetSpec(
        id="office_glass_hq",
        label="Tòa Văn phòng BQL",
        description="Khối văn phòng 3 tầng kính băng ngang hiện đại kèm cụm điều hòa mái.",
        zone_types=("OFFICE",),
        recommended_scale=1.08,
        anchor_x=0.5,
        anchor_y=0.89,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,232 212,190 128,148 44,190" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="52,112 128,150 128,224 52,186" fill="#edf2f9" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,150 204,112 204,186 128,224" fill="#d4dfee" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,74 204,112 128,150 52,112" fill="#f8fafc" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="60,126 120,156 120,172 60,142" fill="#38bdf8" stroke="#1e293b" stroke-width="1.4"/>'
            '<polygon points="60,154 120,184 120,200 60,170" fill="#38bdf8" stroke="#1e293b" stroke-width="1.4"/>'
            '<polygon points="136,156 196,126 196,142 136,172" fill="#0284c7" stroke="#1e293b" stroke-width="1.4"/>'
            '<polygon points="136,184 196,154 196,170 136,200" fill="#0284c7" stroke="#1e293b" stroke-width="1.4"/>'
            '<polygon points="110,96 128,87 146,96 128,105" fill="#94a3b8" stroke="#334155" stroke-width="1.5"/>'
            '<polygon points="110,96 128,105 128,116 110,107" fill="#64748b" stroke="#334155" stroke-width="1.5"/>'
            '<polygon points="128,105 146,96 146,107 128,116" fill="#475569" stroke="#334155" stroke-width="1.5"/>'
            '</svg>'
        ),
    ),
    StampPresetSpec(
        id="technical_me_plant",
        label="Trạm Kỹ thuật M&E",
        description="Nhà trạm kỹ thuật mái bằng kèm bồn nước inox, đường ống xanh và đèn báo.",
        zone_types=("TECHNICAL", "UTILITY"),
        recommended_scale=1.04,
        anchor_x=0.5,
        anchor_y=0.88,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,232 214,189 128,146 42,189" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="52,134 128,172 128,222 52,184" fill="#e2e8f0" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,172 204,134 204,184 128,222" fill="#cbd5e1" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,96 204,134 128,172 52,134" fill="#94a3b8" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="68,154 112,176 112,196 68,174" fill="#475569" stroke="#1e293b" stroke-width="1.5"/>'
            '<polygon points="142,172 188,149 188,184 142,207" fill="#334155" stroke="#0f172a" stroke-width="1.5"/>'
            '<ellipse cx="106" cy="126" rx="16" ry="9" fill="#0284c7" stroke="#0f172a" stroke-width="1.6"/>'
            '<rect x="90" y="106" width="32" height="20" fill="#0ea5e9" stroke="#0f172a" stroke-width="1.6"/>'
            '<ellipse cx="106" cy="106" rx="16" ry="9" fill="#7dd3fc" stroke="#0f172a" stroke-width="1.6"/>'
            '<circle cx="152" cy="130" r="5" fill="#22c55e" stroke="#14532d" stroke-width="1.4"/>'
            '</svg>'
        ),
    ),
    StampPresetSpec(
        id="security_gatehouse",
        label="Trạm An ninh & Barie",
        description="Nhà gác an ninh mái cam nổi bật kèm cửa kính quan sát và trạm kiểm soát.",
        zone_types=("SECURITY", "PARKING"),
        recommended_scale=1.0,
        anchor_x=0.5,
        anchor_y=0.88,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,230 212,188 128,146 44,188" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="58,144 128,179 128,222 58,187" fill="#fef3c7" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,179 198,144 198,187 128,222" fill="#fde68a" stroke="#1e293b" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="128,104 206,143 128,182 50,143" fill="#ea580c" stroke="#7c2d12" stroke-width="2.2" stroke-linejoin="round"/>'
            '<polygon points="72,158 116,180 116,198 72,176" fill="#38bdf8" stroke="#1e293b" stroke-width="1.6"/>'
            '<polygon points="140,180 184,158 184,176 140,198" fill="#0284c7" stroke="#1e293b" stroke-width="1.6"/>'
            '<circle cx="128" cy="116" r="6" fill="#ef4444" stroke="#ffffff" stroke-width="1.6"/>'
            '</svg>'
        ),
    ),
    StampPresetSpec(
        id="pool_resort_deck",
        label="Nhà Câu lạc bộ & Gym",
        description="Pavilion tiện ích 2 tầng mái gỗ kính kết nối khu thể thao nội khu.",
        zone_types=("UTILITY", "OTHER", "COMMERCIAL"),
        recommended_scale=1.04,
        anchor_x=0.5,
        anchor_y=0.88,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,232 214,189 128,146 42,189" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="52,138 128,176 128,222 52,184" fill="#f1f5f9" stroke="#1e293b" stroke-width="2.2"/>'
            '<polygon points="128,176 204,138 204,184 128,222" fill="#cbd5e1" stroke="#1e293b" stroke-width="2.2"/>'
            '<polygon points="128,98 208,138 128,178 48,138" fill="#14b8a6" stroke="#0f766e" stroke-width="2.2"/>'
            '<polygon points="66,154 114,178 114,204 66,180" fill="#7dd3fc" stroke="#0284c7" stroke-width="1.6"/>'
            '<polygon points="142,178 190,154 190,180 142,204" fill="#38bdf8" stroke="#0284c7" stroke-width="1.6"/>'
            '</svg>'
        ),
    ),
    StampPresetSpec(
        id="park_bbq_pavilion",
        label="Chòi Vườn & Tiện ích",
        description="Chòi nghỉ mái ngói gỗ hài hòa cho công viên, sân chơi hoặc khu nướng BBQ.",
        zone_types=("OTHER", "UTILITY"),
        recommended_scale=0.95,
        anchor_x=0.5,
        anchor_y=0.88,
        svg=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<polygon points="128,230 206,191 128,152 50,191" fill="rgba(15,23,42,0.14)"/>'
            '<polygon points="60,186 128,220 196,186 128,152" fill="#e7d7c1" stroke="#78350f" stroke-width="2"/>'
            '<line x1="76" y1="184" x2="76" y2="142" stroke="#78350f" stroke-width="4"/>'
            '<line x1="128" y1="210" x2="128" y2="168" stroke="#78350f" stroke-width="4"/>'
            '<line x1="180" y1="184" x2="180" y2="142" stroke="#78350f" stroke-width="4"/>'
            '<polygon points="128,96 202,138 128,176 54,138" fill="#d97706" stroke="#78350f" stroke-width="2.2" stroke-linejoin="round"/>'
            '<circle cx="128" cy="186" r="10" fill="#475569" stroke="#1e293b" stroke-width="1.5"/>'
            '<circle cx="128" cy="184" r="5" fill="#fb923c"/>'
            '</svg>'
        ),
    ),
]


def get_stamp_preset_by_id(preset_id: str) -> StampPresetSpec | None:
    cleaned = (preset_id or "").strip()
    for spec in BUILTIN_STAMP_PRESETS:
        if spec.id == cleaned:
            return spec
    return None


def resolve_stamp_provider_conn(
    session: Session,
    project: UrbanSimProject,
    workspace_root: Path,
    *,
    llm_config_id: str | None = None,
    model_override: str | None = None,
) -> dict[str, Any]:
    """Resolve provider base_url, api_key, model, thinking, and api_type cleanly."""
    chosen_cfg_id = (
        (llm_config_id or "").strip()
        or (getattr(project, "stamp_llm_config_id", None) or "").strip()
        or (getattr(project, "behavior_llm_config_id", None) or "").strip()
        or (getattr(project, "llm_config_id", None) or "").strip()
    )

    provider = DEFAULT_LLM_PROVIDER
    model = DEFAULT_BEHAVIOR_LLM_MODEL
    raw_base = ""
    api_type = "openai"
    api_key = ""
    thinking = "off"
    effort = ""
    source = "env"
    config_name = "Mặc định Runtime (.env)"

    if chosen_cfg_id:
        row = session.get(PlatformLLMConfig, chosen_cfg_id)
        if row is not None:
            try:
                entries = json.loads(row.config_json or "[]")
            except ValueError:
                entries = []
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                primary = entries[0]
                provider = str(primary.get("provider") or DEFAULT_LLM_PROVIDER).strip().lower()
                model = str(primary.get("model") or "").strip() or DEFAULT_BEHAVIOR_LLM_MODEL
                raw_base = resolve_provider_base_url(provider, primary.get("base_url"))
                api_type = resolve_provider_api_type(provider, primary.get("api_type"))
                thinking, effort = normalize_thinking_config(
                    primary.get("thinking"),
                    primary.get("reasoning_effort"),
                )
                enc_key = str(primary.get("api_key_enc") or "").strip()
                if enc_key:
                    try:
                        api_key = decrypt_secret(enc_key, workspace_root)
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                source = f"llm_config:{row.id}"
                config_name = row.name

    if not raw_base:
        raw_base = resolve_provider_base_url(provider, None)

    is_local_provider = provider.lower() in {"vllm", "ollama", "local", "lmstudio"} or any(
        h in raw_base.lower()
        for h in ("localhost", "127.0.0.1", "host.docker.internal", ":11434", ":8000", ":1234", "vllm")
    )

    if not api_key:
        if chosen_cfg_id and is_local_provider:
            api_key = "local-no-key"
        else:
            model = str(getattr(Config, "LLM_MODEL", "") or model or DEFAULT_LLM_MODEL).strip()
            raw_base = str(getattr(Config, "LLM_API_BASE", "") or raw_base).strip()
            api_key = str(getattr(Config, "LLM_API_KEY", "") or "").strip()
            api_type = str(getattr(Config, "LLM_API_TYPE", "") or api_type or "openai").strip()
            if not chosen_cfg_id:
                is_env_local = any(
                    h in raw_base.lower()
                    for h in ("localhost", "127.0.0.1", "host.docker.internal", ":11434", ":8000", ":1234", "vllm")
                )
                provider = "vllm" if is_env_local else DEFAULT_LLM_PROVIDER
                is_local_provider = is_local_provider or is_env_local
                if is_local_provider and not api_key:
                    api_key = "local-no-key"

    if not raw_base:
        raw_base = resolve_provider_base_url(provider, None)

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="Chưa có API Key hợp lệ cho Provider đã chọn (hoặc AGENTSOCIETY_LLM_API_KEY).",
        )

    allow_local = True if is_local_provider else None
    try:
        safe_base = validate_external_url(raw_base, allow_local=allow_local)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"base_url bị chặn bởi kiểm tra SSRF: {exc}",
        ) from exc

    effective_model = (
        (model_override or "").strip()
        or (getattr(project, "stamp_model_override", None) or "").strip()
        or model
    )
    return {
        "config_id": chosen_cfg_id or None,
        "config_name": config_name,
        "source": source,
        "provider": provider,
        "base_url": safe_base,
        "api_key": api_key,
        "api_type": api_type,
        "model": effective_model,
        "thinking": thinking,
        "effort": effort,
    }


async def fetch_provider_models(
    session: Session,
    project: UrbanSimProject,
    workspace_root: Path,
    *,
    llm_config_id: str | None = None,
) -> dict[str, Any]:
    """Query {base_url}/models from the selected provider and categorize Raster vs LLM SVG models."""
    conn = resolve_stamp_provider_conn(
        session,
        project,
        workspace_root,
        llm_config_id=llm_config_id,
    )
    base_url = conn["base_url"].rstrip("/")
    discovered: list[str] = []
    live_fetched = False
    fetch_error: str | None = None

    try:
        headers = {"Authorization": f"Bearer {conn['api_key']}"}
        if conn["api_type"] == "anthropic":
            headers["x-api-key"] = conn["api_key"]
            headers["anthropic-version"] = "2023-06-01"
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(f"{base_url}/models", headers=headers)
            if resp.status_code < 400:
                payload = resp.json()
                raw_data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(raw_data, list):
                    for item in raw_data:
                        mid = str(item.get("id") or "").strip() if isinstance(item, dict) else ""
                        if mid and mid not in discovered:
                            discovered.append(mid)
                    live_fetched = len(discovered) > 0
            else:
                fetch_error = f"HTTP {resp.status_code}"
    except Exception as exc:
        fetch_error = str(exc)

    if not discovered:
        for cat in VERIFIED_MODEL_CATALOG:
            if cat.get("provider") == conn["provider"] or conn["provider"] == "openai_compatible":
                mid = str(cat.get("model_id") or "").strip()
                if mid and mid not in discovered:
                    discovered.append(mid)
        if conn["model"] and conn["model"] not in discovered:
            discovered.insert(0, conn["model"])

    image_models = sorted([m for m in discovered if is_raster_image_model(m)])
    llm_svg_models = sorted([m for m in discovered if not is_raster_image_model(m)])

    return {
        "config_id": conn["config_id"],
        "config_name": conn["config_name"],
        "provider": conn["provider"],
        "base_url": conn["base_url"],
        "default_model": conn["model"],
        "live_fetched": live_fetched,
        "fetch_error": fetch_error,
        "image_models": image_models,
        "llm_svg_models": llm_svg_models,
    }


def _resolve_vision_chat_model(session: Session, conn: dict[str, Any]) -> str:
    """Pick a multimodal chat model from the selected provider when current model is raster-only."""
    candidate = str(conn.get("model") or "").strip()
    if candidate and not is_raster_image_model(candidate):
        return candidate
    cfg_id = conn.get("config_id")
    if cfg_id:
        row = session.get(PlatformLLMConfig, cfg_id)
        if row is not None:
            try:
                entries = json.loads(row.config_json or "[]")
            except ValueError:
                entries = []
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                cfg_model = str(entries[0].get("model") or "").strip()
                if cfg_model and not is_raster_image_model(cfg_model):
                    return cfg_model
    env_model = str(getattr(Config, "LLM_MODEL", "") or "").strip()
    if env_model and not is_raster_image_model(env_model):
        return env_model
    return DEFAULT_BEHAVIOR_LLM_MODEL


def _fidelity_guidance(reference_fidelity: str) -> str:
    fid = (reference_fidelity or "balanced").strip().lower()
    if fid == "strict":
        return "Strictly preserve the exact silhouette, roof geometry, floor count, window grid, colors, signage placement, and entrance proportions from the reference photo while re-projecting onto clean 2:1 true isometric view."
    if fid == "creative":
        return "Use the reference photo as stylistic and palette inspiration, elevating and tidying proportions into a charming, crisp 2:1 miniature game-style diorama landmark."
    return "Closely match the reference building's distinctive facade colors, roof shape, floor rhythm, and architectural identity while adapting cleanly to 2:1 isometric miniature proportions."


def _build_raster_isometric_prompt(
    project: UrbanSimProject,
    zone: UrbanSimZone,
    *,
    art_style: str,
    custom_prompt: str,
    has_reference: bool = False,
    reference_fidelity: str = "balanced",
    vision_notes: str = "",
) -> str:
    style_desc = (
        "Simile-inspired crisp miniature isometric pixel-illustrated diorama sprite (clean dark 1px architectural outline, rich warm roof & terrace details, subtle shaded pixel-art texture)"
        if art_style == "simile_pixel"
        else "clean modern illustrated 2.5D architectural isometric vector-style miniature building with crisp edges, warm top-left daylight, glass reflections, and landscaped details"
    )
    extra = f" Extra architectural notes: {custom_prompt.strip()}." if custom_prompt.strip() else ""
    desc = f" Purpose/notes: {zone.description.strip()}." if (zone.description or "").strip() else ""
    ref_clause = ""
    if has_reference:
        ref_clause = f" REFERENCE PHOTO CONVERSION: Transform the building shown in the attached reference photo into this 2:1 isometric sprite. {_fidelity_guidance(reference_fidelity)}"
    vision_clause = f" Visual structure cues from photo: {vision_notes.strip()}." if vision_notes.strip() else ""
    return (
        f"Create ONE single isolated architectural building asset in strict 2:1 true isometric projection (26.565 degree edges, facing South-East toward bottom-right). "
        f"Style: {style_desc}. "
        f"Project context: {project.name}. Building: '{zone.name}' (zone_type={zone.zone_type}).{desc}{ref_clause}{vision_clause}{extra} "
        f"CRITICAL CONSTRAINTS: Centered with ~12% breathing margin; isolated single building only; PURE TRANSPARENT BACKGROUND (no background scenery, no surrounding grass island, no roads, no street frame, no sky, no street clutter from original photo); NO text labels, NO letters, NO watermarks."
    )


def _build_svg_isometric_prompts(
    project: UrbanSimProject,
    zone: UrbanSimZone,
    *,
    art_style: str,
    custom_prompt: str,
    has_reference: bool = False,
    reference_fidelity: str = "balanced",
    vision_notes: str = "",
) -> tuple[str, str]:
    sys_prompt = (
        "You are an expert Isometric Architectural Illustrator generating pure inline SVG markup for a miniature 2:1 isometric urban diorama.\n"
        "Output ONLY a valid <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 256 256\" width=\"256\" height=\"256\">...</svg> block.\n"
        "STRICT DESIGN & SECURITY RULES:\n"
        "1. Strict 2:1 Isometric geometry: South-West left facade slopes down-right (+2, +1), South-East right facade slopes up-right (+2, -1). Anchor the bottom front corner cleanly near (128, 224) inside x:[28..228], y:[26..234].\n"
        "2. Transparent background ONLY (do NOT add a full-canvas background <rect>). Add only a compact diamond ground contact shadow under the building base.\n"
        "3. Rich architectural detail tailored to the building type: distinct sunlit SW facade, slightly darker SE facade, clean parapet roof, rows of windows/curtain glass, entrance canopy/awning, rooftop features (garden shrubs, solar panels, HVAC/water tanks, barie or pergola where appropriate), crisp #1e293b strokes.\n"
        "4. Style: "
        + (
            "Cohesive Simile-inspired miniature diorama illustration with warm residential/urban colors and sharp geometric detailing."
            if art_style == "simile_pixel"
            else "Clean modern 2.5D illustrated architecture with crisp shading and subtle glass highlights."
        )
        + "\n5. ABSOLUTELY NO <text>, <script>, <foreignObject>, <image>, external URLs, or event handlers."
    )
    ref_line = (
        f"\nẢnh chụp thực tế đính kèm — hãy tái hiện công trình thật này sang góc nhìn Isometric 2:1. {_fidelity_guidance(reference_fidelity)}"
        if has_reference
        else ""
    )
    vis_line = f"\nTóm tắt kiến trúc ảnh thật: {vision_notes.strip()}" if vision_notes.strip() else ""
    extra = f"\nYêu cầu bổ sung từ người dùng: {custom_prompt.strip()}" if custom_prompt.strip() else ""
    user_prompt = (
        f"Dự án: {project.name}\n"
        f"Công trình cần vẽ: {zone.name} (zone_key={zone.zone_key}, zone_type={zone.zone_type})\n"
        f"Mô tả khu vực: {(zone.description or 'Công trình đô thị tiêu chuẩn').strip()}"
        f"{ref_line}{vis_line}{extra}\n"
        "Hãy xuất ngay khối <svg>...</svg> hoàn chỉnh."
    )
    return sys_prompt, user_prompt


async def analyze_landmark_reference_photo(
    session: Session,
    project: UrbanSimProject,
    zone: UrbanSimZone,
    workspace_root: Path,
    *,
    reference_image_data_url: str,
    llm_config_id: str | None = None,
    model_override: str | None = None,
) -> dict[str, Any]:
    """Use a multimodal chat model to extract architectural details from a real photo of a landmark."""
    _, _, _, w, h, canon_url = decode_reference_image_data_url(reference_image_data_url)
    conn = resolve_stamp_provider_conn(
        session,
        project,
        workspace_root,
        llm_config_id=llm_config_id,
        model_override=model_override,
    )
    vision_model = _resolve_vision_chat_model(session, conn)
    client = LLMClient(
        model_name=vision_model,
        base_url=conn["base_url"],
        api_key=conn["api_key"],
        model_type="landmark_reference_vision",
        thinking=ThinkingSettings(policy="off", reasoning_effort=""),
        api_type=conn["api_type"],
    )
    sys_msg = (
        "Bạn là kiến trúc sư chuyên chuyển thể ảnh chụp công trình thực tế sang tài sản 2.5D Isometric. "
        "Hãy mô tả ngắn gọn, súc tích bằng Tiếng Việt (3-5 câu, tối đa 420 ký tự) chỉ tập trung vào kiến trúc công trình trong ảnh: "
        "hình khối & số tầng ước lượng, màu sắc chủ đạo & vật liệu mặt đứng, kiểu mái/sân thượng, ô cửa/ban công, sảnh đón & chi tiết nhận diện nổi bật. "
        "Không mô tả xe cộ, người đi đường hay nền trời xung quanh."
    )
    user_msg = (
        f"Công trình '{zone.name}' (loại {zone.zone_type}) thuộc dự án '{project.name}'. "
        "Hãy tóm tắt đặc trưng kiến trúc để AI vẽ lại đúng công trình này theo góc Isometric 2:1."
    )
    try:
        resp = await client.call(
            messages=[
                {"role": "system", "content": sys_msg},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_msg},
                        {"type": "image_url", "image_url": {"url": canon_url}},
                    ],
                },
            ],
            max_retries=1,
            thinking="off",
            request_timeout=45.0,
            temperature=0.2,
        )
        summary = str(resp.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.warning("[LandmarkStamp] Vision reference analysis failed model=%s: %s", vision_model, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Model Vision ({vision_model}) không phân tích được ảnh tham chiếu: {exc}",
        ) from exc

    if not summary:
        raise HTTPException(
            status_code=502,
            detail=f"Model Vision ({vision_model}) trả về mô tả rỗng cho ảnh tham chiếu.",
        )
    return {
        "architectural_summary": summary,
        "model_used": vision_model,
        "provider": conn["provider"],
        "width": w,
        "height": h,
    }


async def _extract_raster_bytes_from_response(
    resp: httpx.Response,
    *,
    model_used: str,
    provider: str,
    http_client: httpx.AsyncClient,
) -> tuple[bytes, str, int, int]:
    data = resp.json()
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        raise HTTPException(
            status_code=502,
            detail=f"Gateway ({model_used}) không trả về dữ liệu ảnh hợp lệ.",
        )
    first = items[0]
    if first.get("b64_json"):
        raw_bytes = base64.b64decode(str(first["b64_json"]))
    elif first.get("url"):
        img_url = validate_external_url(
            str(first["url"]), allow_local=True if provider == "vllm" else None
        )
        img_resp = await http_client.get(img_url)
        if img_resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Không tải được ảnh từ URL trả về (HTTP {img_resp.status_code}).",
            )
        raw_bytes = img_resp.content
    else:
        raise HTTPException(
            status_code=502,
            detail=f"Phản hồi từ {model_used} thiếu cả b64_json và url.",
        )

    if len(raw_bytes) > MAX_STAMP_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Ảnh AI sinh ra vượt quá 5MB.")
    ext = "webp" if raw_bytes.startswith(b"RIFF") else "png"
    try:
        w, h = parse_image_dimensions(raw_bytes, ext=ext)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"Ảnh trả về không hợp lệ: {exc}") from exc
    return raw_bytes, ext, w, h


async def generate_zone_landmark_stamp(
    session: Session,
    project: UrbanSimProject,
    zone: UrbanSimZone,
    workspace_root: Path,
    *,
    llm_config_id: str | None = None,
    model_override: str | None = None,
    generation_mode: str = "auto",
    art_style: str = "simile_pixel",
    custom_prompt: str = "",
    reference_image_data_url: str | None = None,
    reference_fidelity: str = "balanced",
) -> dict[str, Any]:
    """Generate a transparent Isometric Landmark Stamp preview via external AI provider (Raster PNG or Vector SVG), optionally conditioned on a real building photo."""
    conn = resolve_stamp_provider_conn(
        session,
        project,
        workspace_root,
        llm_config_id=llm_config_id,
        model_override=model_override,
    )
    model_used = conn["model"]
    mode_norm = (generation_mode or "auto").strip().lower()
    if mode_norm not in {"auto", "raster", "svg"}:
        mode_norm = "auto"

    ref_decoded: tuple[bytes, str, str, int, int, str] | None = None
    if reference_image_data_url and reference_image_data_url.strip():
        ref_decoded = decode_reference_image_data_url(reference_image_data_url)

    use_raster = mode_norm == "raster" or (
        mode_norm == "auto" and is_raster_image_model(model_used)
    )

    if use_raster:
        base_url = conn["base_url"].rstrip("/")
        auth_headers = {"Authorization": f"Bearer {conn['api_key']}"}
        json_headers = {**auth_headers, "Content-Type": "application/json"}
        vision_notes = ""
        ref_strategy = "none"

        async with httpx.AsyncClient(timeout=105.0) as http_client:
            resp: httpx.Response | None = None
            prompt_used = _build_raster_isometric_prompt(
                project,
                zone,
                art_style=art_style,
                custom_prompt=custom_prompt,
                has_reference=ref_decoded is not None,
                reference_fidelity=reference_fidelity,
            )

            # 1) Khi có ảnh tham chiếu thật: ưu tiên gọi /images/edits (img-to-img có giữ cấu trúc thật)
            if ref_decoded is not None:
                ref_bytes, ref_ext, ref_mime, _, _, _ = ref_decoded
                edits_data_primary = {
                    "model": model_used,
                    "prompt": prompt_used,
                    "n": "1",
                    "size": "1024x1024",
                    "background": "transparent",
                    "output_format": "png",
                }
                edits_data_fallback = {
                    "model": model_used,
                    "prompt": prompt_used,
                    "n": "1",
                    "size": "1024x1024",
                    "response_format": "b64_json",
                }
                try:
                    edit_resp = await http_client.post(
                        f"{base_url}/images/edits",
                        headers=auth_headers,
                        data=edits_data_primary,
                        files={"image": (f"reference.{ref_ext}", ref_bytes, ref_mime)},
                    )
                    if edit_resp.status_code == 400:
                        edit_resp = await http_client.post(
                            f"{base_url}/images/edits",
                            headers=auth_headers,
                            data=edits_data_fallback,
                            files={"image": (f"reference.{ref_ext}", ref_bytes, ref_mime)},
                        )
                    if edit_resp.status_code < 400:
                        resp = edit_resp
                        ref_strategy = "images_edits"
                    else:
                        logger.info(
                            "[LandmarkStamp] /images/edits HTTP %s, falling back to Vision-guided /images/generations",
                            edit_resp.status_code,
                        )
                except Exception as exc:
                    logger.info(
                        "[LandmarkStamp] /images/edits error (%s), falling back to Vision-guided /images/generations",
                        exc,
                    )

                # 2) Fallback: dùng Vision Chat đọc ảnh thật -> ghép architectural summary vào /images/generations
                if resp is None:
                    try:
                        vis = await analyze_landmark_reference_photo(
                            session,
                            project,
                            zone,
                            workspace_root,
                            reference_image_data_url=ref_decoded[5],
                            llm_config_id=llm_config_id,
                        )
                        vision_notes = str(vis.get("architectural_summary") or "").strip()
                    except Exception as exc:
                        logger.warning("[LandmarkStamp] Vision fallback failed: %s", exc)
                    prompt_used = _build_raster_isometric_prompt(
                        project,
                        zone,
                        art_style=art_style,
                        custom_prompt=custom_prompt,
                        has_reference=True,
                        reference_fidelity=reference_fidelity,
                        vision_notes=vision_notes,
                    )
                    ref_strategy = "vision_guided_generations"

            if resp is None:
                primary_body: dict[str, Any] = {
                    "model": model_used,
                    "prompt": prompt_used,
                    "n": 1,
                    "size": "1024x1024",
                    "background": "transparent",
                    "output_format": "png",
                }
                fallback_body: dict[str, Any] = {
                    "model": model_used,
                    "prompt": prompt_used,
                    "n": 1,
                    "size": "1024x1024",
                    "response_format": "b64_json",
                }
                resp = await http_client.post(
                    f"{base_url}/images/generations", headers=json_headers, json=primary_body
                )
                if resp.status_code == 400:
                    resp = await http_client.post(
                        f"{base_url}/images/generations", headers=json_headers, json=fallback_body
                    )
                if resp.status_code >= 400:
                    detail_txt = resp.text[:400]
                    raise HTTPException(
                        status_code=502,
                        detail=f"Provider {conn['provider']} ({model_used}) trả lỗi tạo ảnh HTTP {resp.status_code}: {detail_txt}",
                    )

            raw_bytes, ext, w, h = await _extract_raster_bytes_from_response(
                resp,
                model_used=model_used,
                provider=conn["provider"],
                http_client=http_client,
            )

        mime = f"image/{ext}"
        data_url = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
        return {
            "preview_data_url": data_url,
            "mime_type": mime,
            "ext": ext,
            "width": w,
            "height": h,
            "generation_mode": "ai_raster_ref" if ref_decoded is not None else "ai_raster",
            "reference_strategy_used": ref_strategy,
            "vision_notes": vision_notes or None,
            "model_used": model_used,
            "provider": conn["provider"],
            "prompt_used": prompt_used,
        }

    # Vector SVG Engine via LLMClient (supports multimodal reference photo when provided)
    sys_prompt, user_prompt = _build_svg_isometric_prompts(
        project,
        zone,
        art_style=art_style,
        custom_prompt=custom_prompt,
        has_reference=ref_decoded is not None,
        reference_fidelity=reference_fidelity,
    )
    thinking_settings = ThinkingSettings(
        policy="off" if conn["thinking"] == "off" else ("on" if conn["thinking"] == "on" else "inherit"),
        reasoning_effort=conn["effort"] or "",
    )
    client = LLMClient(
        model_name=model_used,
        base_url=conn["base_url"],
        api_key=conn["api_key"],
        model_type="landmark_stamp_svg",
        thinking=thinking_settings,
        api_type=conn["api_type"],
    )
    user_content: Any = (
        [
            {"type": "text", "text": user_prompt},
            {"type": "image_url", "image_url": {"url": ref_decoded[5]}},
        ]
        if ref_decoded is not None
        else user_prompt
    )
    try:
        resp = await client.call(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_content},
            ],
            max_retries=1,
            thinking="off",
            request_timeout=75.0,
            temperature=0.35,
        )
        raw_content = str(resp.choices[0].message.content or "")
        clean_svg = sanitize_isometric_svg(raw_content)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("[LandmarkStamp] SVG generation failed for model=%s: %s", model_used, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Không thể sinh SVG Landmark bằng model {model_used}: {exc}",
        ) from exc

    svg_bytes = clean_svg.encode("utf-8")
    data_url = f"data:image/svg+xml;base64,{base64.b64encode(svg_bytes).decode('ascii')}"
    return {
        "preview_data_url": data_url,
        "mime_type": "image/svg+xml",
        "ext": "svg",
        "width": 256,
        "height": 256,
        "generation_mode": "ai_svg_ref" if ref_decoded is not None else "ai_svg",
        "reference_strategy_used": "multimodal_svg" if ref_decoded is not None else "none",
        "vision_notes": None,
        "model_used": model_used,
        "provider": conn["provider"],
        "prompt_used": user_prompt,
    }


def _angle_rotation_instruction(angle: int) -> str:
    if angle == 90:
        return (
            "Rotated 90 degrees CLOCKWISE around the vertical axis relative to the 0° attached image: "
            "the former South-West left facade now faces North-West (back-left), the former South-East right facade "
            "now faces South-West (front-left), and the previously hidden North-East back-right side is now clearly visible facing South-East (front-right)."
        )
    if angle == 180:
        return (
            "Rotated 180 degrees around the vertical axis relative to the 0° attached image (REAR / BACK VIEW): "
            "both back facades of the exact same building are now facing forward toward the viewer (former back-left & back-right sides visible), "
            "keeping identical roof height, materials, color palette, window rhythm, and architectural style."
        )
    return (
        "Rotated 270 degrees CLOCKWISE (90 degrees COUNTER-CLOCKWISE) around the vertical axis relative to the 0° attached image: "
        "the former South-West front-left facade now faces South-East (front-right), and the previously hidden North-West side "
        "is now clearly visible facing South-West (front-left)."
    )


async def generate_zone_stamp_4_angles(
    session: Session,
    project: UrbanSimProject,
    zone: UrbanSimZone,
    workspace_root: Path,
    *,
    llm_config_id: str | None = None,
    model_override: str | None = None,
    art_style: str = "simile_pixel",
    target_angles: tuple[int, ...] = (90, 180, 270),
) -> dict[str, Any]:
    """Generate 90°/180°/270° isometric rotation views derived cleanly from the zone's existing 0° Stamp."""
    primary_rel = (getattr(zone, "stamp_image_rel", None) or "").strip()
    if not primary_rel:
        raise HTTPException(
            status_code=400,
            detail="Khu vực này chưa có Stamp góc 0°. Vui lòng tạo hoặc tải ảnh góc 0° trước khi sinh đủ 4 góc.",
        )

    primary_path = resolve_urban_sim_stamp_image(workspace_root, primary_rel)
    if not primary_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp Stamp góc 0° trên ổ đĩa.")

    primary_bytes = primary_path.read_bytes()
    primary_is_svg = primary_path.suffix.lower() == ".svg" or primary_bytes.lstrip()[:32].lower().startswith(
        (b"<svg", b"<?xml")
    )
    primary_ext = "svg" if primary_is_svg else ("webp" if primary_bytes.startswith(b"RIFF") else "png")
    primary_mime = "image/svg+xml" if primary_is_svg else f"image/{primary_ext}"

    conn = resolve_stamp_provider_conn(
        session,
        project,
        workspace_root,
        llm_config_id=llm_config_id,
        model_override=model_override,
    )
    model_used = conn["model"]
    use_raster = is_raster_image_model(model_used)

    angles_clean = [int(a) for a in target_angles if int(a) in {90, 180, 270}]
    if not angles_clean:
        angles_clean = [90, 180, 270]

    base_url = conn["base_url"].rstrip("/")
    auth_headers = {"Authorization": f"Bearer {conn['api_key']}"}
    json_headers = {**auth_headers, "Content-Type": "application/json"}
    sem = asyncio.Semaphore(2)

    async def _gen_one_angle(angle: int) -> tuple[int, bytes | None, str, str | None]:
        rot_desc = _angle_rotation_instruction(angle)
        async with sem:
            if use_raster:
                prompt_rot = (
                    f"Create the EXACT SAME isolated building from the 0° reference in strict 2:1 true isometric projection, {rot_desc} "
                    f"Project: {project.name}. Building: '{zone.name}' ({zone.zone_type}). "
                    "Style: preserve exact colors, facade texture, roof shape, floor count, lighting from top-left, and crisp outlines. "
                    "CRITICAL CONSTRAINTS: Centered with ~12% breathing margin; isolated single building only; PURE TRANSPARENT BACKGROUND; NO text, NO watermarks."
                )
                try:
                    async with httpx.AsyncClient(timeout=105.0) as http_client:
                        resp: httpx.Response | None = None
                        if not primary_is_svg:
                            edits_primary = {
                                "model": model_used,
                                "prompt": prompt_rot,
                                "n": "1",
                                "size": "1024x1024",
                                "background": "transparent",
                                "output_format": "png",
                            }
                            edits_fb = {
                                "model": model_used,
                                "prompt": prompt_rot,
                                "n": "1",
                                "size": "1024x1024",
                                "response_format": "b64_json",
                            }
                            r_edit = await http_client.post(
                                f"{base_url}/images/edits",
                                headers=auth_headers,
                                data=edits_primary,
                                files={"image": (f"angle0.{primary_ext}", primary_bytes, primary_mime)},
                            )
                            if r_edit.status_code == 400:
                                r_edit = await http_client.post(
                                    f"{base_url}/images/edits",
                                    headers=auth_headers,
                                    data=edits_fb,
                                    files={"image": (f"angle0.{primary_ext}", primary_bytes, primary_mime)},
                                )
                            if r_edit.status_code < 400:
                                resp = r_edit

                        if resp is None:
                            gen_body = {
                                "model": model_used,
                                "prompt": prompt_rot,
                                "n": 1,
                                "size": "1024x1024",
                                "background": "transparent",
                                "output_format": "png",
                            }
                            r_gen = await http_client.post(
                                f"{base_url}/images/generations", headers=json_headers, json=gen_body
                            )
                            if r_gen.status_code == 400:
                                r_gen = await http_client.post(
                                    f"{base_url}/images/generations",
                                    headers=json_headers,
                                    json={
                                        "model": model_used,
                                        "prompt": prompt_rot,
                                        "n": 1,
                                        "size": "1024x1024",
                                        "response_format": "b64_json",
                                    },
                                )
                            if r_gen.status_code >= 400:
                                return angle, None, "png", f"HTTP {r_gen.status_code}: {r_gen.text[:160]}"
                            resp = r_gen

                        raw_b, ext_out, _, _ = await _extract_raster_bytes_from_response(
                            resp,
                            model_used=model_used,
                            provider=conn["provider"],
                            http_client=http_client,
                        )
                        return angle, raw_b, ext_out, None
                except Exception as exc:
                    return angle, None, "png", str(exc)

            # Vector SVG rotation generation via LLMClient
            sys_prompt, base_user_prompt = _build_svg_isometric_prompts(
                project,
                zone,
                art_style=art_style,
                custom_prompt=f"Góc xoay cần vẽ: {angle}°. {rot_desc}",
                has_reference=True,
                reference_fidelity="strict",
            )
            client = LLMClient(
                model_name=model_used,
                base_url=conn["base_url"],
                api_key=conn["api_key"],
                model_type="landmark_stamp_svg_angle",
                thinking=ThinkingSettings(policy="off", reasoning_effort=""),
                api_type=conn["api_type"],
            )
            if primary_is_svg:
                svg_src = primary_bytes.decode("utf-8", errors="replace")[:14000]
                user_content: Any = (
                    f"{base_user_prompt}\n\nMã SVG góc 0° gốc để giữ đồng nhất tuyệt đối bảng màu & chi tiết kiến trúc:\n"
                    f"```xml\n{svg_src}\n```"
                )
            else:
                b64_src = base64.b64encode(primary_bytes).decode("ascii")
                user_content = [
                    {"type": "text", "text": base_user_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{primary_mime};base64,{b64_src}"}},
                ]
            try:
                llm_resp = await client.call(
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_content},
                    ],
                    max_retries=1,
                    thinking="off",
                    request_timeout=75.0,
                    temperature=0.3,
                )
                raw_txt = str(llm_resp.choices[0].message.content or "")
                clean_svg = sanitize_isometric_svg(raw_txt)
                return angle, clean_svg.encode("utf-8"), "svg", None
            except Exception as exc:
                return angle, None, "svg", str(exc)

    results = await asyncio.gather(*[_gen_one_angle(a) for a in angles_clean])

    old_angle_map = parse_stamp_angle_map(getattr(zone, "stamp_angle_images_json", None))
    new_angle_map = dict(old_angle_map)
    generated_angles: list[int] = []
    failed_angles: dict[str, str] = {}
    files_to_unlink: list[str] = []

    for angle, raw_bytes, ext_out, err_msg in results:
        if raw_bytes is None or err_msg:
            failed_angles[str(angle)] = err_msg or "Không có dữ liệu trả về"
            continue
        new_fname = f"stamp_{project.id}_{zone.id}_a{angle}_{uuid.uuid4().hex[:8]}.{ext_out}"
        dest = resolve_urban_sim_stamp_image(workspace_root, new_fname)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw_bytes)
        prev_rel = new_angle_map.get(str(angle))
        if prev_rel and prev_rel != new_fname:
            files_to_unlink.append(prev_rel)
        new_angle_map[str(angle)] = new_fname
        generated_angles.append(angle)

    if not generated_angles:
        first_err = next(iter(failed_angles.values()), "Không sinh được góc xoay nào.")
        raise HTTPException(
            status_code=502,
            detail=f"Không sinh được các góc xoay bổ sung bằng model {model_used}: {first_err}",
        )

    zone.stamp_angle_images_json = json.dumps(new_angle_map, ensure_ascii=False)
    zone.stamp_version = int(getattr(zone, "stamp_version", 0) or 0) + 1
    session.add(zone)
    session.commit()
    session.refresh(zone)

    for rel_old in files_to_unlink:
        try:
            resolve_urban_sim_stamp_image(workspace_root, rel_old).unlink(missing_ok=True)
        except HTTPException:
            pass

    return {
        "generated_angles": sorted(generated_angles),
        "failed_angles": failed_angles,
        "model_used": model_used,
        "provider": conn["provider"],
        "new_angle_map": new_angle_map,
    }
