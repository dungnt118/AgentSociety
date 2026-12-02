"""Multi-Dashboard Custom Research Instruments & Activity-Typed Sentiment Engine (Wave H3.5).

Cho phép nhà nghiên cứu định nghĩa NHIỀU bộ Dashboard độc lập trên cùng dự án:
- Mỗi bộ Dashboard có bộ lọc chọn tập đối tượng riêng (`custom_agents`, `group_type`,
  `role_codes`, `departments`, `software_access`, `all` + `exclude_agent_ids`) — KHÔNG ép
  mặc định toàn bộ persona vào cùng 1 công thức.
- Chạy phỏng vấn chuẩn hóa trên tập đối tượng đã chọn ở chế độ **Chỉ đọc 0-byte (`INV-H07`)**,
  xác thực SHA-256 trước/sau từng persona, kết hợp dữ liệu cảm xúc theo loại hoạt động
  (`mind_pulses.jsonl` + `urban_events.jsonl`), tổng hợp ma trận so sánh & xuất CSV/JSON.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import statistics
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from agentsociety2.config import extract_json
from agentsociety2.logger import get_logger
from agentsociety2.society.interview import compute_agent_dir_sha256
from agentsociety2.storage.workspace_state import atomic_write_text

logger = get_logger()

DEFAULT_ACTIVITY_CATEGORIES: list[dict[str, str]] = [
    {
        "key": "software_usage",
        "label": "Sử dụng Phần mềm QLTN",
        "description": "Đăng nhập, điều hướng màn hình, thao tác biểu mẫu và báo lỗi phần mềm",
    },
    {
        "key": "support_helpdesk",
        "label": "Hỗ trợ CSKH Thần Nông",
        "description": "Gửi phiếu hỏi, nhận hướng dẫn và mức độ giải quyết được việc",
    },
    {
        "key": "internal_collaboration",
        "label": "Phối hợp Nội bộ BQL",
        "description": "Trao đổi giữa Giám đốc, Trợ lý, Lễ tân, An ninh, Kỹ thuật, Kế toán",
    },
    {
        "key": "field_operations",
        "label": "Kiểm tra Hiện trường & Sự vụ",
        "description": "Di chuyển tuần tra, xác minh sự cố hầm xe, bảo hành kỹ thuật",
    },
    {
        "key": "finance_policy",
        "label": "Tài chính, Công nợ & Chính sách",
        "description": "Rà soát phí dịch vụ, chi tiêu, ngân sách hộ gia đình và quy định tòa nhà",
    },
    {
        "key": "community_living",
        "label": "Đời sống & Phản ánh Cư dân",
        "description": "Báo sự cố cư dân, giao tiếp cộng đồng và cảm nhận tiện ích sinh hoạt",
    },
]

_DEFAULT_CAT_LABELS: dict[str, str] = {
    item["key"]: item["label"] for item in DEFAULT_ACTIVITY_CATEGORIES
}
_DEFAULT_CAT_LABELS["general"] = "Hoạt động Chung"


class ResearchTargetSelector(BaseModel):
    """Bộ lọc chọn tập đối tượng riêng cho từng Dashboard nghiên cứu."""

    mode: Literal[
        "custom_agents",
        "group_type",
        "role_codes",
        "departments",
        "software_access",
        "all",
    ] = "custom_agents"
    agent_ids: list[int] = Field(default_factory=list)
    group_types: list[str] = Field(default_factory=list)
    role_codes: list[str] = Field(default_factory=list)
    departments: list[str] = Field(default_factory=list)
    software_access_only: bool | None = None
    exclude_agent_ids: list[int] = Field(default_factory=list)


class ResearchActivityCategory(BaseModel):
    """Định nghĩa 1 nhóm hoạt động dùng để phân loại cảm xúc & câu hỏi."""

    key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=140)
    description: str = ""


class ResearchInstrumentQuestion(BaseModel):
    """Một câu hỏi / chỉ số chuẩn hóa trong Dashboard nghiên cứu."""

    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=180)
    category_key: str = "general"
    prompt: str = Field(..., min_length=5, max_length=1500)
    metric_type: Literal["likert_1_7", "percent_0_100", "sentiment_choice", "open_text"] = "likert_1_7"
    scale_min: float = 1.0
    scale_max: float = 7.0
    polarity: Literal["positive_high", "negative_high", "neutral"] = "positive_high"
    options: list[str] = Field(default_factory=list)
    require_verbatim_quote: bool = True


class ResearchDashboardConfigPayload(BaseModel):
    """Payload tạo hoặc cập nhật 1 bộ Dashboard nghiên cứu."""

    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    research_topic: str = ""
    enabled: bool = True
    auto_run_post_simulation: bool = True
    tone_mode: Literal["candid_unfiltered", "balanced_professional"] = "candid_unfiltered"
    target_selector: ResearchTargetSelector = Field(default_factory=ResearchTargetSelector)
    activity_categories: list[ResearchActivityCategory] = Field(default_factory=list)
    questions: list[ResearchInstrumentQuestion] = Field(default_factory=list)
    sort_order: int = 0


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
        return parsed
    except ValueError:
        return default


def resolve_target_personas(
    personas: list[dict[str, Any]],
    selector: ResearchTargetSelector | dict[str, Any],
) -> list[dict[str, Any]]:
    """Lọc chính xác tập đối tượng thuộc bộ Dashboard.

    Tuyệt đối không ép mặc định toàn bộ persona khi `mode == "custom_agents"` và
    `agent_ids` rỗng — trả danh sách rỗng để nhà nghiên cứu biết cần chọn đối tượng.
    """
    sel = (
        selector
        if isinstance(selector, ResearchTargetSelector)
        else ResearchTargetSelector.model_validate(selector or {})
    )
    excluded = {int(x) for x in (sel.exclude_agent_ids or [])}
    active_personas = [
        p
        for p in personas
        if isinstance(p, dict)
        and p.get("agent_id") is not None
        and bool(p.get("is_active", True))
    ]

    matched: list[dict[str, Any]] = []
    mode = sel.mode
    if mode == "all":
        matched = list(active_personas)
    elif mode == "custom_agents":
        wanted = {int(x) for x in (sel.agent_ids or [])}
        matched = [p for p in active_personas if int(p["agent_id"]) in wanted]
    elif mode == "group_type":
        wanted_groups = {str(g).strip().upper() for g in (sel.group_types or []) if str(g).strip()}
        matched = [
            p
            for p in active_personas
            if str(p.get("group_type") or "").strip().upper() in wanted_groups
        ]
    elif mode == "role_codes":
        wanted_roles = {str(r).strip().upper() for r in (sel.role_codes or []) if str(r).strip()}
        matched = [
            p
            for p in active_personas
            if str(p.get("role_code") or "").strip().upper() in wanted_roles
        ]
    elif mode == "departments":
        wanted_depts = {str(d).strip().lower() for d in (sel.departments or []) if str(d).strip()}
        matched = [
            p
            for p in active_personas
            if str(p.get("department") or "").strip().lower() in wanted_depts
        ]
    elif mode == "software_access":
        want_access = True if sel.software_access_only is None else bool(sel.software_access_only)
        matched = [
            p for p in active_personas if bool(p.get("software_access_enabled")) is want_access
        ]

    if excluded:
        matched = [p for p in matched if int(p["agent_id"]) not in excluded]
    matched.sort(key=lambda item: int(item["agent_id"]))
    return matched


def describe_target_selector_vi(selector: ResearchTargetSelector, matched_personas: list[dict[str, Any]]) -> str:
    n = len(matched_personas)
    if selector.mode == "custom_agents":
        names = ", ".join(
            f"#{p['agent_id']} {p.get('full_name', '')}" for p in matched_personas[:4]
        )
        suffix = f" (+{n - 4} người khác)" if n > 4 else ""
        return f"Chọn đích danh ({n} đối tượng): {names}{suffix}".strip()
    if selector.mode == "software_access":
        lbl = "Nhóm có quyền dùng phần mềm" if selector.software_access_only is not False else "Nhóm không dùng phần mềm"
        return f"{lbl} ({n} đối tượng)"
    if selector.mode == "group_type":
        return f"Theo nhóm {', '.join(selector.group_types) or '—'} ({n} đối tượng)"
    if selector.mode == "role_codes":
        return f"Theo vai trò {', '.join(selector.role_codes) or '—'} ({n} đối tượng)"
    if selector.mode == "departments":
        return f"Theo phòng ban/tòa nhà {', '.join(selector.departments) or '—'} ({n} đối tượng)"
    return f"Toàn bộ nhân vật đang kích hoạt ({n} đối tượng)"


def get_research_dashboard_templates() -> list[dict[str, Any]]:
    """Trả 4 bộ mẫu Dashboard nghiên cứu chuẩn hóa với tập đối tượng tách biệt."""
    return [
        {
            "template_id": "tpl_bql_software_experience",
            "name": "Trải nghiệm Phần mềm & Hỗ trợ (Nhóm BQL dùng phần mềm)",
            "description": "Đo trực diện mức hài lòng, bực bội và giá trị thực tế của phần mềm QLTN & CSKH đối với nhóm nhân sự có quyền thao tác.",
            "research_topic": "Đánh giá khả năng sử dụng phần mềm QLTN, hiệu quả CSKH & áp lực vận hành",
            "tone_mode": "candid_unfiltered",
            "target_selector": {
                "mode": "software_access",
                "agent_ids": [],
                "group_types": [],
                "role_codes": [],
                "departments": [],
                "software_access_only": True,
                "exclude_agent_ids": [],
            },
            "activity_categories": DEFAULT_ACTIVITY_CATEGORIES[:4],
            "questions": [
                {
                    "id": "q_sw_value",
                    "label": "Giá trị thực tế của phần mềm với công việc",
                    "category_key": "software_usage",
                    "prompt": "Trong ca vừa qua, phần mềm QLTN thực sự giúp ích cho công việc của bạn hay chỉ gây rườm rà, mất thời gian hơn làm thủ công? Hãy nói thẳng cảm nhận và lý do.",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
                {
                    "id": "q_sw_frustration",
                    "label": "Mức độ ức chế / bực bội khi thao tác phần mềm",
                    "category_key": "software_usage",
                    "prompt": "Nếu chấm mức bực bội hoặc thất vọng từ 0% đến 100% khi phải mở/thao tác phần mềm QLTN trong ca vừa qua, bạn chấm bao nhiêu % và điểm nào khiến bạn khó chịu nhất?",
                    "metric_type": "percent_0_100",
                    "scale_min": 0,
                    "scale_max": 100,
                    "polarity": "negative_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
                {
                    "id": "q_cskh_resolution",
                    "label": "Kênh CSKH có giải quyết được việc thật không?",
                    "category_key": "support_helpdesk",
                    "prompt": "Phản hồi từ CSKH/hệ thống hỗ trợ có giúp bạn đi tiếp được quy trình hay chỉ trả lời chung chung làm tốn thời gian?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
                {
                    "id": "q_team_coordination",
                    "label": "Hiệu quả phối hợp nội bộ BQL",
                    "category_key": "internal_collaboration",
                    "prompt": "Việc trao đổi thông tin giữa bạn và đồng nghiệp/cấp trên trong ca diễn ra thuận lợi hay bị nghẽn ở đâu?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
            ],
        },
        {
            "template_id": "tpl_leadership_exec_audit",
            "name": "Phỏng vấn Cấp Điều hành (Giám đốc & Trợ lý)",
            "description": "Chỉ hỏi đúng vai trò quản trị (Giám đốc Dự án, Trợ lý Dự án) về góc độ giám sát tổng thể và tính đáng tin của số liệu phần mềm.",
            "research_topic": "Hiệu quả quản trị điều hành & điểm nghẽn chuyển đổi số của cấp Quản lý",
            "tone_mode": "candid_unfiltered",
            "target_selector": {
                "mode": "role_codes",
                "agent_ids": [],
                "group_types": [],
                "role_codes": ["BQL_DIRECTOR", "BQL_ASSISTANT"],
                "departments": [],
                "software_access_only": None,
                "exclude_agent_ids": [],
            },
            "activity_categories": [
                DEFAULT_ACTIVITY_CATEGORIES[0],
                DEFAULT_ACTIVITY_CATEGORIES[2],
                DEFAULT_ACTIVITY_CATEGORIES[4],
            ],
            "questions": [
                {
                    "id": "q_exec_trust_tool",
                    "label": "Sẵn sàng đưa phần mềm vào vận hành thật",
                    "category_key": "software_usage",
                    "prompt": "Ở góc độ điều hành, bạn đánh giá hệ thống phần mềm hiện tại có đủ hữu ích để ép anh em bỏ cách làm thủ công sang dùng 100% hay không?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
                {
                    "id": "q_exec_visibility",
                    "label": "Độ thông suốt nắm bắt sự vụ từ cấp dưới",
                    "category_key": "internal_collaboration",
                    "prompt": "Bạn có nắm được tình hình cư dân và sự vụ hiện trường kịp thời qua bộ máy hay vẫn thấy mù thông tin / chậm trễ?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
            ],
        },
        {
            "template_id": "tpl_resident_pulse",
            "name": "Cảm nhận Dịch vụ & Đời sống (Nhóm Cư dân)",
            "description": "Khảo sát riêng 100% nhóm Cư dân về chất lượng phản hồi của BQL, niềm tin và những bức xúc đời sống tại tòa nhà.",
            "research_topic": "Trải nghiệm cư dân & niềm tin đối với Ban Quản Lý",
            "tone_mode": "candid_unfiltered",
            "target_selector": {
                "mode": "group_type",
                "agent_ids": [],
                "group_types": ["RESIDENT"],
                "role_codes": [],
                "departments": [],
                "software_access_only": None,
                "exclude_agent_ids": [],
            },
            "activity_categories": [
                DEFAULT_ACTIVITY_CATEGORIES[5],
                DEFAULT_ACTIVITY_CATEGORIES[4],
                DEFAULT_ACTIVITY_CATEGORIES[3],
            ],
            "questions": [
                {
                    "id": "q_res_service_sat",
                    "label": "Mức hài lòng với phản hồi của Lễ tân / BQL",
                    "category_key": "community_living",
                    "prompt": "Khi phản ánh sự cố hoặc nhắn trao đổi với Lễ tân/BQL, bạn thấy cách tiếp nhận và phản hồi có thỏa đáng hay hời hợt, chậm trễ?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
                {
                    "id": "q_res_fee_anxiety",
                    "label": "Mức băn khoăn về phí dịch vụ & minh bạch thông tin",
                    "category_key": "finance_policy",
                    "prompt": "Bạn có thấy rõ ràng, yên tâm về các khoản phí/thông báo từ Ban Quản Lý trong ngày hôm nay không?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                },
            ],
        },
        {
            "template_id": "tpl_custom_blank",
            "name": "Bộ Nghiên cứu Tùy biến Mới (Chọn đối tượng thủ công)",
            "description": "Mẫu trắng cho phép chọn đích danh các nhân vật muốn theo dõi và tự đặt câu hỏi điều tra riêng.",
            "research_topic": "Nghiên cứu tùy biến theo đối tượng chỉ định",
            "tone_mode": "candid_unfiltered",
            "target_selector": {
                "mode": "custom_agents",
                "agent_ids": [],
                "group_types": [],
                "role_codes": [],
                "departments": [],
                "software_access_only": None,
                "exclude_agent_ids": [],
            },
            "activity_categories": [DEFAULT_ACTIVITY_CATEGORIES[0], DEFAULT_ACTIVITY_CATEGORIES[2]],
            "questions": [
                {
                    "id": "q_custom_1",
                    "label": "Đánh giá tổng quan vấn đề nghiên cứu",
                    "category_key": "software_usage",
                    "prompt": "Hãy chia sẻ thẳng thắn cảm nhận thực tế của bạn trong ca vừa qua: điều gì làm bạn hài lòng nhất và điều gì khiến bạn bực bội/nghi ngại nhất?",
                    "metric_type": "likert_1_7",
                    "scale_min": 1,
                    "scale_max": 7,
                    "polarity": "positive_high",
                    "options": [],
                    "require_verbatim_quote": True,
                }
            ],
        },
    ]


def dashboard_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": str(getattr(row, "id", "")),
        "project_id": str(getattr(row, "project_id", "")),
        "name": str(getattr(row, "name", "")),
        "description": str(getattr(row, "description", "") or ""),
        "research_topic": str(getattr(row, "research_topic", "") or ""),
        "enabled": bool(getattr(row, "enabled", True)),
        "auto_run_post_simulation": bool(getattr(row, "auto_run_post_simulation", True)),
        "tone_mode": str(getattr(row, "tone_mode", "candid_unfiltered") or "candid_unfiltered"),
        "target_selector": _safe_json_loads(
            getattr(row, "target_selector_json", None),
            {"mode": "custom_agents", "agent_ids": []},
        ),
        "activity_categories": _safe_json_loads(
            getattr(row, "activity_categories_json", None),
            list(DEFAULT_ACTIVITY_CATEGORIES),
        ),
        "questions": _safe_json_loads(getattr(row, "questions_json", None), []),
        "sort_order": int(getattr(row, "sort_order", 0) or 0),
        "created_at": str(getattr(row, "created_at", "") or ""),
        "updated_at": str(getattr(row, "updated_at", "") or ""),
    }


def _infer_activity_from_events_and_text(pulse: dict[str, Any], events_for_agent: list[dict[str, Any]]) -> str:
    raw_cat = str(pulse.get("activity_category") or "").strip().lower()
    if raw_cat and raw_cat != "general":
        return raw_cat
    stance_low = str(pulse.get("behavioral_stance") or "").lower()
    sim_t = str(pulse.get("sim_time") or "")
    for ev in events_for_agent:
        if sim_t and str(ev.get("sim_time") or "")[:16] == sim_t[:16]:
            act = str(ev.get("action") or "").lower()
            if any(k in act for k in ("web", "login", "navigate", "click", "fill")):
                return "software_usage"
            if "atlas" in act:
                return "support_helpdesk"
            if "incident" in act or "move_to_checkpoint" in act:
                return "field_operations"
            if "send_urban_message" in act or "socialize" in act:
                return "internal_collaboration"
    if any(k in stance_low for k in ("đăng nhập", "qltn", "phần mềm", "màn hình", "biểu mẫu", "công nợ")):
        return "software_usage"
    if any(k in stance_low for k in ("cskh", "hỗ trợ", "atl-", "quên pin")):
        return "support_helpdesk"
    if any(k in stance_low for k in ("phí", "ngân sách", "tiền", "tiết kiệm", "hóa đơn")):
        return "finance_policy"
    if any(k in stance_low for k in ("hầm", "thẻ xe", "tuần tra", "sự vụ", "an ninh")):
        return "field_operations"
    if any(k in stance_low for k in ("cư dân", "ban quản lý", "tiếng ồn", "trao đổi", "đồng nghiệp")):
        return "community_living" if "ban quản lý" in stance_low else "internal_collaboration"
    return "general"


def _infer_sentiment_from_pulse(pulse: dict[str, Any]) -> tuple[str, int, int]:
    val = str(pulse.get("sentiment_valence") or "").strip().lower()
    sat = pulse.get("satisfaction_pct")
    frust = pulse.get("frustration_pct")
    if val in {"positive", "neutral", "negative"} and sat is not None and frust is not None:
        return val, max(0, min(100, int(sat))), max(0, min(100, int(frust)))
    emo = str(pulse.get("emotion_tag") or "focused").strip().lower()
    if emo in {"annoyed", "overwhelmed"}:
        return "negative", 18, 72
    if emo in {"hesitant", "skeptical"}:
        return "negative", 35, 45
    if emo in {"calm", "empathetic"}:
        return "positive", 74, 10
    return "neutral", 55, 18


def compute_live_activity_sentiments(
    run_dir: Path,
    target_agent_ids: list[int],
    activity_categories: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tính trực tiếp phân bố cảm xúc theo Loại hoạt động từ `mind_pulses.jsonl` của tập đối tượng."""
    cat_labels = dict(_DEFAULT_CAT_LABELS)
    for c in (activity_categories or []):
        if isinstance(c, dict) and c.get("key"):
            cat_labels[str(c["key"])] = str(c.get("label") or c["key"])

    events_by_agent: dict[int, list[dict[str, Any]]] = {}
    ev_path = run_dir / "urban_events.jsonl"
    wanted_set = {int(aid) for aid in target_agent_ids}
    if ev_path.is_file():
        for ln in ev_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                ev = json.loads(ln)
                aid = ev.get("agent_id")
                if aid is not None and int(aid) in wanted_set:
                    events_by_agent.setdefault(int(aid), []).append(ev)
            except (ValueError, TypeError):
                continue

    buckets: dict[str, dict[str, Any]] = {}
    by_agent: dict[int, list[dict[str, Any]]] = {}
    total_pulses = 0

    for aid in sorted(wanted_set):
        mp_path = run_dir / "agents" / f"agent_{aid:04d}" / "state" / "mind_pulses.jsonl"
        if not mp_path.is_file():
            continue
        for ln in mp_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                pulse = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(pulse, dict):
                continue
            lane = str(pulse.get("behavioral_lane") or "").strip().lower()
            stance = str(pulse.get("behavioral_stance") or "").strip()
            if lane == "disabled" and not stance and pulse.get("emotion_tag") is None:
                continue
            total_pulses += 1
            cat = _infer_activity_from_events_and_text(pulse, events_by_agent.get(aid, []))
            val, sat, frust = _infer_sentiment_from_pulse(pulse)
            item = {
                "step": int(pulse.get("step") or 0),
                "sim_time": str(pulse.get("sim_time") or ""),
                "activity_category": cat,
                "activity_label": cat_labels.get(cat, cat),
                "emotion_tag": str(pulse.get("emotion_tag") or "focused"),
                "sentiment_valence": val,
                "satisfaction_pct": sat,
                "frustration_pct": frust,
                "inner_voice": str(pulse.get("behavioral_stance") or "")[:320],
            }
            by_agent.setdefault(aid, []).append(item)
            b = buckets.setdefault(
                cat,
                {
                    "category_key": cat,
                    "category_label": cat_labels.get(cat, cat),
                    "pulses_count": 0,
                    "positive_count": 0,
                    "neutral_count": 0,
                    "negative_count": 0,
                    "sat_sum": 0,
                    "frust_sum": 0,
                    "emotions": {},
                    "sample_negative_voice": "",
                    "sample_positive_voice": "",
                },
            )
            b["pulses_count"] += 1
            b[f"{val}_count"] += 1
            b["sat_sum"] += sat
            b["frust_sum"] += frust
            emo_k = item["emotion_tag"]
            b["emotions"][emo_k] = int(b["emotions"].get(emo_k, 0)) + 1
            if val == "negative" and not b["sample_negative_voice"] and item["inner_voice"]:
                b["sample_negative_voice"] = item["inner_voice"]
            if val == "positive" and not b["sample_positive_voice"] and item["inner_voice"]:
                b["sample_positive_voice"] = item["inner_voice"]

    categories_out: list[dict[str, Any]] = []
    for key, b in sorted(buckets.items(), key=lambda kv: (-kv[1]["pulses_count"], kv[0])):
        n = max(1, b["pulses_count"])
        categories_out.append(
            {
                "category_key": key,
                "category_label": b["category_label"],
                "pulses_count": b["pulses_count"],
                "happy_pct_mean": round(b["sat_sum"] / n, 1),
                "frustration_pct_mean": round(b["frust_sum"] / n, 1),
                "positive_pct": round(100.0 * b["positive_count"] / n, 1),
                "neutral_pct": round(100.0 * b["neutral_count"] / n, 1),
                "negative_pct": round(100.0 * b["negative_count"] / n, 1),
                "emotions": b["emotions"],
                "sample_negative_voice": b["sample_negative_voice"],
                "sample_positive_voice": b["sample_positive_voice"],
            }
        )

    return {
        "target_agents_count": len(wanted_set),
        "total_pulses": total_pulses,
        "categories": categories_out,
        "by_agent": by_agent,
    }


