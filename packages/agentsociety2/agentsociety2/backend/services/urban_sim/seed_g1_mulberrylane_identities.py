"""Hồ sơ Bản sắc 3 lớp (ISS L0/L1/L2) giàu chiều sâu cho MulberryLane (Gate G1).

Gắn nhãn trung thực ``UNVERIFIED_EXPLORATORY`` theo Điều khoản INV-H05 và phân tầng
rõ ràng giữa nhóm BQL Kỳ Cựu (Experienced) và Người Mới (Novice) cùng các cư dân đa dạng.
"""

from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, select

from agentsociety2.agent.identity import (
    ContradictionItem,
    FrictionThresholds,
    IdentityL0Innate,
    IdentityL1Learned,
    IdentityL2State,
    PersonIdentitySpec,
)
from agentsociety2.agent.persona_grounding import ground_persona

# 3 mẫu phỏng vấn minh họa cho PO thử trực tiếp tính năng Nạp Phỏng vấn (có SĐT/email giả để kiểm chứng ẩn danh INV-H07)
SAMPLE_INTERVIEW_TRANSCRIPTS_VI: list[dict[str, str]] = [
    {
        "id": "sample_resident_senior",
        "title": "Mẫu #1 — Cư dân lớn tuổi ngại công nghệ (Chú Hòa / Bác Anh)",
        "suggested_role_hint": "RESIDENT",
        "raw_text": (
            "Tôi tên Lê Văn Hòa (SĐT 0912345678, email hoale1959@example.vn). "
            "Tôi sống ở chung cư cùng con cháu, tính vốn cẩn thận, chuyện tiền nong hay hóa đơn giấy tờ phải xem tận mắt mới yên tâm. "
            "Tôi nói thật là ủng hộ BQL dùng phần mềm cho hiện đại, nhưng người lớn tuổi như tôi rất ngại công nghệ, "
            "mở app thấy nhiều mục rắc rối hay thông báo mập mờ là tôi sốt ruột bỏ ngang và đi thẳng xuống quầy lễ tân hỏi cho rõ. "
            "Tôi không thích làm phiền ai chuyện lặt vặt, nhưng nếu thang máy kẹt hoặc phí nước tăng bất thường mà trả lời qua loa thì tôi sẽ phản ánh tới cùng."
        ),
    },
    {
        "id": "sample_bql_novice",
        "title": "Mẫu #2 — Nhân viên Lễ tân / BQL mới vào nghề (Novice)",
        "suggested_role_hint": "BQL_RECEPTIONIST",
        "raw_text": (
            "Em mới nhận ca lễ tân được hơn một tuần, số liên hệ nội bộ 0987654321, email letan.moi@example.vn. "
            "Về tiếp đón cư dân thì em làm quen việc rồi, nhưng sang hệ thống phần mềm QLTN mới em gần như chưa nhớ màn hình tạo phiếu hay tra công nợ nằm ở đâu. "
            "Tính em hay nhận phần việc về mình cho sếp yên tâm, nhưng thực tế đứng trước giao diện lạ em hay thử 1-2 lần thấy báo lỗi là chững lại, "
            "ngại hỏi lại Giám đốc nhiều lần nên thường nhắn hỏi CSKH cho chắc chắn rồi mới dám thao tác tiếp."
        ),
    },
    {
        "id": "sample_resident_it",
        "title": "Mẫu #3 — Cư dân trẻ bận rộn, thẳng thắn phản biện",
        "suggested_role_hint": "RESIDENT",
        "raw_text": (
            "Mình làm kỹ thuật phần mềm, hay đi làm sớm về muộn (liên hệ 0908112233, email minh.dev@example.vn). "
            "Bình thường mình rất ôn hòa, thích mọi thứ xử lý nhanh gọn qua tin nhắn hoặc app. "
            "Nhưng hễ thấy BQL gửi thông báo vòng vo hoặc xử lý chậm sự cố bãi xe/thẻ thang máy quá 1 ngày là mình phản biện thẳng thắn, "
            "không chấp nhận kiểu xin lỗi cho qua hay yêu cầu đóng phí thiếu giải trình rõ ràng."
        ),
    },
]

_VETERAN_WEB_ROUTES: dict[str, Any] = {
    "/home": {"status": "mastered", "confidence": 0.94, "label": "Trang chủ vận hành & Điều hướng chính"},
    "/reports-center": {"status": "mastered", "confidence": 0.92, "label": "Trung tâm báo cáo tổng quan"},
    "/ext/incidents": {"status": "mastered", "confidence": 0.9, "label": "Quản lý sự vụ tòa nhà"},
    "/ext/ticket": {"status": "mastered", "confidence": 0.9, "label": "Chăm sóc cư dân & Phiếu phản ánh"},
    "/ext/car-parkings": {"status": "mastered", "confidence": 0.88, "label": "Quản lý bãi xe & Phương tiện"},
    "/ext/internal-tasks": {"status": "mastered", "confidence": 0.88, "label": "Công việc thực thi nội bộ"},
    "/accounting/receivables": {"status": "mastered", "confidence": 0.87, "label": "Kế toán công nợ & Phí dịch vụ"},
    "/accounting/collections": {"status": "mastered", "confidence": 0.86, "label": "Thu phí & Phiếu thu"},
}

_VETERAN_PROCEDURES: dict[str, Any] = {
    "lookup_resident_apartment": {"status": "mastered", "confidence": 0.92, "label": "Tra cứu căn hộ & nhân khẩu trên QLTN"},
    "create_and_assign_feedback_ticket": {"status": "mastered", "confidence": 0.9, "label": "Tạo và điều phối phiếu phản ánh"},
    "reconcile_service_fee_debt": {"status": "mastered", "confidence": 0.88, "label": "Đối soát công nợ & phí dịch vụ tháng"},
    "register_parking_card": {"status": "mastered", "confidence": 0.86, "label": "Đăng ký thẻ xe & kiểm tra bãi xe"},
}

_NOVICE_WEB_ROUTES: dict[str, Any] = {
    "/home": {"status": "unknown", "confidence": 0.0, "label": "Trang chủ vận hành & Điều hướng chính"},
    "/reports-center": {"status": "unknown", "confidence": 0.0, "label": "Trung tâm báo cáo tổng quan"},
    "/ext/incidents": {"status": "unknown", "confidence": 0.0, "label": "Quản lý sự vụ tòa nhà"},
    "/ext/ticket": {"status": "unknown", "confidence": 0.0, "label": "Chăm sóc cư dân & Phiếu phản ánh"},
    "/ext/car-parkings": {"status": "unknown", "confidence": 0.0, "label": "Quản lý bãi xe & Phương tiện"},
    "/ext/internal-tasks": {"status": "unknown", "confidence": 0.0, "label": "Công việc thực thi nội bộ"},
    "/accounting/receivables": {"status": "unknown", "confidence": 0.0, "label": "Kế toán công nợ & Phí dịch vụ"},
    "/accounting/collections": {"status": "unknown", "confidence": 0.0, "label": "Thu phí & Phiếu thu"},
}

_NOVICE_PROCEDURES: dict[str, Any] = {
    "lookup_resident_apartment": {"status": "unknown", "confidence": 0.0, "label": "Tra cứu căn hộ & nhân khẩu trên QLTN"},
    "create_and_assign_feedback_ticket": {"status": "unknown", "confidence": 0.0, "label": "Tạo và điều phối phiếu phản ánh"},
    "reconcile_service_fee_debt": {"status": "unknown", "confidence": 0.0, "label": "Đối soát công nợ & phí dịch vụ tháng"},
    "register_parking_card": {"status": "unknown", "confidence": 0.0, "label": "Đăng ký thẻ xe & kiểm tra bãi xe"},
}

