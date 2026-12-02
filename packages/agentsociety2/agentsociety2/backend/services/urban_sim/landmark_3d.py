"""Nấc 3B-1 Parametric 3D Blueprint Schema, 6 Built-in Presets, GLB Validator, and Cloud/Local LLM Generator."""

from __future__ import annotations

import base64
import json
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from sqlmodel import Session

from agentsociety2.backend.path_security import resolve_urban_sim_stamp_image
from agentsociety2.backend.services.urban_sim.db import UrbanSimProject, UrbanSimZone
from agentsociety2.backend.services.urban_sim.landmark_stamps import (
    _resolve_vision_chat_model,
    decode_reference_image_data_url,
    resolve_stamp_provider_conn,
)
from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings
from agentsociety2.logger import get_logger

logger = get_logger()

MAX_GLB_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

_ALLOWED_ARCHETYPES: frozenset[str] = frozenset(
    {
        "residential_tower",
        "lobby_pavilion",
        "office_block",
        "security_gate",
        "technical_house",
        "utility_complex",
        "commercial_plaza",
    }
)
_ALLOWED_ROOF_STYLES: frozenset[str] = frozenset(
    {
        "flat_parapet",
        "hip_tile",
        "gable_tile",
        "sloped_metal",
        "glass_skylight",
        "garden_terrace",
    }
)
_ALLOWED_ROOF_PROPS: frozenset[str] = frozenset(
    {
        "water_tank",
        "ac_units",
        "pergola",
        "solar_panels",
        "helipad",
        "rooftop_trees",
    }
)
_ALLOWED_WINDOW_STYLES: frozenset[str] = frozenset(
    {
        "punched_blue",
        "curtain_glass",
        "ribbon_horizontal",
        "warm_residential",
    }
)
_ALLOWED_SIDES: frozenset[str] = frozenset({"south", "north", "east", "west"})
_ALLOWED_BLOCK_SHAPES: frozenset[str] = frozenset({"box", "cylinder", "prism"})


def validate_glb_bytes(raw: bytes) -> dict[str, int]:
    """Verify binary glTF (.glb) v2 header and safe upload bounds without heavy runtime dependencies."""
    if not raw or len(raw) < 12:
        raise ValueError("Tệp .glb rỗng hoặc quá ngắn (không hợp lệ).")
    if len(raw) > MAX_GLB_UPLOAD_BYTES:
        raise ValueError("Tệp .glb vượt quá giới hạn tối đa 15 MB.")
    if raw[:4] != b"glTF":
        raise ValueError("Định dạng không hợp lệ: thiếu header chuẩn glTF (.glb).")
    version, declared_len = struct.unpack_from("<II", raw, 4)
    if version != 2:
        raise ValueError(f"Chỉ hỗ trợ tệp .glb glTF 2.0 (nhận version={version}).")
    if declared_len < 12 or declared_len > len(raw):
        raise ValueError("Header độ dài của tệp .glb không khớp kích thước thực tế.")
    return {"version": int(version), "byte_length": len(raw)}