def _collect_agent_readonly_dossier(run_dir: Path, aid: int) -> dict[str, Any]:
    """Đọc toàn bộ hồ sơ sự thật của 1 persona ở chế độ chỉ đọc 0-byte."""
    agent_dir = run_dir / "agents" / f"agent_{aid:04d}"
    ag_json = {}
    if (agent_dir / "AGENT.json").is_file():
        ag_json = _safe_json_loads((agent_dir / "AGENT.json").read_text(encoding="utf-8"), {}) or {}
    mem_md = ""
    if (agent_dir / "MEMORY.md").is_file():
        mem_md = (agent_dir / "MEMORY.md").read_text(encoding="utf-8", errors="replace")[:1800]
    todos_raw = []
    if (agent_dir / "TODO.json").is_file():
        td = _safe_json_loads((agent_dir / "TODO.json").read_text(encoding="utf-8"), {})
        if isinstance(td, dict) and isinstance(td.get("todos"), list):
            todos_raw = td["todos"][:6]
    hs = {}
    if (agent_dir / "state" / "human_state.json").is_file():
        hs = _safe_json_loads((agent_dir / "state" / "human_state.json").read_text(encoding="utf-8"), {}) or {}

    episodes: list[dict[str, Any]] = []
    ep_path = agent_dir / "memory" / "episodes.jsonl"
    if ep_path.is_file():
        for ln in ep_path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]:
            if ln.strip():
                obj = _safe_json_loads(ln, None)
                if isinstance(obj, dict):
                    episodes.append(
                        {
                            "id": obj.get("id"),
                            "step": obj.get("step_count") or obj.get("step_index"),
                            "type": obj.get("type"),
                            "text": str(obj.get("text") or "")[:240],
                        }
                    )

    reflections: list[dict[str, Any]] = []
    for ref_p in (agent_dir / "state" / "reflections.jsonl", agent_dir / "memory" / "reflections.jsonl"):
        if ref_p.is_file():
            for ln in ref_p.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]:
                if ln.strip():
                    obj = _safe_json_loads(ln, None)
                    if isinstance(obj, dict) and not obj.get("superseded_by"):
                        reflections.append(
                            {
                                "id": obj.get("id"),
                                "kind": obj.get("kind"),
                                "text": str(obj.get("text") or "")[:240],
                            }
                        )
            break

    events: list[dict[str, Any]] = []
    ev_path = run_dir / "urban_events.jsonl"
    if ev_path.is_file():
        for ln in ev_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            ev = _safe_json_loads(ln, None)
            if isinstance(ev, dict) and ev.get("agent_id") == aid:
                events.append(
                    {
                        "seq": ev.get("seq"),
                        "stream": ev.get("stream"),
                        "action": ev.get("action"),
                        "ok": ev.get("ok"),
                        "sim_time": ev.get("sim_time"),
                        "summary": str(ev.get("summary") or "")[:220],
                    }
                )
        events = events[-25:]

    return {
        "agent_dir": agent_dir,
        "profile": ag_json.get("profile") if isinstance(ag_json.get("profile"), dict) else {},
        "memory_md": mem_md,
        "todos": todos_raw,
        "human_state": {
            "stress": hs.get("stress"),
            "mood": hs.get("mood"),
            "fatigue": hs.get("fatigue"),
            "last_friction_reason": hs.get("last_friction_reason"),
        },
        "episodes": episodes,
        "reflections": reflections,
        "events": events,
    }