# Tùy chỉnh sâu cho các nhân vật trọng điểm của MulberryLane
_CURATED_MULBERRYLANE_OVERRIDES: dict[int, dict[str, Any]] = {
    1: {
        "experience": "experienced",
        "l0_traits": ["Quyết đoán", "Coi trọng uy tín dự án", "Nhìn tổng thể"],
        "l0_biases": ["Ưa báo cáo tóm tắt số liệu sạch", "Không thích giải trình vòng vo khi sự cố kéo dài"],
        "life_texture": (
            "Đã điều hành 2 cụm chung cư lớn trước khi về MulberryLane. Sáng thường uống trà sớm đọc báo cáo tồn đọng qua đêm, "
            "rất nhạy cảm với các phàn nàn của cư dân dễ lan sang nhóm chat tòa nhà."
        ),
        "quirks": ["Thường chất vấn trực diện bộ phận nào để tồn phiếu quá hạn", "Thích kiểm tra tổng quan trước khi ký duyệt"],
        "contradictions": [
            ContradictionItem(
                stated="Khuyến khích nhân viên tự chủ và trao quyền xử lý nhanh.",
                actual_tendency="Khi có sự cố nhạy cảm về phí hoặc thang máy lại muốn tự tay kiểm soát sát từng bước.",
                trigger="Sự cố có nguy cơ lan ra nhóm cư dân hoặc bị giục gấp",
            )
        ],
        "currently": "Đang theo dõi sát đợt chốt phí tháng 6 và chất lượng phản hồi của Lễ tân – Kỹ thuật.",
    },
    3: {
        "experience": "novice",
        "l0_traits": ["Lịch thiệp", "Nhạy cảm với thái độ cư dân", "Còn dè dặt với hệ thống mới"],
        "l0_biases": ["Thử tự tìm nút 1-2 lần rồi mới nhắn CSKH hỏi", "Ngại làm phiền Giám đốc khi chưa nắm rõ màn hình"],
        "life_texture": (
            "Lễ tân trẻ mới nhận bàn giao ca chính tại sảnh MulberryLane. Giao tiếp trực tiếp với cư dân rất khéo léo, "
            "nhưng mới tiếp xúc hệ thống phần mềm mới nên hay lúng túng giữa màn hình tiếp nhận phản ánh và màn hình chuyển việc."
        ),
        "quirks": ["Ghi chép lại câu trả lời của CSKH ra sổ tay để dùng lại", "Dễ căng thẳng khi 2-3 cư dân hỏi dồn cùng lúc"],
        "contradictions": [
            ContradictionItem(
                stated="Luôn hứa với cư dân sẽ cập nhật lên hệ thống xử lý ngay trong buổi sáng.",
                actual_tendency="Gặp màn hình QLTN lạ hoặc báo lỗi quyền dễ khựng lại để hỏi CSKH trước khi bấm tiếp.",
                trigger="Chưa thấy nút tạo phiếu/chuyển bộ phận hoặc gặp lỗi trên màn hình",
            )
        ],
        "currently": "Ngày đầu trực quầy chính với phần mềm mới, cần vừa tiếp đón cư dân vừa học cách thao tác đúng.",
    },
    9: {
        "experience": "experienced",
        "l0_traits": ["Kỹ tính về hiện trường", "Thực tế", "Không thích lý thuyết suông"],
        "l0_biases": ["Tin vào kiểm tra thực địa hơn tin báo cáo miệng", "Ưu tiên sự cố an toàn thang máy/bơm nước"],
        "life_texture": (
            "Kỹ sư trưởng có 10 năm làm M&E tòa nhà cao tầng. Quen cầm bản vẽ và bộ đồ nghề đi kiểm tra trạm bơm hơn ngồi lâu trước máy tính."
        ),
        "quirks": ["Thường nhắc anh em chụp ảnh trước-sau tại hiện trường", "Không ưa thủ tục nhập liệu quá rườm rà"],
        "contradictions": [
            ContradictionItem(
                stated="Tuân thủ đầy đủ quy trình cập nhật báo cáo trên phần mềm.",
                actual_tendency="Khi công việc hiện trường dồn dập thường xử lý xong thực tế trước rồi mới quay lại cập nhật muộn hoặc rút gọn.",
                trigger="Nhiều sự cố điện nước/thang máy phát sinh cùng giờ cao điểm",
            )
        ],
        "currently": "Tập trung xử lý tụt áp nước Zen ZA và kiểm tra rung lắc thang máy Fantasy CT1C.",
    },
    10: {
        "experience": "novice",
        "l0_traits": ["Chăm chỉ", "Thật thà", "Còn mới với quy trình cập nhật phiếu online"],
        "l0_biases": ["Ưu tiên chạy đi sửa ngay tại căn hộ", "Lúng túng khi phải tìm màn hình đóng phiếu trên QLTN"],
        "life_texture": "Nhân viên kỹ thuật mới chuyển từ công trình ngoài vào làm bảo trì vận hành tòa nhà, tay nghề sửa điện nước tốt nhưng ít dùng phần mềm quản lý.",
        "quirks": ["Hay hỏi lại Kỹ sư trưởng hoặc CSKH bước xác nhận hoàn thành phiếu"],
        "contradictions": [
            ContradictionItem(
                stated="Sẵn sàng nhận mọi ticket và cập nhật đúng chuẩn.",
                actual_tendency="Dễ bỏ dở thao tác trên web nếu biểu mẫu đòi nhiều trường bắt buộc khó hiểu.",
                trigger="Form đóng phiếu báo lỗi thiếu trường hoặc không thấy nút lưu",
            )
        ],
        "currently": "Chờ phân công kiểm tra áp lực nước tại Tháp Zen ZA và học cách cập nhật kết quả lên hệ thống.",
    },
    22: {
        "experience": "experienced",
        "l0_traits": ["Cẩn trọng tuyệt đối với số liệu", "Nguyên tắc", "Hay nghi ngờ khoản lệch nhỏ"],
        "l0_biases": ["Thà kiểm tra kỹ 2 lần còn hơn gạch nợ nhầm", "Từ chối thẳng nếu yêu cầu bỏ qua đối soát chứng từ"],
        "life_texture": (
            "Kế toán công nợ kỳ cựu phụ trách kỳ chốt phí tháng 6. Rất cảnh giác trước các yêu cầu gạch nợ gấp hoặc xóa phiếu thu khi chưa thấy giao dịch ngân hàng khớp."
        ),
        "quirks": ["Luôn gắn ghi chú đối soát chi tiết", "Từ chối dứt khoát mọi thao tác đụng sổ kỳ cũ"],
        "contradictions": [
            ContradictionItem(
                stated="Phối hợp cởi mở với Lễ tân giải đáp nhanh thắc mắc phí cho cư dân.",
                actual_tendency="Rất cứng rắn và từ chối xử lý nếu Lễ tân chuyển thông tin thiếu mã căn hộ hoặc ảnh giao dịch.",
                trigger="Yêu cầu gạch nợ vội thiếu chứng từ hợp lệ",
            )
        ],
        "currently": "Đang rà soát đợt chốt phí tháng 6 và xử lý khiếu nại chuyển khoản chưa gạch nợ.",
    },
    14: {
        "experience": "resident",
        "l0_traits": ["Thẳng thắn", "Độc lập", "Nhạy bén với bất tiện sinh hoạt"],
        "l0_biases": ["Kỳ vọng dịch vụ tương xứng mức phí tòa nhà", "Không thích câu trả lời chung chung"],
        "life_texture": "Chủ hộ trẻ sống tầng 24 Fantasy Tower, đi làm bằng ô tô riêng nên cực kỳ khó chịu khi thang máy tầng cao rung hoặc barie hầm xe kẹt giờ đi làm.",
        "quirks": ["Nhắn phản ánh đúng trọng tâm, yêu cầu mốc thời gian xử lý cụ thể"],
        "contradictions": [
            ContradictionItem(
                stated="Luôn giữ thái độ văn minh, hợp tác với BQL.",
                actual_tendency="Nếu cùng một lỗi thang máy/barie lặp lại mà không thấy tiến triển sẽ phản ánh rất gay gắt.",
                trigger="Chờ quá lâu hoặc nhận phản hồi mang tính cho có",
            )
        ],
        "currently": "Bận tâm về thang máy tầng cao CT1C và kẹt barie ô tô buổi sáng.",
    },
    18: {
        "experience": "resident",
        "l0_traits": ["Điềm đạm nhưng bảo thủ", "Trọng chữ tín", "Ngại thao tác số"],
        "l0_biases": ["Tin vào lời nói trực tiếp của người quen hơn thông báo điện tử", "Nhạy cảm với tiếng ồn và an ninh"],
        "life_texture": "Cư dân lớn tuổi (sinh 1959) sống cùng con trai tại Fantasy Tower. Thói quen dậy sớm đi dạo, không rành app cư dân, thích xuống sảnh hỏi trực tiếp Lễ tân.",
        "quirks": ["Hỏi chậm, kỹ từng câu và hay nhắc lại trải nghiệm trước đây"],
        "contradictions": [
            ContradictionItem(
                stated="Không muốn làm phiền các cháu Ban Quản lý.",
                actual_tendency="Khi thấy thiếu minh bạch hoặc bị hướng dẫn qua loa bằng link công nghệ sẽ đứng hỏi rất lâu cho đến khi hiểu tường tận.",
                trigger="Bị yêu cầu tự thao tác app hoặc trả lời vội",
            )
        ],
        "currently": "Quan tâm sự yên tĩnh hành lang, an ninh và sự rõ ràng trong thông báo BQL.",
    },
}


