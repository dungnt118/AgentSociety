"""Declarative World Events Library, Overlap Cap Aggregator, Dry-Run & Idempotent Command Queue (WI-D1)."""

from __future__ import annotations

import json
import math
import random
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import UrbanSimEventTemplate
from agentsociety2.backend.services.urban_sim.reproducibility import derive_subsystem_seed
from agentsociety2.storage.workspace_state import atomic_write_text

CAP_HAZARD_LEVEL = 1.0
CAP_HEALTH_LOSS_PER_HOUR = 0.35
CAP_STRESS_GAIN_PER_HOUR = 0.50
CAP_FATIGUE_GAIN_PER_HOUR = 0.30

_COMMAND_FILE_LOCK = threading.Lock()


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class EventPhaseSpec(BaseModel):
    phase_name: str = Field(..., min_length=1, max_length=40)
    duration_minutes: int = Field(default=30, ge=5, le=10080)
    hazard_level: float = Field(default=0.5, ge=0.0, le=1.0)
    health_loss_per_hour: float = Field(default=0.05, ge=0.0, le=1.0)
    stress_gain_per_hour: float = Field(default=0.15, ge=0.0, le=1.0)
    fatigue_gain_per_hour: float = Field(default=0.08, ge=0.0, le=1.0)
    block_zone: bool = False
    close_checkpoints: bool = False
    sensory_cue: str = ""


class EventTemplatePayload(BaseModel):
    template_key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    category: str = "hazard"
    description: str = ""
    severity_default: float = Field(default=0.7, ge=0.1, le=1.0)
    phases: list[EventPhaseSpec] = Field(default_factory=list)


class EventSchedulePayload(BaseModel):
    template_key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    trigger_mode: str = "SCHEDULED"  # SCHEDULED | POISSON | MANUAL_ONLY
    start_offset_minutes: int = Field(default=30, ge=0, le=43200)
    poisson_rate_per_day: float = Field(default=0.0, ge=0.0, le=20.0)
    target_zones: list[str] = Field(default_factory=list)
    target_checkpoints: list[str] = Field(default_factory=list)
    severity_override: float | None = Field(default=None, ge=0.1, le=1.0)
    enabled: bool = True


class EventInjectCommandPayload(BaseModel):
    command_id: str | None = Field(default=None, max_length=80)
    injection_tier: str = Field(default="zone", max_length=32)
    template_key: str = Field(..., min_length=2, max_length=64)
    target_zones: list[str] = Field(default_factory=list)
    target_checkpoints: list[str] = Field(default_factory=list)
    target_x_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    target_y_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    target_floor: int | None = None
    target_asset_code: str | None = Field(default=None, max_length=120)
    target_vehicle_code: str | None = Field(default=None, max_length=120)
    asset_damage_delta: float | None = Field(default=None, ge=0.0, le=100.0)
    asset_force_status: str | None = Field(default=None, max_length=32)
    target_agent_ids: list[int] = Field(default_factory=list)
    target_predicate: dict[str, Any] | None = None
    whisper_thought: str | None = Field(default=None, max_length=400)
    sensory_profile: dict[str, Any] | None = None
    domino_rules: list[dict[str, Any]] = Field(default_factory=list)
    severity: float | None = Field(default=None, ge=0.1, le=1.0)
    note: str = ""


class DryRunRequest(BaseModel):
    run_seed: int = 42
    sim_days: int = Field(default=1, ge=1, le=30)