def _heuristic_fallback_agent_answers(
    persona: dict[str, Any],
    questions: list[dict[str, Any]],
    dossier: dict[str, Any],
    live_pulses: list[dict[str, Any]],
) -> dict[str, Any]:
    """Fallback khi không gọi được LLM (giữ cấu trúc chuẩn, hoàn toàn dựa trên log thật của persona)."""
    events = dossier.get("events") or []
    failed_web = sum(1 for e in events if e.get("stream") == "WEB" and e.get("ok") is False)
    ok_web = sum(1 for e in events if e.get("stream") == "WEB" and e.get("ok") is True)
    avg_frust = (
        round(sum(p["frustration_pct"] for p in live_pulses) / len(live_pulses))
        if live_pulses
        else (68 if failed_web > ok_web else 25)
    )
    avg_happy = max(0, min(100, 100 - avg_frust)) if live_pulses else (22 if failed_web > ok_web else 68)
    hs = dossier.get("human_state") or {}
    stress_val = hs.get("stress")
    mood_val = hs.get("mood")
    try:
        stress_f = float(stress_val) if stress_val is not None else None
    except (TypeError, ValueError):
        stress_f = None
    try:
        mood_f = float(mood_val) if mood_val is not None else None
    except (TypeError, ValueError):
        mood_f = None
    if failed_web > ok_web or (stress_f is not None and stress_f >= 0.60):
        stress_pct = int(round(stress_f * 100)) if stress_f is not None else 0
        avg_frust = max(avg_frust, stress_pct, 68 if failed_web > ok_web else 55)
        avg_frust = max(0, min(100, avg_frust))
        avg_happy = min(avg_happy, max(5, 100 - avg_frust))
        if mood_f is not None:
            avg_happy = min(avg_happy, max(5, int(round(mood_f * 100))))
    answers: list[dict[str, Any]] = []
    for q in questions:
        qid = str(q.get("id") or "")
        mtype = str(q.get("metric_type") or "likert_1_7")
        pol = str(q.get("polarity") or "positive_high")
        if mtype == "percent_0_100":
            score = float(avg_frust if pol == "negative_high" else avg_happy)
        else:
            score = round(1.0 + 6.0 * ((avg_happy if pol != "negative_high" else avg_frust) / 100.0), 1)
        sent = "negative" if avg_frust >= 50 else ("positive" if avg_happy >= 65 else "mixed")
        thought = (
            f"Trong ca vừa qua tôi gặp {failed_web} lỗi thao tác/chặn màn hình và {ok_web} lượt thành công; "
            "cần giải quyết dứt điểm khâu vướng mắc thực tế mới dùng ổn định được."
            if failed_web > 0
            else f"Mọi việc trong ca diễn ra tương đối bình thường ({ok_web} thao tác web thành công)."
        )
        answers.append(
            {
                "question_id": qid,
                "category_key": str(q.get("category_key") or "general"),
                "score": score,
                "happy_pct": avg_happy,
                "frustration_pct": avg_frust,
                "sentiment_label": sent,
                "emotion_tags": ["frustrated"] if sent == "negative" else ["calm"],
                "candid_thought": thought,
                "cited_evidence": [f"ev#{e['seq']}:{e['action']}" for e in events[:3]],
            }
        )
    return {
        "agent_id": int(persona["agent_id"]),
        "full_name": persona.get("full_name"),
        "role_code": persona.get("role_code"),
        "role_title": persona.get("role_title"),
        "department": persona.get("department"),
        "overall_happy_pct": avg_happy,
        "overall_frustration_pct": avg_frust,
        "overall_sentiment": "negative" if avg_frust >= 50 else ("positive" if avg_happy >= 65 else "mixed"),
        "headline_quote": answers[0]["candid_thought"] if answers else "",
        "answers": answers,
        "used_fallback": True,
        "model_used": "heuristic_fallback",
    }


