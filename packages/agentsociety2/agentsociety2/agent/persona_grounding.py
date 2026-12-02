"""Rich Persona Grounding Pipeline (3 Modes — Gate G1, INV-H03/H05/H07).

Hỗ trợ 3 nguồn dựng Bản sắc 3 lớp ``PersonIdentitySpec``:
1. ``interview_import``: Chưng cất từ bản ghi phỏng vấn/khảo sát thực tế; BẮT BUỘC
   có ``consent_id`` và chạy bước phi danh hóa (SĐT, email, CCCD/CMND) trước khi lưu.
2. ``survey_anchored``: Neo vào phân phối/nhóm tuổi-vai trò khảo sát theo seed.
3. ``exploratory_enriched``: Làm giàu có kiểm soát đa dạng từ hồ sơ cơ sở.

Mọi chế độ đều giữ nhãn trung thực ``calibration_label = "UNVERIFIED_EXPLORATORY"``
cho tới khi vượt qua cổng hiệu chỉnh thực nghiệm ở Giai đoạn 4 (``INV-H05``).
"""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime
from typing import Any, Literal

from agentsociety2.agent.humanity_config import (
    PopulationTraitPrior,
    sample_behavioral_economics_traits,
)
from agentsociety2.agent.identity import (
    ContradictionItem,
    FrictionThresholds,
    IdentityL0Innate,
    IdentityL1Learned,
    IdentityL2State,
    PersonIdentitySpec,
)
from agentsociety2.backend.services.urban_sim.reproducibility import (
    derive_subsystem_seed,
)

GroundingMode = Literal["interview_import", "survey_anchored", "exploratory_enriched"]

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CCCD_RE = re.compile(r"(?<!\d)\d{9,12}(?!\d)")
_APARTMENT_RE = re.compile(r"\b(?:ZA|ZB|CT\d[A-Z]?|F|T\d)[-\s]?\d{2,4}[A-Z]?\d{0,2}\b")

GUIDED_INTERVIEW_MODULES_VI: list[dict[str, str]] = [
    {
        "key": "work_context",
        "title_vi": "1. Bối cảnh công việc / đời sống hàng ngày",
        "prompt_vi": "Một ngày làm việc hoặc sinh hoạt điển hình của anh/chị bắt đầu thế nào, những đầu việc nào chiếm nhiều tâm trí nhất?",
        "placeholder": "VD: Sáng 8h tôi thường rà phản ánh cư dân, nhưng hay bị cắt ngang vì sự cố nước và điện hành lang...",
    },
    {
        "key": "software_habits",
        "title_vi": "2. Thói quen & thái độ với phần mềm / công cụ số",
        "prompt_vi": "Khi phải dùng phần mềm QLTN hoặc ứng dụng cư dân mới, anh/chị thường tự mày mò hay hỏi đồng nghiệp/CSKH trước?",
        "placeholder": "VD: Tôi ngại thao tác nhiều bước, nếu đăng nhập hoặc tải trang quá 2 lần không ra là tôi nhắn thẳng Zalo/bộ đàm...",
    },
    {
        "key": "pain_triggers",
        "title_vi": "3. Điểm nóng gây bực bội, mất kiên nhẫn hoặc bỏ cuộc",
        "prompt_vi": "Điều gì trong quy trình hoặc phần mềm khiến anh/chị khó chịu nhất đến mức muốn bỏ qua để làm thủ công?",
        "placeholder": "VD: Nhắn CSKH mà chỉ nhận hướng dẫn chung chung trong khi cư dân đang đứng chờ ngoài sảnh...",
    },
    {
        "key": "conflict_style",
        "title_vi": "4. Cách ứng xử khi gặp xung đột, áp lực hoặc bị hối thúc",
        "prompt_vi": "Khi nhiều việc gấp dồn cùng lúc hoặc có yêu cầu trái quy trình, anh/chị thường nhượng bộ, trì hoãn hay từ chối thẳng?",
        "placeholder": "VD: Ban đầu tôi nói nhẹ nhàng, nhưng nếu thúc ép thiếu chứng từ thì tôi từ chối ký ngay...",
    },
    {
        "key": "trust_and_support",
        "title_vi": "5. Niềm tin với tổ chức, đồng nghiệp & kênh hỗ trợ",
        "prompt_vi": "Anh/chị tin tưởng ai nhất khi gặp sự cố khó, và điều gì làm anh/chị mất niềm tin vào thông báo/hỗ trợ?",
        "placeholder": "VD: Tôi tin anh Kỹ sư trưởng vì anh kiểm tra hiện trường thật; còn tin đồn nhóm chat cư dân thì tôi chỉ tin nửa chừng...",
    },
    {
        "key": "hypothetical_stance",
        "title_vi": "6. Phản ứng trước thay đổi quy trình / chính sách mới",
        "prompt_vi": "Nếu tòa nhà áp dụng quy trình phần mềm mới bắt buộc hoặc thay đổi biểu phí, thái độ thật của anh/chị sẽ thế nào?",
        "placeholder": "VD: Nếu thấy tiện hơn làm tay thì tôi ủng hộ ngay, còn nếu rườm rà hơn thì tôi sẽ phản đối trong cuộc họp giao ban...",
    },
]


def anonymize_interview_text(
    raw_text: str,
    *,
    scrub_apartment_codes: bool = False,
) -> tuple[str, dict[str, int]]:
    """Phi danh hóa dữ liệu nhạy cảm (SĐT, email, CCCD/CMND và tùy chọn mã căn hộ) theo INV-H07."""
    text = str(raw_text or "")
    counts = {"phone": 0, "email": 0, "id_number": 0, "apartment_code": 0}

    def _sub_email(_m: re.Match[str]) -> str:
        counts["email"] += 1
        return "[ĐÃ_ẨN_EMAIL]"

    def _sub_phone(_m: re.Match[str]) -> str:
        counts["phone"] += 1
        return "[ĐÃ_ẨN_SĐT]"

    def _sub_id(_m: re.Match[str]) -> str:
        counts["id_number"] += 1
        return "[ĐÃ_ẨN_CCCD]"

    def _sub_apt(_m: re.Match[str]) -> str:
        counts["apartment_code"] += 1
        return "[ĐÃ_ẨN_CĂN_HỘ]"

    text = _EMAIL_RE.sub(_sub_email, text)
    text = _PHONE_RE.sub(_sub_phone, text)
    text = _CCCD_RE.sub(_sub_id, text)
    if scrub_apartment_codes:
        text = _APARTMENT_RE.sub(_sub_apt, text)
    return text.strip(), counts


def compose_guided_interview_text(modules: dict[str, str]) -> tuple[str, int]:
    """Ghép 6 mô-đun phỏng vấn có cấu trúc thành văn bản chuẩn và đếm số mô-đun có nội dung."""
    parts: list[str] = []
    filled = 0
    for mod in GUIDED_INTERVIEW_MODULES_VI:
        key = mod["key"]
        val = str((modules or {}).get(key) or "").strip()
        if len(val) >= 5:
            filled += 1
            parts.append(f"[{mod['title_vi']}]: {val}")
    return "\n".join(parts), filled


def compute_grounding_quality_score(
    *,
    consent_id: str | None,
    redaction_counts: dict[str, int] | None,
    redacted_text: str = "",
    modules_filled: int = 0,
    total_modules: int = 6,
    has_behavior_logs: bool = False,
    has_holdout_answers: bool = False,
) -> dict[str, Any]:
    """Chấm điểm chất lượng đầu ra của 1 hồ sơ Grounding người thật (0..100) phục vụ kiểm chứng UI."""
    clean_consent = str(consent_id or "").strip()
    residual_pii = bool(
        _EMAIL_RE.search(redacted_text)
        or _PHONE_RE.search(redacted_text)
        or _CCCD_RE.search(redacted_text)
    )
    pii_ok = bool(clean_consent) and (not residual_pii)
    mod_ratio = min(1.0, max(0.0, float(modules_filled) / max(1, int(total_modules))))
    text_rich_ok = len(str(redacted_text or "").strip()) >= 120

    score = 0
    if pii_ok:
        score += 35
    score += int(round(35 * mod_ratio))
    if has_behavior_logs:
        score += 15
    elif text_rich_ok:
        score += 8
    if has_holdout_answers:
        score += 15

    grade = "HIGH" if score >= 80 else ("MEDIUM" if score >= 55 else "LOW")
    red = redaction_counts or {}
    total_redacted = sum(int(v or 0) for v in red.values())
    checks = [
        {
            "key": "consent_and_pii",
            "label_vi": "Đồng thuận (consent_id) & Sạch PII",
            "passed": pii_ok,
            "detail_vi": (
                f"Hợp lệ ({clean_consent}) · Đã che {total_redacted} trường PII, 0 PII tồn dư."
                if pii_ok
                else "Thiếu consent_id hoặc còn dấu vết PII chưa được ẩn."
            ),
        },
        {
            "key": "interview_depth",
            "label_vi": "Độ sâu Phỏng vấn 6 Mô-đun",
            "passed": modules_filled >= 4 or text_rich_ok,
            "detail_vi": f"Hoàn thiện {modules_filled}/{total_modules} mô-đun ({len(redacted_text)} ký tự).",
        },
        {
            "key": "observed_behavior_log",
            "label_vi": "Neo Nhật ký Thao tác Thật (GUM)",
            "passed": bool(has_behavior_logs),
            "detail_vi": (
                "Đã trích xuất ngưỡng ma sát & độ quen màn hình từ log thao tác thật."
                if has_behavior_logs
                else "Chưa nạp log thao tác thực tế (đang ước lượng từ lời kể phỏng vấn)."
            ),
        },
        {
            "key": "holdout_split",
            "label_vi": "Tách Đáp án Holdout Kiểm định Mù",
            "passed": bool(has_holdout_answers),
            "detail_vi": (
                "Có đáp án Holdout tách rời để chấm TVD sau mô phỏng."
                if has_holdout_answers
                else "Chưa đính kèm đáp án Holdout kiểm định mù."
            ),
        },
    ]
    return {
        "score_0_100": min(100, score),
        "grade": grade,
        "pii_residual_detected": residual_pii,
        "modules_filled": int(modules_filled),
        "total_modules": int(total_modules),
        "checks": checks,
    }


def extract_observed_behavior_profile(
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Trích xuất hồ sơ hành vi từ nhật ký thao tác phần mềm thật (Observed Computer-Use Log — GUM-style)."""
    clean_events = [e for e in (events or []) if isinstance(e, dict)]
    if not clean_events:
        return {
            "total_events": 0,
            "error_rate": 0.0,
            "observed_abandon_rate": 0.0,
            "observed_retry_tolerance": 2,
            "preferred_channel": "web",
            "known_screens": [],
            "struggling_screens": [],
            "recommended_friction_thresholds": {
                "max_web_retries_before_help": 2,
                "stress_abandon_threshold": 0.72,
            },
            "derived_quirks_vi": [],
        }

    total = len(clean_events)
    err_cnt = 0
    abandon_cnt = 0
    channel_counts: dict[str, int] = {}
    screen_stats: dict[str, dict[str, int]] = {}
    consecutive_fails: list[int] = []
    cur_streak = 0

    for ev in clean_events:
        ok = bool(ev.get("ok", True))
        abandoned = bool(ev.get("abandoned", False))
        ch = str(ev.get("channel") or "web").strip().lower() or "web"
        channel_counts[ch] = channel_counts.get(ch, 0) + 1
        scr = str(ev.get("screen") or ev.get("route") or "").strip()
        if scr:
            st = screen_stats.setdefault(scr, {"ok": 0, "fail": 0})
            if ok:
                st["ok"] += 1
            else:
                st["fail"] += 1
        if not ok:
            err_cnt += 1
            cur_streak += 1
        else:
            if cur_streak > 0:
                consecutive_fails.append(cur_streak)
                cur_streak = 0
        if abandoned:
            abandon_cnt += 1
            if cur_streak > 0:
                consecutive_fails.append(cur_streak)
                cur_streak = 0
    if cur_streak > 0:
        consecutive_fails.append(cur_streak)

    error_rate = round(err_cnt / total, 3)
    abandon_rate = round(abandon_cnt / total, 3)
    retry_tol = max(1, min(5, int(round(sum(consecutive_fails) / len(consecutive_fails))))) if consecutive_fails else 2
    preferred_channel = max(channel_counts.items(), key=lambda kv: kv[1])[0] if channel_counts else "web"

    known_screens = sorted(
        scr for scr, st in screen_stats.items() if st["ok"] >= 1 and st["ok"] >= st["fail"]
    )
    struggling_screens = sorted(
        scr for scr, st in screen_stats.items() if st["fail"] >= 1 and st["fail"] > st["ok"]
    )

    stress_abandon = round(max(0.42, min(0.88, 0.82 - abandon_rate * 0.45 - error_rate * 0.15)), 2)
    quirks: list[str] = []
    if struggling_screens:
        quirks.append(
            f"Thường vấp lỗi hoặc chuyển kênh sau ~{retry_tol} lần thử tại màn hình {', '.join(struggling_screens[:3])} (tỷ lệ lỗi {error_rate*100:.0f}%)."
        )
    if known_screens:
        quirks.append(f"Thao tác thành thạo trên các màn hình: {', '.join(known_screens[:4])}.")
    if preferred_channel in {"colleague", "support", "chat"}:
        quirks.append(f"Có xu hướng chuyển sang kênh '{preferred_channel}' khi gặp vướng mắc thao tác.")

    return {
        "total_events": total,
        "error_rate": error_rate,
        "observed_abandon_rate": abandon_rate,
        "observed_retry_tolerance": retry_tol,
        "preferred_channel": preferred_channel,
        "known_screens": known_screens,
        "struggling_screens": struggling_screens,
        "recommended_friction_thresholds": {
            "max_web_retries_before_help": retry_tol,
            "stress_abandon_threshold": stress_abandon,
        },
        "derived_quirks_vi": quirks,
    }


def apply_observed_behavior_to_identity_spec(
    spec: PersonIdentitySpec,
    behavior_profile: dict[str, Any],
) -> PersonIdentitySpec:
    """Cập nhật trực tiếp friction_thresholds, quirks và initial_epistemic_seed từ log thao tác thật."""
    rec_thr = behavior_profile.get("recommended_friction_thresholds") or {}
    if "max_web_retries_before_help" in rec_thr:
        spec.l1.friction_thresholds.max_web_retries_before_help = int(rec_thr["max_web_retries_before_help"])
    if "stress_abandon_threshold" in rec_thr:
        spec.l1.friction_thresholds.stress_abandon_threshold = float(rec_thr["stress_abandon_threshold"])
    for q in behavior_profile.get("derived_quirks_vi") or []:
        if q and q not in spec.l1.quirks:
            spec.l1.quirks.append(q)
    spec.l1.quirks = spec.l1.quirks[:6]
    seed_map = dict(spec.initial_epistemic_seed or {})
    tool_wf = dict(seed_map.get("tool_workflows") or {})
    for scr in behavior_profile.get("known_screens") or []:
        tool_wf[str(scr)] = {"status": "mastered", "confidence": 0.88}
    for scr in behavior_profile.get("struggling_screens") or []:
        tool_wf[str(scr)] = {"status": "unknown", "confidence": 0.25}
    if tool_wf:
        seed_map["tool_workflows"] = tool_wf
        spec.initial_epistemic_seed = seed_map
    return spec


_ARCHETYPE_POOL: dict[str, dict[str, Any]] = {
    "methodical_veteran": {
        "core_traits": ["Nguyên tắc", "Thận trọng với sai số", "Nhớ chi tiết từng quy trình"],
        "decision_biases": [
            "Ưu tiên quy trình đã kiểm chứng hơn cách làm tắt",
            "Kiểm tra chéo số liệu trước khi xác nhận",
        ],
        "quirks": [
            "Thói quen ghi chú lại từng bước đã bấm thành công",
            "Hay hỏi lại lý do khi thấy số liệu lệch dù nhỏ",
        ],
        "contradictions": [
            ContradictionItem(
                stated="Luôn nói sẵn sàng hỗ trợ linh hoạt cho nhanh việc cư dân.",
                actual_tendency="Rất ngại ký duyệt hoặc chốt số liệu nếu thiếu chứng từ rõ ràng.",
                trigger="Gặp yêu cầu làm gấp thiếu hồ sơ hoặc lỗi hệ thống chưa rõ nguyên nhân",
            ),
            ContradictionItem(
                stated="Tin rằng mình kiểm soát tốt áp lực công việc.",
                actual_tendency="Khi sự cố dồn dập dễ trở nên cộc lốc và soi lỗi rất gắt.",
                trigger="Stress vượt ngưỡng hoặc nhiều tin nhắn giục liên tiếp",
            ),
        ],
    },
    "eager_novice": {
        "core_traits": ["Nhiệt tình nhưng còn dè dặt", "Sợ làm sai quy trình", "Ham học hỏi"],
        "decision_biases": [
            "Thử tự tìm kiếm trước 1-2 lần để khỏi mang tiếng hay hỏi",
            "Khi thấy báo lỗi lạ lập tức chững lại và đi hỏi người hướng dẫn",
        ],
        "quirks": [
            "Thường đọc rất kỹ thông báo lỗi trên màn hình trước khi dám bấm tiếp",
            "Ghi chép lại lời dặn của đồng nghiệp kỳ cựu hoặc CSKH",
        ],
        "contradictions": [
            ContradictionItem(
                stated="Luôn nhận mình nắm việc nhanh và tự xoay sở được.",
                actual_tendency="Đứng trước màn hình nghiệp vụ chưa quen dễ ngập ngừng và phải hỏi CSKH/đồng nghiệp.",
                trigger="Mở phải phân hệ mới hoặc gặp lỗi quyền / thông báo lạ",
            ),
            ContradictionItem(
                stated="Thích giao tiếp cởi mở với mọi người.",
                actual_tendency="Ngại hỏi lại sếp trực tiếp quá nhiều lần vì sợ bị đánh giá thiếu kinh nghiệm.",
                trigger="Cùng một lỗi bị vướng quá 2 lần trong buổi",
            ),
        ],
    },
    "pragmatic_busy": {
        "core_traits": ["Thực dụng", "Ưa gọn gàng nhanh chóng", "Ít kiên nhẫn với thủ tục rườm rà"],
        "decision_biases": [
            "Chọn đường ngắn nhất giải quyết xong việc trong ngày",
            "Nếu phần mềm/quy trình rắc rối quá 2 bước sẽ bỏ qua hoặc chuyển sang nhắn trực tiếp",
        ],
        "quirks": [
            "Trả lời tin nhắn ngắn gọn, đi thẳng vào kết quả cần gì",
            "Dễ bỏ cuộc giữa chừng nếu thao tác phải chờ đợi lâu",
        ],
        "contradictions": [
            ContradictionItem(
                stated="Ủng hộ số hóa toàn bộ thủ tục trên ứng dụng.",
                actual_tendency="Gặp giao diện chậm hoặc nhiều bước xác nhận lại gọi điện/nhắn thẳng BQL đòi xử lý hộ.",
                trigger="Ứng dụng/biểu mẫu yêu cầu nhập quá nhiều trường hoặc lỗi bất ngờ",
            ),
        ],
    },
    "skeptical_senior": {
        "core_traits": ["Sống tình cảm nhưng đa nghi với công nghệ mới", "Coi trọng sự tôn trọng và lời giải thích rõ ràng"],
        "decision_biases": [
            "Tin lời hàng xóm quen và trao đổi mặt đối mặt hơn thông báo tự động",
            "Ưu tiên an toàn và minh bạch hóa đơn hơn tốc độ",
        ],
        "quirks": [
            "Hay kể lại bối cảnh sinh hoạt trước khi hỏi vào vấn đề chính",
            "Lưu giữ biên lai giấy hoặc hỏi lại lần hai cho chắc chắn",
        ],
        "contradictions": [
            ContradictionItem(
                stated="Không muốn làm phiền Ban Quản Lý những chuyện nhỏ.",
                actual_tendency="Khi thấy bất an về phí, tiếng ồn hay an ninh sẽ phản ánh rất dai dẳng đến khi nhận lời giải thích thỏa đáng.",
                trigger="Thông báo mập mờ hoặc trả lời qua loa thiếu chi tiết",
            ),
        ],
    },
    "community_connector": {
        "core_traits": ["Hoạt bát", "Hay để ý chuyện chung quanh", "Nhạy với dư luận cư dân"],
        "decision_biases": [
            "Hỏi thăm ý kiến hàng xóm/đồng nghiệp trước khi tin một thông báo mới",
            "Sẵn sàng phản biện thẳng nếu thấy quy định thiếu công bằng",
        ],
        "quirks": [
            "Hay tổng hợp lại nhiều bức xúc nhỏ thành góp ý chung",
            "Thường kiểm tra bảng tin và nhóm chat tòa nhà đầu ngày",
        ],
        "contradictions": [
            ContradictionItem(
                stated="Luôn giữ thái độ hòa nhã, xây dựng cộng đồng.",
                actual_tendency="Sẵn sàng từ chối thẳng hoặc lên tiếng gay gắt nếu thấy quyền lợi tập thể bị ảnh hưởng.",
                trigger="Yêu cầu vô lý, thiếu minh bạch hoặc chậm xử lý sự cố chung",
            ),
        ],
    },
}


def _select_archetype_key(
    base_meta: dict[str, Any],
    *,
    rng: random.Random,
    experience_hint: str = "auto",
) -> str:
    group_type = str(base_meta.get("group_type") or "RESIDENT").upper()
    role_code = str(base_meta.get("role_code") or "").upper()
    role_title = str(base_meta.get("role_title") or base_meta.get("role") or "").lower()
    age_raw = base_meta.get("age")
    try:
        age = int(age_raw) if age_raw is not None else 35
    except (TypeError, ValueError):
        age = 35

    if group_type == "BQL":
        if experience_hint == "novice" or "mới" in role_title or "thực tập" in role_title or "staff" in role_code.lower() and rng.random() < 0.45:
            return "eager_novice"
        if "director" in role_code.lower() or "lead" in role_code.lower() or "accountant" in role_code.lower():
            return rng.choice(["methodical_veteran", "pragmatic_busy"])
        return rng.choice(["methodical_veteran", "eager_novice", "pragmatic_busy"])

    if age >= 58:
        return "skeptical_senior"
    if age <= 34:
        return rng.choice(["pragmatic_busy", "community_connector"])
    return rng.choice(["community_connector", "pragmatic_busy", "skeptical_senior"])


def _extract_interview_cues(clean_text: str, base_meta: dict[str, Any]) -> PersonIdentitySpec:
    low = clean_text.lower()
    bf = {
        "openness": 0.52,
        "conscientiousness": 0.58,
        "extraversion": 0.5,
        "agreeableness": 0.54,
        "neuroticism": 0.48,
    }
    traits: list[str] = []
    biases: list[str] = []
    quirks: list[str] = []
    contradictions: list[ContradictionItem] = []

    if any(w in low for w in ("cẩn thận", "kỹ tính", "chi tiết", "kiểm tra", "nguyên tắc")):
        traits.append("Kỹ tính, thích kiểm chứng rõ ràng")
        bf["conscientiousness"] = 0.78
    if any(w in low for w in ("sốt ruột", "nhanh", "bận", "ngại chờ", "gấp")):
        traits.append("Thiếu kiên nhẫn khi phải chờ đợi")
        biases.append("Dễ bỏ qua thủ tục nhiều bước nếu không có phản hồi sớm")
        bf["neuroticism"] = 0.64
    if any(w in low for w in ("ngại công nghệ", "lớn tuổi", "khó dùng", "chưa quen", "mới vào")):
        traits.append("Chưa tự tin khi thao tác phần mềm mới")
        quirks.append("Thường hỏi người quen hoặc CSKH thay vì tự mày mò quá lâu")
        bf["openness"] = 0.42
    if any(w in low for w in ("từ chối", "thẳng thắn", "không đồng ý", "bức xúc")):
        traits.append("Thẳng thắn phản biện khi thấy bất hợp lý")
        bf["agreeableness"] = 0.36

    if not traits:
        traits = ["Thực tế", "Quan tâm sự rõ ràng trong giao tiếp"]
    if not biases:
        biases = ["Đưa quyết định dựa trên trải nghiệm gần nhất với hàng xóm/BQL"]
    if not quirks:
        quirks = ["Đọc kỹ phản hồi thực tế trước khi tin tưởng thay đổi mới"]

    # Rút mâu thuẫn nếu đoạn phỏng vấn có cấu trúc "tuy nhiên / nhưng / nói vậy chứ"
    if any(w in low for w in ("nhưng", "tuy nhiên", "mặc dù", "nói vậy")):
        contradictions.append(
            ContradictionItem(
                stated="Muốn phối hợp êm đẹp và xử lý nhanh theo quy định.",
                actual_tendency="Khi gặp rào cản thực tế như chờ lâu hoặc khó hiểu lại dễ phản ứng cứng hoặc tự xoay theo thói quen riêng.",
                trigger="Phát sinh bất tiện lặp lại từ hồ sơ/phần mềm",
            )
        )
    else:
        contradictions.append(
            ContradictionItem(
                stated="Thể hiện quan điểm chừng mực khi trao đổi ban đầu.",
                actual_tendency="Hành vi thực tế chịu tác động mạnh bởi mức độ thuận tiện và sự minh bạch ngay lúc đó.",
                trigger="Áp lực thời gian hoặc thông tin thiếu nhất quán",
            )
        )

    is_low_tech = any(w in low for w in ("ngại công nghệ", "mới", "chưa quen", "khó dùng"))
    thresholds = FrictionThresholds(
        max_web_retries_before_help=1 if is_low_tech else 2,
        stress_abandon_threshold=0.62 if bf["neuroticism"] >= 0.6 else 0.75,
        refusal_propensity=0.68 if bf["agreeableness"] <= 0.4 else 0.45,
        fatigue_disruption_threshold=0.72,
    )
    sentences = [s.strip() for s in re.split(r"[.!?\n]+", clean_text) if len(s.strip()) >= 12]
    currently = (
        f"Đang mang mối quan tâm trực tiếp: {sentences[0][:180]}."
        if sentences
        else "Bắt đầu ngày mới với góc nhìn phản ánh từ buổi phỏng vấn."
    )
    return PersonIdentitySpec(
        schema_version=1,
        l0=IdentityL0Innate(
            core_traits=traits[:5],
            decision_biases=biases[:4],
            big_five_anchor=bf,
        ),
        l1=IdentityL1Learned(
            life_texture=clean_text[:1800],
            quirks=quirks[:4],
            contradictions=contradictions,
            friction_thresholds=thresholds,
            grounding_mode="interview_import",
            calibration_label="UNVERIFIED_EXPLORATORY",
            anonymized=True,
        ),
        l2=IdentityL2State(
            day_index=1,
            sim_date="",
            currently=currently,
            daily_outlook="Hành xử bám sát trải nghiệm đời sống đã chia sẻ trong phỏng vấn.",
            active_concerns=[s[:120] for s in sentences[:2]],
            recent_impressions={},
            evidence_step_refs=[],
            updated_at=datetime.now(UTC).isoformat(),
        ),
    )


def ground_persona(
    mode: GroundingMode,
    *,
    base_meta: dict[str, Any],
    raw_interview_text: str | None = None,
    consent_id: str | None = None,
    survey_priors: dict[str, Any] | None = None,
    population_prior: PopulationTraitPrior | dict[str, Any] | None = None,
    seed: int = 42,
    existing_psych: dict[str, Any] | None = None,
    experience_hint: str = "auto",
    scrub_apartment_codes: bool = False,
) -> tuple[PersonIdentitySpec, dict[str, Any]]:
    """Tạo ``PersonIdentitySpec`` theo 1 trong 3 chế độ và trả kèm metadata kiểm toán."""
    agent_id = int(base_meta.get("agent_id", base_meta.get("id", 1)) or 1)
    full_name = str(base_meta.get("full_name") or base_meta.get("name") or f"Nhân vật #{agent_id}")
    role_title = str(base_meta.get("role_title") or base_meta.get("role") or "Thành viên")
    home_zone = str(base_meta.get("home_zone") or "")

    if mode == "interview_import":
        clean_consent = str(consent_id or "").strip()
        if not clean_consent:
            raise ValueError("Thiếu mã đồng thuận consent_id — bắt buộc theo Điều khoản INV-H07.")
        raw_txt = str(raw_interview_text or "").strip()
        if len(raw_txt) < 20:
            raise ValueError("Nội dung phỏng vấn quá ngắn (cần tối thiểu 20 ký tự).")
        redacted_text, redaction_counts = anonymize_interview_text(
            raw_txt, scrub_apartment_codes=scrub_apartment_codes
        )
        spec = _extract_interview_cues(redacted_text, base_meta)
        spec.l0.behavioral_economics = sample_behavioral_economics_traits(
            seed=seed,
            agent_id=agent_id,
            population_prior=population_prior,
            big_five=spec.l0.big_five_anchor,
        )
        spec.l1.consent_id = clean_consent
        spec.l1.anonymized = True
        spec.l1.grounding_mode = "interview_import"
        spec.l1.calibration_label = "UNVERIFIED_EXPLORATORY"
        if home_zone:
            spec.initial_epistemic_seed = {"spatial_zones": {home_zone: {"status": "mastered", "confidence": 0.95}}}
        return spec, {
            "mode": "interview_import",
            "consent_id": clean_consent,
            "anonymized": True,
            "redaction_counts": redaction_counts,
            "redacted_preview": redacted_text,
            "calibration_label": "UNVERIFIED_EXPLORATORY",
        }

    sub_seed = derive_subsystem_seed(int(seed), f"persona_grounding:{mode}", agent_id)
    rng = random.Random(sub_seed)
    arch_key = _select_archetype_key(base_meta, rng=rng, experience_hint=experience_hint)
    arch = _ARCHETYPE_POOL[arch_key]

    psych_bf = (
        dict(existing_psych.get("big_five") or {})
        if isinstance(existing_psych, dict)
        else {}
    )
    bf_anchor = {
        "openness": float(psych_bf.get("openness", round(rng.uniform(0.32, 0.82), 2))),
        "conscientiousness": float(psych_bf.get("conscientiousness", round(rng.uniform(0.38, 0.86), 2))),
        "extraversion": float(psych_bf.get("extraversion", round(rng.uniform(0.28, 0.85), 2))),
        "agreeableness": float(psych_bf.get("agreeableness", round(rng.uniform(0.30, 0.78), 2))),
        "neuroticism": float(psych_bf.get("neuroticism", round(rng.uniform(0.25, 0.76), 2))),
    }
    cap = (
        dict(existing_psych.get("capabilities") or {})
        if isinstance(existing_psych, dict)
        else {}
    )
    dig = float(cap.get("digital_literacy", 0.55))

    age_txt = f", {base_meta['age']} tuổi" if base_meta.get("age") else ""
    occ_txt = f" ({base_meta['occupation']})" if base_meta.get("occupation") else ""
    bg_story = str(base_meta.get("background_story") or "").strip()
    prior_note = ""
    if mode == "survey_anchored" and isinstance(survey_priors, dict) and survey_priors:
        prior_note = f" Nhóm khảo sát tham chiếu: {str(survey_priors.get('cohort_label') or 'Cư dân/BQL đô thị')}."

    life_texture = (
        f"{full_name} đảm nhiệm vai trò {role_title}{age_txt}{occ_txt} gắn bó sinh hoạt/công việc quanh khu vực {home_zone or 'trung tâm'}. "
        + (bg_story if bg_story else f"Thói quen làm việc chịu ảnh hưởng rõ bởi phong cách {arch['core_traits'][0].lower()} và trải nghiệm thực tế từng ngày.")
        + prior_note
    )

    refusal_base = round(max(0.25, min(0.88, 0.65 - 0.35 * bf_anchor["agreeableness"] + rng.uniform(-0.08, 0.12))), 2)
    stress_base = round(max(0.45, min(0.88, 0.85 - 0.25 * bf_anchor["neuroticism"])), 2)
    thresholds = FrictionThresholds(
        max_web_retries_before_help=1 if (arch_key == "eager_novice" or dig < 0.45) else (2 if dig < 0.75 else 3),
        stress_abandon_threshold=stress_base,
        refusal_propensity=refusal_base,
        fatigue_disruption_threshold=round(rng.uniform(0.66, 0.84), 2),
    )

    be_traits = sample_behavioral_economics_traits(
        seed=seed,
        agent_id=agent_id,
        population_prior=population_prior,
        big_five=bf_anchor,
    )

    spec = PersonIdentitySpec(
        schema_version=1,
        l0=IdentityL0Innate(
            core_traits=list(arch["core_traits"]),
            decision_biases=list(arch["decision_biases"]),
            big_five_anchor=bf_anchor,
            behavioral_economics=be_traits,
        ),
        l1=IdentityL1Learned(
            life_texture=life_texture[:2000],
            quirks=list(arch["quirks"]),
            contradictions=[c.model_copy(deep=True) for c in arch["contradictions"]],
            friction_thresholds=thresholds,
            grounding_mode=mode,
            calibration_label="UNVERIFIED_EXPLORATORY",
            consent_id=None,
            anonymized=False,
        ),
        l2=IdentityL2State(
            day_index=1,
            sim_date="",
            currently=(
                f"Bắt đầu ngày làm việc tại {home_zone or 'khu đô thị'} với tâm thế đặc trưng: {arch['core_traits'][0].lower()}."
            ),
            daily_outlook="Ưu tiên giải quyết các đầu việc sát thực tế nhưng giữ đúng ranh giới cá nhân.",
            active_concerns=[arch["contradictions"][0].trigger] if arch["contradictions"] else [],
            recent_impressions={},
            evidence_step_refs=[],
            updated_at=datetime.now(UTC).isoformat(),
        ),
    )
    return spec, {
        "mode": mode,
        "archetype": arch_key,
        "sub_seed": sub_seed,
        "calibration_label": "UNVERIFIED_EXPLORATORY",
    }
