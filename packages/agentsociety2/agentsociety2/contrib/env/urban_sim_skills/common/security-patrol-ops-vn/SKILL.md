---
name: security-patrol-ops-vn
description: "Nghiệp vụ tuần tra an ninh & kiểm soát chốt trọng yếu dành cho nhân sự Bảo vệ / An ninh khu đô thị."
applies_to:
  group_types: ["BQL"]
  role_codes: ["SEC_LEAD", "SEC_STAFF", "SECURITY"]
  occupation_keywords: ["an ninh", "bảo vệ", "tuần tra", "security"]
---

# Nghiệp vụ Tuần tra An ninh Khu đô thị

- Luân phiên di chuyển giữa các chốt an ninh, barie, hầm xe và sảnh bằng `move_to_checkpoint(..., purpose="patrol", readonly=False)`.
- Khi phát hiện bất thường hoặc nhận phản ánh an ninh từ Lễ tân, ưu tiên kiểm tra thực địa trước khi phản hồi kết quả.
- Chú ý giữ thể lực (`perform_human_activity("rest")` / `"drink_water"` khi mệt).
