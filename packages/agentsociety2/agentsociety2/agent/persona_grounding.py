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


def anonymize_interview_text(raw_text: str) -> tuple[str, dict[str, int]]:
    """Phi danh hóa dữ liệu nhạy cảm (SĐT, email, CCCD/CMND) theo INV-H07."""
    text = str(raw_text or "")
    counts = {"phone": 0, "email": 0, "id_number": 0}

    def _sub_email(_m: re.Match[str]) -> str:
        counts["email"] += 1
        return "[ĐÃ_ẨN_EMAIL]"

    def _sub_phone(_m: re.Match[str]) -> str:
        counts["phone"] += 1
        return "[ĐÃ_ẨN_SĐT]"

    def _sub_id(_m: re.Match[str]) -> str:
        counts["id_number"] += 1
        return "[ĐÃ_ẨN_CCCD]"

    text = _EMAIL_RE.sub(_sub_email, text)
    text = _PHONE_RE.sub(_sub_phone, text)
    text = _CCCD_RE.sub(_sub_id, text)
    return text.strip(), counts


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
        redacted_text, redaction_counts = anonymize_interview_text(raw_txt)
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