def sanitize_hex_color(value: Any, fallback: str) -> str:
    txt = str(value or "").strip()
    if _HEX_COLOR_RE.fullmatch(txt):
        return txt.lower()
    if re.fullmatch(r"^#[0-9a-fA-F]{3}$", txt):
        r, g, b = txt[1], txt[2], txt[3]
        return f"#{r}{r}{g}{g}{b}{b}".lower()
    return fallback.lower()


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return round(max(lo, min(hi, num)), 3)


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def default_3d_spec_for_zone_type(zone_type: str | None) -> dict[str, Any]:
    """Return balanced default ParametricBuilding3DSpec suited for each zone category."""
    zt = (zone_type or "OFFICE").strip().upper()
    if zt == "TOWER":
        return {
            "schema_version": 1,
            "archetype": "residential_tower",
            "footprint_ratio": {"w": 0.72, "d": 0.68},
            "podium": {"enabled": True, "floors": 1, "width_scale": 1.12, "color": "#e7dfd3", "glass_lobby": True},
            "tower": {
                "floors": 9,
                "floor_height": 1.0,
                "body_color": "#f3ece1",
                "trim_color": "#2563eb",
                "accent_band_every": 3,
                "setback_top_floors": 0,
            },
            "roof": {"style": "flat_parapet", "color": "#e2e8f0", "height": 1.0, "props": ["pergola", "rooftop_trees"]},
            "facade": {
                "window_cols": 5,
                "window_style": "punched_blue",
                "window_color": "#38bdf8",
                "balconies": {"enabled": True, "depth": 0.22, "railing_color": "#64748b"},
                "entrance_canopy": {"enabled": True, "side": "south", "color": "#1e3a8a"},
            },
            "custom_blocks": [],
            "style_notes": "Tháp căn hộ chung cư tiêu chuẩn có khối đế kính và vườn mái.",
        }
    if zt == "LOBBY":
        return {
            "schema_version": 1,
            "archetype": "lobby_pavilion",
            "footprint_ratio": {"w": 0.78, "d": 0.72},
            "podium": {"enabled": True, "floors": 1, "width_scale": 1.08, "color": "#dcd1c0", "glass_lobby": True},
            "tower": {
                "floors": 2,
                "floor_height": 1.2,
                "body_color": "#efe6d8",
                "trim_color": "#0284c7",
                "accent_band_every": 0,
                "setback_top_floors": 0,
            },
            "roof": {"style": "glass_skylight", "color": "#cbd5e1", "height": 1.1, "props": ["solar_panels"]},
            "facade": {
                "window_cols": 6,
                "window_style": "curtain_glass",
                "window_color": "#7dd3fc",
                "balconies": {"enabled": False, "depth": 0.16, "railing_color": "#64748b"},
                "entrance_canopy": {"enabled": True, "side": "south", "color": "#0369a1"},
            },
            "custom_blocks": [],
            "style_notes": "Sảnh lễ tân mặt kính rộng kèm mái đón khách.",
        }
    if zt == "SECURITY":
        return {
            "schema_version": 1,
            "archetype": "security_gate",
            "footprint_ratio": {"w": 0.62, "d": 0.56},
            "podium": {"enabled": False, "floors": 0, "width_scale": 1.0, "color": "#e2e8f0", "glass_lobby": False},
            "tower": {
                "floors": 2,
                "floor_height": 1.05,
                "body_color": "#f8fafc",
                "trim_color": "#ea580c",
                "accent_band_every": 0,
                "setback_top_floors": 0,
            },
            "roof": {"style": "sloped_metal", "color": "#ea580c", "height": 1.1, "props": ["ac_units"]},
            "facade": {
                "window_cols": 3,
                "window_style": "ribbon_horizontal",
                "window_color": "#38bdf8",
                "balconies": {"enabled": False, "depth": 0.15, "railing_color": "#64748b"},
                "entrance_canopy": {"enabled": True, "side": "south", "color": "#c2410c"},
            },
            "custom_blocks": [],
            "style_notes": "Phòng trực an ninh & điều phối cổng barie.",
        }
    if zt == "TECHNICAL":
        return {
            "schema_version": 1,
            "archetype": "technical_house",
            "footprint_ratio": {"w": 0.68, "d": 0.64},
            "podium": {"enabled": False, "floors": 0, "width_scale": 1.0, "color": "#cbd5e1", "glass_lobby": False},
            "tower": {
                "floors": 3,
                "floor_height": 1.0,
                "body_color": "#e2e8f0",
                "trim_color": "#475569",
                "accent_band_every": 0,
                "setback_top_floors": 0,
            },
            "roof": {"style": "flat_parapet", "color": "#94a3b8", "height": 0.9, "props": ["water_tank", "ac_units"]},
            "facade": {
                "window_cols": 3,
                "window_style": "ribbon_horizontal",
                "window_color": "#64748b",
                "balconies": {"enabled": False, "depth": 0.15, "railing_color": "#475569"},
                "entrance_canopy": {"enabled": False, "side": "south", "color": "#334155"},
            },
            "custom_blocks": [],
            "style_notes": "Trạm kỹ thuật M&E có bồn nước & dàn lạnh trên mái.",
        }
    if zt == "UTILITY":
        return {
            "schema_version": 1,
            "archetype": "utility_complex",
            "footprint_ratio": {"w": 0.66, "d": 0.62},
            "podium": {"enabled": True, "floors": 1, "width_scale": 1.1, "color": "#dcfce7", "glass_lobby": True},
            "tower": {
                "floors": 3,
                "floor_height": 1.0,
                "body_color": "#f0fdf4",
                "trim_color": "#10b981",
                "accent_band_every": 0,
                "setback_top_floors": 0,
            },
            "roof": {"style": "garden_terrace", "color": "#16a34a", "height": 0.9, "props": ["pergola", "rooftop_trees"]},
            "facade": {
                "window_cols": 4,
                "window_style": "curtain_glass",
                "window_color": "#2dd4bf",
                "balconies": {"enabled": True, "depth": 0.2, "railing_color": "#0d9488"},
                "entrance_canopy": {"enabled": True, "side": "south", "color": "#0f766e"},
            },
            "custom_blocks": [],
            "style_notes": "Khối tiện ích xanh với vườn mái và giàn hoa.",
        }
    return {
        "schema_version": 1,
        "archetype": "office_block",
        "footprint_ratio": {"w": 0.68, "d": 0.64},
        "podium": {"enabled": False, "floors": 0, "width_scale": 1.0, "color": "#e2e8f0", "glass_lobby": True},
        "tower": {
            "floors": 4,
            "floor_height": 1.0,
            "body_color": "#f8fafc",
            "trim_color": "#2563eb",
            "accent_band_every": 2,
            "setback_top_floors": 0,
        },
        "roof": {"style": "flat_parapet", "color": "#cbd5e1", "height": 1.0, "props": ["ac_units"]},
        "facade": {
            "window_cols": 4,
            "window_style": "punched_blue",
            "window_color": "#38bdf8",
            "balconies": {"enabled": False, "depth": 0.18, "railing_color": "#64748b"},
            "entrance_canopy": {"enabled": True, "side": "south", "color": "#1d4ed8"},
        },
        "custom_blocks": [],
        "style_notes": "Khối văn phòng điều hành sạch sẽ hiện đại.",
    }