DEFAULT_EVENT_TEMPLATES: list[dict[str, Any]] = [
    {
        "template_key": "flood_basement_b1",
        "name": "Ngập hầm B1",
        "category": "hydro_weather",
        "description": "Nước mưa dâng nhanh tại tầng hầm và khu vực trũng, gây đóng chốt bãi xe và cản trở lối đi.",
        "severity_default": 0.8,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 15, "hazard_level": 0.45, "health_loss_per_hour": 0.04, "stress_gain_per_hour": 0.16, "fatigue_gain_per_hour": 0.08, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Nước tràn qua ram dốc xuống hầm xe, sàn trơn trượt và ẩm ướt."},
            {"phase_name": "peak", "duration_minutes": 45, "hazard_level": 0.85, "health_loss_per_hour": 0.12, "stress_gain_per_hour": 0.30, "fatigue_gain_per_hour": 0.16, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Nước ngập sâu khu vực hầm, đèn báo ngập nhấp nháy và lối vào bị phong tỏa."},
            {"phase_name": "subsiding", "duration_minutes": 30, "hazard_level": 0.30, "health_loss_per_hour": 0.02, "stress_gain_per_hour": 0.08, "fatigue_gain_per_hour": 0.05, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Nước bắt đầu rút nhờ bơm thoát nước nhưng sàn vẫn còn bùn ướt."},
        ],
    },
    {
        "template_key": "storm_heavy_rain",
        "name": "Bão & Mưa lớn diện rộng",
        "category": "hydro_weather",
        "description": "Mưa giông gió giật mạnh ảnh hưởng không gian ngoài trời và tiện ích sân vườn.",
        "severity_default": 0.65,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 20, "hazard_level": 0.35, "health_loss_per_hour": 0.02, "stress_gain_per_hour": 0.12, "fatigue_gain_per_hour": 0.06, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Gió giật mạnh và mây đen kéo đến, mưa nặng hạt ngoài sân."},
            {"phase_name": "peak", "duration_minutes": 60, "hazard_level": 0.70, "health_loss_per_hour": 0.08, "stress_gain_per_hour": 0.22, "fatigue_gain_per_hour": 0.14, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Mưa xối xả kèm gió lớn khiến tầm nhìn ngoài trời bị hạn chế."},
            {"phase_name": "subsiding", "duration_minutes": 30, "hazard_level": 0.25, "health_loss_per_hour": 0.01, "stress_gain_per_hour": 0.05, "fatigue_gain_per_hour": 0.03, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Gió dịu dần và mưa ngớt hạt."},
        ],
    },
    {
        "template_key": "heatwave",
        "name": "Nắng nóng cực đoan",
        "category": "climate",
        "description": "Nền nhiệt ngoài trời tăng cao làm tiêu hao thể lực và tăng mệt mỏi khi di chuyển.",
        "severity_default": 0.55,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 45, "hazard_level": 0.35, "health_loss_per_hour": 0.04, "stress_gain_per_hour": 0.10, "fatigue_gain_per_hour": 0.12, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Không khí oi bức rõ rệt tại các khu vực ngoài trời."},
            {"phase_name": "peak", "duration_minutes": 120, "hazard_level": 0.65, "health_loss_per_hour": 0.10, "stress_gain_per_hour": 0.18, "fatigue_gain_per_hour": 0.22, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Nắng gắt gay gắt, mặt sân bốc hơi nóng và gây kiệt sức nhanh."},
            {"phase_name": "subsiding", "duration_minutes": 45, "hazard_level": 0.25, "health_loss_per_hour": 0.02, "stress_gain_per_hour": 0.05, "fatigue_gain_per_hour": 0.06, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Nhiệt độ bắt đầu hạ nhẹ về cuối buổi."},
        ],
    },
    {
        "template_key": "power_water_outage",
        "name": "Mất điện / Gián đoạn cấp nước",
        "category": "utility",
        "description": "Sự cố lưới điện hoặc trạm bơm làm ngừng thang máy và giảm tiện nghi sinh hoạt.",
        "severity_default": 0.65,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 10, "hazard_level": 0.40, "health_loss_per_hour": 0.01, "stress_gain_per_hour": 0.18, "fatigue_gain_per_hour": 0.06, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Đèn hành lang chớp tắt rồi chuyển sang chiếu sáng sự cố."},
            {"phase_name": "peak", "duration_minutes": 90, "hazard_level": 0.55, "health_loss_per_hour": 0.03, "stress_gain_per_hour": 0.24, "fatigue_gain_per_hour": 0.12, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Mất điện diện rộng, thang máy tạm dừng và vòi nước áp lực yếu."},
            {"phase_name": "subsiding", "duration_minutes": 20, "hazard_level": 0.20, "health_loss_per_hour": 0.0, "stress_gain_per_hour": 0.06, "fatigue_gain_per_hour": 0.02, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Máy phát dự phòng hoạt động ổn định trở lại."},
        ],
    },
    {
        "template_key": "elevator_trap",
        "name": "Kẹt thang máy",
        "category": "facility",
        "description": "Cabin thang máy dừng đột ngột giữa tầng, gây hoảng loạn cục bộ tại sảnh và cần cứu hộ kỹ thuật.",
        "severity_default": 0.70,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 10, "hazard_level": 0.55, "health_loss_per_hour": 0.02, "stress_gain_per_hour": 0.28, "fatigue_gain_per_hour": 0.08, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Chuông báo khẩn thang máy vang lên tại sảnh tầng trệt."},
            {"phase_name": "peak", "duration_minutes": 35, "hazard_level": 0.70, "health_loss_per_hour": 0.05, "stress_gain_per_hour": 0.34, "fatigue_gain_per_hour": 0.12, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Thang máy trục C ngừng hoạt động, kỹ thuật viên đang mở cửa cứu hộ."},
            {"phase_name": "subsiding", "duration_minutes": 15, "hazard_level": 0.20, "health_loss_per_hour": 0.01, "stress_gain_per_hour": 0.08, "fatigue_gain_per_hour": 0.02, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Cửa thang đã mở an toàn, đội kỹ thuật kiểm tra lại hành trình."},
        ],
    },
    {
        "template_key": "apartment_fire",
        "name": "Cháy căn hộ / Khói hành lang",
        "category": "fire",
        "description": "Đám cháy phát sinh khói dày đặc kích hoạt chuông báo cháy, yêu cầu sơ tán khẩn cấp.",
        "severity_default": 0.90,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 10, "hazard_level": 0.65, "health_loss_per_hour": 0.12, "stress_gain_per_hour": 0.36, "fatigue_gain_per_hour": 0.14, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Mùi khét và khói nhẹ bốc ra từ hành lang, chuông báo cháy reo liên hồi."},
            {"phase_name": "peak", "duration_minutes": 40, "hazard_level": 0.95, "health_loss_per_hour": 0.28, "stress_gain_per_hour": 0.48, "fatigue_gain_per_hour": 0.24, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Khói dày đặc và nhiệt độ tăng cao, hệ thống PCCC phun nước chữa cháy."},
            {"phase_name": "subsiding", "duration_minutes": 25, "hazard_level": 0.35, "health_loss_per_hour": 0.05, "stress_gain_per_hour": 0.12, "fatigue_gain_per_hour": 0.08, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Đám cháy đã được khống chế, quạt hút khói đang vận hành."},
        ],
    },
    {
        "template_key": "gas_explosion",
        "name": "Sự cố rò rỉ / Cháy nổ kỹ thuật",
        "category": "industrial",
        "description": "Rò rỉ khí hoặc nổ tủ kỹ thuật gây hư hại hạ tầng và chấn động khu vực lân cận.",
        "severity_default": 0.90,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 10, "hazard_level": 0.75, "health_loss_per_hour": 0.20, "stress_gain_per_hour": 0.42, "fatigue_gain_per_hour": 0.16, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Nghe thấy tiếng nổ lớn và mùi khí khét từ phòng kỹ thuật."},
            {"phase_name": "peak", "duration_minutes": 35, "hazard_level": 0.90, "health_loss_per_hour": 0.26, "stress_gain_per_hour": 0.46, "fatigue_gain_per_hour": 0.22, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Khu vực bị phong tỏa nghiêm ngặt để xử lý van khóa và dập tàn lửa."},
            {"phase_name": "subsiding", "duration_minutes": 30, "hazard_level": 0.30, "health_loss_per_hour": 0.04, "stress_gain_per_hour": 0.12, "fatigue_gain_per_hour": 0.06, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Lực lượng an toàn đã cô lập nguồn rò rỉ và thông gió khu vực."},
        ],
    },
    {
        "template_key": "basement_subsidence",
        "name": "Sụt lún / Sập cục bộ công trình",
        "category": "structural",
        "description": "Nền kết cấu bị lún nứt khiến lối giao thông bị cắt đứt và cần rào chắn khẩn cấp.",
        "severity_default": 0.85,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 15, "hazard_level": 0.65, "health_loss_per_hour": 0.14, "stress_gain_per_hour": 0.34, "fatigue_gain_per_hour": 0.14, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Mặt nền rung nhẹ, xuất hiện vết nứt lớn kèm tiếng bê tông rơi."},
            {"phase_name": "peak", "duration_minutes": 60, "hazard_level": 0.85, "health_loss_per_hour": 0.22, "stress_gain_per_hour": 0.40, "fatigue_gain_per_hour": 0.18, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Lối đi bị cắt hoàn toàn, dải băng cảnh báo nguy hiểm được giăng kín."},
            {"phase_name": "subsiding", "duration_minutes": 45, "hazard_level": 0.40, "health_loss_per_hour": 0.04, "stress_gain_per_hour": 0.10, "fatigue_gain_per_hour": 0.06, "block_zone": True, "close_checkpoints": True, "sensory_cue": "Đơn vị kiểm định đang gia cố tạm khung chống đỡ kết cấu."},
        ],
    },
    {
        "template_key": "food_poisoning",
        "name": "Ngộ độc thực phẩm tập thể",
        "category": "health",
        "description": "Nhiều người có triệu chứng suy giảm sức khỏe sau khi dùng thực phẩm không đảm bảo.",
        "severity_default": 0.70,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 30, "hazard_level": 0.45, "health_loss_per_hour": 0.14, "stress_gain_per_hour": 0.18, "fatigue_gain_per_hour": 0.18, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Nhiều cư dân quanh khu vực cảm thấy buồn nôn, đau bụng bất thường."},
            {"phase_name": "peak", "duration_minutes": 60, "hazard_level": 0.65, "health_loss_per_hour": 0.22, "stress_gain_per_hour": 0.26, "fatigue_gain_per_hour": 0.24, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Xe y tế tiếp cận hỗ trợ sơ cứu và niêm phong mẫu thực phẩm."},
            {"phase_name": "subsiding", "duration_minutes": 40, "hazard_level": 0.20, "health_loss_per_hour": 0.04, "stress_gain_per_hour": 0.06, "fatigue_gain_per_hour": 0.08, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Tình hình y tế cơ bản được kiểm soát."},
        ],
    },
    {
        "template_key": "infectious_outbreak",
        "name": "Dịch bệnh / Cách ly y tế khu vực",
        "category": "health",
        "description": "Nguy cơ lây nhiễm tại điểm tập trung đông người, yêu cầu hạn chế tụ tập và khử khuẩn.",
        "severity_default": 0.65,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 45, "hazard_level": 0.40, "health_loss_per_hour": 0.08, "stress_gain_per_hour": 0.16, "fatigue_gain_per_hour": 0.10, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Thông báo khuyến cáo đeo khẩu trang và theo dõi thân nhiệt tại khu vực."},
            {"phase_name": "peak", "duration_minutes": 120, "hazard_level": 0.60, "health_loss_per_hour": 0.14, "stress_gain_per_hour": 0.24, "fatigue_gain_per_hour": 0.16, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Đội y tế phun khử khuẩn và tạm đóng các chốt tiện ích tập trung."},
            {"phase_name": "subsiding", "duration_minutes": 60, "hazard_level": 0.25, "health_loss_per_hour": 0.03, "stress_gain_per_hour": 0.08, "fatigue_gain_per_hour": 0.04, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Khu vực đã được khử khuẩn hoàn tất."},
        ],
    },
    {
        "template_key": "traffic_accident",
        "name": "Tai nạn va chạm giao thông nội khu",
        "category": "transport",
        "description": "Va chạm phương tiện tại cổng/lối vào làm ùn tắc và phong tỏa cục bộ đường đi.",
        "severity_default": 0.65,
        "phases": [
            {"phase_name": "onset", "duration_minutes": 15, "hazard_level": 0.55, "health_loss_per_hour": 0.10, "stress_gain_per_hour": 0.26, "fatigue_gain_per_hour": 0.08, "block_zone": False, "close_checkpoints": True, "sensory_cue": "Tiếng phanh gấp và va chạm tại chốt barie khiến xe cộ dồn ứ."},
            {"phase_name": "peak", "duration_minutes": 30, "hazard_level": 0.65, "health_loss_per_hour": 0.12, "stress_gain_per_hour": 0.28, "fatigue_gain_per_hour": 0.10, "block_zone": True, "close_checkpoints": True, "sensory_cue": "An ninh phong tỏa làn đường hiện trường để hỗ trợ người bị nạn."},
            {"phase_name": "subsiding", "duration_minutes": 20, "hazard_level": 0.20, "health_loss_per_hour": 0.02, "stress_gain_per_hour": 0.06, "fatigue_gain_per_hour": 0.03, "block_zone": False, "close_checkpoints": False, "sensory_cue": "Hiện trường đã giải tỏa, giao thông dần thông suốt."},
        ],
    },
]


def ensure_default_event_templates(session: Session, project_id: str) -> list[UrbanSimEventTemplate]:
    """Idempotently seed declared event templates for a project if none exist yet."""
    existing = list(
        session.exec(
            select(UrbanSimEventTemplate).where(UrbanSimEventTemplate.project_id == project_id)
        ).all()
    )
    if existing:
        return existing
    created: list[UrbanSimEventTemplate] = []
    for item in DEFAULT_EVENT_TEMPLATES:
        row = UrbanSimEventTemplate(
            project_id=project_id,
            template_key=item["template_key"],
            name=item["name"],
            category=item["category"],
            description=item["description"],
            severity_default=float(item["severity_default"]),
            phases_json=json.dumps(item["phases"], ensure_ascii=False),
            is_builtin=True,
        )
        session.add(row)
        created.append(row)
    session.commit()
    return created


def aggregate_zone_hazards(
    entries_by_zone: dict[str, list[dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Aggregate overlapping event impacts per zone using bounded diminishing-sum + hard caps (RISK-V3-09)."""
    out: dict[str, dict[str, Any]] = {}
    for zone_key, items in entries_by_zone.items():
        if not items:
            continue
        hazards = [max(0.0, min(1.0, float(x.get("hazard_level") or 0.0))) for x in items]
        healths = [max(0.0, float(x.get("health_loss_per_hour") or 0.0)) for x in items]
        stresses = [max(0.0, float(x.get("stress_gain_per_hour") or 0.0)) for x in items]
        fatigues = [max(0.0, float(x.get("fatigue_gain_per_hour") or 0.0)) for x in items]

        raw_h, max_h = sum(hazards), max(hazards)
        raw_hl, max_hl = sum(healths), max(healths)
        raw_st, max_st = sum(stresses), max(stresses)
        raw_ft, max_ft = sum(fatigues), max(fatigues)

        if len(items) == 1:
            comb_h = min(CAP_HAZARD_LEVEL, max_h)
            comb_hl = min(CAP_HEALTH_LOSS_PER_HOUR, max_hl)
            comb_st = min(CAP_STRESS_GAIN_PER_HOUR, max_st)
            comb_ft = min(CAP_FATIGUE_GAIN_PER_HOUR, max_ft)
        else:
            comb_h = min(CAP_HAZARD_LEVEL, max_h + 0.15 * (raw_h - max_h))
            comb_hl = min(CAP_HEALTH_LOSS_PER_HOUR, max_hl + 0.25 * (raw_hl - max_hl))
            comb_st = min(CAP_STRESS_GAIN_PER_HOUR, max_st + 0.25 * (raw_st - max_st))
            comb_ft = min(CAP_FATIGUE_GAIN_PER_HOUR, max_ft + 0.25 * (raw_ft - max_ft))

        cues = [str(x.get("sensory_cue") or "").strip() for x in items if str(x.get("sensory_cue") or "").strip()]
        out[zone_key] = {
            "zone_key": zone_key,
            "hazard_level": round(comb_h, 4),
            "health_loss_per_hour": round(comb_hl, 4),
            "stress_gain_per_hour": round(comb_st, 4),
            "fatigue_gain_per_hour": round(comb_ft, 4),
            "raw_sum_health_loss_per_hour": round(raw_hl, 4),
            "raw_sum_stress_gain_per_hour": round(raw_st, 4),
            "raw_sum_fatigue_gain_per_hour": round(raw_ft, 4),
            "overlap_count": len(items),
            "overlap_capped": len(items) > 1 or raw_hl > CAP_HEALTH_LOSS_PER_HOUR or raw_st > CAP_STRESS_GAIN_PER_HOUR,
            "block_zone": any(bool(x.get("block_zone")) for x in items),
            "close_checkpoints": any(bool(x.get("close_checkpoints")) for x in items),
            "active_event_ids": [str(x.get("event_id") or "") for x in items],
            "active_event_names": [str(x.get("event_name") or "") for x in items],
            "sensory_cues": cues,
        }
    return out


def expand_schedules_deterministic(
    *,
    templates_by_key: dict[str, dict[str, Any]],
    schedules: list[dict[str, Any]],
    default_zone_key: str,
    run_seed: int,
    total_sim_minutes: int,
) -> list[dict[str, Any]]:
    """Expand SCHEDULED + Poisson schedules deterministically from run_seed."""
    planned: list[dict[str, Any]] = []
    horizon = max(60, int(total_sim_minutes))

    for idx, sch in enumerate(schedules):
        if not bool(sch.get("enabled", True)):
            continue
        tkey = str(sch.get("template_key") or "").strip()
        tpl = templates_by_key.get(tkey)
        if tpl is None:
            continue
        mode = str(sch.get("trigger_mode") or "SCHEDULED").upper()
        if mode == "MANUAL_ONLY":
            continue
        phases = [p for p in (tpl.get("phases") or []) if isinstance(p, dict)]
        if not phases:
            phases = [{"phase_name": "peak", "duration_minutes": 45, "hazard_level": 0.6, "health_loss_per_hour": 0.08, "stress_gain_per_hour": 0.2, "fatigue_gain_per_hour": 0.1, "block_zone": False, "close_checkpoints": False, "sensory_cue": tpl.get("name", tkey)}]
        total_dur = sum(max(5, int(p.get("duration_minutes") or 30)) for p in phases)
        zones = [str(z).strip() for z in (sch.get("target_zones") or []) if str(z).strip()] or ([default_zone_key] if default_zone_key else [])
        cps = [str(c).strip().upper() for c in (sch.get("target_checkpoints") or []) if str(c).strip()]
        sev = float(sch.get("severity_override") if sch.get("severity_override") is not None else tpl.get("severity_default", 0.7))

        if mode == "SCHEDULED":
            start_min = max(0, int(sch.get("start_offset_minutes") or 0))
            if start_min < horizon:
                planned.append(
                    {
                        "occurrence_id": f"sch_{sch.get('id', idx)}_{start_min}",
                        "schedule_id": str(sch.get("id") or f"sch_{idx}"),
                        "template_key": tkey,
                        "name": str(sch.get("name") or tpl.get("name") or tkey),
                        "trigger_mode": "SCHEDULED",
                        "start_offset_minutes": start_min,
                        "end_offset_minutes": start_min + total_dur,
                        "duration_minutes": total_dur,
                        "severity": round(sev, 3),
                        "target_zones": zones,
                        "target_checkpoints": cps,
                        "phases": phases,
                    }
                )
        elif mode == "POISSON":
            rate_day = max(0.0, float(sch.get("poisson_rate_per_day") or 0.0))
            if rate_day <= 0.0:
                continue
            rate_per_min = rate_day / 1440.0
            stream_seed = derive_subsystem_seed(
                run_seed, "world_events_poisson", str(sch.get("id") or idx), tkey
            )
            rng = random.Random(stream_seed)
            cur = 0.0
            occ = 0
            while occ < 40:
                u = max(1e-9, min(1.0 - 1e-9, rng.random()))
                cur += -math.log(u) / rate_per_min
                start_min = int(round(cur))
                if start_min >= horizon:
                    break
                planned.append(
                    {
                        "occurrence_id": f"poi_{sch.get('id', idx)}_{occ}_{start_min}",
                        "schedule_id": str(sch.get("id") or f"sch_{idx}"),
                        "template_key": tkey,
                        "name": str(sch.get("name") or tpl.get("name") or tkey),
                        "trigger_mode": "POISSON",
                        "start_offset_minutes": start_min,
                        "end_offset_minutes": start_min + total_dur,
                        "duration_minutes": total_dur,
                        "severity": round(sev, 3),
                        "target_zones": zones,
                        "target_checkpoints": cps,
                        "phases": phases,
                    }
                )
                occ += 1

    planned.sort(key=lambda item: (int(item["start_offset_minutes"]), str(item["occurrence_id"])))
    return planned


def _phase_at_offset(event_occ: dict[str, Any], offset_from_start_min: float) -> dict[str, Any] | None:
    if offset_from_start_min < 0:
        return None
    acc = 0.0
    sev = max(0.1, min(1.0, float(event_occ.get("severity") or 0.7)))
    sev_base = 0.7
    scale = max(0.25, min(1.5, sev / sev_base))
    for p in event_occ.get("phases") or []:
        dur = max(5, int(p.get("duration_minutes") or 30))
        if offset_from_start_min < acc + dur:
            return {
                "event_id": event_occ.get("occurrence_id") or event_occ.get("event_id"),
                "event_name": event_occ.get("name") or event_occ.get("template_key"),
                "phase_name": p.get("phase_name", "peak"),
                "hazard_level": round(min(1.0, float(p.get("hazard_level") or 0.5) * scale), 4),
                "health_loss_per_hour": round(float(p.get("health_loss_per_hour") or 0.0) * scale, 4),
                "stress_gain_per_hour": round(float(p.get("stress_gain_per_hour") or 0.0) * scale, 4),
                "fatigue_gain_per_hour": round(float(p.get("fatigue_gain_per_hour") or 0.0) * scale, 4),
                "block_zone": bool(p.get("block_zone")),
                "close_checkpoints": bool(p.get("close_checkpoints")),
                "sensory_cue": str(p.get("sensory_cue") or ""),
            }
        acc += dur
    return None


def simulate_event_schedule_dry_run(
    *,
    templates_by_key: dict[str, dict[str, Any]],
    schedules: list[dict[str, Any]],
    default_zone_key: str,
    run_seed: int = 42,
    sim_days: int = 1,
) -> dict[str, Any]:
    """Preview expanded event timeline & warn when overlapping zone hazards hit safety caps."""
    total_minutes = max(60, int(sim_days) * 1440)
    planned = expand_schedules_deterministic(
        templates_by_key=templates_by_key,
        schedules=schedules,
        default_zone_key=default_zone_key,
        run_seed=int(run_seed),
        total_sim_minutes=total_minutes,
    )

    overlap_warnings: list[dict[str, Any]] = []
    step_min = 5
    open_warning: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    for minute in range(0, total_minutes + 1, step_min):
        entries_by_zone: dict[str, list[dict[str, Any]]] = {}
        for occ in planned:
            if occ["start_offset_minutes"] <= minute < occ["end_offset_minutes"]:
                ph = _phase_at_offset(occ, minute - occ["start_offset_minutes"])
                if ph is None:
                    continue
                for z in occ.get("target_zones") or []:
                    entries_by_zone.setdefault(z, []).append(ph)
        agg = aggregate_zone_hazards(entries_by_zone)
        for z, info in agg.items():
            if info["overlap_count"] >= 2:
                ev_names = tuple(sorted(info["active_event_names"]))
                k = (z, ev_names)
                if k not in open_warning:
                    open_warning[k] = {
                        "zone_key": z,
                        "start_offset_minutes": minute,
                        "end_offset_minutes": minute + step_min,
                        "event_names": list(ev_names),
                        "max_overlap_count": info["overlap_count"],
                        "raw_sum_health_loss_per_hour": info["raw_sum_health_loss_per_hour"],
                        "capped_health_loss_per_hour": info["health_loss_per_hour"],
                        "overlap_capped": info["overlap_capped"],
                    }
                else:
                    w = open_warning[k]
                    w["end_offset_minutes"] = minute + step_min
                    w["raw_sum_health_loss_per_hour"] = max(
                        w["raw_sum_health_loss_per_hour"], info["raw_sum_health_loss_per_hour"]
                    )
                    w["capped_health_loss_per_hour"] = max(
                        w["capped_health_loss_per_hour"], info["health_loss_per_hour"]
                    )
        # Flush closed intervals
        to_close = [
            k
            for k in list(open_warning)
            if k[0] not in agg or agg[k[0]]["overlap_count"] < 2 or tuple(sorted(agg[k[0]]["active_event_names"])) != k[1]
        ]
        for k in to_close:
            overlap_warnings.append(open_warning.pop(k))
    overlap_warnings.extend(open_warning.values())
    overlap_warnings.sort(key=lambda w: (int(w["start_offset_minutes"]), str(w["zone_key"])))

    return {
        "run_seed": int(run_seed),
        "sim_days": int(sim_days),
        "total_sim_minutes": total_minutes,
        "planned_events": planned,
        "overlap_warnings": overlap_warnings,
    }


def enqueue_event_command(
    run_dir: Path,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Idempotently enqueue an injected world event command into state/event_commands.json."""
    cmd_id = str(payload.get("command_id") or "").strip() or f"cmd_{uuid.uuid4().hex[:12]}"
    cmd_path = (Path(run_dir) / "state" / "event_commands.json").resolve()
    cmd_path.parent.mkdir(parents=True, exist_ok=True)
    with _COMMAND_FILE_LOCK:
        items: list[dict[str, Any]] = []
        if cmd_path.is_file():
            try:
                raw = json.loads(cmd_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    items = [x for x in raw if isinstance(x, dict)]
            except (OSError, ValueError):
                items = []
        for existing in items:
            if str(existing.get("command_id") or "") == cmd_id:
                return dict(existing), True

        raw_tier = str(payload.get("injection_tier") or "zone").strip().lower()
        if raw_tier not in {"zone", "point_asset", "agent_group", "domino"}:
            raw_tier = "zone"
        raw_agents = payload.get("target_agent_ids") or []
        target_agent_ids = sorted({int(x) for x in raw_agents if str(x).strip().lstrip("-").isdigit()})
        sensory_profile = payload.get("sensory_profile") if isinstance(payload.get("sensory_profile"), dict) else None
        domino_rules = [r for r in (payload.get("domino_rules") or []) if isinstance(r, dict)]
        target_predicate = payload.get("target_predicate") if isinstance(payload.get("target_predicate"), dict) else None

        rec = {
            "command_id": cmd_id,
            "injection_tier": raw_tier,
            "template_key": str(payload.get("template_key") or "").strip(),
            "target_zones": [str(z).strip() for z in (payload.get("target_zones") or []) if str(z).strip()],
            "target_checkpoints": [
                str(c).strip().upper() for c in (payload.get("target_checkpoints") or []) if str(c).strip()
            ],
            "target_x_pct": float(payload["target_x_pct"]) if payload.get("target_x_pct") is not None else None,
            "target_y_pct": float(payload["target_y_pct"]) if payload.get("target_y_pct") is not None else None,
            "target_floor": int(payload["target_floor"]) if payload.get("target_floor") is not None else None,
            "target_asset_code": str(payload.get("target_asset_code") or "").strip() or None,
            "target_vehicle_code": str(payload.get("target_vehicle_code") or "").strip() or None,
            "asset_damage_delta": float(payload["asset_damage_delta"]) if payload.get("asset_damage_delta") is not None else None,
            "asset_force_status": str(payload.get("asset_force_status") or "").strip().upper() or None,
            "target_agent_ids": target_agent_ids,
            "target_predicate": target_predicate,
            "whisper_thought": str(payload.get("whisper_thought") or "").strip()[:400] or None,
            "sensory_profile": sensory_profile,
            "domino_rules": domino_rules,
            "severity": payload.get("severity"),
            "note": str(payload.get("note") or "").strip()[:300],
            "status": "PENDING",
            "applied_tick": None,
            "applied_sim_time": None,
            "created_at": _utcnow_iso(),
        }
        items.append(rec)
        atomic_write_text(cmd_path, json.dumps(items, ensure_ascii=False, indent=2))
        return dict(rec), False


def list_event_commands(run_dir: Path) -> list[dict[str, Any]]:
    """Read persisted runtime inject commands for a run."""
    cmd_path = (Path(run_dir) / "state" / "event_commands.json").resolve()
    if not cmd_path.is_file():
        return []
    try:
        raw = json.loads(cmd_path.read_text(encoding="utf-8"))
        return [dict(x) for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []
