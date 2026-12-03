"""Declarative World Events Library, Overlap Cap Aggregator, Dry-Run & Idempotent Command Queue (WI-D1)."""

from __future__ import annotations

import json
import math
import random
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimEventTemplate,
    UrbanSimPersona,
    UrbanSimVehicleFleet,
    UrbanSimZone,
    resolve_default_persona_icon,
)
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


class StandbyPersonaSpec(BaseModel):
    role_code: str = Field(..., min_length=2, max_length=64)
    role_title: str = Field(..., min_length=1, max_length=120)
    full_name: str = Field(..., min_length=1, max_length=120)
    avatar_icon: str = Field(default="🧑‍🚒", max_length=16)
    department: str = Field(default="Lực lượng Ứng cứu Dự phòng", max_length=120)
    skills: list[str] = Field(default_factory=list)
    domain_knowledge_prompt: str = ""


class StandbyVehicleSpec(BaseModel):
    asset_key: str = Field(default="fire_engine_truck", min_length=2, max_length=64)
    vehicle_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    vehicle_type: str = Field(default="emergency", max_length=32)
    vehicle_subtype: Literal["fire_truck", "ambulance", "rescue_van", "police_car", "general"] = "fire_truck"
    icon_emoji: str = Field(default="🚒", max_length=16)
    speed_mps: float = Field(default=13.0, ge=3.0, le=30.0)
    capacity: int = Field(default=4, ge=1, le=20)


class StandbyResponderSpec(BaseModel):
    unit_key: str = Field(..., min_length=2, max_length=64)
    label: str = Field(..., min_length=1, max_length=140)
    category: Literal["fire_rescue", "medical", "structural_rescue", "security_response"] = "fire_rescue"
    persona_templates: list[StandbyPersonaSpec] = Field(default_factory=list)
    vehicle_template: StandbyVehicleSpec | None = None
    entry_zone: str = Field(default="SEC_CONTROL", max_length=64)
    dispatch_trigger: Literal["auto_on_event", "on_emergency_call", "hybrid"] = "hybrid"
    min_severity: float = Field(default=0.70, ge=0.1, le=1.0)
    dispatch_delay_ticks: int = Field(default=1, ge=0, le=20)
    hazard_mitigation_rate: float = Field(default=0.25, ge=0.0, le=1.0)
    cooldown_ticks: int = Field(default=2, ge=1, le=20)
    enabled: bool = True


class EventTemplatePayload(BaseModel):
    template_key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    category: str = "hazard"
    description: str = ""
    severity_default: float = Field(default=0.7, ge=0.1, le=1.0)
    phases: list[EventPhaseSpec] = Field(default_factory=list)
    standby_roster: list[StandbyResponderSpec] = Field(default_factory=list)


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


DEFAULT_STANDBY_UNITS: dict[str, dict[str, Any]] = {
    "pccc_fire_squad_1": {
        "unit_key": "pccc_fire_squad_1",
        "label": "Xe cứu hỏa & Tổ Lính PCCC 114",
        "category": "fire_rescue",
        "entry_zone": "SEC_CONTROL",
        "dispatch_trigger": "hybrid",
        "min_severity": 0.70,
        "dispatch_delay_ticks": 1,
        "hazard_mitigation_rate": 0.30,
        "cooldown_ticks": 2,
        "enabled": True,
        "vehicle_template": {
            "asset_key": "fire_engine_truck",
            "vehicle_code": "VEH-FIRE-114",
            "name": "Xe cứu hỏa PCCC 114",
            "vehicle_type": "emergency",
            "vehicle_subtype": "fire_truck",
            "icon_emoji": "🚒",
            "speed_mps": 14.0,
            "capacity": 4,
        },
        "persona_templates": [
            {
                "role_code": "RESPONDER_FIREFIGHTER",
                "role_title": "Đội trưởng PCCC 114",
                "full_name": "Đội trưởng PCCC Minh Đức",
                "avatar_icon": "🧑‍🚒",
                "department": "Cảnh sát PCCC & CNCH 114",
                "skills": ["fire_suppression", "evacuation_lead"],
                "domain_knowledge_prompt": (
                    "Bạn là Đội trưởng Cảnh sát PCCC & CNCH 114. Khi được điều động tới hiện trường hỏa hoạn/cháy nổ, "
                    "hãy di chuyển ngay tới vùng tâm chấn, gọi deploy_emergency_response(action_type='suppress_fire') để khống chế đám cháy, "
                    "phối hợp BQL hướng dẫn cư dân sơ tán an toàn và thông báo khi hiện trường được kiểm soát."
                ),
            },
            {
                "role_code": "RESPONDER_FIREFIGHTER",
                "role_title": "Chiến sĩ PCCC 114",
                "full_name": "Chiến sĩ PCCC Hoàng Nam",
                "avatar_icon": "🧑‍🚒",
                "department": "Cảnh sát PCCC & CNCH 114",
                "skills": ["fire_suppression", "hose_ops"],
                "domain_knowledge_prompt": (
                    "Bạn là Chiến sĩ PCCC 114. Khi có lệnh xuất kích, lập tức tiếp cận tâm chấn đám cháy, "
                    "gọi deploy_emergency_response(action_type='suppress_fire') hỗ trợ phun nước/dập lửa và kiểm tra an toàn hành lang."
                ),
            },
        ],
    },
    "med_ems_squad_1": {
        "unit_key": "med_ems_squad_1",
        "label": "Xe cứu thương & Tổ Bác sĩ Cấp cứu 115",
        "category": "medical",
        "entry_zone": "SEC_CONTROL",
        "dispatch_trigger": "hybrid",
        "min_severity": 0.65,
        "dispatch_delay_ticks": 1,
        "hazard_mitigation_rate": 0.05,
        "cooldown_ticks": 2,
        "enabled": True,
        "vehicle_template": {
            "asset_key": "emergency_ambulance_van",
            "vehicle_code": "VEH-EMS-115",
            "name": "Xe cứu thương Cấp cứu 115",
            "vehicle_type": "emergency",
            "vehicle_subtype": "ambulance",
            "icon_emoji": "🚑",
            "speed_mps": 13.0,
            "capacity": 4,
        },
        "persona_templates": [
            {
                "role_code": "RESPONDER_DOCTOR",
                "role_title": "Bác sĩ Cấp cứu 115",
                "full_name": "BS. Nguyễn Thu Hà (Cấp cứu 115)",
                "avatar_icon": "👨‍⚕️",
                "department": "Trung tâm Cấp cứu 115",
                "skills": ["medical_triage", "first_aid"],
                "domain_knowledge_prompt": (
                    "Bạn là Bác sĩ Cấp cứu 115. Khi được điều động tới hiện trường sự cố cháy nổ/y tế, "
                    "hãy tiếp cận khu vực có nạn nhân, gọi deploy_emergency_response(action_type='medical_triage') để sơ cứu, "
                    "ổn định tâm lý và phục hồi sức khỏe cho cư dân bị ảnh hưởng."
                ),
            },
            {
                "role_code": "RESPONDER_MEDIC",
                "role_title": "Điều dưỡng Cấp cứu 115",
                "full_name": "Điều dưỡng 115 Quốc Bảo",
                "avatar_icon": "👨‍⚕️",
                "department": "Trung tâm Cấp cứu 115",
                "skills": ["first_aid", "evacuation_support"],
                "domain_knowledge_prompt": (
                    "Bạn là Điều dưỡng Cấp cứu 115. Phối hợp cùng Bác sĩ tại hiện trường, "
                    "gọi deploy_emergency_response(action_type='medical_triage') hỗ trợ sơ cứu cư dân ngạt khói hoặc hoảng loạn."
                ),
            },
        ],
    },
    "rescue_tech_squad_1": {
        "unit_key": "rescue_tech_squad_1",
        "label": "Xe cứu hộ & Đội Cứu nạn Kỹ thuật 114",
        "category": "structural_rescue",
        "entry_zone": "SEC_CONTROL",
        "dispatch_trigger": "hybrid",
        "min_severity": 0.70,
        "dispatch_delay_ticks": 1,
        "hazard_mitigation_rate": 0.25,
        "cooldown_ticks": 2,
        "enabled": True,
        "vehicle_template": {
            "asset_key": "rescue_command_van",
            "vehicle_code": "VEH-RESCUE-114",
            "name": "Xe cứu hộ Kỹ thuật 114",
            "vehicle_type": "emergency",
            "vehicle_subtype": "rescue_van",
            "icon_emoji": "🚐",
            "speed_mps": 12.0,
            "capacity": 4,
        },
        "persona_templates": [
            {
                "role_code": "RESPONDER_RESCUE",
                "role_title": "Đội trưởng Cứu hộ Kỹ thuật",
                "full_name": "Đội trưởng Cứu hộ Văn Hùng",
                "avatar_icon": "🦺",
                "department": "Đội Cứu nạn Cứu hộ 114",
                "skills": ["structural_rescue", "pump_ops"],
                "domain_knowledge_prompt": (
                    "Bạn là Đội trưởng Cứu hộ Kỹ thuật. Khi có sự cố ngập hầm, sụt lún hoặc kẹt thang máy, "
                    "hãy di chuyển tới tâm chấn và gọi deploy_emergency_response(action_type='rescue_assist') để khắc phục sự cố."
                ),
            },
        ],
    },
    "police_resp_squad_1": {
        "unit_key": "police_resp_squad_1",
        "label": "Xe ANTT & Cảnh sát Cơ động 113",
        "category": "security_response",
        "entry_zone": "SEC_CONTROL",
        "dispatch_trigger": "hybrid",
        "min_severity": 0.65,
        "dispatch_delay_ticks": 1,
        "hazard_mitigation_rate": 0.20,
        "cooldown_ticks": 2,
        "enabled": True,
        "vehicle_template": {
            "asset_key": "police_response_car",
            "vehicle_code": "VEH-POL-113",
            "name": "Xe Cảnh sát Cơ động 113",
            "vehicle_type": "emergency",
            "vehicle_subtype": "police_car",
            "icon_emoji": "🚓",
            "speed_mps": 13.0,
            "capacity": 4,
        },
        "persona_templates": [
            {
                "role_code": "RESPONDER_POLICE",
                "role_title": "Cán bộ Cảnh sát ANTT 113",
                "full_name": "Cán bộ ANTT 113 Tuấn Kiệt",
                "avatar_icon": "👮",
                "department": "Cảnh sát Phản ứng nhanh 113",
                "skills": ["perimeter_control", "traffic_control"],
                "domain_knowledge_prompt": (
                    "Bạn là Cán bộ Cảnh sát ANTT 113. Khi có sự cố tai nạn hoặc mất trật tự nghiêm trọng, "
                    "hãy tới hiện trường gọi deploy_emergency_response(action_type='perimeter_control') để phân luồng và giữ an toàn."
                ),
            },
        ],
    },
}

DEFAULT_STANDBY_BY_TEMPLATE: dict[str, list[str]] = {
    "apartment_fire": ["pccc_fire_squad_1", "med_ems_squad_1"],
    "gas_explosion": ["pccc_fire_squad_1", "med_ems_squad_1"],
    "food_poisoning": ["med_ems_squad_1"],
    "infectious_outbreak": ["med_ems_squad_1"],
    "basement_subsidence": ["rescue_tech_squad_1"],
    "elevator_trap": ["rescue_tech_squad_1"],
    "flood_basement_b1": ["rescue_tech_squad_1"],
    "traffic_accident": ["police_resp_squad_1", "med_ems_squad_1"],
}


def default_standby_roster_for_template(template_key: str) -> list[dict[str, Any]]:
    keys = DEFAULT_STANDBY_BY_TEMPLATE.get(str(template_key or "").strip(), [])
    return [json.loads(json.dumps(DEFAULT_STANDBY_UNITS[k])) for k in keys if k in DEFAULT_STANDBY_UNITS]


def ensure_default_event_templates(session: Session, project_id: str) -> list[UrbanSimEventTemplate]:
    """Idempotently seed declared event templates for a project if none exist yet."""
    existing = list(
        session.exec(
            select(UrbanSimEventTemplate).where(UrbanSimEventTemplate.project_id == project_id)
        ).all()
    )
    if existing:
        backfill_default_event_standby_rosters(session, project_id, sync_initial_standby=False)
        return existing
    created: list[UrbanSimEventTemplate] = []
    for item in DEFAULT_EVENT_TEMPLATES:
        roster = default_standby_roster_for_template(item["template_key"])
        row = UrbanSimEventTemplate(
            project_id=project_id,
            template_key=item["template_key"],
            name=item["name"],
            category=item["category"],
            description=item["description"],
            severity_default=float(item["severity_default"]),
            phases_json=json.dumps(item["phases"], ensure_ascii=False),
            standby_roster_json=json.dumps(roster, ensure_ascii=False),
            is_builtin=True,
        )
        session.add(row)
        created.append(row)
    session.commit()
    return created


def sync_event_template_standby_to_project(
    session: Session,
    project_id: str,
    template: UrbanSimEventTemplate,
) -> dict[str, Any]:
    """Idempotently upsert standby personas & emergency vehicles declared on an EventTemplate by (project_id, unit_key)."""
    try:
        raw_roster = json.loads(getattr(template, "standby_roster_json", "[]") or "[]")
    except ValueError:
        raw_roster = []
    if not isinstance(raw_roster, list):
        raw_roster = []

    existing_personas = list(
        session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)).all()
    )
    existing_vehicles = list(
        session.exec(select(UrbanSimVehicleFleet).where(UrbanSimVehicleFleet.project_id == project_id)).all()
    )
    zones = list(
        session.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)).all()
    )
    zone_map = {z.zone_key: z for z in zones}
    default_entry_zone = "SEC_CONTROL" if "SEC_CONTROL" in zone_map else (zones[0].zone_key if zones else "LOBBY_MAIN")

    max_aid = max((int(p.agent_id) for p in existing_personas), default=0)
    next_aid = max(max_aid + 1, 101)
    persona_by_unit_slot: dict[tuple[str, int], UrbanSimPersona] = {}
    for p in existing_personas:
        try:
            tr = json.loads(p.profile_traits_json or "{}") if p.profile_traits_json else {}
        except ValueError:
            tr = {}
        if isinstance(tr, dict) and tr.get("standby_unit_key"):
            persona_by_unit_slot[(str(tr["standby_unit_key"]), int(tr.get("standby_slot_idx") or 0))] = p

    veh_by_code = {v.vehicle_code: v for v in existing_vehicles}
    created_personas = 0
    updated_personas = 0
    created_vehicles = 0
    updated_vehicles = 0
    tkey = str(template.template_key)

    for raw_unit in raw_roster:
        if not isinstance(raw_unit, dict) or not raw_unit.get("enabled", True):
            continue
        unit_key = str(raw_unit.get("unit_key") or "").strip()
        if not unit_key:
            continue
        entry_zone = str(raw_unit.get("entry_zone") or default_entry_zone).strip()
        if entry_zone not in zone_map:
            entry_zone = default_entry_zone
        ez_obj = zone_map.get(entry_zone)
        ex = float(ez_obj.center_x_pct) if ez_obj and ez_obj.center_x_pct is not None else 17.0
        ey = float(ez_obj.center_y_pct) if ez_obj and ez_obj.center_y_pct is not None else 81.5

        vspec = raw_unit.get("vehicle_template")
        assigned_vcode: str | None = None
        if isinstance(vspec, dict) and str(vspec.get("vehicle_code") or "").strip():
            vcode = str(vspec["vehicle_code"]).strip()
            assigned_vcode = vcode
            existing_v = veh_by_code.get(vcode)
            if existing_v is None:
                vrow = UrbanSimVehicleFleet(
                    project_id=project_id,
                    vehicle_code=vcode,
                    asset_key=str(vspec.get("asset_key") or "fire_engine_truck"),
                    name=str(vspec.get("name") or vcode),
                    vehicle_type=str(vspec.get("vehicle_type") or "emergency"),
                    vehicle_subtype=str(vspec.get("vehicle_subtype") or "fire_truck"),
                    standby_only=True,
                    bound_event_templates_json=json.dumps([tkey], ensure_ascii=False),
                    icon_emoji=str(vspec.get("icon_emoji") or "🚒"),
                    zone_key=entry_zone,
                    x_pct=ex,
                    y_pct=ey,
                    floor=0,
                    speed_mps=float(vspec.get("speed_mps") or 13.0),
                    capacity=int(vspec.get("capacity") or 4),
                    status="STANDBY_OFFMAP",
                    properties_json=json.dumps({"standby_unit_key": unit_key, "entry_zone": entry_zone}, ensure_ascii=False),
                )
                session.add(vrow)
                veh_by_code[vcode] = vrow
                created_vehicles += 1
            else:
                try:
                    cur_bound = json.loads(getattr(existing_v, "bound_event_templates_json", "[]") or "[]")
                except ValueError:
                    cur_bound = []
                if tkey not in cur_bound:
                    cur_bound.append(tkey)
                existing_v.standby_only = True
                existing_v.vehicle_subtype = str(vspec.get("vehicle_subtype") or existing_v.vehicle_subtype or "general")
                existing_v.bound_event_templates_json = json.dumps(sorted(set(cur_bound)), ensure_ascii=False)
                existing_v.zone_key = entry_zone
                existing_v.name = str(vspec.get("name") or existing_v.name)
                existing_v.icon_emoji = str(vspec.get("icon_emoji") or existing_v.icon_emoji)
                session.add(existing_v)
                updated_vehicles += 1

        ptemplates = raw_unit.get("persona_templates") or []
        for idx, pt in enumerate(ptemplates):
            if not isinstance(pt, dict):
                continue
            slot_key = (unit_key, idx)
            existing_p = persona_by_unit_slot.get(slot_key)
            role_code = str(pt.get("role_code") or "RESPONDER_FIREFIGHTER").strip()
            full_name = str(pt.get("full_name") or f"Nhân sự dự phòng {unit_key} #{idx + 1}").strip()
            role_title = str(pt.get("role_title") or "Lực lượng Ứng cứu Dự phòng").strip()
            avatar_icon = str(pt.get("avatar_icon") or resolve_default_persona_icon(role_code, "EMERGENCY_STANDBY", full_name))
            traits_payload = {
                "standby_unit_key": unit_key,
                "standby_slot_idx": idx,
                "standby_category": str(raw_unit.get("category") or "fire_rescue"),
                "skills": list(pt.get("skills") or []),
                "entry_zone": entry_zone,
                "dispatch_trigger": str(raw_unit.get("dispatch_trigger") or "hybrid"),
                "min_severity": float(raw_unit.get("min_severity") or 0.70),
                "dispatch_delay_ticks": int(raw_unit.get("dispatch_delay_ticks") if raw_unit.get("dispatch_delay_ticks") is not None else 1),
                "hazard_mitigation_rate": float(raw_unit.get("hazard_mitigation_rate") or 0.25),
                "cooldown_ticks": int(raw_unit.get("cooldown_ticks") or 2),
                "calibration_label": "UNVERIFIED_EXPLORATORY",
            }
            if existing_p is None:
                prow = UrbanSimPersona(
                    project_id=project_id,
                    agent_id=next_aid,
                    full_name=full_name,
                    role_code=role_code,
                    role_title=role_title,
                    department=str(pt.get("department") or "Lực lượng Ứng cứu Dự phòng"),
                    group_type="EMERGENCY_STANDBY",
                    activation_mode="standby_reserve",
                    bound_event_templates_json=json.dumps([tkey], ensure_ascii=False),
                    assigned_vehicle_key=assigned_vcode,
                    software_access_enabled=False,
                    is_pilot_member=False,
                    is_active=True,
                    home_zone=entry_zone,
                    avatar_icon=avatar_icon,
                    domain_knowledge_prompt=str(pt.get("domain_knowledge_prompt") or ""),
                    initial_tasks_json="[]",
                    profile_traits_json=json.dumps(traits_payload, ensure_ascii=False),
                )
                session.add(prow)
                persona_by_unit_slot[slot_key] = prow
                next_aid += 1
                created_personas += 1
            else:
                try:
                    cur_bound = json.loads(getattr(existing_p, "bound_event_templates_json", "[]") or "[]")
                except ValueError:
                    cur_bound = []
                if tkey not in cur_bound:
                    cur_bound.append(tkey)
                existing_p.group_type = "EMERGENCY_STANDBY"
                existing_p.activation_mode = "standby_reserve"
                existing_p.bound_event_templates_json = json.dumps(sorted(set(cur_bound)), ensure_ascii=False)
                existing_p.assigned_vehicle_key = assigned_vcode or existing_p.assigned_vehicle_key
                existing_p.home_zone = entry_zone
                existing_p.full_name = full_name
                existing_p.role_title = role_title
                existing_p.avatar_icon = avatar_icon
                if pt.get("domain_knowledge_prompt"):
                    existing_p.domain_knowledge_prompt = str(pt["domain_knowledge_prompt"])
                existing_p.profile_traits_json = json.dumps(traits_payload, ensure_ascii=False)
                session.add(existing_p)
                updated_personas += 1

    session.flush()
    return {
        "template_key": tkey,
        "created_personas": created_personas,
        "updated_personas": updated_personas,
        "created_vehicles": created_vehicles,
        "updated_vehicles": updated_vehicles,
    }


def backfill_default_event_standby_rosters(
    session: Session,
    project_id: str,
    *,
    sync_initial_standby: bool = False,
) -> int:
    """Idempotently populate standby_roster_json on built-in templates that currently have '[]' (FND-R3-08)."""
    rows = list(
        session.exec(
            select(UrbanSimEventTemplate).where(UrbanSimEventTemplate.project_id == project_id)
        ).all()
    )
    updated = 0
    for row in rows:
        raw = (getattr(row, "standby_roster_json", None) or "").strip()
        if not raw or raw == "[]":
            roster = default_standby_roster_for_template(row.template_key)
            if roster:
                row.standby_roster_json = json.dumps(roster, ensure_ascii=False)
                session.add(row)
                updated += 1
    if sync_initial_standby and rows:
        has_any_standby = session.exec(
            select(UrbanSimPersona.id).where(
                UrbanSimPersona.project_id == project_id,
                UrbanSimPersona.activation_mode == "standby_reserve",
            )
        ).first()
        if has_any_standby is None:
            for row in rows:
                if row.template_key in {"gas_explosion", "apartment_fire"}:
                    res = sync_event_template_standby_to_project(session, project_id, row)
                    updated += int(res["created_personas"]) + int(res["created_vehicles"])
    return updated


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