async def _interview_one_persona_for_dashboard(
    run_dir: Path,
    persona: dict[str, Any],
    dashboard: dict[str, Any],
    live_pulses: list[dict[str, Any]],
    llm_client: Any,
    model_name: str | None,
    *,
    fallback_llm_client: Any = None,
    fallback_model_name: str | None = None,
) -> dict[str, Any]:
    aid = int(persona["agent_id"])
    agent_dir = run_dir / "agents" / f"agent_{aid:04d}"
    sha_before = compute_agent_dir_sha256(agent_dir) if agent_dir.is_dir() else ""
    dossier = _collect_agent_readonly_dossier(run_dir, aid)
    questions = dashboard.get("questions") or []
    tone_mode = str(dashboard.get("tone_mode") or "candid_unfiltered")

    result_row: dict[str, Any] | None = None
    if llm_client is not None and questions:
        tone_directive = (
            "PHONG CÁCH TRẢ LỜI BẮT BUỘC (KHÔNG LỊCH SỰ GIẢ TẠO): "
            "Hãy nhập vai 100% nhân vật này với toàn bộ bực bội, thất vọng hoặc hài lòng thật từ nhật ký sự kiện. "
            "Nếu bị kẹt đăng nhập, báo lỗi nút bấm, hoặc CSKH trả lời vô thưởng vô phạt trong khi còn nhiều việc đang chờ, "
            "hãy nói thẳng theo đúng khẩu khí đời thực (ví dụ bức xúc vì phần mềm rườm rà hơn làm tay) thay vì khen xã giao. "
            "TUYỆT ĐỐI chỉ căn cứ dữ liệu được cung cấp bên dưới, không bịa chuyện không có."
            if tone_mode == "candid_unfiltered"
            else "Trả lời trung thực, khách quan dựa trên đúng dữ liệu trải nghiệm đã xảy ra."
        )
        q_specs = [
            {
                "question_id": q.get("id"),
                "label": q.get("label"),
                "category_key": q.get("category_key"),
                "prompt": q.get("prompt"),
                "metric_type": q.get("metric_type"),
                "scale": f"{q.get('scale_min', 1)}..{q.get('scale_max', 7)}",
            }
            for q in questions
        ]
        user_payload = {
            "persona": {
                "agent_id": aid,
                "full_name": persona.get("full_name"),
                "role_title": persona.get("role_title"),
                "department": persona.get("department"),
                "group_type": persona.get("group_type"),
            },
            "research_topic": dashboard.get("research_topic") or dashboard.get("name"),
            "human_state": dossier["human_state"],
            "todos": dossier["todos"],
            "memory_summary": dossier["memory_md"][:1200],
            "recent_episodes": dossier["episodes"][-8:],
            "recent_reflections": dossier["reflections"][-5:],
            "mind_pulses_recent": live_pulses[-6:],
            "observed_events": dossier["events"][-18:],
            "questions": q_specs,
        }
        sys_prompt = (
            f"{tone_directive}\n\n"
            "Trả về ĐÚNG 1 đối tượng JSON (không giải thích ngoài JSON) có cấu trúc:\n"
            "{\n"
            '  "overall_happy_pct": <int 0..100>,\n'
            '  "overall_frustration_pct": <int 0..100>,\n'
            '  "overall_sentiment": "positive | mixed | negative",\n'
            '  "headline_quote": "<1-2 câu phát biểu đắt giá, thẳng thắn nhất của nhân vật>",\n'
            '  "answers": [\n'
            "    {\n"
            '      "question_id": "<khớp đúng id câu hỏi>",\n'
            '      "score": <số theo đúng scale của câu hỏi hoặc null nếu open_text>,\n'
            '      "happy_pct": <int 0..100>,\n'
            '      "frustration_pct": <int 0..100>,\n'
            '      "sentiment_label": "positive | mixed | negative",\n'
            '      "emotion_tags": ["bực bội", "thất vọng", "yên tâm"...],\n'
            '      "candid_thought": "<1-3 câu suy nghĩ & lý do cụ thể ngôi thứ nhất>",\n'
            '      "cited_evidence": ["ev#seq hoặc milestone có thật"]\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        candidates: list[tuple[Any, str | None]] = []
        if llm_client is not None:
            candidates.append((llm_client, model_name or getattr(llm_client, "model_name", None)))
        if fallback_llm_client is not None and fallback_llm_client is not llm_client:
            fb_name = fallback_model_name or getattr(fallback_llm_client, "model_name", None)
            if not candidates or fb_name != candidates[0][1]:
                candidates.append((fallback_llm_client, fb_name))

        call_messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ]
        call_temp = 0.55 if tone_mode == "candid_unfiltered" else 0.35
        q_by_id = {str(q.get("id")): q for q in questions}

        for cand_idx, (cand_client, cand_model) in enumerate(candidates):
            try:
                if hasattr(cand_client, "call"):
                    resp = await cand_client.call(
                        model=cand_model or getattr(cand_client, "model_name", None),
                        messages=call_messages,
                        temperature=call_temp,
                        max_tokens=1100,
                        stream=False,
                    )
                else:
                    resp = await cand_client.acompletion(
                        messages=call_messages,
                        temperature=call_temp,
                        max_tokens=1100,
                        stream=False,
                    )
                content = ""
                if getattr(resp, "choices", None):
                    msg = getattr(resp.choices[0], "message", None)
                    content = str(getattr(msg, "content", "") or "").strip()
                parsed = extract_json(content) if content else None
                if isinstance(parsed, str):
                    parsed = _safe_json_loads(parsed, None)
                if not isinstance(parsed, dict) and content:
                    parsed = _safe_json_loads(content, None)
                if isinstance(parsed, dict) and isinstance(parsed.get("answers"), list):
                    clean_answers: list[dict[str, Any]] = []
                    for ans in parsed["answers"]:
                        if not isinstance(ans, dict):
                            continue
                        qid = str(ans.get("question_id") or "").strip()
                        qmeta = q_by_id.get(qid)
                        if not qmeta:
                            continue
                        hp = max(0, min(100, int(round(float(ans.get("happy_pct", 50) or 50)))))
                        fp = max(0, min(100, int(round(float(ans.get("frustration_pct", 20) or 20)))))
                        raw_sl = str(ans.get("sentiment_label") or "").strip().lower()
                        sl = raw_sl if raw_sl in {"positive", "mixed", "negative"} else (
                            "negative" if fp >= 50 or hp <= 35 else ("positive" if hp >= 65 else "mixed")
                        )
                        raw_score = ans.get("score")
                        score_val: float | None = None
                        if raw_score is not None and str(qmeta.get("metric_type")) != "open_text":
                            try:
                                s_min = float(qmeta.get("scale_min", 1))
                                s_max = float(qmeta.get("scale_max", 7))
                                score_val = round(max(s_min, min(s_max, float(raw_score))), 2)
                            except (TypeError, ValueError):
                                score_val = None
                        clean_answers.append(
                            {
                                "question_id": qid,
                                "category_key": str(qmeta.get("category_key") or "general"),
                                "score": score_val,
                                "happy_pct": hp,
                                "frustration_pct": fp,
                                "sentiment_label": sl,
                                "emotion_tags": [str(t)[:40] for t in (ans.get("emotion_tags") or [])[:5]],
                                "candid_thought": str(ans.get("candid_thought") or "").strip()[:500],
                                "cited_evidence": [str(e)[:80] for e in (ans.get("cited_evidence") or [])[:5]],
                            }
                        )
                    if clean_answers:
                        ov_hp = max(0, min(100, int(round(float(parsed.get("overall_happy_pct", 50) or 50)))))
                        ov_fp = max(0, min(100, int(round(float(parsed.get("overall_frustration_pct", 25) or 25)))))
                        ov_sl = str(parsed.get("overall_sentiment") or "").strip().lower()
                        if ov_sl not in {"positive", "mixed", "negative"}:
                            ov_sl = "negative" if ov_fp >= 50 else ("positive" if ov_hp >= 65 else "mixed")
                        used_model_name = (
                            getattr(resp, "model", None)
                            or cand_model
                            or getattr(cand_client, "model_name", None)
                            or "llm"
                        )
                        result_row = {
                            "agent_id": aid,
                            "full_name": persona.get("full_name"),
                            "role_code": persona.get("role_code"),
                            "role_title": persona.get("role_title"),
                            "department": persona.get("department"),
                            "overall_happy_pct": ov_hp,
                            "overall_frustration_pct": ov_fp,
                            "overall_sentiment": ov_sl,
                            "headline_quote": str(parsed.get("headline_quote") or clean_answers[0]["candid_thought"])[:400],
                            "answers": clean_answers,
                            "used_fallback": False,
                            "model_used": str(used_model_name),
                        }
                        break
            except Exception as exc:
                logger.warning(
                    "Research dashboard interview failed for agent %s (candidate %s/%s, model=%s): %s",
                    aid,
                    cand_idx + 1,
                    len(candidates),
                    cand_model,
                    exc,
                )

    if result_row is None:
        result_row = _heuristic_fallback_agent_answers(persona, questions, dossier, live_pulses)

    sha_after = compute_agent_dir_sha256(agent_dir) if agent_dir.is_dir() else ""
    result_row["zero_mutation_verified"] = (sha_before == sha_after)
    result_row["workspace_sha256"] = sha_after[:16]
    return result_row


def resolve_dashboard_interview_clients(
    *,
    beh_env: dict[str, str] | None,
    def_env: dict[str, str] | None,
    enable_dual: bool,
) -> tuple[Any, str | None, str, Any, str | None]:
    """Resolve primary (behavior/default) and fallback (default) LLM clients for dashboard interviews."""
    from agentsociety2.config.config import get_llm_connection, is_behavior_llm_configured
    from agentsociety2.config.llm_dispatcher import (
        LLMClient,
        ThinkingSettings,
        build_client_for_role,
    )

    default_client: Any = None
    default_model_name: str | None = None
    if def_env:
        base_url = def_env.get("AGENTSOCIETY_LLM_API_BASE") or get_llm_connection("default")[0]
        api_key = def_env.get("AGENTSOCIETY_LLM_API_KEY") or get_llm_connection("default")[1] or ""
        default_model_name = def_env.get("AGENTSOCIETY_LLM_MODEL") or get_llm_connection("default")[2]
        api_type = def_env.get("AGENTSOCIETY_LLM_API_TYPE") or "openai"
        thinking = ThinkingSettings(policy=def_env.get("AGENTSOCIETY_LLM_THINKING") or "off")
        default_client = LLMClient(
            model_name=default_model_name,
            base_url=base_url,
            api_key=api_key,
            model_type="default",
            thinking=thinking,
            api_type=api_type,
        )
    else:
        try:
            default_client = build_client_for_role("default")
            default_model_name = getattr(default_client, "model_name", None) or getattr(default_client, "model", None)
        except Exception:
            default_client = None

    client: Any = None
    model_name: str | None = None
    llm_role = "default"
    if beh_env:
        base_url = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_BASE") or get_llm_connection("behavior")[0]
        api_key = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_KEY") or get_llm_connection("default")[1] or ""
        model_name = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_MODEL") or get_llm_connection("behavior")[2]
        api_type = beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_API_TYPE") or "openai"
        thinking = ThinkingSettings(policy=beh_env.get("AGENTSOCIETY_BEHAVIOR_LLM_THINKING") or "off")
        llm_role = "behavior"
        client = LLMClient(
            model_name=model_name,
            base_url=base_url,
            api_key=api_key,
            model_type="behavior",
            thinking=thinking,
            api_type=api_type,
        )
    elif enable_dual and is_behavior_llm_configured():
        base_url, api_key, model_name = get_llm_connection("behavior")
        llm_role = "behavior"
        client = LLMClient(
            model_name=model_name,
            base_url=base_url,
            api_key=api_key or "",
            model_type="behavior",
            thinking=ThinkingSettings(policy="off"),
            api_type="openai",
        )
    elif default_client is not None:
        client = default_client
        model_name = default_model_name

    if client is None:
        if enable_dual and is_behavior_llm_configured():
            llm_role = "behavior"
            client = build_client_for_role("behavior")
        else:
            llm_role = "default"
            client = build_client_for_role("default")
        model_name = getattr(client, "model_name", None) or getattr(client, "model", None) or model_name

    fallback_client = default_client if llm_role == "behavior" else None
    fallback_model = default_model_name if llm_role == "behavior" else None
    return client, model_name, llm_role, fallback_client, fallback_model


async def execute_research_dashboard_for_run(
    run_dir: Path,
    dashboard: dict[str, Any],
    target_personas: list[dict[str, Any]],
    *,
    llm_client: Any = None,
    model_name: str | None = None,
    llm_role: str = "behavior",
    fallback_llm_client: Any = None,
    fallback_model_name: str | None = None,
) -> dict[str, Any]:
    """Thực thi 1 bộ Research Dashboard trên đúng tập `target_personas`, bảo toàn 0-byte mutation."""
    sel = ResearchTargetSelector.model_validate(dashboard.get("target_selector") or {})
    target_ids = [int(p["agent_id"]) for p in target_personas]
    categories = dashboard.get("activity_categories") or DEFAULT_ACTIVITY_CATEGORIES
    questions = dashboard.get("questions") or []
    cat_labels = dict(_DEFAULT_CAT_LABELS)
    for c in categories:
        if isinstance(c, dict) and c.get("key"):
            cat_labels[str(c["key"])] = str(c.get("label") or c["key"])

    live_activity = compute_live_activity_sentiments(run_dir, target_ids, categories)
    by_agent_pulses = live_activity.get("by_agent") or {}

    sem = asyncio.Semaphore(4)

    async def _run_one(p: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            aid = int(p["agent_id"])
            return await _interview_one_persona_for_dashboard(
                run_dir,
                p,
                dashboard,
                by_agent_pulses.get(aid, []),
                llm_client,
                model_name,
                fallback_llm_client=fallback_llm_client,
                fallback_model_name=fallback_model_name,
            )

    rows = await asyncio.gather(*(_run_one(p) for p in target_personas)) if target_personas else []

    # Tổng hợp theo từng Loại hoạt động (kết hợp trả lời phỏng vấn + live pulses)
    cat_agg: dict[str, dict[str, Any]] = {}
    for ans_row in rows:
        for ans in ans_row.get("answers") or []:
            ck = str(ans.get("category_key") or "general")
            entry = cat_agg.setdefault(
                ck,
                {
                    "category_key": ck,
                    "category_label": cat_labels.get(ck, ck),
                    "happy_vals": [],
                    "frust_vals": [],
                    "positive_n": 0,
                    "mixed_n": 0,
                    "negative_n": 0,
                    "quotes": [],
                },
            )
            entry["happy_vals"].append(float(ans.get("happy_pct", 50)))
            entry["frust_vals"].append(float(ans.get("frustration_pct", 20)))
            sl = str(ans.get("sentiment_label") or "mixed")
            if sl in {"positive", "mixed", "negative"}:
                entry[f"{sl}_n"] += 1
            if ans.get("candid_thought"):
                entry["quotes"].append(
                    {
                        "agent_id": ans_row["agent_id"],
                        "full_name": ans_row["full_name"],
                        "frustration_pct": ans["frustration_pct"],
                        "happy_pct": ans["happy_pct"],
                        "quote": ans["candid_thought"],
                    }
                )

    category_breakdown: list[dict[str, Any]] = []
    live_by_cat = {c["category_key"]: c for c in (live_activity.get("categories") or [])}
    all_cat_keys = sorted(set(cat_agg.keys()) | {c["key"] for c in categories if isinstance(c, dict) and c.get("key")})
    for ck in all_cat_keys:
        ag = cat_agg.get(ck)
        lv = live_by_cat.get(ck)
        if not ag and not lv:
            continue
        if ag:
            n = max(1, len(ag["happy_vals"]))
            quotes_sorted = sorted(ag["quotes"], key=lambda x: -x["frustration_pct"])
            top_neg = quotes_sorted[0] if quotes_sorted else None
            top_pos = sorted(ag["quotes"], key=lambda x: -x["happy_pct"])[0] if ag["quotes"] else None
            category_breakdown.append(
                {
                    "category_key": ck,
                    "category_label": ag["category_label"],
                    "responses_count": len(ag["happy_vals"]),
                    "live_pulses_count": int(lv["pulses_count"]) if lv else 0,
                    "happy_pct_mean": round(sum(ag["happy_vals"]) / n, 1),
                    "frustration_pct_mean": round(sum(ag["frust_vals"]) / n, 1),
                    "positive_pct": round(100.0 * ag["positive_n"] / n, 1),
                    "mixed_pct": round(100.0 * ag["mixed_n"] / n, 1),
                    "negative_pct": round(100.0 * ag["negative_n"] / n, 1),
                    "top_negative_quote": top_neg,
                    "top_positive_quote": top_pos,
                }
            )
        elif lv:
            category_breakdown.append(
                {
                    "category_key": ck,
                    "category_label": lv["category_label"],
                    "responses_count": 0,
                    "live_pulses_count": lv["pulses_count"],
                    "happy_pct_mean": lv["happy_pct_mean"],
                    "frustration_pct_mean": lv["frustration_pct_mean"],
                    "positive_pct": lv["positive_pct"],
                    "mixed_pct": lv["neutral_pct"],
                    "negative_pct": lv["negative_pct"],
                    "top_negative_quote": (
                        {"quote": lv["sample_negative_voice"]} if lv.get("sample_negative_voice") else None
                    ),
                    "top_positive_quote": (
                        {"quote": lv["sample_positive_voice"]} if lv.get("sample_positive_voice") else None
                    ),
                }
            )

    # Tổng hợp theo từng câu hỏi chuẩn hóa
    question_summaries: list[dict[str, Any]] = []
    for q in questions:
        qid = str(q.get("id") or "")
        q_ans = [
            ans
            for row in rows
            for ans in (row.get("answers") or [])
            if ans.get("question_id") == qid
        ]
        scores = [float(a["score"]) for a in q_ans if a.get("score") is not None]
        happys = [float(a.get("happy_pct", 50)) for a in q_ans]
        frusts = [float(a.get("frustration_pct", 20)) for a in q_ans]
        pos_n = sum(1 for a in q_ans if a.get("sentiment_label") == "positive")
        mix_n = sum(1 for a in q_ans if a.get("sentiment_label") == "mixed")
        neg_n = sum(1 for a in q_ans if a.get("sentiment_label") == "negative")
        n_ans = max(1, len(q_ans))
        question_summaries.append(
            {
                "question_id": qid,
                "label": q.get("label"),
                "category_key": q.get("category_key"),
                "category_label": cat_labels.get(str(q.get("category_key") or "general"), str(q.get("category_key") or "general")),
                "metric_type": q.get("metric_type"),
                "scale_min": q.get("scale_min", 1),
                "scale_max": q.get("scale_max", 7),
                "polarity": q.get("polarity", "positive_high"),
                "respondents_n": len(q_ans),
                "score_mean": round(statistics.mean(scores), 2) if scores else None,
                "score_median": round(statistics.median(scores), 2) if scores else None,
                "score_min": round(min(scores), 2) if scores else None,
                "score_max": round(max(scores), 2) if scores else None,
                "happy_pct_mean": round(statistics.mean(happys), 1) if happys else None,
                "frustration_pct_mean": round(statistics.mean(frusts), 1) if frusts else None,
                "positive_pct": round(100.0 * pos_n / n_ans, 1) if q_ans else 0.0,
                "mixed_pct": round(100.0 * mix_n / n_ans, 1) if q_ans else 0.0,
                "negative_pct": round(100.0 * neg_n / n_ans, 1) if q_ans else 0.0,
            }
        )

    most_frustrated = sorted(
        [
            {
                "agent_id": r["agent_id"],
                "full_name": r["full_name"],
                "role_title": r.get("role_title"),
                "happy_pct": r["overall_happy_pct"],
                "frustration_pct": r["overall_frustration_pct"],
                "quote": r.get("headline_quote") or "",
            }
            for r in rows
            if r.get("headline_quote")
        ],
        key=lambda x: (-x["frustration_pct"], x["happy_pct"]),
    )[:5]

    most_satisfied = sorted(
        [
            {
                "agent_id": r["agent_id"],
                "full_name": r["full_name"],
                "role_title": r.get("role_title"),
                "happy_pct": r["overall_happy_pct"],
                "frustration_pct": r["overall_frustration_pct"],
                "quote": r.get("headline_quote") or "",
            }
            for r in rows
            if r.get("headline_quote")
        ],
        key=lambda x: (-x["happy_pct"], x["frustration_pct"]),
    )[:5]

    used_models = sorted({str(r.get("model_used")) for r in rows if r.get("model_used") and not r.get("used_fallback")})
    resolved_model_used = ", ".join(used_models) if used_models else (model_name or "heuristic_fallback")

    result = {
        "schema_version": 1,
        "dashboard_id": dashboard["id"],
        "dashboard_name": dashboard["name"],
        "research_topic": dashboard.get("research_topic") or "",
        "tone_mode": dashboard.get("tone_mode") or "candid_unfiltered",
        "cohort_meta": {
            "matched_n": len(target_personas),
            "responded_n": len(rows),
            "target_agent_ids": target_ids,
            "target_selector": sel.model_dump(),
            "target_summary_vi": describe_target_selector_vi(sel, target_personas),
            "zero_mutation_verified_all": all(r.get("zero_mutation_verified", False) for r in rows),
            "model_used": resolved_model_used,
            "llm_role": llm_role,
            "generated_at": _utcnow_iso(),
        },
        "overall_kpis": {
            "happy_pct_mean": round(statistics.mean([r["overall_happy_pct"] for r in rows]), 1) if rows else None,
            "frustration_pct_mean": round(statistics.mean([r["overall_frustration_pct"] for r in rows]), 1) if rows else None,
            "negative_personas_count": sum(1 for r in rows if r.get("overall_sentiment") == "negative"),
            "positive_personas_count": sum(1 for r in rows if r.get("overall_sentiment") == "positive"),
            "mixed_personas_count": sum(1 for r in rows if r.get("overall_sentiment") == "mixed"),
        },
        "category_breakdown": category_breakdown,
        "question_summaries": question_summaries,
        "notable_quotes": {
            "most_frustrated": most_frustrated,
            "most_satisfied": most_satisfied,
        },
        "persona_matrix": rows,
        "live_activity_sentiments": {
            "total_pulses": live_activity.get("total_pulses", 0),
            "categories": live_activity.get("categories", []),
        },
    }

    out_dir = run_dir / "research_dashboards"
    out_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        out_dir / f"{dashboard['id']}.json",
        json.dumps(result, ensure_ascii=False, indent=2),
    )
    return result


