# Báo cáo Giải quyết Issue: Run #9 FAILED ngay 0/20 tick do compiler tạo trước thư mục agents/ xung đột _guard_fresh_run

- **Dự án**: `AgentSociety` | **Phân hệ / Domain**: `urban-sim`
- **Mã Issue**: `run9-startup-guard-fail`
- **Phán quyết**: **`VERIFIED_DOD_LEVEL_1`**
- **Kịch bản Tái hiện & DoD Cấp 1**: `repro-scenario.mjs` (SHA-256 Khớp 100%: `56099b7ff4554b28...`)
- **Số vòng lặp Fix/Test (Bước 4)**: `1`

## 1. Nguyên nhân Gốc rễ & Giải pháp (`Root-Cause Fix`)
- **Hành vi kỳ vọng**: Khi bấm khởi chạy một Run mới, compile_run_from_db() chỉ xuất cấu hình sạch vào init/ và kho bí mật, KHÔNG tạo sẵn run_dir/agents/; CLI agentsociety2.society.cli vượt qua _guard_fresh_run(), tự khởi tạo workspace từng agent via AgentBase.create() kèm initial_todos trong TODO.json và chạy trọn vẹn các tick. Nếu có SystemExit hoặc lỗi subprocess sớm, thông báo lỗi phải được ghi rõ vào output.log/stderr.log/pid.json và hiển thị lên UI.
- **Hiện tượng lỗi**: compile_run_from_db() tạo sẵn thư mục run_dir/agents/agent_XXXX/TODO.json ngay ở pha compile. Khi CLI khởi chạy Run mới (resume=False, overwrite=False), _guard_fresh_run() phát hiện thư mục agents/ đã tồn tại nên ném SystemExit('run_dir already contains previous run artifacts (agents)...') và thoát với exit=1 ngay tại 0/20 tick ($0.0000, 0 tokens). Đồng thời SystemExit kế thừa BaseException nên không bị khối except (Exception, asyncio.CancelledError) bắt, còn lifecycle._spawn_cli đặt stderr=DEVNULL làm thông báo lỗi biến mất khỏi cả output.log lẫn UI.
- **Phân tích kỹ thuật**: 1) compiler.py:869-890 tạo trực tiếp agents/agent_XXXX/TODO.json trên đĩa trong pha compile -> vi phạm điều kiện sạch của cli.py:74-122 (_guard_fresh_run liệt kê 'agents' trong _STALE_RUN_ENTRIES).
2) cli.py:1004 chỉ bắt (Exception, asyncio.CancelledError) mà bỏ qua SystemExit (BaseException), còn lifecycle.py:293-299 chuyển hướng stderr=DEVNULL và không đọc fallback khi pid.json chưa có error.
- **Tọa độ mã nguồn**: `packages/agentsociety2/agentsociety2/backend/services/urban_sim/compiler.py:869-890`, `packages/agentsociety2/agentsociety2/society/cli.py:74-122,1004-1010`, `packages/agentsociety2/agentsociety2/backend/services/urban_sim/lifecycle.py:293-300,359-366`, `packages/agentsociety2/agentsociety2/agent/base/agent.py:551-565`, `packages/agentsociety2/agentsociety2/skills/experiment/models.py:12-23`
- **Tóm tắt bản sửa**: Chuyển cơ chế seed TODO sang truyền danh sách initial_todos qua AGENT_CONFIG_KEYS vào init_config.json -> materialize an toàn trong AgentBase.create() khi CLI khởi tạo agent workspace (zero pre-created agents/ lúc compile). Đồng thời bắt SystemExit trong cli.py để ghi output.log + pid.json, và lưu stderr.log của CLI subprocess trong lifecycle.py làm fallback error_message.

## 2. Đối sánh Thực nghiệm Trước ↔ Sau (`Local Docker Desktop`)
| Tiêu chí đối chiếu | TRƯỚC KHI SỬA (Bước 1 — Repro) | SAU KHI SỬA (Bước 3 — Verified) |
| :--- | :--- | :--- |
| **Trạng thái** | `REPRODUCED_FAIL` | `VERIFIED_PASS` |
| **Tóm tắt kết quả** | Tái hiện thành công lỗi trên Local Docker Desktop (agentsociety-backend-1): compile_run_from_db tạo sẵn thư mục agents/, khiến python -m agentsociety2.society.cli bị _guard_fresh_run chặn với exit=1 ngay sau dòng 'Loading steps' (NO_PRE_CREATED_AGENTS_DIR=false, CLI_EXIT_ZERO=false, SOCIETY_AND_SEEDED_TODO_CREATED=false). | Chạy lại nguyên vẹn repro-scenario.mjs (khớp 100% SHA-256 Bước 1) đạt PASS toàn bộ 3 assertion (REPRO[after] all_passed=true). Kết hợp Human-Like Playwright UI E2E bấm nút 'Bắt đầu Run mới (Start)' trên /urban-sim -> Run COMPLETED 1/1 tick, F5 reload bền vững, hậu trường DB/TODO.json/stderr.log sạch 100%. |
| **HTTP / Event Outcome** | `Exit Code 1 (SystemExit)` | `Exit Code 0 / HTTP 200 / Run COMPLETED (1/1 tick)` |
| **Database / State** | Run #9 thật trên MulberryLane có status='FAILED', step_count=0/20, total_tokens=0, error_message='Tiến trình mô phỏng kết thúc bất thường (exit=1). Xem output.log.'; thư mục agents/ tồn tại trước khi CLI chạy. | SOCIETY.json tồn tại, agents/agent_0001/TODO.json chứa đúng 2 task created_by='seed', urban_sim_runs.status='COMPLETED' (step_count=1). Sau cleanup DB chỉ còn đúng [('proj_5737687c333e', 'mulberrylane')] và Run #9 lịch sử nguyên vẹn. |

## 3. Minh chứng Ảnh chụp Màn hình
- **[TRƯỚC] TRƯỚC KHI SỬA: Lịch sử MulberryLane trên /urban-sim hiển thị Run #9 FAILED ngay 0/20 tick, $0.0000 · 0 tokens**: ![TRƯỚC KHI SỬA: Lịch sử MulberryLane trên /urban-sim hiển thị Run #9 FAILED ngay 0/20 tick, $0.0000 · 0 tokens](./artifacts/before/screenshots/run9-failed-history-before.png)
- **[SAU] SAU KHI SỬA: Lịch sử chạy trên /urban-sim đạt COMPLETED (1/1 tick, 54 tokens) sau khi bấm nút Bắt đầu Run mới**: ![SAU KHI SỬA: Lịch sử chạy trên /urban-sim đạt COMPLETED (1/1 tick, 54 tokens) sau khi bấm nút Bắt đầu Run mới](./artifacts/after/screenshots/human-like-history-after.png)
- **[SAU] SAU KHI SỬA: Trang Live Monitor Run COMPLETED (B1/1) bền vững sau khi bấm F5 reload (0 console/page/HTTP errors)**: ![SAU KHI SỬA: Trang Live Monitor Run COMPLETED (B1/1) bền vững sau khi bấm F5 reload (0 console/page/HTTP errors)](./artifacts/after/screenshots/human-like-run-completed-after.png)

> Mở file `issue-report.html` cùng thư mục để xem bảng đối sánh trực diện 2 cột và phóng to ảnh Lightbox.