def normalize_3d_spec(raw: dict[str, Any] | str | None, zone_type: str = "OFFICE") -> dict[str, Any]:
    """Validate and clamp a ParametricBuilding3DSpec payload into a safe, strict dict (zero-eval)."""
    base = default_3d_spec_for_zone_type(zone_type)
    parsed: dict[str, Any] = {}
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                parsed = obj
        except ValueError:
            parsed = {}
    elif isinstance(raw, dict):
        parsed = raw

    archetype = str(parsed.get("archetype") or base["archetype"]).strip()
    if archetype not in _ALLOWED_ARCHETYPES:
        archetype = base["archetype"]

    fp_raw = parsed.get("footprint_ratio") if isinstance(parsed.get("footprint_ratio"), dict) else {}
    footprint_ratio = {
        "w": _clamp_float(fp_raw.get("w"), 0.35, 0.92, base["footprint_ratio"]["w"]),
        "d": _clamp_float(fp_raw.get("d"), 0.35, 0.92, base["footprint_ratio"]["d"]),
    }

    pod_raw = parsed.get("podium") if isinstance(parsed.get("podium"), dict) else {}
    pod_base = base["podium"]
    podium = {
        "enabled": bool(pod_raw["enabled"]) if "enabled" in pod_raw else bool(pod_base["enabled"]),
        "floors": _clamp_int(pod_raw.get("floors"), 0, 4, pod_base["floors"]),
        "width_scale": _clamp_float(pod_raw.get("width_scale"), 0.9, 1.25, pod_base["width_scale"]),
        "color": sanitize_hex_color(pod_raw.get("color"), pod_base["color"]),
        "glass_lobby": bool(pod_raw["glass_lobby"]) if "glass_lobby" in pod_raw else bool(pod_base["glass_lobby"]),
    }

    tw_raw = parsed.get("tower") if isinstance(parsed.get("tower"), dict) else {}
    tw_base = base["tower"]
    tower_floors = _clamp_int(tw_raw.get("floors"), 1, 35, tw_base["floors"])
    tower = {
        "floors": tower_floors,
        "floor_height": _clamp_float(tw_raw.get("floor_height"), 0.7, 1.5, tw_base["floor_height"]),
        "body_color": sanitize_hex_color(tw_raw.get("body_color"), tw_base["body_color"]),
        "trim_color": sanitize_hex_color(tw_raw.get("trim_color"), tw_base["trim_color"]),
        "accent_band_every": _clamp_int(tw_raw.get("accent_band_every"), 0, 10, tw_base["accent_band_every"]),
        "setback_top_floors": _clamp_int(
            tw_raw.get("setback_top_floors"),
            0,
            max(0, tower_floors - 2),
            tw_base["setback_top_floors"],
        ),
    }

    rf_raw = parsed.get("roof") if isinstance(parsed.get("roof"), dict) else {}
    rf_base = base["roof"]
    roof_style = str(rf_raw.get("style") or rf_base["style"]).strip()
    if roof_style not in _ALLOWED_ROOF_STYLES:
        roof_style = rf_base["style"]
    raw_props = rf_raw.get("props") if isinstance(rf_raw.get("props"), list) else rf_base["props"]
    props = []
    for p in raw_props:
        sp = str(p or "").strip()
        if sp in _ALLOWED_ROOF_PROPS and sp not in props:
            props.append(sp)
        if len(props) >= 6:
            break
    roof = {
        "style": roof_style,
        "color": sanitize_hex_color(rf_raw.get("color"), rf_base["color"]),
        "height": _clamp_float(rf_raw.get("height"), 0.4, 3.2, rf_base["height"]),
        "props": props,
    }

    fc_raw = parsed.get("facade") if isinstance(parsed.get("facade"), dict) else {}
    fc_base = base["facade"]
    win_style = str(fc_raw.get("window_style") or fc_base["window_style"]).strip()
    if win_style not in _ALLOWED_WINDOW_STYLES:
        win_style = fc_base["window_style"]
    bal_raw = fc_raw.get("balconies") if isinstance(fc_raw.get("balconies"), dict) else {}
    bal_base = fc_base["balconies"]
    can_raw = fc_raw.get("entrance_canopy") if isinstance(fc_raw.get("entrance_canopy"), dict) else {}
    can_base = fc_base["entrance_canopy"]
    can_side = str(can_raw.get("side") or can_base["side"]).strip().lower()
    if can_side not in _ALLOWED_SIDES:
        can_side = can_base["side"]
    facade = {
        "window_cols": _clamp_int(fc_raw.get("window_cols"), 2, 12, fc_base["window_cols"]),
        "window_style": win_style,
        "window_color": sanitize_hex_color(fc_raw.get("window_color"), fc_base["window_color"]),
        "balconies": {
            "enabled": bool(bal_raw["enabled"]) if "enabled" in bal_raw else bool(bal_base["enabled"]),
            "depth": _clamp_float(bal_raw.get("depth"), 0.1, 0.55, bal_base["depth"]),
            "railing_color": sanitize_hex_color(bal_raw.get("railing_color"), bal_base["railing_color"]),
        },
        "entrance_canopy": {
            "enabled": bool(can_raw["enabled"]) if "enabled" in can_raw else bool(can_base["enabled"]),
            "side": can_side,
            "color": sanitize_hex_color(can_raw.get("color"), can_base["color"]),
        },
    }

    blocks_out: list[dict[str, Any]] = []
    raw_blocks = parsed.get("custom_blocks") if isinstance(parsed.get("custom_blocks"), list) else []
    for blk in raw_blocks[:16]:
        if not isinstance(blk, dict):
            continue
        shape = str(blk.get("shape") or "box").strip().lower()
        if shape not in _ALLOWED_BLOCK_SHAPES:
            shape = "box"
        blocks_out.append(
            {
                "shape": shape,
                "x": _clamp_float(blk.get("x"), -0.8, 0.8, 0.0),
                "y": _clamp_float(blk.get("y"), 0.0, 28.0, 0.5),
                "z": _clamp_float(blk.get("z"), -0.8, 0.8, 0.0),
                "w": _clamp_float(blk.get("w"), 0.05, 1.2, 0.25),
                "h": _clamp_float(blk.get("h"), 0.05, 8.0, 0.5),
                "d": _clamp_float(blk.get("d"), 0.05, 1.2, 0.25),
                "color": sanitize_hex_color(blk.get("color"), "#cbd5e1"),
            }
        )

    notes = str(parsed.get("style_notes") or base["style_notes"]).strip()[:300]
    return {
        "schema_version": 1,
        "archetype": archetype,
        "footprint_ratio": footprint_ratio,
        "podium": podium,
        "tower": tower,
        "roof": roof,
        "facade": facade,
        "custom_blocks": blocks_out,
        "style_notes": notes,
    }


def parse_stored_3d_spec(raw_json: str | None) -> dict[str, Any] | None:
    txt = (raw_json or "").strip()
    if not txt:
        return None
    try:
        obj = json.loads(txt)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


@dataclass(frozen=True)
class Preset3DSpec:
    id: str
    label: str
    description: str
    zone_types: tuple[str, ...]
    spec: dict[str, Any]


BUILTIN_3D_PRESETS: tuple[Preset3DSpec, ...] = (
    Preset3DSpec(
        id="tower_terracotta_roof_3d",
        label="Chung cư Mái ngói Cam (6–8 tầng)",
        description="Thân kem ấm, cửa sổ kính xanh, khối đế đón khách và mái ngói cam kiểu MulberryLane.",
        zone_types=("TOWER",),
        spec=normalize_3d_spec(
            {
                "archetype": "residential_tower",
                "footprint_ratio": {"w": 0.72, "d": 0.68},
                "podium": {"enabled": True, "floors": 1, "width_scale": 1.1, "color": "#e7d8c5", "glass_lobby": True},
                "tower": {
                    "floors": 6,
                    "floor_height": 1.02,
                    "body_color": "#f4e7d3",
                    "trim_color": "#d97706",
                    "accent_band_every": 0,
                    "setback_top_floors": 0,
                },
                "roof": {"style": "hip_tile", "color": "#ea580c", "height": 1.5, "props": ["water_tank"]},
                "facade": {
                    "window_cols": 6,
                    "window_style": "punched_blue",
                    "window_color": "#38bdf8",
                    "balconies": {"enabled": True, "depth": 0.18, "railing_color": "#94a3b8"},
                    "entrance_canopy": {"enabled": True, "side": "south", "color": "#1d4ed8"},
                },
                "style_notes": "Tháp căn hộ mái ngói cam ấm đồng bộ phân khu ZA.",
            },
            "TOWER",
        ),
    ),
    Preset3DSpec(
        id="tower_modern_glass_3d",
        label="Tháp Kính Hiện đại (12 tầng)",
        description="Kiến trúc cao tầng kính xanh hiện đại, khối đế rộng và vườn mái pergola.",
        zone_types=("TOWER", "COMMERCIAL"),
        spec=normalize_3d_spec(
            {
                "archetype": "residential_tower",
                "footprint_ratio": {"w": 0.7, "d": 0.66},
                "podium": {"enabled": True, "floors": 2, "width_scale": 1.15, "color": "#dbeafe", "glass_lobby": True},
                "tower": {
                    "floors": 12,
                    "floor_height": 0.96,
                    "body_color": "#f8fafc",
                    "trim_color": "#1d4ed8",
                    "accent_band_every": 4,
                    "setback_top_floors": 2,
                },
                "roof": {"style": "garden_terrace", "color": "#10b981", "height": 0.9, "props": ["pergola", "rooftop_trees"]},
                "facade": {
                    "window_cols": 6,
                    "window_style": "curtain_glass",
                    "window_color": "#0284c7",
                    "balconies": {"enabled": True, "depth": 0.22, "railing_color": "#475569"},
                    "entrance_canopy": {"enabled": True, "side": "south", "color": "#0f172a"},
                },
                "style_notes": "Tháp kính cao tầng giật cấp đỉnh có vườn cây sân thượng.",
            },
            "TOWER",
        ),
    ),
    Preset3DSpec(
        id="lobby_pavilion_3d",
        label="Sảnh Lễ tân & Đón khách",
        description="Khối sảnh thấp tầng sang trọng với vách kính lớn, mái giếng trời và mái đón rộng.",
        zone_types=("LOBBY", "OFFICE"),
        spec=normalize_3d_spec(default_3d_spec_for_zone_type("LOBBY"), "LOBBY"),
    ),
    Preset3DSpec(
        id="security_gate_3d",
        label="Phòng Trực An ninh & Cổng",
        description="Nhà bảo vệ gọn đẹp mái vát cam dễ nhận diện gần lối ra vào và barie.",
        zone_types=("SECURITY", "PARKING"),
        spec=normalize_3d_spec(default_3d_spec_for_zone_type("SECURITY"), "SECURITY"),
    ),
    Preset3DSpec(
        id="technical_station_3d",
        label="Trạm Điều hành Kỹ thuật M&E",
        description="Khối kỹ thuật xám công nghiệp có bồn nước và cụm dàn điều hòa trên mái.",
        zone_types=("TECHNICAL",),
        spec=normalize_3d_spec(default_3d_spec_for_zone_type("TECHNICAL"), "TECHNICAL"),
    ),
    Preset3DSpec(
        id="utility_garden_3d",
        label="Khu Tiện ích & Vườn mái",
        description="Tòa nhà tiện ích cư dân thoáng sáng kèm giàn pergola và cây xanh tầng mái.",
        zone_types=("UTILITY", "OTHER"),
        spec=normalize_3d_spec(default_3d_spec_for_zone_type("UTILITY"), "UTILITY"),
    ),
)