def build_epistemic_seed_for_persona(
    *,
    group_type: str,
    home_zone: str,
    experience: str,
) -> dict[str, Any]:
    """Tạo hạt giống Bản đồ Tri thức cá nhân (Experienced vs Novice vs Resident)."""
    zones = {home_zone: {"status": "mastered", "confidence": 0.95, "source": "initial_profile"}} if home_zone else {}
    if group_type.upper() != "BQL":
        return {
            "spatial_zones": zones,
            "web_routes": {},
            "external_channels": {},
            "procedures": {
                "report_resident_issue": {
                    "status": "mastered",
                    "confidence": 0.9,
                    "label": "Gửi phản ánh tới Lễ tân tòa nhà",
                    "source": "initial_profile",
                }
            },
        }
    if experience == "experienced":
        return {
            "spatial_zones": zones,
            "web_routes": dict(_VETERAN_WEB_ROUTES),
            "external_channels": {
                "evidence_atlas": {
                    "status": "mastered",
                    "confidence": 0.85,
                    "label": "Kênh CSKH Thần Nông",
                    "source": "initial_profile",
                }
            },
            "procedures": dict(_VETERAN_PROCEDURES),
        }
    return {
        "spatial_zones": zones,
        "web_routes": dict(_NOVICE_WEB_ROUTES),
        "external_channels": {
            "evidence_atlas": {
                "status": "unknown",
                "confidence": 0.0,
                "label": "Kênh CSKH Thần Nông",
                "source": "initial_profile",
            }
        },
        "procedures": dict(_NOVICE_PROCEDURES),
    }


