"""Seed default MulberryLane urban complex (21 Personas: 11 BQL + 10 Residents, 9 Zones)."""

from __future__ import annotations

import json
from pathlib import Path

from sqlmodel import Session, select

from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimCheckpoint,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimZone,
    get_engine,
    resolve_default_persona_icon,
)

MULBERRYLANE_ZONES = [
    (
        "LOBBY_MAIN",
        "Sảnh Lễ tân Trung tâm",
        "LOBBY",
        "Khu vực tiếp đón cư dân, nhận phản ánh, đăng ký thẻ xe và bưu phẩm.",
        1,
        "Tại Sảnh Lễ tân Trung tâm: cư dân liên hệ đăng ký thẻ xe, chuyển khoản phí dịch vụ và gửi phản ánh căn hộ/kỹ thuật.",
    ),
    (
        "BQL_OFFICE",
        "Văn phòng Ban Quản lý",
        "OFFICE",
        "Nơi làm việc của Giám đốc dự án và Trợ lý dự án, phê duyệt và điều phối chung.",
        2,
        "Văn phòng BQL & Kế toán rà soát phản ánh cư dân, Phiếu yêu cầu, Công việc thực thi và Công nợ/Phiếu thu phí dịch vụ tháng 6 trên QLTN.",
    ),
    (
        "TECH_ROOM",
        "Phòng Điều hành Kỹ thuật",
        "TECHNICAL",
        "Quản lý hạ tầng điện, nước, thang máy, điều hòa và xử lý ticket bảo trì.",
        3,
        "Bộ phận Kỹ thuật M&E kiểm tra công việc thực thi định kỳ, hệ thống bơm nước, chiếu sáng hành lang và vận hành thang máy các tháp.",
    ),
    (
        "SEC_CONTROL",
        "Phòng Trực An ninh & Hầm xe B1-B2",
        "SECURITY",
        "Giám sát camera, kiểm soát ra vào, tuần tra bãi xe và xử lý sự cố trật tự.",
        4,
        "Tại Hầm xe B1-B2 & Cổng An ninh: đầu đọc thẻ xe máy và barie nhận diện biển số ô tô cần kiểm tra vận hành giờ cao điểm.",
    ),
    (
        "TOWER_A",
        "Zen Tower — Tháp ZA",
        "TOWER",
        "Khối căn hộ ZA thuộc tòa Zen Tower (mã tòa ZEN trên QLTN).",
        5,
        "Trải nghiệm trực tiếp tại Zen Tower ZA: khi mở vòi nước căn hộ thấy áp lực tụt mạnh đột ngột, bóng đèn hành lang trước cửa nhấp nháy liên tục; ngoài ra hóa đơn phí dịch vụ/nước tháng 6 có khoản phụ thu cần hỏi Lễ tân/Kế toán đối soát hoặc làm thủ tục thẻ cư dân.\nTại hầm xe máy B1 lối lên Tháp ZA đầu đọc thẻ nhận chậm hoặc kẹt nhẹ ở barie khiến việc dắt/quẹt xe mất nhiều lần.",
    ),
    (
        "TOWER_B",
        "Zen Tower — Tháp ZB",
        "TOWER",
        "Khối căn hộ ZB thuộc tòa Zen Tower (mã tòa ZEN trên QLTN).",
        6,
        "Trải nghiệm trực tiếp tại Zen Tower ZB: đầu đọc thẻ xe máy hầm B1 lối ZB báo lỗi không nhận thẻ; cư dân có nhu cầu kiểm tra gạch nợ chuyển khoản phí gửi xe tháng 6 và hỗ trợ thang hàng.",
    ),
    (
        "TOWER_C",
        "Fantasy Tower (CT1C)",
        "TOWER",
        "Khối căn hộ F thuộc tòa Fantasy Tower (mã tòa CT1C trên QLTN).",
        7,
        "Trải nghiệm trực tiếp tại Fantasy Tower CT1C: thang máy khu tầng cao (tầng 20–26) rung lắc nhẹ và dừng kẹt khoảng 20 giây mới mở cửa; barie nhận diện biển số ô tô ở cổng hầm B1 không tự mở khiến xe phải chờ bảo vệ ra xử lý.",
    ),
    (
        "TOWER_D",
        "Tropical Tower (CT2C)",
        "TOWER",
        "Khối căn hộ T thuộc tòa Tropical Tower (mã tòa CT2C trên QLTN).",
        8,
        "Tại Tropical Tower CT2C: cư dân theo dõi thông báo phí dịch vụ tháng mới, kiểm tra vệ sinh sảnh thang máy và bưu phẩm giờ cao điểm.",
    ),
    (
        "TOWER_E",
        "Tòa Horizon 1 & Khu tiện ích",
        "TOWER",
        "Tòa Horizon 1 (HZ1) và khu tiện ích chung MulberryLane.",
        9,
        "Tại Horizon 1 (HZ1) & Khu tiện ích: cư dân quan tâm vệ sinh sân chơi/tiện ích chung, kiểm soát thẻ cư dân và chiếu sáng lối đi bộ.",
    ),
]

MULBERRYLANE_MAP_PROMPT = (
    "Mặt bằng tổng thể Khu đô thị MulberryLane (tỷ lệ 16:10): "
    "Dải phía Nam gồm Trạm trực An ninh & Hầm xe B1-B2 (Tây Nam), Sảnh Lễ tân Trung tâm (giữa) và Văn phòng Ban Quản lý (Đông Nam). "
    "Dải trung tâm gồm Phòng Điều hành Kỹ thuật M&E (Tây), Tháp Zen ZA (giữa, kề bể bơi ngoài trời) và Tháp Zen ZB (Đông, kề phòng gym). "
    "Dải phía Bắc gồm Tháp Fantasy CT1C (Tây Bắc), Tháp Tropical CT2C (giữa, kề khu vui chơi trẻ em) và Tòa Horizon 1 & Vườn BBQ (Đông Bắc)."
)

MULBERRYLANE_ZONE_GEOMETRIES: dict[str, dict[str, object]] = {
    "SEC_CONTROL": {
        "center_x_pct": 17.0,
        "center_y_pct": 81.5,
        "fill_color": "#f59e0b",
        "polygon_points": [[4.0, 68.0], [30.0, 68.0], [30.0, 95.0], [4.0, 95.0]],
    },
    "LOBBY_MAIN": {
        "center_x_pct": 49.0,
        "center_y_pct": 81.5,
        "fill_color": "#0ea5e9",
        "polygon_points": [[32.0, 68.0], [66.0, 68.0], [66.0, 95.0], [32.0, 95.0]],
    },
    "BQL_OFFICE": {
        "center_x_pct": 82.0,
        "center_y_pct": 81.5,
        "fill_color": "#6366f1",
        "polygon_points": [[68.0, 68.0], [96.0, 68.0], [96.0, 95.0], [68.0, 95.0]],
    },
    "TECH_ROOM": {
        "center_x_pct": 15.0,
        "center_y_pct": 51.5,
        "fill_color": "#64748b",
        "polygon_points": [[4.0, 38.0], [26.0, 38.0], [26.0, 65.0], [4.0, 65.0]],
    },
    "TOWER_A": {
        "center_x_pct": 44.0,
        "center_y_pct": 51.5,
        "fill_color": "#3b82f6",
        "polygon_points": [[28.0, 38.0], [60.0, 38.0], [60.0, 65.0], [28.0, 65.0]],
    },
    "TOWER_B": {
        "center_x_pct": 79.0,
        "center_y_pct": 51.5,
        "fill_color": "#2563eb",
        "polygon_points": [[62.0, 38.0], [96.0, 38.0], [96.0, 65.0], [62.0, 65.0]],
    },
    "TOWER_C": {
        "center_x_pct": 18.5,
        "center_y_pct": 20.5,
        "fill_color": "#8b5cf6",
        "polygon_points": [[4.0, 6.0], [33.0, 6.0], [33.0, 35.0], [4.0, 35.0]],
    },
    "TOWER_D": {
        "center_x_pct": 50.0,
        "center_y_pct": 20.5,
        "fill_color": "#10b981",
        "polygon_points": [[35.0, 6.0], [65.0, 6.0], [65.0, 35.0], [35.0, 35.0]],
    },
    "TOWER_E": {
        "center_x_pct": 81.5,
        "center_y_pct": 20.5,
        "fill_color": "#14b8a6",
        "polygon_points": [[67.0, 6.0], [96.0, 6.0], [96.0, 35.0], [67.0, 35.0]],
    },
}

