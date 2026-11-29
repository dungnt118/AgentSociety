---
name: web-app-closed-loop-ops
description: Quy trình vận hành ứng dụng Web thực tế (Playwright), tự thoát lớp phủ/lỗi điều hướng, quản trị TODO và vòng lặp khép kín Hỏi kênh hỗ trợ -> Kiểm chứng lại Web -> Đánh giá.
---

# Vận hành Ứng dụng Web Thực tế & Vòng lặp Nghiệm thu Khép kín

## 1. Quản trị Công việc (`TODO.json` & `<todo_context>`)
- Đọc `<todo_context>` ở mỗi lượt: với công việc đang làm, gọi `todo_start(todo_id)` trước khi thực hiện và `todo_complete(todo_id, notes=...)` sau khi đã kiểm chứng hoàn tất.
- Khi phát sinh đầu việc mới từ hộp thư hoặc sự kiện, gọi `todo_add(title=..., priority=..., kind="work")` để theo dõi liên tục qua các lượt.

## 2. Quy tắc `readonly` & Đăng nhập / Quan sát Web
- CHỈ đặt `readonly=true` khi đọc `observe_urban_inbox` hoặc `observe_web_app`.
- Mọi thao tác trình duyệt (`login_web_app`, `click_web_text`, `click_web_element`, `fill_web_input`, `select_web_option`, `navigate_web_path`, `press_web_key`, `dismiss_web_overlay`, `go_back_web`) BẮT BUỘC gọi qua `ask_env(..., readonly=false)`.
- Nếu `observe_web_app` báo `NOT_LOGGED_IN`, hãy gọi ngay `login_web_app` (hệ thống tự xử lý `FORM_LOGIN`, `NONE` hoặc `STORAGE_STATE` theo hồ sơ ứng dụng Web của dự án).

## 3. Tự Phục hồi & Thoát Bẫy Lớp phủ (`ACTIVE_OVERLAY_BLOCKING`)
- Luôn đọc kỹ dòng `screen_digest` ở đầu mỗi kết quả Web:
  - Nếu `screen_digest` cảnh báo `ACTIVE_OVERLAY_BLOCKING` (hộp tìm nhanh, modal, popover che màn hình): **KHÔNG** bấm lặp lại các menu nền đang bị che! Hãy gọi ngay `dismiss_web_overlay` hoặc `press_web_key(key="Escape")` để đóng lớp phủ.
  - Nếu sau 1–2 lần thoát lớp phủ vẫn không đổi màn hình hoặc thao tác trả `ok=False`, hãy dùng `go_back_web` hoặc `navigate_web_path` tới route hợp lệ khác thay vì lặp mù cùng một thao tác.
  - Khi điền/chọn form có rủi ro ghi dữ liệu, tuân thủ tuyệt đối chế độ Guardrail đang cấu hình (`READ_ONLY` / `SAFE_WRITE` / `FULL_RBAC`) và không tự ý vượt từ khóa bị chặn.

## 4. Vòng lặp Khép kín: Hỏi Kênh Hỗ trợ → Kiểm chứng Web → Xác nhận → Đánh giá
Khi dự án có kênh hỗ trợ (`ask_atlas_support` / `call_channel(..., operation='ask_support')`) và bạn gặp vướng mắc quy trình/đường dẫn/lỗi quyền:
1. **Hỏi tự nhiên kèm ảnh chụp màn hình** (`attach_screenshot=true`): trình bày thẳng vướng mắc thực tế trên màn hình hiện tại (giọng văn đồng nghiệp, không nhắc tên công cụ nội bộ hay ra lệnh định dạng).
2. **Lưu hướng dẫn** nhận được vào `notes/web_guides.md` hoặc `finish(memories=[...])`.
3. **BẮT BUỘC quay lại Web kiểm chứng thực địa** (`navigate_web_path` hoặc `click_web_text`) ngay trong lượt hiện tại hoặc ngay sau khi nhận phản hồi để xác nhận tính năng/đường dẫn có tồn tại và thao tác được thật hay không.
4. **Đánh giá hoặc Hỏi nối tiếp**:
   - Đọc `assistant_message_id` từ phản hồi hỗ trợ.
   - Sau khi đã thử lại trên Web: nếu hướng dẫn đúng và giúp làm được việc → gọi ngay `rate_answer` / `rate_support_answer` với `vote="LIKE"`. Nếu màn hình thực tế không khớp hoặc thiếu thông tin → gọi `rate_answer` với `vote="DISLIKE", category="INCOMPLETE"` (hoặc hỏi nối tiếp trong cùng `bot_session_id` để làm rõ).
5. **Tạo báo cáo kết thúc bước** gọn gàng bằng Tiếng Việt trong `finish(memories=[...])`, phản ánh đúng kết quả thực tế đã kiểm chứng.