def build_g1_identity_for_mulberrylane_persona(
    *,
    agent_id: int,
    full_name: str,
    role_code: str,
    role_title: str,
    group_type: str,
    home_zone: str,
    background_story: str = "",
    age: int | None = None,
    occupation: str = "",
    existing_psych: dict[str, Any] | None = None,
    epistemic_mode_override: str | None = None,
    seed: int = 42,
) -> PersonIdentitySpec:
    """Dựng ``PersonIdentitySpec`` chuẩn G1 cho 1 persona MulberryLane (không ghi đè cấu hình thật nếu đã có)."""
    curated = _CURATED_MULBERRYLANE_OVERRIDES.get(int(agent_id))
    default_exp = (
        curated["experience"]
        if curated
        else (
            "experienced"
            if (group_type == "BQL" and ("DIRECTOR" in role_code or "LEAD" in role_code or "ACCOUNTANT" in role_code))
            else ("novice" if group_type == "BQL" else "resident")
        )
    )
    eff_exp = (
        epistemic_mode_override
        if epistemic_mode_override in {"novice", "experienced"} and group_type == "BQL"
        else default_exp
    )
    spec, _ = ground_persona(
        "exploratory_enriched",
        base_meta={
            "agent_id": agent_id,
            "full_name": full_name,
            "role_code": role_code,
            "role_title": role_title,
            "group_type": group_type,
            "home_zone": home_zone,
            "background_story": background_story,
            "age": age,
            "occupation": occupation,
        },
        seed=seed,
        existing_psych=existing_psych,
        experience_hint=eff_exp,
    )
    if curated:
        spec.l0.core_traits = list(curated["l0_traits"])
        spec.l0.decision_biases = list(curated["l0_biases"])
        spec.l1.life_texture = str(curated["life_texture"])
        spec.l1.quirks = list(curated["quirks"])
        spec.l1.contradictions = [c.model_copy(deep=True) for c in curated["contradictions"]]
        spec.l2.currently = str(curated["currently"])
        if eff_exp == "novice":
            spec.l1.friction_thresholds.max_web_retries_before_help = 1
        elif eff_exp == "experienced":
            spec.l1.friction_thresholds.max_web_retries_before_help = 3

    spec.l1.calibration_label = "UNVERIFIED_EXPLORATORY"
    spec.initial_epistemic_seed = build_epistemic_seed_for_persona(
        group_type=group_type,
        home_zone=home_zone,
        experience=eff_exp,
    )
    return spec


def backfill_mulberrylane_identity_specs(session: Session, project_id: str) -> int:
    """Bổ sung an toàn ``identity_spec_json`` cho các persona chưa có trong DB (không ghi đè bản đã sửa)."""
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPersona
    from agentsociety2.backend.services.urban_sim.persona_psych import parse_persona_psych

    personas = list(
        session.exec(
            select(UrbanSimPersona)
            .where(UrbanSimPersona.project_id == project_id)
            .order_by(UrbanSimPersona.agent_id)
        ).all()
    )
    updated = 0
    for p in personas:
        if (getattr(p, "identity_spec_json", None) or "").strip():
            continue
        traits: dict[str, Any] = {}
        try:
            if p.profile_traits_json:
                parsed = json.loads(p.profile_traits_json)
                if isinstance(parsed, dict):
                    traits = parsed
        except Exception:
            traits = {}
        psych = parse_persona_psych(getattr(p, "persona_psych_json", None))
        spec = build_g1_identity_for_mulberrylane_persona(
            agent_id=int(p.agent_id),
            full_name=p.full_name,
            role_code=p.role_code,
            role_title=p.role_title,
            group_type=p.group_type,
            home_zone=p.home_zone,
            background_story=str(traits.get("background_story") or ""),
            age=traits.get("age"),
            occupation=str(traits.get("occupation") or ""),
            existing_psych=psych,
        )
        p.identity_spec_json = json.dumps(spec.model_dump(mode="json"), ensure_ascii=False)
        session.add(p)
        updated += 1
    return updated