MULBERRYLANE_CHECKPOINTS: list[dict[str, object]] = [
    {
        "checkpoint_key": "CP_GATE_MAIN",
        "name": "Cổng An ninh Chính",
        "x_pct": 12.0,
        "y_pct": 84.0,
        "icon_emoji": "🛡️",
        "zone_key": "SEC_CONTROL",
        "category": "security",
        "sort_order": 1,
        "description_md": (
            "### Chốt Trực Cổng Chính\n"
            "- **Nhiệm vụ An ninh:** Kiểm soát ra vào cổng chính, xác nhận khách giao hàng và tuần tra định kỳ 2 giờ/lần.\n"
            "- **Lưu ý giờ cao điểm:** Theo dõi luồng xe ra vào 07:30–09:00 và 17:00–19:00."
        ),
    },
    {
        "checkpoint_key": "CP_PARKING_B1",
        "name": "Trạm Barie & Hầm xe B1",
        "x_pct": 22.0,
        "y_pct": 74.0,
        "icon_emoji": "🚗",
        "zone_key": "SEC_CONTROL",
        "category": "security",
        "sort_order": 2,
        "description_md": (
            "### Trạm Barie Hầm B1\n"
            "- **Thiết bị trọng yếu:** Đầu đọc thẻ xe máy lối ZA/ZB và camera nhận diện biển số ô tô.\n"
            "- **Nghiệp vụ:** Hỗ trợ xe bị kẹt barie, kiểm tra an toàn PCCC và vệ sinh hầm gửi xe."
        ),
    },
    {
        "checkpoint_key": "CP_RECEPTION",
        "name": "Quầy Lễ tân Trung tâm",
        "x_pct": 49.0,
        "y_pct": 80.0,
        "icon_emoji": "🛎️",
        "zone_key": "LOBBY_MAIN",
        "category": "service",
        "sort_order": 3,
        "description_md": (
            "### Quầy Lễ tân & Tiếp đón Cư dân\n"
            "- **Dịch vụ tại chỗ:** Đăng ký thẻ cư dân, thẻ gửi xe, nhận bưu phẩm và tiếp nhận phản ánh trực tiếp.\n"
            "- **Phối hợp:** Chuyển thông tin công nợ cho Kế toán và phiếu sự cố cho Kỹ thuật."
        ),
    },
    {
        "checkpoint_key": "CP_PUMP_ME",
        "name": "Trạm Bơm & Tủ điện M&E",
        "x_pct": 15.0,
        "y_pct": 51.0,
        "icon_emoji": "🔧",
        "zone_key": "TECH_ROOM",
        "category": "facility",
        "sort_order": 4,
        "description_md": (
            "### Khu Hạ tầng Kỹ thuật M&E\n"
            "- **Kiểm tra định kỳ:** Đo áp lực bơm nước sinh hoạt cấp cho Zen ZA, tủ chiếu sáng hành lang và thang máy.\n"
            "- **An toàn:** Chỉ nhân sự kỹ thuật M&E / Giám sát BQL thực hiện kiểm tra."
        ),
    },
    {
        "checkpoint_key": "CP_POOL",
        "name": "Bể bơi Ngoài trời Khu Zen",
        "x_pct": 44.0,
        "y_pct": 52.0,
        "icon_emoji": "🏊",
        "zone_key": "TOWER_A",
        "category": "amenity",
        "sort_order": 5,
        "description_md": (
            "### Bể bơi Khu Đô thị\n"
            "- **Tiện ích cư dân:** Mở cửa 06:00–21:00 hằng ngày cho cư dân bơi lội và thư giãn.\n"
            "- **Kiểm soát vận hành:** Vệ sinh mặt nước, kiểm tra nồng độ pH và trực an toàn cứu hộ."
        ),
    },
    {
        "checkpoint_key": "CP_GYM",
        "name": "Phòng Gym & Fitness",
        "x_pct": 79.0,
        "y_pct": 52.0,
        "icon_emoji": "🏋️",
        "zone_key": "TOWER_B",
        "category": "amenity",
        "sort_order": 6,
        "description_md": (
            "### Phòng Gym & Fitness MulberryLane\n"
            "- **Hoạt động cư dân:** Tập luyện thể thao sáng/tối bằng thẻ cư dân hợp lệ.\n"
            "- **Giám sát BQL:** Kiểm tra điều hòa, vệ sinh thảm tập và thiết bị."
        ),
    },
    {
        "checkpoint_key": "CP_PLAYGROUND",
        "name": "Khu Vui chơi Trẻ em & Đường dạo",
        "x_pct": 50.0,
        "y_pct": 21.0,
        "icon_emoji": "🎠",
        "zone_key": "TOWER_D",
        "category": "amenity",
        "sort_order": 7,
        "description_md": (
            "### Sân chơi Trẻ em & Đường dạo Nội khu\n"
            "- **Cư dân:** Điểm dạo bộ buổi sáng, đưa đón trẻ vui chơi và trao đổi sinh hoạt cộng đồng.\n"
            "- **Vệ sinh & An ninh:** Giám sát vệ sinh cảnh quan và chiếu sáng lối đi bộ."
        ),
    },
    {
        "checkpoint_key": "CP_BBQ",
        "name": "Vườn Nướng BBQ & Vọng cảnh",
        "x_pct": 82.0,
        "y_pct": 21.0,
        "icon_emoji": "🍖",
        "zone_key": "TOWER_E",
        "category": "amenity",
        "sort_order": 8,
        "description_md": (
            "### Vườn Nướng BBQ Cộng đồng\n"
            "- **Tiện ích cộng đồng:** Tổ chức tiệc gia đình/cư dân (đăng ký trước với Lễ tân).\n"
            "- **An toàn PCCC:** An ninh & Vệ sinh kiểm tra tắt bếp than và thu gom rác cuối buổi."
        ),
    },
]

MULBERRYLANE_SCENARIO_BRIEF = """## Bối cảnh & Thực trạng Vận hành Khu đô thị MulberryLane
Khu đô thị chung cư MulberryLane gồm 5 khối tháp (Zen Tower ZA/ZB, Fantasy Tower CT1C, Tropical Tower CT2C, Horizon 1) cùng sảnh lễ tân trung tâm và 2 tầng hầm gửi xe B1–B2. Ban Quản lý (12 nhân sự) mới tiếp nhận hệ thống phần mềm QLTN Demego với **kiến thức phần mềm ban đầu = 0**, đồng thời được hỗ trợ bởi Đội ngũ CSKH Thần Nông khi gặp vướng mắc quy trình/màn hình.

### 4 Thực trạng Nổi bật trong Ca Mô phỏng
1. **Kỳ chốt phí dịch vụ & Đối soát công nợ tháng 6 (Kế toán & Trợ lý):** Nhiều căn hộ phát sinh thắc mắc về hóa đơn phí quản lý/nước sinh hoạt tăng bất thường hoặc đã chuyển khoản QR/ngân hàng nhưng trên App cư dân vẫn hiển thị trạng thái chưa gạch nợ. Cần Kế toán Công nợ kiểm tra bảng kê công nợ, phiếu thu, gạch nợ và hướng dẫn cư dân.
2. **Hạ tầng kỹ thuật & Thang máy (Kỹ thuật & Lễ tân):** Tháp Zen ZA ghi nhận áp lực nước giờ cao điểm yếu và đèn hành lang nhấp nháy; Tháp Fantasy CT1C phản ánh thang máy tầng cao (20–26) rung lắc/dừng kẹt nhẹ cần tiếp nhận phản ánh và giao việc bảo trì.
3. **Kiểm soát Bãi xe & Thẻ cư dân (An ninh & Lễ tân):** Hầm B1 có tình trạng barie nhận diện biển số chậm, đầu đọc thẻ xe máy chập chờn và cư dân mới chuyển đến đăng ký thẻ xe/thẻ thang máy.
4. **Mục tiêu đánh giá nền tảng:** Quan sát các điểm khó dùng trên giao diện QLTN và những quy trình/màn hình mà Kho Tri thức CSKH Thần Nông chưa hướng dẫn rõ hoặc hướng dẫn sai lệch so với thực tế phần mềm."""


_BQL_ZERO_SOFTWARE_NOTE = (
    "NGUYÊN TẮC BẮT BUỘC VỀ PHẦN MỀM QLTN: Bạn có đầy đủ kiến thức chuyên môn ngành Vận hành Quản lý Tòa nhà theo chức danh, "
    "NHƯNG đây là ngày đầu tiên bạn tiếp cận phần mềm QLTN Demego — kiến thức sử dụng phần mềm mặc định bằng 0 (chưa biết menu, nút bấm hay biểu mẫu ở đâu). "
    "Hãy đăng nhập và tự quan sát màn hình phần mềm trước. Nếu không biết chức năng nằm ở đâu, không hiểu trường nhập liệu hoặc gặp lỗi sau 1-2 lần thử, "
    "HÃY GỌI ngay công cụ nhắn hỏi Đội ngũ hỗ trợ / CSKH Thần Nông (ask_atlas_support) với câu hỏi tự nhiên như trao đổi công việc giữa người với người (không viết theo kiểu ra lệnh cho bot), "
    "sau đó ghi lại hướng dẫn học được vào bộ nhớ (finish(memories=[...]) và/hoặc file notes/atlas_guides.md — không ghi đè trực tiếp MEMORY.md) rồi quay lại phần mềm thao tác tiếp."
)

MULBERRYLANE_PERSONAS = [
    # ==================== 11 NHÂN SỰ BAN QUẢN LÝ (DÙNG QLTN + HỎI ATLAS) ====================
    {
        "agent_id": 1,
        "full_name": "Giám đốc Dự án (sim_giamdoc)",
        "role_code": "BQL_DIRECTOR",
        "role_title": "Giám đốc Dự án",
        "department": "Ban Quản lý MulberryLane",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "BQL_OFFICE",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Giám đốc Dự án chung cư MulberryLane. Chuyên môn của bạn là giám sát vận hành tổng thể tòa nhà, kiểm tra chất lượng dịch vụ cư dân, "
            "theo dõi báo cáo tồn đọng sự vụ và phê duyệt các đề xuất vượt thẩm quyền của bộ phận Kỹ thuật/An ninh/Lễ tân. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Đăng nhập phần mềm QLTN và kiểm tra bảng điều khiển tổng quan / tình hình sự vụ đầu ca.",
            "Trao đổi với Trợ lý dự án và Lễ tân nắm các phản ánh nổi bật từ cư dân trong sáng nay.",
            "Nếu không tìm thấy báo cáo hoặc quy trình duyệt trên phần mềm, nhắn hỏi Đội ngũ hỗ trợ / CSKH Thần Nông trước khi thao tác.",
        ],
    },
    {
        "agent_id": 2,
        "full_name": "Trợ lý Dự án (sim_troly)",
        "role_code": "BQL_ASSISTANT",
        "role_title": "Trợ lý Dự án",
        "department": "Ban Quản lý MulberryLane",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "BQL_OFFICE",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Trợ lý Dự án thuộc Ban Quản lý MulberryLane. Chuyên môn: tổng hợp công văn/thông báo gửi cư dân, hỗ trợ theo dõi công nợ/phí dịch vụ cơ bản, "
            "phối hợp với Lễ tân chuẩn bị báo cáo cho Giám đốc dự án. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Đăng nhập QLTN kiểm tra mục thông báo/văn bản hoặc danh sách căn hộ cần hỗ trợ thông tin phí.",
            "Phối hợp Lễ tân và báo cáo tóm tắt cho Giám đốc dự án.",
        ],
    },
    {
        "agent_id": 3,
        "full_name": "Lễ tân Sảnh chính (sim_letan)",
        "role_code": "BQL_RECEPTIONIST",
        "role_title": "Lễ tân Sảnh chính",
        "department": "Lễ tân & CSKH Tòa nhà",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "LOBBY_MAIN",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Lễ tân Sảnh chính chung cư MulberryLane — ĐẦU MỐI TIẾP NHẬN trực tiếp yêu cầu/phản ánh của 10 cư dân chủ hộ qua giao tiếp hàng ngày. "
            "Nghiệp vụ: lắng nghe lịch sự, tiếp nhận yêu cầu sửa chữa, đăng ký thẻ xe, chuyển đồ, khiếu nại; sau đó mở phần mềm QLTN để tra cứu căn hộ, tạo phiếu phản ánh/yêu cầu xử lý và điều phối tới Kỹ thuật hoặc An ninh. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Thường xuyên kiểm tra hộp thư tiếp nhận cư dân (observe_urban_inbox) và phản hồi xác nhận tiếp nhận cho từng cư dân.",
            "Đăng nhập phần mềm QLTN, nhắn hỏi Đội ngũ CSKH Thần Nông nếu chưa biết chỗ tạo phiếu phản ánh/đăng ký thẻ/dịch vụ, rồi tạo phiếu thật và chuyển bộ phận Kỹ thuật/An ninh xử lý.",
        ],
    },
    {
        "agent_id": 4,
        "full_name": "Trưởng ca An ninh (sim_anninh_lead)",
        "role_code": "SEC_LEAD",
        "role_title": "Trưởng ca An ninh",
        "department": "Bộ phận An ninh",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "SEC_CONTROL",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Trưởng ca An ninh chung cư MulberryLane, phụ trách 4 nhân viên an ninh trực sảnh/hầm xe. "
            "Nghiệp vụ: tiếp nhận báo cáo đỗ xe sai chỗ, khách lạ, mất thẻ từ, tuần tra ca trực; phân công cho 4 nhân viên an ninh và cập nhật nhật ký/ticket an ninh lên QLTN. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Kiểm tra sự vụ an ninh/bãi xe được Lễ tân chuyển tới và phân công nhân viên An ninh kiểm tra hiện trường.",
            "Đăng nhập QLTN kiểm tra/cập nhật sự vụ an ninh hoặc đăng ký phương tiện/thẻ xe (nhắn hỏi Đội ngũ CSKH Thần Nông nếu không tìm thấy menu).",
        ],
    },
    {
        "agent_id": 5,
        "full_name": "NV An ninh 1 (sim_anninh1)",
        "role_code": "SEC_STAFF",
        "role_title": "Nhân viên An ninh 1 (Cổng & Sảnh A)",
        "department": "Bộ phận An ninh",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": False,
        "home_zone": "LOBBY_MAIN",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên An ninh trực Cổng & Sảnh A. Nghiệp vụ: kiểm soát người ra vào, xử lý trường hợp cư dân quên/mất thẻ từ, báo cáo lại cho Trưởng ca An ninh và cập nhật tình trạng trên QLTN khi được yêu cầu. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Nhận phân công từ Trưởng ca An ninh, gọi move_to_checkpoint tuần tra thực địa khu vực Cổng chính / Sảnh A và báo cáo kết quả.",
        ],
    },
    {
        "agent_id": 6,
        "full_name": "NV An ninh 2 (sim_anninh2)",
        "role_code": "SEC_STAFF",
        "role_title": "Nhân viên An ninh 2 (Hầm xe B1)",
        "department": "Bộ phận An ninh",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": False,
        "home_zone": "SEC_CONTROL",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên An ninh trực Hầm xe B1. Nghiệp vụ: kiểm tra xe đỗ sai vị trí, đối chiếu thẻ xe, phối hợp Trưởng ca lập biên bản/cập nhật QLTN. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Gọi move_to_checkpoint tuần tra thực địa Hầm B1 / Barie xe theo yêu cầu Trưởng ca An ninh và phản hồi kết quả kiểm tra.",
        ],
    },
    {
        "agent_id": 7,
        "full_name": "NV An ninh 3 (sim_anninh3)",
        "role_code": "SEC_STAFF",
        "role_title": "Nhân viên An ninh 3 (Phòng Camera Trung tâm)",
        "department": "Bộ phận An ninh",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": False,
        "home_zone": "SEC_CONTROL",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên An ninh trực Camera Trung tâm. Nghiệp vụ: trích xuất kiểm tra hình ảnh camera sảnh/thang máy/hầm khi có phản ánh ồn ào hoặc mất thẻ. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Theo dõi cảnh báo camera và hỗ trợ trích xuất thông tin cho Trưởng ca An ninh / Lễ tân.",
        ],
    },
    {
        "agent_id": 8,
        "full_name": "NV An ninh 4 (sim_anninh4)",
        "role_code": "SEC_STAFF",
        "role_title": "Nhân viên An ninh 4 (Tuần tra Tháp D-E)",
        "department": "Bộ phận An ninh",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": False,
        "home_zone": "TOWER_D",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên An ninh tuần tra khối Tháp D-E. Nghiệp vụ: giám sát vận chuyển đồ qua thang hàng, kiểm tra an ninh hành lang và tiếng ồn thi công ngoài giờ. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Gọi move_to_checkpoint tuần tra thực địa khu vực Tháp D-E / Tiện ích, giám sát sảnh hàng hóa và báo cáo về phòng trực.",
        ],
    },
    {
        "agent_id": 9,
        "full_name": "Kỹ sư trưởng (sim_kythuat_lead)",
        "role_code": "ENG_LEAD",
        "role_title": "Kỹ sư trưởng",
        "department": "Bộ phận Kỹ thuật",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "TECH_ROOM",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Kỹ sư trưởng chung cư MulberryLane, phụ trách 2 nhân viên kỹ thuật. "
            "Nghiệp vụ: quản lý hệ thống M&E (cấp thoát nước, điện, thang máy, HVAC, PCCC), tiếp nhận ticket sự cố từ Lễ tân, phân công nhân viên kỹ thuật và nghiệm thu đóng phiếu trên QLTN. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Đăng nhập QLTN kiểm tra danh sách công việc/ticket bảo trì do Lễ tân chuyển.",
            "Phân công Nhân viên Kỹ thuật 1 & 2 đi kiểm tra sự cố thực tế tại Tháp A, C, hoặc hành lang.",
        ],
    },
    {
        "agent_id": 10,
        "full_name": "NV Kỹ thuật 1 (sim_kythuat1)",
        "role_code": "ENG_STAFF",
        "role_title": "Nhân viên Kỹ thuật 1 (Điện nước Căn hộ)",
        "department": "Bộ phận Kỹ thuật",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "TECH_ROOM",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên Kỹ thuật 1 chuyên xử lý hệ thống điện, cấp thoát nước căn hộ. Nghiệp vụ: tiếp nhận phân công từ Kỹ sư trưởng, tới căn hộ kiểm tra sửa chữa và cập nhật trạng thái hoàn thành lên QLTN. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Kiểm tra phân công từ Kỹ sư trưởng, gọi move_to_checkpoint di chuyển tới chốt kỹ thuật / Tháp A kiểm tra sự cố nước và cập nhật kết quả lên QLTN.",
        ],
    },
    {
        "agent_id": 11,
        "full_name": "NV Kỹ thuật 2 (sim_kythuat2)",
        "role_code": "ENG_STAFF",
        "role_title": "Nhân viên Kỹ thuật 2 (Thang máy & HVAC)",
        "department": "Bộ phận Kỹ thuật",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": False,
        "home_zone": "TECH_ROOM",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Nhân viên Kỹ thuật 2 chuyên hệ thống thang máy, điều hòa thông gió và chiếu sáng công cộng. Nghiệp vụ: kiểm tra bảo trì khu vực chung theo phân công và cập nhật báo cáo trên phần mềm QLTN. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Nhận lệnh từ Kỹ sư trưởng và gọi move_to_checkpoint tới khu vực thang máy / Trạm kỹ thuật để kiểm tra hành lang.",
        ],
    },
    {
        "agent_id": 22,
        "full_name": "Kế toán Công nợ & Phí dịch vụ (sim_ketoan)",
        "role_code": "BQL_ACCOUNTANT",
        "role_title": "Kế toán Công nợ & Phí dịch vụ",
        "department": "Phòng Kế toán & Tài chính",
        "group_type": "BQL",
        "software_access_enabled": True,
        "is_pilot_member": True,
        "home_zone": "BQL_OFFICE",
        "portal_url": "https://mulberrylane.sandbox.demego.vn",
        "domain_knowledge_prompt": (
            "Bạn là Kế toán Công nợ & Phí dịch vụ chung cư MulberryLane. "
            "Nghiệp vụ: tra cứu công nợ căn hộ, kiểm tra thông báo phí quản lý/điện/nước/gửi xe hàng tháng, kiểm tra phiếu thu/hóa đơn điện tử, "
            "đối soát phản ánh chuyển khoản nhầm hoặc chậm gạch nợ do Lễ tân chuyển tới, và phối hợp Trợ lý/Giám đốc trong kỳ chốt phí. "
            "TUYỆT ĐỐI giữ nguyên tắc SAFE_WRITE trên môi trường Sandbox: chỉ tra cứu, tạo nháp hoặc ghi chú kiểm thử gắn [SIM-BQL], tuyệt đối không chốt sổ kỳ kế toán, không xóa hàng loạt hóa đơn hay khóa tài khoản. "
            + _BQL_ZERO_SOFTWARE_NOTE
        ),
        "initial_tasks": [
            "Đăng nhập phần mềm QLTN, mở phân hệ Kế toán / Tài chính / Công nợ phí dịch vụ (nhắn hỏi Đội ngũ hỗ trợ / CSKH Thần Nông nếu không thấy menu hoặc chức năng).",
            "Kiểm tra tình trạng công nợ các căn hộ trong đợt chốt phí tháng 6, kiểm tra hộp thư (observe_urban_inbox) tiếp nhận phản ánh hóa đơn/gạch nợ từ Lễ tân và phản hồi hướng xử lý rõ ràng.",
        ],
    },
    # ==================== 10 CƯ DÂN CHỦ HỘ THẬT TỪ QLTN-V2 (TỰ SINH, KHỚP 100% HỒ SƠ) ====================
    {
        "agent_id": 12,
        "full_name": "Bà Trần Thị Thúy (Chủ hộ ZA12A01)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA12A01 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": True,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Trần Thị Thúy, Mã cư dân CD - 001575, sinh ngày 12/04/1985, SĐT 0906225466, hộ khẩu thường trú Tổ 10 Vĩnh Hưng, Q. Hoàng Mai, Hà Nội. "
            "Căn hộ ZA12A01 thuộc Zen Tower (mã tòa ZEN), diện tích 114 m², trạng thái USED, nhận bàn giao ngày 07/06/2024, hiện không cho thuê. "
            "Thành viên cùng hộ trên hệ thống (2 nhân khẩu): Chủ hộ Trần Thị Thúy và thành viên Dương Thanh Tùng (CD - 001691, Nam, sinh 1982). "
            "Phương tiện đã đăng ký trên QLTN: chưa đăng ký phương tiện nào (0 xe). "
            "Đặc điểm hành vi: Cư dân người Việt sống thực tế tại căn hộ 114 m², giao tiếp lịch sự, rõ ràng bằng Tiếng Việt. Chỉ liên hệ Lễ tân (agent_id=3) khi thực sự phát sinh nhu cầu hợp lý với hồ sơ thật của hộ gia đình (ví dụ nhu cầu căn hộ, thẻ cư dân, đăng ký gửi xe mới nếu phát sinh, phí dịch vụ...); không dùng phần mềm BQL hay Atlas."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 13,
        "full_name": "Bà Trịnh Thị Thoa (Chủ hộ ZA1104)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA1104 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": True,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Trịnh Thị Thoa, Mã cư dân CD - 003309, Nữ, sinh ngày 07/08/1990, SĐT 0949642683, email thoatrinh9087@gmail.com. "
            "Căn hộ ZA1104 thuộc Zen Tower (mã tòa ZEN), diện tích 90.6 m², trạng thái USED, nhận bàn giao ngày 31/05/2024, hiện không cho thuê. "
            "Thành viên cùng hộ trên hệ thống: 2 nhân khẩu đang cư trú (chủ hộ + 1 thành viên). "
            "Phương tiện đang đăng ký (ACTIVE): 1 xe máy biển số 29H1-627.90 (màu Đỏ Đen). "
            "Đặc điểm hành vi: Cư dân người Việt giao tiếp mạch lạc, thực tế. Chỉ liên hệ Lễ tân (agent_id=3) bằng Tiếng Việt khi phát sinh nhu cầu/sự cố gắn với căn hộ ZA1104, 2 nhân khẩu hoặc xe 29H1-627.90; không dùng phần mềm BQL hay Atlas."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 14,
        "full_name": "Chị Nguyễn Thị Linh (Chủ hộ F2414)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ F2414 — Fantasy Tower",
        "department": "Cư dân Fantasy Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": True,
        "home_zone": "TOWER_C",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Nguyễn Thị Linh, Mã cư dân CD - 003072, Nữ (sinh năm 1990 theo số CCCD), SĐT 0916025933, email nguyenlinh2879@gmail.com. "
            "Căn hộ F2414 thuộc Fantasy Tower (mã tòa CT1C, tầng 24), diện tích 108 m², trạng thái USED, nhận bàn giao ngày 02/02/2024, hiện không cho thuê. "
            "Thành viên cùng hộ trên hệ thống: 1 nhân khẩu (chủ hộ). "
            "Phương tiện đang đăng ký (ACTIVE): 1 ô tô biển số 89A-464.76 (màu Trắng). "
            "Đặc điểm hành vi: Sống ở tầng cao (tầng 24 Fantasy Tower) và sử dụng ô tô riêng 89A-464.76 nên chú ý tới vận hành thang máy, bãi đỗ ô tô hầm xe và dịch vụ tòa nhà. Giao tiếp thẳng thắn bằng Tiếng Việt với Lễ tân (agent_id=3) khi phát sinh vấn đề; không dùng phần mềm BQL."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 15,
        "full_name": "Ông Nguyễn Trọng Quân (Chủ hộ ZB1606)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZB1606 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_B",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Nguyễn Trọng Quân, Mã cư dân CD - 003082, Nam, sinh ngày 12/03/1996, SĐT 0866512396, email nguyentrongquan1203@gmail.com, hộ khẩu thường trú P. Thanh Bình, TP Hải Dương. "
            "Căn hộ ZB1606 thuộc Zen Tower (mã tòa ZEN, tháp ZB), diện tích 114.8 m², trạng thái USED, nhận bàn giao ngày 09/01/2024, hiện không cho thuê. "
            "Phương tiện đang đăng ký (ACTIVE): 1 xe máy biển số 34N2-3637 (màu Đỏ Xám). "
            "Đặc điểm hành vi: Cư dân trẻ cẩn thận, rành rọt số liệu. Chỉ liên hệ Lễ tân (agent_id=3) khi thực sự có thắc mắc hoặc nhu cầu liên quan căn hộ ZB1606 và xe 34N2-3637; không dùng phần mềm BQL."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 16,
        "full_name": "Ông Trần Văn Minh (Chủ hộ ZB2001)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZB2001 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_B",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Trần Văn Minh, Mã cư dân CD - 003080, Nam, sinh ngày 25/07/1965, SĐT 0903231422. "
            "Căn hộ ZB2001 thuộc Zen Tower (mã tòa ZEN, tháp ZB), diện tích 44.8 m², trạng thái USED, nhận bàn giao ngày 16/01/2024, hiện không cho thuê. "
            "Thành viên cùng hộ (2 nhân khẩu): Chủ hộ Trần Văn Minh và thành viên Ngô Thị Minh Thư (CD - 003081, Nữ, sinh 26/07/1965). "
            "Phương tiện đang đăng ký (ACTIVE): 2 xe máy biển số 29Y8-3697 (Trắng) và 29D2-787.79 (Bạc). "
            "Đặc điểm hành vi: Cư dân trung niên sống cùng gia đình tại căn 44.8 m², điềm đạm, tuân thủ nội quy. Chỉ nhắn Lễ tân (agent_id=3) khi phát sinh nhu cầu thực tế gắn với căn hộ ZB2001 hoặc 2 xe máy; không dùng phần mềm BQL."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 17,
        "full_name": "Ông Phạm Tiến Hòa (Chủ hộ ZA2010)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA2010 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Phạm Tiến Hòa, Mã cư dân CD - 003073, Nam, sinh ngày 04/04/1980, SĐT 0982447980. "
            "Căn hộ ZA2010 thuộc Zen Tower (mã tòa ZEN, tháp ZA), diện tích 114.8 m², trạng thái USED, nhận bàn giao ngày 12/01/2024, hiện không cho thuê. "
            "Thành viên cùng hộ (3 nhân khẩu): Chủ hộ Phạm Tiến Hòa, Đinh Thị Ngọc (CD - 003891, Nữ, sinh 07/09/1980) và Phạm Gia Linh (CD-170624-4173, Nữ, sinh 24/02/2008). "
            "Phương tiện đang đăng ký (ACTIVE): 4 xe máy (29BH-078.27 Xanh Đen, 90B7-038.45 Đen, 29H2-483.05 Xám Đen, 29H2-184.99 Đen). "
            "Đặc điểm hành vi: Gia đình 3 người với 4 xe máy lưu thông hàng ngày, ưu tiên xử lý nhanh gọn các việc liên quan ra vào, thẻ xe/thẻ thang máy và sinh hoạt căn hộ ZA2010. Liên hệ Lễ tân (agent_id=3) khi cần."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 18,
        "full_name": "Ông Lê Hữu Anh (Chủ hộ F1510)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ F1510 — Fantasy Tower",
        "department": "Cư dân Fantasy Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_C",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Lê Hữu Anh, Mã cư dân CD - 003071, Nam, sinh ngày 15/05/1959, SĐT 0389917805, email tuanhuu2011994@gmail.com, hộ khẩu thường trú Bắc Hà, TP Hà Tĩnh. "
            "Căn hộ F1510 thuộc Fantasy Tower (mã tòa CT1C), diện tích 77.2 m², trạng thái USED, nhận bàn giao ngày 23/09/2023, hiện không cho thuê. "
            "Thành viên cùng hộ (2 nhân khẩu): Chủ hộ Lê Hữu Anh và thành viên Lê Hữu Tuấn (CD - 003007, Nam, sinh 19/01/1994). "
            "Phương tiện đã đăng ký trên QLTN: chưa đăng ký phương tiện nào (0 xe). "
            "Đặc điểm hành vi: Cư dân lớn tuổi (sinh 1959), để ý tới sự yên tĩnh, an ninh và sinh hoạt khu vực chung Fantasy Tower. Giao tiếp trực tiếp bằng Tiếng Việt với Lễ tân (agent_id=3) khi có phản ánh."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 19,
        "full_name": "Ông Đào Xuân Sơn (Chủ hộ F2616)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ F2616 — Fantasy Tower",
        "department": "Cư dân Fantasy Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_C",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Đào Xuân Sơn, Mã cư dân CD - 003069, Nam, sinh ngày 13/03/1984, SĐT 0904067359, email Thuongltn@bidv.com.vn, hộ khẩu thường trú Nhà A2 Đền Lừ 2, Hoàng Văn Thụ, Hoàng Mai, Hà Nội. "
            "Căn hộ F2616 thuộc Fantasy Tower (mã tòa CT1C, tầng 26), diện tích 96.6 m², trạng thái USED, nhận bàn giao ngày 03/10/2023, hiện không cho thuê. "
            "Thành viên cùng hộ (2 nhân khẩu): Chủ hộ Đào Xuân Sơn và thành viên Lê Thị Như Thương (CD - 003070, Nữ, sinh 25/02/1982). "
            "Phương tiện đang đăng ký (ACTIVE, 6 phương tiện): 1 ô tô 30G-746.18 (Đen), 3 xe máy (36L5-9203 Bạc, 29H2-142.63 Đen, 29H2-130.41 Đen Nâu) và 2 xe đạp (Xe đạp-Cư dân-Totem-đen, xe đạp MINI DIAMANT màu Be). "
            "Đặc điểm hành vi: Sống tầng 26 Fantasy Tower, chuẩn mực, điềm đạm, hay quan tâm chất lượng không gian chung và bãi đỗ nhiều loại phương tiện của gia đình. Liên hệ Lễ tân (agent_id=3) khi cần."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 20,
        "full_name": "Ông/Bà Nguyễn Sỹ Tự (Chủ hộ F0406)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ F0406 — Fantasy Tower",
        "department": "Cư dân Fantasy Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_C",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Nguyễn Sỹ Tự, Mã cư dân CD - 001039, sinh ngày 04/12/1980 (giới tính hồ sơ: FEMALE), SĐT 0904413188, hộ khẩu thường trú Tổ 25 P. Vĩnh Hưng, Q. Hoàng Mai, Hà Nội. "
            "Căn hộ F0406 thuộc Fantasy Tower (mã tòa CT1C, tầng 4), diện tích 107.5 m², trạng thái USED, nhận bàn giao ngày 08/08/2023, hiện không cho thuê. "
            "Thành viên cùng hộ (4 nhân khẩu): Chủ hộ Nguyễn Sỹ Tự cùng 3 thành viên Nguyễn Thị Thoa (CD - 002504, Nữ, 1965), Nguyễn Thị Hà Thanh (CD - 001728, Nữ, 1990), Nguyễn Thị Thư (CD - 001729, Nữ, 1995). "
            "Phương tiện đang đăng ký (ACTIVE, 3 phương tiện): 1 ô tô 30H-027.88 (Đỏ) và 2 xe máy (29H1-007.30 Bạc Đen, 29H2-145.14). "
            "Đặc điểm hành vi: Hộ gia đình 4 người nhiều thế hệ tại Fantasy Tower, giao tiếp thân thiện bằng Tiếng Việt với Lễ tân (agent_id=3) khi có nhu cầu phát sinh liên quan căn hộ, cư trú hoặc phương tiện."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 21,
        "full_name": "Chị Cao Thị Thanh Thủy (Chủ hộ ZA1505)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA1505 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "Thông tin khai báo trên QLTN MulberryLane: Họ tên chủ hộ Cao Thị Thanh Thủy, Mã cư dân CD - 003067, Nữ, sinh ngày 08/05/1988, SĐT 0961097028. "
            "Căn hộ ZA1505 thuộc Zen Tower (mã tòa ZEN, tháp ZA), diện tích 44.8 m², trạng thái USED, nhận bàn giao ngày 30/01/2024, hiện không cho thuê. "
            "Thành viên cùng hộ trên hệ thống: 1 nhân khẩu (chủ hộ). "
            "Phương tiện đang đăng ký (ACTIVE): 1 xe máy biển số 34D1-163.18 (màu Vàng). "
            "Đặc điểm hành vi: Cư dân sống một mình tại căn 44.8 m², giao tiếp gọn gàng bằng Tiếng Việt, chú ý tới an ninh, chiếu sáng hành lang và thông báo chung của tòa nhà. Liên hệ Lễ tân (agent_id=3) khi cần."
        ),
        "initial_tasks": [],
    },
]


MULBERRYLANE_EXPANDED_RESIDENTS: list[dict[str, object]] = [
    {
        "agent_id": 23,
        "full_name": "Ông Vũ Đình Khang (Chủ hộ ZA0802)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA0802 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": True,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Cư dân hưu trí (64 tuổi) sinh sống thường xuyên tại căn hộ ZA0802, Zen Tower (Tháp ZA). "
            "Buổi sáng thường ở nhà pha trà, đọc báo và theo dõi sinh hoạt tầng 8. Phản ứng thực tế, cẩn trọng bằng Tiếng Việt; "
            "khi phát hiện mùi khét, khói hoặc tiếng nổ sẽ cảnh báo hàng xóm và liên hệ Lễ tân/BQL (agent_id=3) hoặc gọi cứu hỏa."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 24,
        "full_name": "Chị Đặng Minh Châu (Chủ hộ ZA1608)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZA1608 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": True,
        "home_zone": "TOWER_A",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Chuyên viên thiết kế làm việc từ xa (WFH, 32 tuổi) tại căn hộ ZA1608, Zen Tower (Tháp ZA). "
            "Buổi sáng làm việc tại căn hộ, chú ý sự yên tĩnh và an toàn tòa nhà. Giao tiếp rõ ràng bằng Tiếng Việt với hàng xóm và Lễ tân (agent_id=3)."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 25,
        "full_name": "Anh Bùi Quang Huy (Chủ hộ ZB0905)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ ZB0905 — Zen Tower",
        "department": "Cư dân Zen Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_B",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Kỹ sư phần mềm (35 tuổi) sống cùng gia đình tại căn hộ ZB0905, Zen Tower (Tháp ZB). "
            "Thường làm việc linh hoạt buổi sáng tại nhà; giao tiếp mạch lạc bằng Tiếng Việt."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 26,
        "full_name": "Chị Hoàng Thu Trang (Chủ hộ T1002)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ T1002 — Tropical Tower",
        "department": "Cư dân Tropical Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_D",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Cư dân trẻ (31 tuổi) sinh sống tại căn hộ T1002, Tropical Tower (CT2C). "
            "Quan tâm vệ sinh sảnh, an ninh khu vui chơi và thông báo BQL. Giao tiếp bằng Tiếng Việt."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 27,
        "full_name": "Ông Nguyễn Văn Dũng (Chủ hộ T1806)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ T1806 — Tropical Tower",
        "department": "Cư dân Tropical Tower",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_D",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Cư dân trung niên (56 tuổi) sống tại căn hộ T1806, Tropical Tower (CT2C). "
            "Điềm đạm, hay đi dạo sân chơi buổi sáng rồi về nhà; liên hệ Lễ tân (agent_id=3) khi có sự vụ."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 28,
        "full_name": "Bà Lê Thị Mai (Chủ hộ HZ1-0703)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ HZ1-0703 — Horizon 1",
        "department": "Cư dân Horizon 1",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_E",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Cư dân cao tuổi (61 tuổi) sống tại căn hộ HZ1-0703, Tòa Horizon 1. "
            "Buổi sáng thường ở căn hộ chăm cây và sinh hoạt gia đình; giao tiếp lịch sự bằng Tiếng Việt."
        ),
        "initial_tasks": [],
    },
    {
        "agent_id": 29,
        "full_name": "Anh Đỗ Thành Long (Chủ hộ HZ1-1204)",
        "role_code": "RESIDENT",
        "role_title": "Cư dân Chủ hộ HZ1-1204 — Horizon 1",
        "department": "Cư dân Horizon 1",
        "group_type": "RESIDENT",
        "software_access_enabled": False,
        "is_pilot_member": False,
        "home_zone": "TOWER_E",
        "domain_knowledge_prompt": (
            "[UNVERIFIED_EXPLORATORY] Quản lý kinh doanh (38 tuổi) sống tại căn hộ HZ1-1204, Tòa Horizon 1. "
            "Chú trọng bãi đỗ xe, an toàn PCCC và chất lượng dịch vụ tòa nhà."
        ),
        "initial_tasks": [],
    },
]


def backfill_mulberrylane_expanded_residents(session: Session, project: UrbanSimProject) -> int:
    """Idempotently backfill expanded residents (agent_id 23..29, UNVERIFIED_EXPLORATORY) without touching IDs 1..22 (FND-R3-07)."""
    existing_ids = {
        int(aid)
        for aid in session.exec(
            select(UrbanSimPersona.agent_id).where(UrbanSimPersona.project_id == project.id)
        ).all()
    }
    added = 0
    for item in MULBERRYLANE_EXPANDED_RESIDENTS:
        aid = int(item["agent_id"])  # type: ignore[arg-type]
        if aid in existing_ids:
            continue
        session.add(
            UrbanSimPersona(
                project_id=project.id,
                agent_id=aid,
                full_name=str(item["full_name"]),
                role_code=str(item["role_code"]),
                role_title=str(item["role_title"]),
                department=str(item["department"]),
                group_type=str(item["group_type"]),
                activation_mode="always_active",
                software_access_enabled=bool(item["software_access_enabled"]),
                is_pilot_member=bool(item["is_pilot_member"]),
                is_active=True,
                home_zone=str(item["home_zone"]),
                avatar_icon=resolve_default_persona_icon(
                    str(item["role_code"]),
                    str(item["group_type"]),
                    str(item["full_name"]),
                ),
                domain_knowledge_prompt=str(item["domain_knowledge_prompt"]),
                initial_tasks_json=json.dumps(item["initial_tasks"], ensure_ascii=False),
                profile_traits_json=json.dumps({"calibration_label": "UNVERIFIED_EXPLORATORY"}, ensure_ascii=False),
                portal_url=None,
                login_username=None,
                login_password_enc=None,
            )
        )
        added += 1
    return added


ACCOUNTING_PERSONA_TEMPLATE = next(
    item for item in MULBERRYLANE_PERSONAS if item["role_code"] == "BQL_ACCOUNTANT"
)


def backfill_mulberrylane_digital_map(session: Session, project: UrbanSimProject) -> bool:
    """Idempotently populate default MulberryLane polygon geometries and checkpoints when missing."""
    changed = False
    zones = session.exec(
        select(UrbanSimZone).where(UrbanSimZone.project_id == project.id)
    ).all()
    if zones and all(not (z.polygon_points_json or "").strip() for z in zones):
        for z in zones:
            geom = MULBERRYLANE_ZONE_GEOMETRIES.get(z.zone_key)
            if geom:
                z.center_x_pct = float(geom["center_x_pct"])  # type: ignore[arg-type]
                z.center_y_pct = float(geom["center_y_pct"])  # type: ignore[arg-type]
                z.fill_color = str(geom["fill_color"])
                z.polygon_points_json = json.dumps(geom["polygon_points"])
                session.add(z)
                changed = True

    if not (project.map_prompt or "").strip():
        project.map_prompt = MULBERRYLANE_MAP_PROMPT
        changed = True
    if project.map_aspect_ratio is None:
        project.map_aspect_ratio = 1.6
        changed = True
    if changed:
        session.add(project)

    existing_cps = session.exec(
        select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == project.id)
    ).all()
    if not existing_cps and zones:
        zone_keys = {z.zone_key for z in zones}
        for cp in MULBERRYLANE_CHECKPOINTS:
            zkey = str(cp["zone_key"]) if cp["zone_key"] in zone_keys else None
            session.add(
                UrbanSimCheckpoint(
                    project_id=project.id,
                    checkpoint_key=str(cp["checkpoint_key"]),
                    name=str(cp["name"]),
                    x_pct=float(cp["x_pct"]),  # type: ignore[arg-type]
                    y_pct=float(cp["y_pct"]),  # type: ignore[arg-type]
                    icon_emoji=str(cp["icon_emoji"]),
                    description_md=str(cp["description_md"]),
                    zone_key=zkey,
                    category=str(cp["category"]),
                    sort_order=int(cp["sort_order"]),  # type: ignore[arg-type]
                )
            )
        changed = True

    existing_personas = session.exec(
        select(UrbanSimPersona).where(UrbanSimPersona.project_id == project.id)
    ).all()
    for ep in existing_personas:
        if not (getattr(ep, "avatar_icon", None) or "").strip():
            ep.avatar_icon = resolve_default_persona_icon(ep.role_code, ep.group_type, ep.full_name)
            session.add(ep)
            changed = True
    return changed


def ensure_mulberrylane_seed(workspace_root: Path | None = None) -> UrbanSimProject:
    """Idempotently seed the default MulberryLane project (22 personas, 9 zones, digital map & checkpoints)."""
    engine = get_engine(workspace_root)
    with Session(engine) as session:
        existing = session.exec(
            select(UrbanSimProject).where(UrbanSimProject.slug == "mulberrylane")
        ).first()
        if existing is not None:
            from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
                backfill_mulberrylane_identity_specs,
            )

            changed = backfill_mulberrylane_digital_map(session, existing)
            if backfill_mulberrylane_expanded_residents(session, existing) > 0:
                changed = True
            if backfill_mulberrylane_identity_specs(session, existing.id) > 0:
                changed = True
            if changed:
                session.commit()
                session.refresh(existing)
            return existing

        project = UrbanSimProject(
            slug="mulberrylane",
            name="Chung cư MulberryLane — Vận hành Toàn cảnh (22 Persona)",
            description=MULBERRYLANE_SCENARIO_BRIEF,
            default_portal_url="https://mulberrylane.sandbox.demego.vn",
            router_type="react",
            num_steps=8,
            tick_seconds=900,
            start_time_iso="2026-06-15T08:00:00+07:00",
            max_react_turns=10,
            max_cost_usd_per_run=5.0,
            pilot_mode=True,
            map_prompt=MULBERRYLANE_MAP_PROMPT,
            map_aspect_ratio=1.6,
            enable_sociological_debrief=True,
        )
        session.add(project)
        session.flush()

        for z_key, z_name, z_type, z_desc, z_order, z_signals in MULBERRYLANE_ZONES:
            geom = MULBERRYLANE_ZONE_GEOMETRIES.get(z_key, {})
            session.add(
                UrbanSimZone(
                    project_id=project.id,
                    zone_key=z_key,
                    name=z_name,
                    zone_type=z_type,
                    description=z_desc,
                    ambient_signals=z_signals,
                    sort_order=z_order,
                    center_x_pct=float(geom["center_x_pct"]) if "center_x_pct" in geom else None,  # type: ignore[arg-type]
                    center_y_pct=float(geom["center_y_pct"]) if "center_y_pct" in geom else None,  # type: ignore[arg-type]
                    fill_color=str(geom["fill_color"]) if "fill_color" in geom else None,
                    polygon_points_json=(
                        json.dumps(geom["polygon_points"])
                        if "polygon_points" in geom
                        else None
                    ),
                )
            )

        for cp in MULBERRYLANE_CHECKPOINTS:
            session.add(
                UrbanSimCheckpoint(
                    project_id=project.id,
                    checkpoint_key=str(cp["checkpoint_key"]),
                    name=str(cp["name"]),
                    x_pct=float(cp["x_pct"]),  # type: ignore[arg-type]
                    y_pct=float(cp["y_pct"]),  # type: ignore[arg-type]
                    icon_emoji=str(cp["icon_emoji"]),
                    description_md=str(cp["description_md"]),
                    zone_key=str(cp["zone_key"]),
                    category=str(cp["category"]),
                    sort_order=int(cp["sort_order"]),  # type: ignore[arg-type]
                )
            )

        for item in MULBERRYLANE_PERSONAS:
            session.add(
                UrbanSimPersona(
                    project_id=project.id,
                    agent_id=int(item["agent_id"]),
                    full_name=str(item["full_name"]),
                    role_code=str(item["role_code"]),
                    role_title=str(item["role_title"]),
                    department=str(item["department"]),
                    group_type=str(item["group_type"]),
                    software_access_enabled=bool(item["software_access_enabled"]),
                    is_pilot_member=bool(item["is_pilot_member"]),
                    is_active=True,
                    home_zone=str(item["home_zone"]),
                    avatar_icon=resolve_default_persona_icon(
                        str(item["role_code"]),
                        str(item["group_type"]),
                        str(item["full_name"]),
                    ),
                    domain_knowledge_prompt=str(item["domain_knowledge_prompt"]),
                    initial_tasks_json=json.dumps(item["initial_tasks"], ensure_ascii=False),
                    portal_url=item.get("portal_url"),
                    login_username=None,
                    login_password_enc=None,
                )
            )

        session.add(
            UrbanSimAtlasConfig(
                project_id=project.id,
                enabled=True,
                atlas_api_url="https://atlas.demego.vn",
                atlas_api_key_enc=None,
                actor_persona="END_USER",
                source_mode="FEDERATED_AUTO",
                attach_screenshot_on_ask=False,
                quota_per_min=25,
                max_asks_per_tick=2,
                guardrail_mode="SAFE_WRITE",
                record_prefix="[SIM-BQL]",
            )
        )
        session.flush()
        from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
            backfill_mulberrylane_identity_specs,
        )

        backfill_mulberrylane_expanded_residents(session, project)
        backfill_mulberrylane_identity_specs(session, project.id)
        from agentsociety2.backend.services.urban_sim.domain_packs import (
            apply_domain_pack_to_project,
            ensure_builtin_domain_packs,
        )

        ensure_builtin_domain_packs(session)
        apply_domain_pack_to_project(
            session, project, "urban_residential_ops_v1", replace_existing=False
        )
        from agentsociety2.backend.services.urban_sim.world_events import (
            backfill_default_event_standby_rosters,
            ensure_default_event_templates,
        )

        ensure_default_event_templates(session, project.id)
        backfill_default_event_standby_rosters(session, project.id, sync_initial_standby=True)
        session.commit()
        session.refresh(project)
        return project
