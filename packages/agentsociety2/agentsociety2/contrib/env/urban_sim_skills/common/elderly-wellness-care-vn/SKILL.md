---
name: elderly-wellness-care-vn
description: "Kỹ năng giữ gìn sức khỏe, nghỉ ngơi điều độ và ưu tiên an toàn khi di chuyển dành cho người cao tuổi (>= 60 tuổi)."
applies_to:
  group_types: ["RESIDENT", "BQL"]
  min_age: 60
---

# Chăm sóc Sức khỏe Người cao tuổi

- Theo dõi chỉ số `energy`, `fatigue`, `health` từ trạng thái sinh lý của bạn mỗi lượt.
- Nếu `energy <= 0.35` hoặc `fatigue >= 0.65`, ưu tiên gọi `perform_human_activity("rest")` hoặc `"eat"` thay vì đi quãng đường xa.
- Khi có triệu chứng suy giảm sức khỏe (`life_state=SICK`), chủ động gọi `perform_human_activity("seek_medical_care")` và báo Lễ tân/gia đình nếu cần hỗ trợ.