def load_saved_dashboard_result(run_dir: Path, dashboard_id: str) -> dict[str, Any] | None:
    path = run_dir / "research_dashboards" / f"{dashboard_id}.json"
    if not path.is_file():
        return None
    return _safe_json_loads(path.read_text(encoding="utf-8", errors="replace"), None)


def render_research_dashboard_csv(result: dict[str, Any]) -> str:
    """Xuất CSV chuẩn UTF-8 BOM từ kết quả 1 bộ Research Dashboard."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "dashboard_id",
            "dashboard_name",
            "agent_id",
            "full_name",
            "role_code",
            "department",
            "overall_happy_pct",
            "overall_frustration_pct",
            "overall_sentiment",
            "question_id",
            "category_key",
            "score",
            "q_happy_pct",
            "q_frustration_pct",
            "q_sentiment",
            "candid_thought",
            "cited_evidence",
            "zero_mutation_verified",
        ]
    )
    did = result.get("dashboard_id", "")
    dname = result.get("dashboard_name", "")
    for row in result.get("persona_matrix") or []:
        answers = row.get("answers") or [{}]
        for ans in answers:
            writer.writerow(
                [
                    did,
                    dname,
                    row.get("agent_id"),
                    row.get("full_name"),
                    row.get("role_code"),
                    row.get("department"),
                    row.get("overall_happy_pct"),
                    row.get("overall_frustration_pct"),
                    row.get("overall_sentiment"),
                    ans.get("question_id", ""),
                    ans.get("category_key", ""),
                    ans.get("score", ""),
                    ans.get("happy_pct", ""),
                    ans.get("frustration_pct", ""),
                    ans.get("sentiment_label", ""),
                    ans.get("candid_thought", row.get("headline_quote", "")),
                    "; ".join(ans.get("cited_evidence") or []),
                    row.get("zero_mutation_verified"),
                ]
            )
    return "\ufeff" + buf.getvalue()


def extract_persona_dashboard_highlights(run_dir: Path, agent_id: int) -> list[dict[str, Any]]:
    """Đọc toàn bộ kết quả Research Dashboards đã chạy cho riêng `agent_id` (0-byte read-only)."""
    rdir = run_dir / "research_dashboards"
    if not rdir.is_dir():
        return []
    highlights: list[dict[str, Any]] = []
    for fpath in sorted(rdir.glob("*.json")):
        data = _safe_json_loads(fpath.read_text(encoding="utf-8", errors="replace"), None)
        if not isinstance(data, dict):
            continue
        row = next(
            (r for r in (data.get("persona_matrix") or []) if isinstance(r, dict) and r.get("agent_id") == agent_id),
            None,
        )
        if row is not None:
            highlights.append(
                {
                    "dashboard_id": data.get("dashboard_id"),
                    "dashboard_name": data.get("dashboard_name"),
                    "research_topic": data.get("research_topic"),
                    "generated_at": (data.get("cohort_meta") or {}).get("generated_at"),
                    "overall_happy_pct": row.get("overall_happy_pct"),
                    "overall_frustration_pct": row.get("overall_frustration_pct"),
                    "overall_sentiment": row.get("overall_sentiment"),
                    "headline_quote": row.get("headline_quote"),
                    "answers": row.get("answers") or [],
                }
            )
    return highlights