def list_3d_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": p.id,
            "label": p.label,
            "description": p.description,
            "zone_types": list(p.zone_types),
            "spec": p.spec,
        }
        for p in BUILTIN_3D_PRESETS
    ]


def get_3d_preset_by_id(preset_id: str) -> Preset3DSpec | None:
    cleaned = (preset_id or "").strip()
    for p in BUILTIN_3D_PRESETS:
        if p.id == cleaned:
            return p
    return None


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    txt = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", txt, flags=re.IGNORECASE)
    if fence:
        txt = fence.group(1).strip()
    start = txt.find("{")
    end = txt.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM không trả về đối tượng JSON hợp lệ.")
    parsed = json.loads(txt[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Kết quả JSON không phải đối tượng (object).")
    return parsed


def _load_zone_stamp_as_data_url(zone: UrbanSimZone, workspace_root: Path) -> str | None:
    rel = (getattr(zone, "stamp_image_rel", None) or "").strip()
    if not rel or rel.lower().endswith(".svg"):
        return None
    try:
        path = resolve_urban_sim_stamp_image(workspace_root, rel)
    except HTTPException:
        return None
    if not path.is_file():
        return None
    raw = path.read_bytes()
    if not raw or len(raw) > 6 * 1024 * 1024:
        return None
    mime = "image/webp" if raw.startswith(b"RIFF") else "image/png"
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


async def generate_zone_3d_blueprint(
    session: Session,
    project: UrbanSimProject,
    zone: UrbanSimZone,
    workspace_root: Path,
    *,
    llm_config_id: str | None = None,
    model_override: str | None = None,
    custom_prompt: str = "",
    reference_image_data_url: str | None = None,
    use_existing_stamp_as_reference: bool = False,
) -> dict[str, Any]:
    """Generate a validated ParametricBuilding3DSpec using configured Cloud or Local LLM/VLM."""
    conn = resolve_stamp_provider_conn(
        session,
        project,
        workspace_root,
        llm_config_id=llm_config_id,
        model_override=model_override,
    )
    llm_model = _resolve_vision_chat_model(session, conn)

    canon_ref_url: str | None = None
    if (reference_image_data_url or "").strip():
        _, _, _, _, _, canon_ref_url = decode_reference_image_data_url(str(reference_image_data_url))
    elif use_existing_stamp_as_reference:
        canon_ref_url = _load_zone_stamp_as_data_url(zone, workspace_root)

    sys_prompt = (
        "You are an expert 3D urban architect creating a structured ParametricBuilding3DSpec v1 JSON for a stylized Three.js urban diorama.\n"
        "Output ONLY ONE valid JSON object (no markdown commentary outside JSON) adhering strictly to this schema:\n"
        "{\n"
        '  "schema_version": 1,\n'
        '  "archetype": "residential_tower|lobby_pavilion|office_block|security_gate|technical_house|utility_complex|commercial_plaza",\n'
        '  "footprint_ratio": { "w": 0.35..0.92, "d": 0.35..0.92 },\n'
        '  "podium": { "enabled": bool, "floors": 0..4, "width_scale": 0.9..1.25, "color": "#rrggbb", "glass_lobby": bool },\n'
        '  "tower": { "floors": 1..35, "floor_height": 0.7..1.5, "body_color": "#rrggbb", "trim_color": "#rrggbb", "accent_band_every": 0..10, "setback_top_floors": 0..5 },\n'
        '  "roof": { "style": "flat_parapet|hip_tile|gable_tile|sloped_metal|glass_skylight|garden_terrace", "color": "#rrggbb", "height": 0.4..3.2, "props": ["water_tank"|"ac_units"|"pergola"|"solar_panels"|"helipad"|"rooftop_trees"] },\n'
        '  "facade": { "window_cols": 2..12, "window_style": "punched_blue|curtain_glass|ribbon_horizontal|warm_residential", "window_color": "#rrggbb", "balconies": { "enabled": bool, "depth": 0.1..0.55, "railing_color": "#rrggbb" }, "entrance_canopy": { "enabled": bool, "side": "south|north|east|west", "color": "#rrggbb" } },\n'
        '  "custom_blocks": [ { "shape": "box|cylinder|prism", "x": -0.8..0.8, "y": 0..28, "z": -0.8..0.8, "w": 0.05..1.2, "h": 0.05..8, "d": 0.05..1.2, "color": "#rrggbb" } ],\n'
        '  "style_notes": "short Vietnamese summary <= 180 chars"\n'
        "}\n"
        "Match colors, floor count, roof geometry, podium, windows, and silhouette accurately to the reference image (if attached) and building description."
    )

    desc = (zone.description or "Công trình đô thị tiêu chuẩn").strip()
    extra = f"\nYêu cầu bổ sung: {custom_prompt.strip()}" if custom_prompt.strip() else ""
    ref_hint = (
        "\nHãy quan sát kỹ ảnh công trình đính kèm để bóc tách đúng số tầng, màu tường, kiểu mái, ô cửa sổ và sảnh đón."
        if canon_ref_url
        else ""
    )
    user_text = (
        f"Dự án: {project.name}\n"
        f"Khu vực: {zone.name} (zone_key={zone.zone_key}, zone_type={zone.zone_type})\n"
        f"Mô tả: {desc}{extra}{ref_hint}\n"
        "Trả về duy nhất đối tượng JSON ParametricBuilding3DSpec."
    )

    client = LLMClient(
        model_name=llm_model,
        base_url=conn["base_url"],
        api_key=conn["api_key"],
        model_type="landmark_3d_blueprint",
        thinking=ThinkingSettings(policy="off", reasoning_effort=""),
        api_type=conn["api_type"],
    )

    used_vision = False
    raw_content = ""
    if canon_ref_url:
        try:
            resp = await client.call(
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {"type": "image_url", "image_url": {"url": canon_ref_url}},
                        ],
                    },
                ],
                max_retries=1,
                thinking="off",
                request_timeout=60.0,
                temperature=0.25,
            )
            raw_content = str(resp.choices[0].message.content or "")
            used_vision = True
        except Exception as exc:
            logger.info("[Landmark3D] Vision blueprint call failed (%s), falling back to text-only", exc)

    if not raw_content:
        try:
            resp = await client.call(
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_text},
                ],
                max_retries=1,
                thinking="off",
                request_timeout=60.0,
                temperature=0.25,
            )
            raw_content = str(resp.choices[0].message.content or "")
        except Exception as exc:
            logger.warning("[Landmark3D] Text blueprint call failed model=%s: %s", llm_model, exc)
            raise HTTPException(
                status_code=502,
                detail=f"Model ({llm_model}) không sinh được bản vẽ 3D: {exc}",
            ) from exc

    try:
        parsed_obj = _extract_json_object(raw_content)
    except Exception as exc:
        logger.warning("[Landmark3D] Invalid JSON from model=%s: %s", llm_model, raw_content[:260])
        raise HTTPException(
            status_code=502,
            detail=f"Model ({llm_model}) trả về JSON bản vẽ 3D chưa hợp lệ: {exc}",
        ) from exc

    normalized = normalize_3d_spec(parsed_obj, zone.zone_type)
    return {
        "spec": normalized,
        "model_used": llm_model,
        "provider_used": conn["provider"],
        "used_vision": used_vision,
    }
