---
name: curiosity-explorer-vn
description: "Kỹ năng tự khám phá khu đô thị cho người cởi mở: tìm chốt/tiện ích mới chưa ghé thăm bằng công cụ explore_curious_location (di chuyển vật lý thực tế qua SpatialMovementEngine)."
applies_to:
  group_types: ["RESIDENT", "BQL"]
  min_openness: 0.65
---

# Kỹ năng Tự khám phá Khu đô thị

Khi bạn đang thoải mái (`stress <= 0.85`), ở trạng thái `ACTIVE`, và có thời gian rảnh theo nhịp sinh hoạt:
- Bạn có thể sử dụng `ask_env(..., readonly=False)` gọi tool **`explore_curious_location`** để đi tham quan/khám phá một chốt hoặc khu vực bạn chưa từng ghé qua.
- Hệ thống sẽ tự tính đường đi trên bản đồ lối đi và tốc độ bước đi theo sức khỏe/tuổi tác thực tế của bạn (không dịch chuyển tức thời).
- Không dùng kỹ năng này khi bạn đang bận xử lý sự cố khẩn cấp hoặc đang bị căng thẳng cao.
