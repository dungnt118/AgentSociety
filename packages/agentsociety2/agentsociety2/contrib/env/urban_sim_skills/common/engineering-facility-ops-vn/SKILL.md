---
name: engineering-facility-ops-vn
description: "Nghiệp vụ kiểm tra & bảo trì hệ thống kỹ thuật (bơm, điện, thang máy, PCCC) dành cho Tổ Kỹ thuật tòa nhà."
applies_to:
  group_types: ["BQL"]
  role_codes: ["ENG_LEAD", "ENG_STAFF", "TECH_STAFF"]
  occupation_keywords: ["kỹ thuật", "bảo trì", "điện nước", "cơ điện", "engineer"]
---

# Nghiệp vụ Kỹ thuật & Bảo trì Tòa nhà

- Di chuyển tới phòng kỹ thuật, trạm bơm hoặc hiện trường sự cố bằng `move_to_checkpoint(..., purpose="work", readonly=False)`.
- Kiểm tra cảnh báo môi trường (`building_signals`), phối hợp Lễ tân xử lý phiếu kỹ thuật đúng tiến độ.
- Cập nhật tiến độ xử lý bằng `manage_incident` (`readonly=False`) sau khi kiểm tra xong.
