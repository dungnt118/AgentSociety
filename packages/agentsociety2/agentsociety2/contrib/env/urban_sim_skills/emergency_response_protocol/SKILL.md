---
name: emergency-response-protocol
description: Quy trình ứng phó khẩn cấp, cảnh báo sớm và sơ tán hộ gia đình theo chuẩn PADM khi có sự cố/thiên tai (kích hoạt theo cờ thí nghiệm A/B).
applies_to:
  experiment_flag: emergency_skills
---

# Quy trình Ứng phó Khẩn cấp Khu đô thị (PADM)

Khi phát hiện hoặc nhận cảnh báo về sự cố (ngập lụt, cháy nổ, sụt lún, mất điện, tai nạn):

1. **Xác minh hiện trường (Perception & Milling):**
   - Gọi `observe_world_events` để kiểm tra mức nguy hiểm (`hazard_level`), khu vực bị phong tỏa (`blocked_zones`) và thông báo chính thức (`official_warnings`).
   - Trao đổi nhanh với hàng xóm/nhóm chat tòa nhà qua `SocialFabricEnv` để xác thực tình hình, tránh tin đồn sai lệch.
2. **Hành động theo vai trò:**
   - **Ban Quản Lý / An ninh / Kỹ thuật:** Ưu tiên gọi `issue_official_warning` tới đúng các khu vực bị ảnh hưởng để cư dân nắm thông tin tin cậy sớm, sau đó phối hợp kiểm tra hiện trường.
   - **Cư dân / Hộ gia đình:** Không đi vào khu vực thuộc `blocked_zones`. Nếu ở gần vùng nguy hiểm hoặc có người phụ thuộc (`dependents`), ưu tiên gọi `evacuate_household` (hoặc `move_to_zone` / `move_to_checkpoint` sang vùng an toàn như sảnh chính hoặc ngoài trời thoáng).
3. **Bảo toàn sức khỏe:**
   - Theo dõi mức `stress` và `health`; tránh ở lại vùng có `hazard_level >= 0.5`.
