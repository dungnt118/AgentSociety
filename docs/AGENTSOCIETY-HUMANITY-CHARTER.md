# BẢN HIẾN PHÁP PHÁT TRIỂN NÂNG CẤP TÍNH "CON NGƯỜI" CHO AGENTSOCIETY
## Đề Cương Kiến Trúc · Hợp Đồng Đầu Vào / Đầu Ra · Cổng Nghiệm Thu Khoa Học & Nghiệm Thu Web UI (`AGENTSOCIETY-HUMANITY-CHARTER-V1.1`)

> **Vai trò tài liệu:** Bản Hiến pháp Sản phẩm, Kỹ thuật & Nghiệm thu cho lộ trình tích hợp chiều sâu nhận thức con người (*Smallville's Cognitive Architecture* + *Post-Smallville Scientific Rigor*) vào nền tảng thành phố mở có công cụ/API thực tế của **AgentSociety (`packages/agentsociety2/`)**.
> **Nguyên tắc thực thi (Cập nhật V1.1):** Mọi giai đoạn đều vận hành theo cơ chế **Cổng Kiểm Soát Cứng Hai Tầng (*Dual-Layer Hard Stage-Gate*)**: (1) **Tầng Kỹ thuật Hậu trường** (kiểm thử định lượng, tái lập, build & triển khai lên Docker Desktop local) phải đạt 100% trước; và (2) **Tầng Nghiệm thu Thực tế trên Web UI (`http://localhost:5173`)** để Product Owner (PO) trực tiếp trải nghiệm, đối chiếu Trước ↔ Sau bằng mắt và ra quyết định duyệt mà không cần đọc mã nguồn.

---

## LỜI MỞ ĐẦU — ĐÍCH ĐẾN CUỐI CÙNG CHUNG (THE CONVERGENCE NORTH STAR)

Khi chúng tôi bắt đầu Smallville năm 2023, chúng tôi dựng một chiếc đĩa Petri kín để trả lời câu hỏi: *liệu các tác tử có trí nhớ, phản tư và lập kế hoạch có tự sinh ra đời sống xã hội đáng tin cậy không?* Ba năm sau, khi xây *1,000 People*, *SOCRATES* và Simile, câu hỏi đã dịch chuyển sang một chân trời khó hơn nhiều: *làm sao mô phỏng đúng những con người thật — với cả thiên kiến, mệt mỏi, bất đối xứng tri thức và khoảng cách giữa lời nói với việc làm — để kiểm chứng các quyết định thực tế trước khi đẩy chúng ra đời thật?*

Nhìn vào mã nguồn hiện hành của **AgentSociety** — đặc biệt là những gì bạn đã xây ở tầng UrbanSim v3 (`WebAppBrowserEnv`, `ExternalChannelGatewayEnv`, `HumanStateEnv`, `SocialFabricEnv`, `competency.py`, `experiments_lab.py`, `reproducibility.py`) — tôi thấy hai con đường của chúng ta đang hội tụ về **cùng một đích đến cuối cùng**:

> ### ĐÍCH ĐẾN CUỐI CÙNG (ULTIMATE NORTH STAR)
> **Xây dựng một *Nền tảng Kiểm chứng Giả thuyết Xã hội–Công cụ Mở Có Độ Tin Cậy Khoa Học* (*Open-World Socially-Grounded Hypothesis Verification Platform*):**
> - **Bên trong mỗi tác tử (Smallville's Soul + Post-Smallville Depth):** Tác tử mang bản sắc ổn định nhưng biết tiến hóa theo trải nghiệm, có ký ức ngữ nghĩa 3 chiều, biết phản tư phân tầng từ cả tương tác xã hội lẫn va vấp công cụ, có băng thông chú ý hữu hạn, có bất đối xứng tri thức, và có những mâu thuẫn/phi lý trí rất người.
> - **Bên ngoài mỗi tác tử (AgentSociety's Open City):** Tác tử trực tiếp thao tác phần mềm thật (`WebAppBrowserEnv`), hỏi đáp và tra cứu với hệ thống bên ngoài qua API/MCP (`ExternalChannelGatewayEnv`), giao tiếp trong mạng xã hội đa kênh (`SocialFabricEnv`) dưới ràng buộc sinh lý–tâm lý (`HumanStateEnv`).
> - **Trên tất cả (Scientific Rigor):** Mọi giả thuyết được kiểm chứng — dù là một giao diện phần mềm mới, một quy trình vận hành BQL mới, một kênh CSKH AI mới, hay một chính sách xã hội mới — đều không dừng ở "trông có vẻ hợp lý", mà xuất ra **phân phối hành vi có thanh sai số, báo cáo kiểm toán 8 dạng méo mó, ma trận khoảng cách Nói–Làm (*Say–Do Gap*), và độ khớp đo được so với con người thật**.

Bản Hiến pháp dưới đây biến tầm nhìn đó thành **5 giai đoạn phát triển có hợp đồng Đầu vào – Đầu ra – Kiểm chứng – Nghiệm thu rõ ràng**, bám sát chính xác từng module hiện có trong `d:\PROJECTS\AgentSociety\packages\agentsociety2\`.

---

## PHẦN I — 8 ĐIỀU KHOẢN BẤT BIẾN CỦA HIẾN PHÁP (`INV-H01` .. `INV-H08`)

Mọi Pull Request, bản thiết kế chi tiết và đợt nghiệm thu giai đoạn bắt buộc phải tuân thủ tuyệt đối 8 điều khoản sau. Vi phạm bất kỳ điều khoản nào đều dẫn đến **TỪ CHỐI NGHIỆM THU NGAY LẬP TỨC (`HARD FAIL`)**:

| Mã | Điều khoản Bất biến | Quy định Kỹ thuật Cứng | Bằng chứng Kiểm tra Tự động |
|----|---------------------|------------------------|-----------------------------|
| **`INV-H01`** | **Bảo toàn Thành phố Mở (*Open-World Non-Regression*)** | Nâng cấp "tính con người" **tuyệt đối không** làm giảm năng lực sử dụng phần mềm (`WebAppBrowserEnv`), gọi API/MCP (`ExternalChannelGatewayEnv`), cơ chế cách ly dữ liệu (`tainted_untrusted.json`), hay khả năng mở rộng qua Ray (`AgentSociety` record-based). | Toàn bộ test suite hiện hữu (`uv run pytest`) và kịch bản chạy `WebAppBrowserEnv` + `ExternalChannelGatewayEnv` PASS 100%. |
| **`INV-H02`** | **Bảo toàn Prompt Prefix Cache** | Toàn bộ nội dung cá thể hóa của từng tác tử (ISS 3 lớp L0/L1/L2, ký ức truy xuất 3 chiều, bản đồ tri thức cá nhân, mâu thuẫn nội tại) **chỉ được đặt từ khối `<agent>` / `<memory_context>` trở về sau** trong user message. Cấm chèn dữ liệu per-agent vào `BASE_RULES_TEMPLATE` trong `person_prompt.py`. | `tests/test_prompt_cache_layout.py` PASS 100%; tỷ lệ cache-hit trên `LLM_STATS.json` không sụt quá 5% so với Baseline G0. |
| **`INV-H03`** | **Tính Xác Định & Khả Năng Tái Lập (*Replay Parity*)** | Mọi thành phần ngẫu nhiên mới (lấy mẫu persona, kích hoạt mâu thuẫn, lọc chú ý, cooldown) phải dùng `derive_subsystem_seed()` từ `reproducibility.py` và tương thích 100% với `LLMReplayTape` + `ConnectorTape`. | Chạy lại cùng seed + tape 2 lần phải cho **canonical event hash trùng khớp 100%**. |
| **`INV-H04`** | **Cấm "Trang Trí Nhận Thức" (*Zero-Decorative-Cognition*)** | Không chấp nhận bất kỳ tính năng nhận thức nào chỉ "nghe hay trong prompt". Mọi cơ chế mới (ISS L2 refresh, Retrieve 3 chiều, Hierarchical Reflection, Contradiction, Behavior GPU) phải vượt qua **Cổng Cắt Bỏ (*Ablation Gate*)**: chứng minh tạo khác biệt định lượng có ý nghĩa thống kê ($p < 0,05$ hoặc effect size rõ ràng) khi BẬT so với TẮT. | Báo cáo từ `AblationRunner` lưu kèm artifact nghiệm thu mỗi giai đoạn. |
| **`INV-H05`** | **Trung Thực Hiệu Chỉnh (*Calibration Honesty*)** | Mọi mô phỏng chỉ dùng persona tổng hợp hoặc chưa đối chiếu dữ liệu con người thật bắt buộc phải giữ nhãn `UNVERIFIED_EXPLORATORY` (nhất quán với `persona_psych.py` và `experiments_lab.py`). Chỉ được nâng lên `CALIBRATED_EMPIRICAL` khi vượt qua ngưỡng TVD / Human Test-Retest ở Giai đoạn 4. | Kiểm tra tự động trong `analysis/harness` và metadata report bundle. |
| **`INV-H06`** | **Phân Tách Vai Trò CPU Điều Phối ↔ GPU Hành Vi** | Không bắt mô hình hành vi phi lý trí phải sinh cú pháp tool-calling / Playwright selector phức tạp; không bắt mô hình kỹ thuật siêu lý trí phải tự diễn cảm xúc hay sự chần chừ của con người mà không có cơ chế hiệu chỉnh. | Trace span trong `trace/` ghi rõ `llm_role` (`default` / `coder` / `behavior` / `embedding`) cho 100% lệnh gọi. |
| **`INV-H07`** | **Rào Chắn Đạo Đức & Chống Nhân Hóa** | Mọi dữ liệu phỏng vấn/khảo sát người thật nhập vào hệ thống phải qua bước phi danh hóa (`anonymization`) và gắn cờ đồng thuận (`consent_id`). Chế độ phỏng vấn nội tâm tác tử (*Analysis Interview*) bắt buộc giữ chế độ `readonly=True` và kích hoạt cảnh báo ranh giới mô phỏng khi có dấu hiệu nhân hóa quá mức. | Unit/integration test kiểm tra `readonly` bất biến trên `episodes.jsonl` và audit log đồng thuận dữ liệu. |
| **`INV-H08`** | **Nghiệm Thu Thực Nghiệm Qua Web UI (*PO-First Verifiability*)** | Mọi giai đoạn `G1 → G4` chỉ được bàn giao nghiệm thu khi đã hoàn tất cả hai tầng: (1) tầng kỹ thuật hậu trường (`pytest`, tái lập, build & triển khai sống trên Docker Desktop local `http://localhost:5173`), và (2) giao diện Web UI kèm kịch bản PO tự bấm kiểm chứng trong 5–10 phút bằng ngôn ngữ sản phẩm (không yêu cầu PO đọc code/JSON/log thô). Mọi báo cáo gửi PO trên chat bắt buộc tuân theo khung 3 câu hỏi: *(i) Hôm nay nhân vật "người" hơn ở điểm nào? (ii) PO bấm màn hình nào trên Web UI để tự kiểm chứng? (iii) Giới hạn nào còn tồn tại & cần PO chốt gì?* | Stack local `http://localhost:5173` chạy xanh (`healthy`), Frontend build 0 lỗi TypeScript, có sẵn dữ liệu/phiên chạy đối chiếu Trước ↔ Sau hiển thị trực quan trên Web UI cho PO UAT. |

---

## PHẦN II — BẢN ĐỒ KẾ THỪA MÃ NGUỒN (AS-IS → TO-BE ARCHITECTURE)

Để tránh xây lại những gì bạn đã làm rất tốt ở UrbanSim v3, Bản Hiến pháp phân định rạch ròi giữa **Nền móng Kế thừa** và **Lỗ hổng Lõi Con Người cần lắp ghép**:

### 2.1. Kiểm kê Nền móng Hiện hành vs. Lỗ hổng Cần Bổ Khuyết

| Tầng Kiến trúc | Đã có sẵn trong `packages/agentsociety2/` (KẾ THỪA NGUYÊN VẸN) | Lỗ hổng "Tính Con Người" Cần Lắp Ghép (PHẠM VI HIẾN PHÁP) |
|---|---|---|
| **Hồ sơ & Tâm lý** | `backend/services/urban_sim/persona_psych.py` (Big Five, 5 năng lực, 6 kênh thông tin), `routine_compiler.py` (lịch 24h theo zone/checkpoint) | `PersonAgent` nhận `profile` phẳng, chưa có **ISS 3 lớp (L0/L1/L2)**, chưa có **`revise_identity()`** tiến hóa hàng ngày, chưa có **mâu thuẫn nội tại & quy tắc từ chối**, chưa có **Rich Grounding Pipeline** từ phỏng vấn/khảo sát thật. |
| **Sinh lý & Đời sống** | `contrib/env/human_state_env.py` (`energy, hunger, health, stress, mood, fatigue, social_need, life_state`) | Số liệu sinh lý mới chỉ là chuỗi text phụ trợ; chưa điều biến **băng thông chú ý (*attention bandwidth*)**, **điểm ấn tượng (*poignancy bias*)**, và **ngưỡng bỏ cuộc khi dùng phần mềm khó**. |
| **Trí nhớ & Phản tư** | `agent/memory.py` (`ExtractedMemoryEpisode` 9 loại + `importance: 0..1`), `agent/memory_runtime.py` (`MEMORY.md`, `day_rollover_consolidation`), `ServiceProxy.llm.embedding` slot | `AgentMemoryStore.search()` vẫn là **substring scan** (`q in json.dumps()`); chưa dùng embedding; chưa có **Retrieve 3 chiều ($R \times V \times I$)**; chưa có **Hierarchical Reflection (`depth` + `evidence_refs`)**; chưa có **Post-Chat & Post-Tool Reflection**. |
| **Bất đối xứng Tri thức & Xã hội** | `contrib/env/social_fabric_env.py` (đồ thị quan hệ, 3 kênh giao tiếp, `InformationItem` diffusion) | Chưa có **Personal Epistemic & Spatial Map** (ai biết khu nào, ai biết chức năng phần mềm nào, ai chưa biết phải đi hỏi); chưa có **Social Cooldown** & **Dynamic Relationship Summary** ở tầng nhận thức `PersonAgent`. |
| **Thế giới Mở & Công cụ** | `contrib/env/web_app_browser.py` (`WebAppBrowserEnv`), `contrib/env/external_channel_gateway.py` (`ExternalChannelGatewayEnv` + `ConnectorTape` + `tainted_untrusted.json` + `naturalize_support_question`) | Kết quả thao tác phần mềm và câu trả lời từ API/CSKH chưa chảy vào **Personal Tool-Epistemic Map** và **Post-Tool Reflection** có `poignancy` để tác tử thực sự *học và đổi hành vi* ở các bước sau. |
| **Khoa học & Đánh giá** | `backend/services/urban_sim/competency.py` (6 khung đo năng lực + G-Eval), `experiments_lab.py` (Multi-Seed CI 95% + A/B), `reproducibility.py` (LLM/Connector Tape), `skills/analysis/harness/` (5-phase + gates) | Thiếu **8-Distortion Audit**, thiếu **Say–Do Gap Auditor** (so sánh lời nói vs. hành động thực trên web/API/kinh tế), thiếu **TVD & Human Test–Retest Ceiling**, thiếu **Convergent/Divergent Classifier**, thiếu **Automated Cognitive Ablation Runner**. |
| **Kiến trúc Mô hình** | `config/config.py` + `agent/service_proxy.py` (`LLMClients`: `default`, `coder`, `embedding`) | Chưa tách **`LLMClients.behavior`** (`AGENTSOCIETY_BEHAVIOR_LLM_*`) để tách **CPU điều phối công cụ** khỏi **GPU mô phỏng hành vi người** + kiểm soát hội chứng quá lịch sự RLHF. |

### 2.2. Luồng Vòng Đời Nhận Thức Đích Của `PersonAgent` (To-Be Cognitive Loop)

```mermaid
flowchart TB
    subgraph ENV["🌐 THÀNH PHỐ MỞ (Open-World Environments)"]
        HS["HumanStateEnv\n(energy, stress, mood, fatigue)"]
        SF["SocialFabricEnv\n(nearby, contact, building chat)"]
        WA["WebAppBrowserEnv\n(Playwright Web Software)"]
        EX["ExternalChannelGatewayEnv\n(REST / MCP / CSKH / EvidenceAtlas)"]
        GE["Behavioral Econ & Mobility Envs\n(Trust, Public Goods, Economy)"]
    end

    subgraph SOUL["🧠 LÕI CON NGƯỜI TRONG PersonAgent (Smallville's Soul + Post-Smallville)"]
        direction TB
        ISS["1. ISS 3 Lớp (L0 Innate · L1 Rich Learned · L2 Evolving Currently)\n+ Contradictions & Behavioral Friction"]
        ATT["2. Bounded Perception & Attention Filter\n(Điều biến bởi HumanState stress/fatigue + Personal Epistemic Map)"]
        RET["3. Hybrid 3D Memory Retrieval\nScore = w_r·Recency + w_v·Relevance(Embed) + w_i·Importance"]
        DEC{"4. Dual-Model Router\nCPU ↔ GPU"}
        GPU["GPU Hành Vi (behavior LLM)\nCảm xúc · Ý định · Từ chối · Đối thoại · Đánh giá chủ quan"]
        CPU["CPU Điều Phối (default/coder LLM)\nKế hoạch tool · Thao tác WebApp · Gọi API/MCP · JSON Schema"]
        REF["5. Hierarchical & Post-Event Reflection\n• Post-Chat (planning + memo thought)\n• Post-Tool/Support (kinh nghiệm phần mềm)\n• Focal-Point Depth≥1 Reflection\n• Daily revise_identity() → L2"]
        MEM[("Workspace Memory\n• episodes.jsonl (+ embeddings, poignancy)\n• reflections.jsonl (depth, evidence_refs)\n• epistemic_map.json (spatial + tool)\n• MEMORY.md (compiled view)")]
    end

    subgraph SCI["📏 HẠ TẦNG KIỂM CHỨNG KHOA HỌC (Analysis Harness & Lab)"]
        AUD["8-Distortion Audit\n+ Say–Do Gap Matrix"]
        STAT["Test–Retest · TVD · Bootstrap\nConvergent vs. Divergent"]
        ABL["Automated Ablation Runner\n+ Empirical Calibration Gate"]
    end

    HS --> ATT
    SF --> ATT
    WA --> ATT
    EX --> ATT
    GE --> ATT

    ISS --> DEC
    ATT --> RET
    MEM <--> RET
    RET --> DEC
    DEC --> GPU
    DEC --> CPU
    GPU -->|"Ý định chủ quan\n(bỏ cuộc / hỏi / đồng ý / từ chối)"| CPU
    CPU -->|"Hành động thực"| WA
    CPU -->|"Gọi API / CSKH"| EX
    GPU -->|"Lời thoại tự nhiên"| SF
    CPU -->|"Giao dịch / Di chuyển"| GE

    WA & EX & SF & GE -->|"Kết quả thực + Poignancy"| REF
    REF --> MEM
    REF -->|"Cập nhật L2 cuối ngày"| ISS

    MEM & WA & EX & SF & GE --> AUD --> STAT --> ABL

    style ENV fill:#e8f4f8,stroke:#2980b9
    style SOUL fill:#fff8e7,stroke:#d35400
    style SCI fill:#eafaf1,stroke:#27ae60
```

---

## PHẦN III — ĐỀ CƯƠNG 5 GIAI ĐOẠN PHÁT TRIỂN & CỔNG NGHIỆM THU CỨNG

Mỗi giai đoạn dưới đây là một **Hợp đồng Nghiệm thu Độc lập**. Cấu trúc bắt buộc: **Đầu vào → Phạm vi Kỹ thuật → Đầu ra → Phương pháp Kiểm chứng → Cổng Nghiệm Thu Cứng (`Exit Gate`)**.

---

### GIAI ĐOẠN 0 (`GATE G0`): KHÓA ĐƯỜNG CƠ SỞ & ĐO LƯỜNG HIỆN TRẠNG (*Baseline Lock & Cognitive Telemetry*)
> **Thời lượng dự kiến:** 2–3 tuần
> **Mục tiêu cốt lõi:** Trước khi viết bất kỳ thuật toán "tính con người" nào, ta phải thiết lập thước đo đường cơ sở khách quan trên chính phiên bản AgentSociety hiện hành. Không có số đường cơ sở G0, mọi tuyên bố "cải thiện" ở các giai đoạn sau đều là cảm tính.

#### 1. Đầu vào Bắt buộc (`Inputs & Entry Criteria`)
- Mã nguồn `packages/agentsociety2/` ở nhánh sạch (`git status` sạch, `uv run pytest` hiện hữu PASS 100%).
- 3 Kịch bản Chuẩn Vàng (*Golden Benchmark Scenarios*) được chọn làm bộ đối chứng cố định xuyên suốt 4 giai đoạn sau:
  1. **Suite A — Thành phố Mở & Công cụ Thực (*Open-World Software & Support Suite*):** Tối thiểu 10 tác tử (BQL + Cư dân từ `seed_mulberrylane.py`) chạy ≥ 2 ngày mô phỏng trên `HumanStateEnv` + `SocialFabricEnv` + `WebAppBrowserEnv` (chế độ replay/sandbox an toàn) + `ExternalChannelGatewayEnv` (kèm `ConnectorTape` đóng băng để tái lập) + bộ câu hỏi Pre/Post/Debrief (`QuestionnaireStep`).
  2. **Suite B — Kinh tế Hành vi & Áp lực Xã hội (*Behavioral & Pressure Suite*):** `trust_game` + `public_goods` + `SimpleSocialSpace` có tình huống xung đột/yêu cầu vô lý (tối thiểu 20 tác tử, 20 steps) để đo *refusal rate*, *variance compression*, và *hyper-rationality*.
  3. **Suite C — Dịch chuyển & Hành vi Thường nhật (*Daily Mobility Suite*):** `examples/v2/daily_mobility/` có sẵn ground truth (`daily_intentions.json`, `gyration_radius.csv`).
- Cấu hình LLM chuẩn và ngân sách chạy (`max_cost_usd`) được chốt cùng 1 phiên bản model làm mốc tham chiếu cố định.

#### 2. Phạm vi Triển khai Kỹ thuật (`Target Scope`)
- Chuẩn hóa bộ **Cognitive Telemetry Spans** trong `agentsociety2/trace/span.py` và `PersonAgent`: ghi nhận đầy đủ số lượt `memory_search` hit/miss, số ký ức nạp vào prompt, độ dài prompt cache hit, loại hành động thực (`web_action`, `external_channel`, `social_chat`, `abandon_or_refuse`), và token/cost theo vai trò.
- Xây dựng gói script đóng băng 3 Golden Suites (kèm `ConnectorTape` & `LLMReplayTape` mẫu) tại `packages/agentsociety2/benchmarks/humanity_charter/`.
- Chạy thu thập số liệu Baseline (ít nhất $K = 5$ seeds độc lập cho Suite B & C; $K = 3$ seeds với `ConnectorTape` đóng băng cho Suite A) để lập hồ sơ hiện trạng.

#### 3. Đầu ra Bắt buộc (`Deliverable Artifacts`)
1. `benchmarks/humanity_charter/suites/` — 3 bộ cấu hình Golden Suites (`suite_a_open_world.json`, `suite_b_behavioral.json`, `suite_c_mobility.json`) kèm mã băm SHA-256 cố định.
2. `benchmarks/humanity_charter/baseline_g0/baseline_report.json` — Hồ sơ định lượng hiện trạng gồm:
   - Behavioral action entropy (Shannon entropy trên phân phối hành động giữa các tác tử)
   - Cross-agent variance (phương sai câu trả lời `QuestionnaireStep` và lựa chọn hành vi)
   - Refusal / pushback rate trong tình huống có áp lực (Suite B) và tỷ lệ bỏ cuộc/hỏi trợ giúp hợp lý khi gặp lỗi UX (Suite A)
   - Memory retrieval precision@K (đo thủ công/bán tự động trên 30 truy vấn ký ức mẫu của `AgentMemoryStore.search()` hiện hành)
   - Prompt prefix cache hit ratio (`cached_input / input` từ `LLM_STATS.json`)
   - Task completion & Lostness baseline trên `WebAppBrowserEnv` (từ `competency.py`)
3. `tests/test_humanity_baseline_contract.py` — Bộ test tự động xác minh telemetry spans và tính toàn vẹn của 3 bộ suite.

#### 4. Phương pháp Kiểm chứng Nghiêm ngặt (`Verification Protocol`)
- Chạy `uv run pytest tests/test_humanity_baseline_contract.py tests/test_prompt_cache_layout.py` → 0 lỗi.
- Chạy kiểm tra tái lập: chạy lại 1 seed của Suite A & Suite B bằng `LLMReplayTape` + `ConnectorTape` → so sánh canonical event hash phải khớp **100%**.
- Đối soát thủ công 10 trace hoàn chỉnh từ Suite A & Suite B để ghi nhận danh mục các lỗi "giả người" tiêu biểu làm bằng chứng đối chiếu (VD: tác tử quên câu trả lời CSKH ở bước trước do không khớp substring; 10 tác tử trả lời debrief giống nhau gần như nguyên văn).

#### 5. Cổng Nghiệm Thu Cứng — `EXIT GATE G0`
- [ ] Cả 3 Golden Suites chạy hoàn tất không crash, có `baseline_report.json` đầy đủ 6 nhóm chỉ số.
- [ ] Tái lập bằng Replay Tape đạt **100% canonical hash parity** (`INV-H03`).
- [ ] Đã khóa mã băm SHA-256 của 3 bộ đề kiểm chứng — cấm sửa mềm đề ở các giai đoạn sau.
- **Điều kiện NO-GO:** Nếu không tái lập được cùng seed hoặc thiếu số liệu baseline của bất kỳ Suite nào → **DỪNG, không sang Giai đoạn 1**.

---

### GIAI ĐOẠN 1 (`GATE G1`): NHÂN CÁCH 3 LỚP, TIẾN HÓA BẢN SẮC & BẤT ĐỐI XỨNG TRI THỨC (*Deep Persona, ISS 3-Layer & Epistemic Asymmetry*)
> **Thời lượng dự kiến:** 6–8 tuần
> **Mục tiêu cốt lõi:** Xóa bỏ tình trạng "nhãn nhân khẩu học mỏng" và "25 bản sao lịch sự giống nhau". Đưa cấu trúc **ISS 3 lớp + `revise_identity()` + Bất đối xứng Tri thức** của Smallville kết nối liền mạch với `persona_psych.py`, `HumanStateEnv`, `WebAppBrowserEnv` và `ExternalChannelGatewayEnv`.

#### 1. Đầu vào Bắt buộc (`Inputs & Entry Criteria`)
- **Bắt buộc:** `GATE G0 = PASS` và có `baseline_report.json`.
- Mã nguồn hiện hữu: `agent/person.py`, `agent/person_prompt.py`, `backend/services/urban_sim/persona_psych.py`, `routine_compiler.py`, `contrib/env/human_state_env.py`.
- Mẫu dữ liệu đời sống thật (hoặc bộ phỏng vấn/hồ sơ nhân sự BQL & cư dân mẫu đã phi danh hóa — tối thiểu 10 hồ sơ sâu > 500 từ/người) để kiểm thử **Rich Persona Grounding Pipeline**.

#### 2. Phạm vi Triển khai Kỹ thuật (`Target Scope`)
1. **Chuẩn hóa Schema `PersonIdentitySpec` (ISS 3 lớp — tương thích ngược 100% với `profile` cũ):**
   - Tạo module `agentsociety2/agent/identity.py`:
     - **L0 (`innate`):** Tính cách nền bất biến (liên kết trực tiếp từ `big_five` của `persona_psych.py` + 3–5 đặc tính cốt lõi + `decision_biases`).
     - **L1 (`learned` & `life_texture`):** Tiểu sử đời sống đuôi dài (*rich self-report* 300–1.500 từ), kinh nghiệm công việc/công nghệ (`digital_literacy`, `trust_in_bql`), thói quen đặc thù (`quirks`), và **`contradictions`** (các cặp mâu thuẫn nội tại giữa giá trị tự nhận *stated* và xu hướng hành vi thực *actual*, cùng **`friction_thresholds`** — ngưỡng bực bội/từ chối/bỏ cuộc).
     - **L2 (`currently` & `daily_outlook`):** Trạng thái sống động hiện tại (mục tiêu hôm nay, mối bận tâm nổi bật, ấn tượng gần nhất về đồng nghiệp/hệ thống) — lưu tách tại `workspace/state/identity_l2.json`, cập nhật qua cơ chế **`revise_identity()`** mỗi khi chuyển ngày mới (`day_rollover`).
   - Xây hàm render `render_iss_block()` nạp vào `<agent>` trong `person_prompt.py` (tuyệt đối KHÔNG chạm vào `BASE_RULES_TEMPLATE` theo `INV-H02`).
2. **Động cơ Tiến hóa Bản sắc `revise_identity()` (Kế thừa và nâng cấp từ `plan.py` của Smallville):**
   - Chạy tự động tại ranh giới chuyển ngày trong `PersonMemoryRuntime` (cùng pha với `day_rollover_consolidation` đã có sẵn ở `memory.py:586`!).
   - Đầu vào: L2 cũ + `MEMORY.md` + tóm tắt sự kiện nổi bật trong ngày (cả sự kiện xã hội lẫn trải nghiệm phần mềm/CSKH) + xu hướng `HumanStateEnv` (VD: bị quá tải stress liên tục 2 ngày).
   - Đầu ra: `identity_l2.json` mới có version history (`identity_l2_history.jsonl`) để truy vết sự biến đổi nhân cách qua thời gian.
3. **Bản đồ Tri thức Cá nhân Hóa (`PersonalEpistemicMap` — Nâng cấp `SpatialMemory` của Smallville cho Thành phố Mở):**
   - Tạo module `agentsociety2/agent/epistemic_map.py`, lưu tại `workspace/state/epistemic_map.json`, gồm 2 cây tri thức riêng biệt cho từng tác tử:
     - **Spatial Tree:** Các khu vực/điểm mốc vật lý tác tử thực sự biết hoặc đã đi qua (tương tự `MemoryTree` Smallville).
     - **Tool & Procedural Knowledge Map:** Các màn hình phần mềm (`web_routes_known`), công cụ/API (`external_channels_known`), và quy trình nghiệp vụ (`procedures_known`, kèm độ tin cậy `confidence: 0..1` và nguồn `source: direct_experience | colleague | support_cskh | rumor`).
   - Tự động cập nhật khi tác tử đi qua khu vực mới, mở thành công một route trên `WebAppBrowserEnv`, nhận thông tin từ `SocialFabricEnv`, hoặc nhận hướng dẫn từ `ExternalChannelGatewayEnv`.
   - Quy tắc bất đối xứng: tác tử **không được tự ý giả định biết một quy trình/màn hình chưa có trong `epistemic_map.json`** — buộc phải khám phá, hỏi hàng xóm/đồng nghiệp (`SocialFabricEnv`), hoặc hỏi CSKH (`ExternalChannelGatewayEnv`) tùy theo `digital_literacy` và `extraversion`!
4. **Rich Persona Grounding Pipeline (`agentsociety2/agent/persona_grounding.py`):**
   - Hỗ trợ 3 chế độ tạo population:
     - `interview_import`: Chưng cất trực tiếp từ bản ghi phỏng vấn sâu / khảo sát định tính thành `PersonIdentitySpec` (có gắn `consent_id` + `anonymized=True` theo `INV-H07`).
     - `survey_anchored`: Neo vào phân phối khảo sát chuẩn (GSS / khảo sát cư dân thật).
     - `exploratory_enriched`: Sinh từ `persona_psych.py` + LLM enrichment có kiểm soát đa dạng (bắt buộc gắn nhãn `UNVERIFIED_EXPLORATORY` theo `INV-H05`).
5. **Nâng cấp `routine_compiler.py` & `daily-guidance` skill:**
   - Cho phép phá vỡ lịch trình mềm (*soft routine disruption*) dựa trên `HumanStateEnv` (`stress`/`fatigue`/`hunger`), `identity_l2.currently`, và sự kiện ngoại sinh — xóa bỏ lỗi lịch 9-segment đồng nhất mọi persona.

#### 3. Đầu ra Bắt buộc (`Deliverable Artifacts`)
1. Mã nguồn đã tích hợp & chạy ổn định:
   - `agentsociety2/agent/identity.py` (`PersonIdentitySpec`, `IdentityL2State`, `revise_identity`)
   - `agentsociety2/agent/epistemic_map.py` (`PersonalEpistemicMap`)
   - `agentsociety2/agent/persona_grounding.py` (3-mode grounding pipeline)
   - Bản cập nhật `person.py`, `person_prompt.py`, `memory_runtime.py`, `routine_compiler.py` (tương thích ngược 100% với `profile` cũ không có L0/L1/L2).
2. Bộ kiểm thử tự động:
   - `tests/test_identity_iss_lifecycle.py` (tạo, serialize/restore qua Ray workspace, `revise_identity()` day rollover, backward-compatibility với dict profile cũ).
   - `tests/test_epistemic_asymmetry.py` (2 tác tử có `epistemic_map` khác nhau phải thể hiện hành vi tra cứu/hỏi CSKH khác nhau).
   - `tests/test_persona_grounding_privacy.py` (kiểm tra `INV-H05` nhãn calibration & `INV-H07` phi danh hóa).
3. `benchmarks/humanity_charter/gate_g1/g1_verification_report.json` — So sánh định lượng trực tiếp với `baseline_report.json` của G0 trên cả 3 Golden Suites.

#### 4. Phương pháp Kiểm chứng Nghiêm ngặt (`Verification Protocol`)
- **Kiểm tra Tương thích Ngược & Cache:** Chạy toàn bộ `uv run pytest` (bao gồm `test_prompt_cache_layout.py`, `test_agent_state_regressions.py`, `test_resume_cursor.py`).
- **Kiểm chứng Tiến hóa L2:** Chạy Suite A tối thiểu 3 ngày mô phỏng → xác minh 100% tác tử hoạt động có `identity_l2_history.jsonl` cập nhật thực sự theo sự kiện đã trải qua (không lặp nguyên văn bản ngày 1 và không hallucinate sự kiện chưa từng xảy ra).
- **Kiểm chứng Bất đối xứng Tri thức (A/B Test có kiểm soát trên Suite A):** Cho 2 nhóm nhân viên BQL làm cùng một nghiệp vụ trên `WebAppBrowserEnv`: Nhóm *Experienced* (có sẵn route/procedure trong `epistemic_map`) vs. Nhóm *Novice* (`epistemic_map` rỗng). Đo tỷ lệ kích hoạt `ExternalChannelGatewayEnv` (hỏi CSKH) hoặc hỏi đồng nghiệp và chỉ số Lostness (`competency.py`).
- **Kiểm chứng Đa dạng Hành vi (Suite B):** So sánh *Behavioral Action Entropy* và *Cross-agent Variance* giữa Population G1 vs. Baseline G0 (trên cùng seed/model).

#### 5. Cổng Nghiệm Thu Cứng — `EXIT GATE G1`
- [ ] **100% Regression PASS:** Toàn bộ `uv run pytest` cũ + 3 file test G1 mới PASS; `prompt_cache_hit_ratio` không sụt quá **5%** so với G0 (`INV-H02`).
- [ ] **Tăng đa dạng hành vi rõ rệt (Suite B):** Behavioral Action Entropy tăng tối thiểu **≥ 25%** và phương sai phản hồi giữa các tác tử tăng tối thiểu **≥ 30%** so với Baseline G0 (không còn hiện tượng 20 bản sao giống hệt nhau).
- [ ] **Chứng minh Bất đối xứng Tri thức thực (Suite A):** Nhóm *Novice* có tỷ lệ tìm kiếm trợ giúp (`ExternalChannelGatewayEnv` / `SocialFabricEnv`) cao hơn nhóm *Experienced* có ý nghĩa thống kê ($p < 0,05$), đồng thời *Novice* sau khi được CSKH hướng dẫn thành công sẽ cập nhật `epistemic_map.json` và không phải hỏi lại cùng câu hỏi ở ngày kế tiếp.
- [ ] **Bằng chứng Tiến hóa L2:** ≥ 90% tác tử có biến đổi L2 `currently` có căn cứ thực tế từ log ngày trước (tỷ lệ hallucination sự kiện không tồn tại trong `identity_l2_history.jsonl` phải **< 5%** khi kiểm toán).
- [ ] **Bảo toàn Thành phố Mở (`INV-H01`):** Tỷ lệ hoàn thành tác vụ kỹ thuật trên `WebAppBrowserEnv` của nhóm *Experienced* không thấp hơn G0 quá 3%.
- **Điều kiện NO-GO:** Nếu entropy không tăng đáng kể, hoặc prompt prefix cache bị vỡ, hoặc *Novice* tự "thần giao cách cảm" biết màn hình chưa từng học → **FAIL GATE G1, quay lại tinh chỉnh**.

---

### GIAI ĐOẠN 2 (`GATE G2`): ĐỘNG CƠ TRÍ NHỚ 3 CHIỀU & PHẢN TƯ PHÂN TẦNG (*Smallville Memory Engine + Tool-Aware Reflection*)
> **Thời lượng dự kiến:** 6–8 tuần
> **Mục tiêu cốt lõi:** Lắp "bộ nhớ sống" thực thụ cho `PersonAgent`. Chấm dứt hoàn toàn việc tìm ký ức bằng substring scan; thay bằng **Retrieval 3 chiều ($R \times V \times I$)** có embedding, **Poignancy được điều biến bởi trạng thái sinh lý**, **Hierarchical Reflection có chuỗi bằng chứng (`depth` + `evidence_refs`)**, và **Post-Chat / Post-Tool Reflection** để tác tử thực sự *học từ giao tiếp và học từ phần mềm*.

#### 1. Đầu vào Bắt buộc (`Inputs & Entry Criteria`)
- **Bắt buộc:** `GATE G1 = PASS`.
- Mã nguồn hiện hữu: `agent/memory.py`, `agent/memory_runtime.py`, `agent/service_proxy.py` (`ServiceProxy.llm.embedding`), `agent/person_tools.py`, `contrib/env/social_fabric_env.py`, `contrib/env/web_app_browser.py`, `contrib/env/external_channel_gateway.py`.
- Bộ **50 Truy vấn Ký ức Đánh nhãn Chuẩn (*Memory Retrieval Golden Query Set*)** trích từ log thực tế của Suite A & Suite B (trong đó có ít nhất 25 truy vấn *đồng nghĩa / không trùng từ khóa* — nơi substring search chắc chắn thất bại, VD: ký ức ghi *"bị kẹt lỗi 500 ở màn hình thu phí căn hộ B12"*, truy vấn hỏi *"vấn đề thanh toán cư dân hôm qua"*).

#### 2. Phạm vi Triển khai Kỹ thuật (`Target Scope`)
1. **Động cơ Truy xuất Ký ức 3 Chiều (`HybridMemoryRetriever` trong `agent/memory_retrieval.py`):**
   - Tích hợp lưu trữ embedding vào `workspace/memory/embeddings.bin` (hoặc JSONL/numpy nhẹ, gắn key `episode_id`) thông qua `ServiceProxy.llm.embedding` (tự động cache, chỉ embed 1 lần cho mỗi episode mới).
   - Công thức điểm chuẩn hóa có cấu hình (`MemoryRetrievalWeights` — mặc định kế thừa tỷ lệ Smallville `[0.5, 3.0, 2.0]` nhưng **không hardcode**, cho phép tune theo experiment):
     $$\text{Score}(e, q, t) = \frac{w_r \cdot \tilde{R}(e, t) + w_v \cdot \tilde{V}(e, q) + w_i \cdot \tilde{I}(e)}{w_r + w_v + w_i}$$
   - **Khắc phục triệt để 2 lỗi lịch sử của Smallville gốc:**
     - **Recency theo thời gian thực mô phỏng (không đảo chiều index!):** $R(e, t) = \exp(-\lambda \cdot \Delta t_{\text{hours}}(t, e.\text{last\_accessed}))$, mặc định $\lambda = 0,035/\text{giờ}$ (nửa đời nhớ gần ~20 giờ mô phỏng, có thể cấu hình; bảo đảm ký ức *mới truy xuất nhất* luôn có Recency cao nhất!).
     - **Degraded Mode minh bạch:** Khi không cấu hình `embedding` model (VD trong unit test không mạng), tự động chuyển sang BM25/token-overlap có ghi log rõ ràng `retrieval_mode="lexical_fallback"` (không im lặng giấu chế độ).
   - Cập nhật `last_accessed` cho top-K nodes được truy xuất; thay thế hoàn toàn `AgentMemoryStore.search()` (giữ `memory_search` tool interface tương thích ngược, nâng cấp ruột + tự động nạp *contextual recalled memories* vào `<memory_context>` dựa trên quan sát bước hiện tại!).
2. **Hiệu chỉnh Poignancy & Băng thông Chú ý Có Điều Biến Sinh Lý (`BoundedPerceptionFilter`):**
   - Nâng cấp `ExtractedMemoryEpisode` thêm `poignancy_raw` (hoặc tái sử dụng và hiệu chỉnh `importance` 0.0–1.0 với rubric 5 mức kiểu Smallville: `0.1` sinh hoạt thường lệ/idle → `0.9–1.0` biến cố lớn/xung đột/lỗi phần mềm chặn việc), cộng thêm biên độ điều biến từ `HumanStateEnv`:
     - Khi `stress >= 0.7` hoặc `fatigue >= 0.7`: thu hẹp *attention bandwidth* (chỉ chú ý top-$k$ sự kiện gần/khẩn cấp nhất, bỏ lỡ chi tiết ngoại biên như người thật đang căng thẳng!) và khuếch đại `importance` của các sự kiện xung đột/thất bại.
3. **Động cơ Phản tư Phân tầng (`HierarchicalReflectionEngine` trong `agent/reflection.py`):**
   - Lưu trữ chuyên biệt tại `workspace/memory/reflections.jsonl` với schema:
     ```json
     {
       "id": "ref_00012",
       "kind": "focal_insight | post_chat_planning | post_chat_memo | post_tool_lesson",
       "depth": 2,
       "text": "...",
       "importance": 0.82,
       "evidence_refs": ["ep_0041", "ref_00004"],
       "target_entity": "agent:5 | route:/fees/billing | connector:evidence_atlas",
       "created_at": "...",
       "last_accessed": "...",
       "reinforcement_count": 1
     }
     ```
   - **3 Bộ kích hoạt Phản tư:**
     - **Trigger A — Focal-Point Reflection (Kế thừa Smallville):** Khi tổng `importance` tích lũy vượt ngưỡng `reflection_importance_threshold` (VD: `12.0` trên thang `0..1` ≈ `150` trên thang `1..10`) → sinh 3 *focal points* → dùng `HybridMemoryRetriever` lấy top-15 → sinh insights kèm `evidence_refs` bắt buộc hợp lệ (tự validate `evidence_refs` tồn tại thật trong store; tính `depth = 1 + max(depth của evidence)`).
     - **Trigger B — Post-Chat Reflection + Relationship Digest (cho `SocialFabricEnv`):** Ngay sau cuộc hội thoại đáng kể → sinh `post_chat_planning` (ảnh hưởng kế hoạch/hành động) + `post_chat_memo` (ấn tượng/độ tin cậy với đối phương); kết hợp **Social Interaction Cooldown** (cấu hình theo thời gian mô phỏng, tránh spam chat lặp) và **Pre-Chat Relationship Recall** (trước khi đáp lời ai, tự retrieve ký ức về người đó!).
     - **Trigger C — Post-Tool & Post-Support Reflection (Độc bản cho Thành phố Mở):** Ngay sau khi `WebAppBrowserEnv` gặp lỗi/thành công đáng nhớ hoặc `ExternalChannelGatewayEnv` trả về hướng dẫn từ CSKH/API → sinh `post_tool_lesson` gắn `target_entity` (route/connector) + cập nhật ngược vào `PersonalEpistemicMap`!
   - **Reinforcement & Decay thông minh (vượt Smallville):** Không xóa cứng sau 30 ngày; mỗi lần một thought được truy xuất và xác nhận bởi bằng chứng mới thì tăng `reinforcement_count`, nếu bị mâu thuẫn bởi bằng chứng mới thì ghi nhận `superseded_by` (cho phép con người *đổi ý*!).
   - Đồng bộ chiếu các reflection `depth >= 1` có `importance >= 0.7` lên `MEMORY.md` mà vẫn giữ giới hạn `max_memory_chars`.

#### 3. Đầu ra Bắt buộc (`Deliverable Artifacts`)
1. Mã nguồn mới & nâng cấp:
   - `agentsociety2/agent/memory_retrieval.py` (`HybridMemoryRetriever`, `MemoryRetrievalWeights`)
   - `agentsociety2/agent/reflection.py` (`HierarchicalReflectionEngine`, 3 triggers + evidence validator)
   - Bản cập nhật `memory.py`, `memory_runtime.py`, `person.py`, `social_fabric_env.py` (hook cooldown + pre-chat recall).
2. Bộ kiểm thử tự động:
   - `tests/test_memory_3d_retrieval.py` (kiểm chứng công thức R×V×I, chứng minh recency KHÔNG bị đảo chiều như bug Smallville gốc, kiểm chứng fallback lexical, benchmark tốc độ O(N) dưới 10ms cho 1.000 episodes).
   - `tests/test_hierarchical_reflection.py` (validate `evidence_refs` 100% tồn tại, `depth` tăng chính xác khi reflection chồng lên reflection, `superseded_by` khi có bằng chứng mâu thuẫn).
   - `tests/test_post_tool_and_chat_learning.py` (kiểm chứng agent nhớ hướng dẫn CSKH từ `ExternalChannelGatewayEnv` khi quay lại `WebAppBrowserEnv` ở bước sau mà không cần hỏi lại).
3. `benchmarks/humanity_charter/gate_g2/g2_retrieval_and_learning_report.json` — Kết quả trên 50 Golden Queries + kết quả Suite A/B/C so với G0 & G1.

#### 4. Phương pháp Kiểm chứng Nghiêm ngặt (`Verification Protocol`)
- **Đánh giá IR trên 50 Golden Queries:** Đo **Recall@5** và **MRR (Mean Reciprocal Rank)** giữa `AgentMemoryStore.search()` (G0 substring) vs. `HybridMemoryRetriever` (G2 3D) — tách riêng nhóm *25 truy vấn đồng nghĩa không trùng từ khóa*.
- **Kiểm thử Học Kinh Nghiệm Khép Kín (*Closed-Loop Software Learning Test* trên Suite A):**
  - Ngày 1: Nhân viên BQL vướng lỗi nghiệp vụ trên `WebAppBrowserEnv` → gọi `ExternalChannelGatewayEnv` hỏi CSKH → nhận câu trả lời → kích hoạt `post_tool_lesson`.
  - Ngày 2 (sau ≥ 15 bước có nhiều nhiễu xen giữa khiến sự kiện trôi khỏi `recent_limit=8`): Giao lại tình huống tương tự (dùng diễn đạt khác từ khóa). Đo **tỷ lệ tự giải quyết thành công ngay lần đầu không hỏi lại CSKH** giữa G1 (không có 3D Retrieve + Post-Tool Reflection) vs. G2.
- **Kiểm tra Chi phí & Độ trễ (`Cost & Latency Guard`):** Đo chi phí LLM/step và latency trung bình mỗi tick trên Suite A/B (vì Smallville gốc thất bại về chi phí khi gọi 50–80 LLM calls/ngày/agent!).

#### 5. Cổng Nghiệm Thu Cứng — `EXIT GATE G2`
- [ ] **Vượt trội Retrieval trên 50 Golden Queries:** Recall@5 trên 25 truy vấn đồng nghĩa đạt **≥ 0,80** (so với baseline substring G0 thường < 0,25) và MRR tăng tối thiểu **≥ +0,35**.
- [ ] **Chứng minh Recency chuẩn:** Unit test khẳng định mọi cặp episode đồng relevance & importance thì episode mới hơn luôn xếp trên (**0 lỗi đảo chiều**).
- [ ] **Toàn vẹn Chuỗi Bằng Chứng Reflection:** **100%** reflection nodes trong `reflections.jsonl` có `evidence_refs` tồn tại thực tế (0 dangling/hallucinated refs), và xuất hiện tự nhiên các chuỗi tư duy `depth >= 2` trong chạy dài ≥ 2 ngày.
- [ ] **Học từ Công cụ & Hỗ trợ thực tế (Suite A):** Tỷ lệ lặp lại câu hỏi đã từng được CSKH giải đáp ở ngày trước giảm tối thiểu **≥ 60%** so với G1; chỉ số Lostness (`competency.py`) ở lần thao tác lặp lại giảm tối thiểu **≥ 25%**.
- [ ] **Kỷ luật Chi phí (vượt nhược điểm Smallville 2023):** Tổng số LLM calls trung bình tăng **≤ 25%** và chi phí USD/step tăng **≤ 20%** so với G1 (nhờ gộp batch reflection + cache embedding, không sa vào bẫy 80 calls/ngày của Smallville).
- [ ] **100% Regression & Replay Parity (`INV-H01`, `INV-H02`, `INV-H03`).**
- **Điều kiện NO-GO:** Nếu chi phí bùng nổ > 30%, hoặc xuất hiện reflection bịa bằng chứng, hoặc agent vẫn hỏi lại đúng câu CSKH đã trả lời hôm trước → **FAIL GATE G2**.

---

### GIAI ĐOẠN 3 (`GATE G3`): LẮP THƯỚC ĐO KHOA HỌC — KIỂM TOÁN MÉO MÓ, SAY–DO GAP & ABLATION TỰ ĐỘNG (*Scientific Measurement & Distortion Audit*)
> **Thời lượng dự kiến:** 6–8 tuần
> **Mục tiêu cốt lõi:** Trao cho AgentSociety "chiếc thước kẻ khoa học" còn thiếu ở cả Smallville lẫn phiên bản hiện tại. Mọi thí nghiệm mô phỏng — dù kiểm chứng hành vi xã hội hay kiểm chứng phần mềm mới — đều tự động xuất **Báo cáo Kiểm toán 8 Dạng Méo Mó**, **Ma trận Khoảng cách Nói–Làm (*Say–Do Gap*)**, **Độ tin cậy Test–Retest / TVD / Phân loại Hội tụ–Phân kỳ**, và **Báo cáo Cắt Bỏ (*Ablation Study*)** chứng minh từng cơ chế ở G1–G2 thực sự có giá trị (`INV-H04`).

#### 1. Đầu vào Bắt buộc (`Inputs & Entry Criteria`)
- **Bắt buộc:** `GATE G2 = PASS`.
- Mã nguồn hiện hữu: `skills/analysis/harness/` (`gates.py`, `validators/`, `report_bundle.py`), `backend/services/urban_sim/experiments_lab.py` (CI 95%, batch admission), `competency.py`, `society/questionnaire.py`.
- Bộ phân phối tham chiếu (Reference Distributions) để kiểm định thuật toán thống kê:
  - Phân phối tổng hợp đã biết (*synthetic ground truth* có chủ đích tiêm từng dạng méo mó) dùng cho unit test độ nhạy của bộ phát hiện 8 dạng méo mó.
  - Dữ liệu công khai có sẵn: `examples/v2/daily_mobility/` ground truth + phân phối hành vi chuẩn công bố trong văn liệu cho `trust_game` & `public_goods` (VD: phân phối mức gửi/trả trung bình & độ lệch chuẩn của người thật trong Berg et al. 1995 / Fehr & Gächter 2000).

#### 2. Phạm vi Triển khai Kỹ thuật (`Target Scope`)
1. **Module Kiểm toán 8 Dạng Méo Mó (`agentsociety2/evaluation/distortion_audit.py`):**
   - Triển khai thuật toán định lượng chuẩn cho trọn bộ **8 dạng méo mó từ nghiên cứu *1,000 People***:
     1. *Shifted Means* (Độ lệch trung bình chuẩn hóa — Standardized Mean Difference / Cohen's $d$)
     2. *Compressed Variance* (Tỷ lệ phương sai $\sigma^2_{\text{sim}} / \sigma^2_{\text{ref}}$; cảnh báo đỏ khi $< 0,65$)
     3. *Distributional Skew* (Wasserstein-1 & Total Variation Distance — TVD)
     4. *Excess Correlations* (Chênh lệch ma trận tương quan Frobenius norm giữa các biến thái độ/hành vi)
     5. *Attitude Collapse* (Tỷ lệ tập trung về 1 lựa chọn trung dung/an toàn hoặc đồng thuận quá mức)
     6. *Ideological / Group Polarization* (Độ tách cực giả tạo giữa các nhóm vai trò — VD BQL vs. Cư dân)
     7. *Amplified Effects* (Phóng đại kích thước hiệu ứng can thiệp so với thực tế/baseline)
     8. *Hyper-Rationality Index* (Độ lệch về phía cân bằng Nash ích kỷ hoặc tối ưu thuần túy trong game/tài chính/phần mềm — bỏ qua mệt mỏi, thói quen, sự tin tưởng phi lý trí)
   - Tích hợp làm validator chính thức trong `skills/analysis/harness/validators/distortion.py` và xuất card trực quan trong HTML report bundle.
2. **Bộ Đo Khoảng Cách Nói–Làm (`SayDoGapAuditor` trong `agentsociety2/evaluation/say_do_gap.py`):**
   - Thiết kế chuẩn ánh xạ `ClaimActionPair` kết nối 2 nguồn dữ liệu thật của AgentSociety:
     - **Lớp NÓI (*Stated*):** `QuestionnaireStep` (Pre/Post/Debrief), `episodes.jsonl` (`type in {commitment, preference, goal}`), và phát ngôn công khai trên `SocialFabricEnv` (`post_building_chat`, `talk_to_nearby`).
     - **Lớp LÀM (*Revealed*):** Hành vi thực tế trong `WebAppBrowserEnv` (có thực hiện đúng quy trình đã cam kết không, có bỏ cuộc giữa chừng không), `ExternalChannelGatewayEnv` (nói "tự làm được" nhưng vẫn gọi CSKH hay ngược lại), `HouseholdEconomyEnv` (nói "sẽ tiết kiệm" vs. mức chi thực), và `trust_game` / `public_goods`.
   - Xuất **Ma trận Say–Do Gap** theo từng cá nhân và toàn quần thể: tỷ lệ nhất quán thực (*behavioral adherence*), tỷ lệ mâu thuẫn có lý do ngữ cảnh (VD: vì `stress` cao hoặc UX lỗi), và tỷ lệ "hứa suông".
3. **Khung Test–Retest, TVD & Phân Loại Hội Tụ / Phân Kỳ (`agentsociety2/evaluation/reliability.py`):**
   - Nâng cấp `experiments_lab.py` với:
     - **Total Variation Distance (TVD)** trên phân phối rời rạc & histogram liên tục, gắn thang đánh giá chuẩn: `TVD < 0.15` (*Strong*), `0.15–0.30` (*Moderate*), `> 0.30` (*Weak*).
     - **Normalized Agreement against Human Test–Retest Ceiling:** $\text{NormAcc} = \text{Acc}_{\text{sim}} / \text{Ceiling}_{\text{human}}$ (không bao giờ đánh giá rời khỏi trần tự nhất quán của con người thật!).
     - **Convergent vs. Divergent Classifier:** Chạy $K$ runs độc lập ($K \ge 10$ cho Suite B/C, $K \ge 5$ cho Suite A với replay/frozen tape), tính hệ số phân tán liên-run (*inter-run dispersion* + bootstrap 1.000 mẫu):
       - Nếu **Hội tụ (*Convergent*)** → báo giá trị trung bình + CI 95%.
       - Nếu **Phân kỳ (*Divergent*)** → cảnh báo không được dùng 1 kịch bản đơn lẻ, tự động phân cụm xuất **Bản đồ Phân phối Kịch bản (*Scenario Distribution Map*)** kèm xác suất từng nhánh tương lai!
4. **Bộ Chạy Cắt Bỏ Tự Động (`AblationRunner` trong `agentsociety2/evaluation/ablation.py` + CLI `agentsociety2 ablation`):**
   - Nhận file khai báo ma trận biến thể (`full`, `no_iss_l2`, `substring_retrieval`, `no_reflection`, `no_contradiction`, `no_epistemic_map`), tự động chạy song song/tuần tự có kiểm soát ngân sách (`max_cost_usd`) và xuất bảng so sánh kèm **p-value (Mann-Whitney U / Wilcoxon / permutation test)** + **Effect Size (Cohen's $d$ / Cliff's $\delta$)**.

#### 3. Đầu ra Bắt buộc (`Deliverable Artifacts`)
1. Gói `agentsociety2/evaluation/` gồm:
   - `distortion_audit.py`, `say_do_gap.py`, `reliability.py`, `ablation.py`, `__init__.py`
2. Tích hợp vào `skills/analysis/harness/` (`validators/distortion.py`, cập nhật `report_bundle.py` hiển thị *Distortion Scorecard* + *Say–Do Matrix* + *Reliability/TVD Badge*) và tích hợp API/service vào `backend/services/urban_sim/experiments_lab.py`.
3. Lệnh CLI chuẩn: `agentsociety2 audit-run <run_dir>` và `agentsociety2 ablation --config <ablation.yaml>`.
4. Bộ kiểm thử tự động:
   - `tests/test_distortion_audit_synthetic.py` (tiêm từng lỗi trong 8 dạng méo mó vào dữ liệu giả lập → chứng minh detector bắt trúng 8/8 với tỷ lệ false positive < 5%).
   - `tests/test_say_do_gap_auditor.py` (kiểm chứng ghép cặp claim-action trên log thật của `WebAppBrowserEnv` + `QuestionnaireStep` + `trust_game`).
   - `tests/test_reliability_and_ablation.py` (kiểm chứng TVD, Convergent/Divergent classification, permutation p-value, và CLI ablation).
5. **Báo cáo Cắt Bỏ G1+G2 Chính Thức** (`benchmarks/humanity_charter/gate_g3/g3_ablation_and_audit_report.html` + `.json`) chạy trên toàn bộ 3 Golden Suites (tối thiểu $K=10$ runs/biến thể cho Suite B & C; $K=5$ runs/biến thể cho Suite A).

#### 4. Phương pháp Kiểm chứng Nghiêm ngặt (`Verification Protocol`)
- **Kiểm chứng Độ nhạy Bộ Đo (Synthetic Injection Test):** Không tin một chiếc thước chưa được hiệu chuẩn! Tạo 8 tập dữ liệu lỗi nhân tạo (VD: cố tình nén phương sai còn 0,3x; cố tình cho 95% tác tử chọn cùng 1 đáp án; cố tình cho 100% tác tử chơi Nash equilibrium) → xác minh `distortion_audit.py` phát hiện chính xác 8/8 dạng lỗi.
- **Kiểm chứng Cắt Bỏ Thực Tế (`INV-H04` Audit):** Chạy `AblationRunner` so sánh **Full (G2)** với từng biến thể tháo bỏ (`no_iss_l2`, `substring_retrieval`, `no_reflection`, `no_epistemic_map`). Mọi thành phần đã xây ở G1 & G2 phải chứng minh đóng góp thực tế; bất kỳ thành phần nào có effect size $\approx 0$ ($p \ge 0,05$ trên mọi chỉ số mục tiêu) phải bị **gắn cờ rà soát/thiết kế lại** trước khi đóng cổng!
- **Kiểm chứng Nhất quán Nhãn Calibration (`INV-H05`):** Xác minh 100% báo cáo chưa gắn ground truth người thật đều hiển thị rõ banner `UNVERIFIED_EXPLORATORY`.

#### 5. Cổng Nghiệm Thu Cứng — `EXIT GATE G3`
- [ ] **Độ chính xác Bộ Đo:** Phát hiện chính xác **8/8 dạng méo mó** trên tập synthetic injection với 0 lỗi công thức toán học (đối chiếu độc lập bằng `scipy`/`numpy`).
- [ ] **Tích hợp Đầu-Cuối:** Mọi thí nghiệm chạy qua `analysis/harness` và `experiments_lab.py` đều tự động xuất *Distortion Scorecard* + *Say–Do Gap Matrix* + *TVD & Convergent/Divergent Badge* mà không cần script rời bên ngoài.
- [ ] **Vượt Cổng Cắt Bỏ (`INV-H04`):** Báo cáo Ablation chứng minh ít nhất **4/4 trụ cột lõi** (ISS 3 lớp + L2 refresh, 3D Memory Retrieval, Hierarchical/Post-Tool Reflection, Personal Epistemic Map) tạo khác biệt có ý nghĩa thống kê ($p < 0,05$) trên ít nhất 1 thước đo chất lượng chính (Entropy/Variance, Recall/Learning, Lostness, hoặc Say–Do Realism).
- [ ] **Kiểm chứng Say–Do Gap chạy thật trên Thành phố Mở (Suite A):** Hệ thống tự động trích xuất và phân tích được tối thiểu **100% các cặp cam kết ↔ thao tác WebApp/CSKH** không bị sót log.
- [ ] **100% `uv run pytest` PASS & Không vi phạm `INV-H01..H07`.**
- **Điều kiện NO-GO:** Nếu bộ đo méo mó không bắt được lỗi tiêm nhân tạo, hoặc Ablation cho thấy cơ chế G1/G2 chỉ là "trang trí" không tạo khác biệt thống kê → **FAIL GATE G3 — bắt buộc quay lại sửa kiến trúc lõi trước khi tiến sang Giai đoạn 4**.

---

### GIAI ĐOẠN 4 (`GATE G4`): KIẾN TRÚC CPU/GPU HÀNH VI, CAN THIỆP NỘI TÂM & ĐỐI CHỨNG THẾ GIỚI THẬT (*Dual-Model CPU/GPU, Counterfactual Lab & Empirical Calibration*)
> **Thời lượng dự kiến:** 8–12 tuần (và tiếp tục mở rộng thư viện đối chứng theo vòng đời sản phẩm)
> **Mục tiêu cốt lõi:** Xử lý vết nứt khó nhất mà cả Smallville lẫn mọi hệ thống chỉ dùng LLM frontier đều vấp phải — **hội chứng siêu lý trí & quá ngoan của RLHF** — bằng cách tách **CPU điều phối công cụ** khỏi **GPU mô phỏng hành vi**, bổ sung công cụ nghiên cứu phản thực tế (*Whisper* + *Stateless Analysis Interview*), và mở **Cổng Hiệu Chỉnh Thực Nghiệm (`CALIBRATED_EMPIRICAL`)** đối chiếu trực tiếp với hành vi con người thật.

#### 1. Đầu vào Bắt buộc (`Inputs & Entry Criteria`)
- **Bắt buộc:** `GATE G3 = PASS` (đã có trọn bộ 8-Distortion Audit, Say–Do Gap, TVD, Ablation Runner làm trọng tài khách quan).
- Mã nguồn hiện hữu: `config/config.py`, `config/llm_dispatcher.py`, `agent/service_proxy.py`, `agent/base/react.py`, `society/society.py`.
- Dữ liệu hiệu chỉnh & đối chứng thực tế (Empirical Calibration Pack):
  - **Tập mở (Open Behavioral Benchmark):** Dữ liệu hành vi thực nghiệm công bố công khai (GSS / SocSci210 subset / phân phối thực nghiệm Trust Game & Public Goods / Daily Mobility Beijing ground truth).
  - **Tập ứng dụng thực tế (Real-World Software/Domain Pilot — bắt buộc đã phi danh hóa & có `consent_id`):** Tối thiểu 1 phiên quan sát/nhật ký người dùng thật (VD: 15–30 nhân sự BQL hoặc cư dân thật thao tác cùng luồng trên phần mềm QLTN + khảo sát test–retest 2 vòng cách nhau 1–2 tuần để thiết lập **Trần Tự Nhất Quán Con Người — Human Test–Retest Ceiling**!).

#### 2. Phạm vi Triển khai Kỹ thuật (`Target Scope`)
1. **Kiến trúc Hai Mô Hình `CPU ↔ GPU` (`Dual-Model Dispatcher` — `INV-H06`):**
   - Mở rộng `config/config.py` và `agent/service_proxy.py`: thêm vai trò **`behavior`** vào `LLMClients(coder, default, behavior, embedding)` với nhóm biến môi trường `AGENTSOCIETY_BEHAVIOR_LLM_API_KEY`, `AGENTSOCIETY_BEHAVIOR_LLM_API_BASE`, `AGENTSOCIETY_BEHAVIOR_LLM_MODEL`, `AGENTSOCIETY_BEHAVIOR_LLM_API_TYPE` (mặc định fallback an toàn về `default` nếu chưa cấu hình, kèm đánh dấu rõ `dual_model_active=False` trong telemetry).
   - **Phân định tuyến gọi rõ ràng trong `PersonAgent`:**
     - **Tầng GPU (`behavior` LLM):** Sinh thái độ/ý định chủ quan (*subjective stance*), phản ứng cảm xúc, quyết định xã hội (có đồng ý hay từ chối, có bỏ cuộc vì phần mềm khó dùng hay không), lời thoại tự nhiên trên `SocialFabricEnv` và câu hỏi tự nhiên gửi `ExternalChannelGatewayEnv`, câu trả lời khảo sát `QuestionnaireStep`, và nội dung phản tư chủ quan.
     - **Tầng CPU (`default` / `coder` LLM):** Chuyển đổi ý định thành chuỗi gọi công cụ chính xác (`WebAppBrowserEnv` Playwright actions, tham số JSON API `ExternalChannelGatewayEnv`, mã thực thi `CodeGenRouter`, quản lý `todo_*`, schema validation).
2. **Hiệu chỉnh Hành vi & Chống Hội chứng Isabella (`Anti-RLHF Behavioral Calibration`):**
   - Pipeline huấn luyện/tinh chỉnh mở (`training/behavior_lora/`) hỗ trợ LoRA fine-tuning cho mô hình 7B–14B (VD: Qwen/Llama open weights) trên dữ liệu phản hồi hành vi thực (kiểu *SOCRATES* trên `SocSci210` / dữ liệu thực nghiệm phi danh hóa), chạy được qua vLLM/OpenAI-compatible endpoint với biến `AGENTSOCIETY_BEHAVIOR_LLM_*`.
   - Khi chưa dùng model fine-tuned (chạy prompt-calibrated model), tích hợp **Behavioral Realism Guard**:
     - Tự động cảnh báo *Isabella Syndrome* trong `distortion_audit.py` nếu tỷ lệ đồng thuận vô điều kiện > 90% trong tình huống xung đột, hoặc tỷ lệ kiên nhẫn vô hạn = 100% khi `WebAppBrowserEnv` cố tình tiêm lỗi chậm/lỗi UI.
3. **Hai Công Cụ Phòng Thí Nghiệm Phản Thực Tế (Kế thừa tinh hoa `converse.py` Smallville ở quy mô Thành phố Mở):**
   - **Inner-Thought Whisper Intervention (`society.whisper(agent_ids, thought_seed, source_tag)` + `WhisperStep` trong `society/models.py`):**
     - Tiêm một suy nghĩ/lo ngại/tin đồn vào nhận thức nội tâm của nhóm tác tử mục tiêu (lưu vào `episodes.jsonl` dưới dạng `source="whisper_intervention"`, đi qua `poignancy` và kích hoạt phản ứng tự nhiên — *không ra lệnh cưỡng ép hành động* như `InterveneStep` cứng!).
     - Cho phép chạy thí nghiệm phản thực tế (*Counterfactual Path*): *"Nếu có tin đồn phần mềm mới làm mất dữ liệu công nợ, hành vi né tránh phần mềm và lượng ticket đổ về CSKH sẽ lan truyền ra sao trong 48 giờ?"*
   - **Stateless Analysis Interview (`society.interview(agent_id, questions, readonly=True)` + UI/CLI):**
     - Phỏng vấn sâu bất kỳ tác tử nào ở bất kỳ tick nào, tự động chạy `HybridMemoryRetriever` lấy top-30 ký ức + reflections liên quan để tác tử giải trình *tại sao nó bấm nút đó, tại sao nó từ chối, tại sao nó bỏ cuộc*.
     - **Cứng theo `INV-H07`:** Tuyệt đối `readonly=True` (không ghi vào `episodes.jsonl`, không đổi `epistemic_map.json`, không đổi `identity_l2.json`) + bộ kiểm tra an toàn nhắc ranh giới mô phỏng (*Anti-Anthropomorphism Safety Notice*).
4. **Cổng Chứng Nhận Hiệu Chỉnh Thực Nghiệm (`Empirical Calibration Promotion`):**
   - Khi người dùng nạp tập đối chứng người thật (`EmpiricalGroundTruthPack` có `human_test_retest_ceiling` + `reference_distribution` + `consent_audit`), `analysis/harness` tự động tính:
     - TVD trên từng biến hành vi trọng yếu
     - Normalized Accuracy so với Human Test–Retest Ceiling
     - 8-Distortion Scorecard so với phân phối người thật
     - Nếu vượt ngưỡng → nâng cấp chính thức chứng nhận thí nghiệm từ `UNVERIFIED_EXPLORATORY` sang **`CALIBRATED_EMPIRICAL`** kèm biên bản ký số (`attestation.py`)!

#### 3. Đầu ra Bắt buộc (`Deliverable Artifacts`)
1. Mã nguồn lõi:
   - Cập nhật `config/config.py`, `config/llm_dispatcher.py`, `agent/service_proxy.py` (`LLMClients.behavior` + `AGENTSOCIETY_BEHAVIOR_LLM_*`)
   - `agentsociety2/agent/dual_model_router.py` (tách tuyến CPU ↔ GPU kèm trace span `llm_role`)
   - `society/whisper.py` & `society/interview.py` (`WhisperStep`, `society.whisper()`, `society.interview()` readonly + safety guardrail)
   - `agentsociety2/evaluation/empirical_calibration.py` (cổng thăng hạng `CALIBRATED_EMPIRICAL` gắn với `harness/attestation.py`)
   - `training/behavior_lora/` (pipeline chuẩn bị dữ liệu + script fine-tune/eval tái lập được cho mô hình hành vi 7B–14B)
2. Bộ kiểm thử tự động:
   - `tests/test_dual_model_routing.py` (xác minh tool-calling JSON/Playwright đi qua CPU `default`, quyết định xã hội/đối thoại/khảo sát đi qua GPU `behavior`, fallback an toàn khi chưa set `behavior`).
   - `tests/test_whisper_and_stateless_interview.py` (xác minh `interview()` không thay đổi dù 1 byte trong `episodes.jsonl`/`MEMORY.md`/`state/`; xác minh `whisper()` tạo phản ứng nội sinh không cưỡng ép).
   - `tests/test_empirical_calibration_gate.py` (chứng minh hệ thống **từ chối** nâng nhãn `CALIBRATED_EMPIRICAL` nếu thiếu `consent_audit` hoặc TVD vượt ngưỡng).
3. **Hồ sơ Nghiệm Thu Đích Cuối (`benchmarks/humanity_charter/gate_g4/final_charter_attestation.html` + `.json`)**:
   - So sánh trực diện **Single Frontier LLM (G3)** vs. **Dual-Model CPU+GPU (G4)** trên cả 3 Golden Suites + ít nhất 1 bài toán đối chứng người thật (Trust Game / GSS / Usability Pilot thật).

#### 4. Phương pháp Kiểm chứng Nghiêm ngặt (`Verification Protocol`)
- **Kiểm chứng Tách Tuyến CPU ↔ GPU:** Quét `trace/` của một run đầy đủ trên Suite A → xác nhận **0%** lệnh gọi `WebAppBrowserEnv` tool-schema bị đẩy nhầm sang GPU hành vi, và **100%** lượt đối thoại xã hội / quyết định thái độ / debrief đi qua GPU hành vi (khi bật chế độ Dual-Model).
- **Kiểm chứng Giảm Hội Chứng Quá Ngoan & Siêu Lý Trí (Suite B + Suite A UX Stress Test):**
  - Chạy Suite B (Trust Game + Public Goods + Social Pressure) so sánh Dual-Model G4 với Single-Model G3 và dữ liệu phân phối người thật.
  - Chạy **UX Friction Stress Test trên Suite A:** Cố tình tiêm độ trễ hoặc luồng giao diện rắc rối trên phần mềm giả lập/sandbox → kiểm chứng tác tử có `digital_literacy` thấp và `stress` cao thực sự biểu hiện ngập ngừng, tìm trợ giúp CSKH hoặc bỏ cuộc (thay vì robot kiên nhẫn thử 10 lần không mệt mỏi).
- **Kiểm chứng Bất Biến Phi Xâm Lấn của `interview()`:** Tính SHA-256 toàn bộ thư mục `run/agents/agent_<id>/` trước và sau 10 câu hỏi `society.interview()` → **SHA-256 phải trùng khớp tuyệt đối**.
- **Kiểm chứng Đối Chứng Người Thật (*Empirical Holdout Validation*):** Tách một phần câu hỏi/tình huống người thật làm tập **holdout chưa từng thấy** (*unseen tasks*), đo TVD và Normalized Accuracy so với trần *Human Test–Retest*.

#### 5. Cổng Nghiệm Thu Cứng — `EXIT GATE G4` (HOÀN THÀNH HIẾN PHÁP V1)
- [ ] **Dual-Model Sạch & Ổn Định (`INV-H06`):** `WebAppBrowserEnv` + `ExternalChannelGatewayEnv` task success rate ở luồng chuẩn không giảm quá **3%** khi bật Dual-Model CPU/GPU (CPU gánh trọn kỹ thuật công cụ).
- [ ] **Giảm Méo Mó Hành Vi Định Lượng:** So với Baseline G0, giảm trung vị điểm méo mó trên 8 dạng tối thiểu **≥ 40%**; tỷ lệ nén phương sai $\sigma^2_{\text{sim}} / \sigma^2_{\text{ref}}$ đạt trong dải **`[0.70, 1.30]`**; *refusal / pushback rate* trong tình huống áp lực xã hội (Suite B) đạt **≥ 15%** (chấm dứt hội chứng Isabella quá ngoan).
- [ ] **Độ Khớp Thực Nghiệm Trên Tập Đối Chứng (*Empirical Holdout*):**
  - Trên phân phối thái độ/khảo sát hoặc hành vi thường nhật (Mobility / Survey / Usability): **TVD < 0,20** (mục tiêu xuất sắc `< 0,15`) và đạt **≥ 80% trần tự nhất quán của con người (*Human Test–Retest Ceiling*)**.
  - Trên trò chơi kinh tế có thưởng phạt (Trust Game / Public Goods): cải thiện TVD rõ rệt so với Baseline G0 (**TVD < 0,25**; mọi sai lệch hyper-rationality còn sót phải được ghi nhận minh bạch trong báo cáo, không che giấu).
- [ ] **Công Cụ Phản Thực Tế Vận Hành Chuẩn:** `WhisperStep` chạy được ít nhất 1 kịch bản phản thực tế lan truyền tin đồn/thay đổi quy trình trên Suite A có biểu đồ phân nhánh kịch bản; `society.interview()` chứng minh **0 byte mutation** trên workspace + hiển thị đầy đủ safety notice (`INV-H07`).
- [ ] **Chứng Nhận Tái Lập Đầy Đủ:** Toàn bộ gói nghiệm thu đóng gói qua `attestation.py` với mã băm artifact, có thể clone và chạy lại xác minh độc lập bởi người thứ ba.
- **Điều kiện NO-GO:** Nếu bật Dual-Model làm hỏng độ ổn định gọi tool `WebAppBrowserEnv`/`ExternalChannelGatewayEnv`, hoặc không chứng minh được cải thiện TVD/Distortion rõ rệt so với G3 trên tập holdout, hoặc `interview()` làm bẩn state tác tử → **FAIL GATE G4**.

---

## PHẦN IV — MA TRẬN NGHIỆM THU TỔNG HỢP (`MASTER STAGE-GATE MATRIX`)

```mermaid
flowchart LR
    G0["G0: Baseline Lock\n2–3 tuần\n(3 Golden Suites + Telemetry)"]
    G1["G1: Deep Identity\n6–8 tuần\n(ISS 3-Layer + Epistemic Map)"]
    G2["G2: Living Memory\n6–8 tuần\n(3D Retrieve + Hierarchical Reflect)"]
    G3["G3: Scientific Ruler\n6–8 tuần\n(8-Distortion + Say–Do + Ablation)"]
    G4["G4: CPU/GPU & Reality\n8–12 tuần\n(Dual-Model + Whisper + Empirical)"]
    DONE(["🏛️ AGENTSOCIETY CHARTER V1\nThành Phố Mở Có Linh Hồn Con Người\n& Thước Đo Khoa Học"])

    G0 -->|"Gate G0 PASS\n(100% Replay Parity)"| G1
    G1 -->|"Gate G1 PASS\n(Entropy ↑25%, Asymmetry p<0.05)"| G2
    G2 -->|"Gate G2 PASS\n(Recall@5 ≥0.80, Repeat Q ↓60%)"| G3
    G3 -->|"Gate G3 PASS\n(8/8 Detector, 4/4 Ablation p<0.05)"| G4
    G4 -->|"Gate G4 PASS\n(TVD <0.20, Refusal ≥15%)"| DONE

    G1 -.->|"FAIL → Sửa lõi"| G1
    G2 -.->|"FAIL → Sửa lõi"| G2
    G3 -.->|"Ablation FAIL → Quay lại G1/G2"| G1
    G4 -.->|"FAIL → Hiệu chỉnh"| G4

    style G0 fill:#636e72,color:#fff
    style G1 fill:#e17055,color:#fff
    style G2 fill:#fdcb6e,color:#2d3436
    style G3 fill:#0984e3,color:#fff
    style G4 fill:#00b894,color:#fff
    style DONE fill:#6c5ce7,color:#fff
```

| Cổng | Đầu vào Chính | Đầu ra Cốt lõi | Phương pháp Kiểm chứng | Ngưỡng PASS Bắt buộc (Hard DoD) | Trải Nghiệm PO Tự Bấm Kiểm Chứng Trên Web UI (`INV-H08`) |
|---|---|---|---|---|---|
| **G0** *(2–3 tuần)* | Codebase sạch + 3 kịch bản chọn lọc + 1 model mốc | 3 Golden Suites khóa SHA-256 + `baseline_report.json` + Cognitive Telemetry | Replay Tape parity + `pytest` + đối soát 10 trace mẫu | 100% canonical hash parity; đủ 6 nhóm chỉ số baseline | Xem **Mốc Đường Cơ Sở G0** hiển thị trực tiếp trên `Phòng Thí Nghiệm` làm cột chuẩn đối chiếu Trước ↔ Sau. |
| **G1** *(6–8 tuần)* | Gate G0 PASS + ≥10 hồ sơ grounding mẫu | `identity.py` (ISS L0/L1/L2 + `revise_identity`), `epistemic_map.py`, `persona_grounding.py` + 3 khu vực Web UI + deploy local | A/B Novice vs. Experienced trên WebApp/CSKH + Entropy Suite B + Cache check + PO UAT trên Web UI | Entropy ↑≥25%, Variance ↑≥30%, Novice hỏi trợ giúp cao hơn ($p<0,05$), Cache sụt ≤5%, Hallucination L2 <5% | (1) Tab **Bản sắc 3 lớp** & nút **Nạp Phỏng vấn / Làm giàu** ở `Nhân sự & Cư dân`; (2) Tab **Bản sắc & Bản đồ Tri thức** (tiến hóa Ngày 1→2→3 + Chưa biết/Vừa học/Đã biết) trong Ngăn kéo nhân vật ở `Theo dõi Mô phỏng`; (3) **Bảng điểm G0 ↔ G1** kèm trích dẫn đối chiếu giọng nói thật ở `Phòng Thí Nghiệm`. |
| **G2** *(6–8 tuần)* | Gate G1 PASS + 50 Golden Queries (25 đồng nghĩa) | `memory_retrieval.py` (3D R×V×I + embed), `reflection.py` (Focal + Post-Chat + Post-Tool) + nâng cấp UI Trí nhớ | IR eval (Recall@5, MRR) + Closed-loop học CSKH Ngày 1→Ngày 2 + Cost guard + PO UAT trên Web UI | Recall@5 đồng nghĩa ≥0,80, 0 lỗi đảo recency, 100% valid `evidence_refs`, hỏi lặp CSKH ↓≥60%, chi phí tăng ≤20% | Tab **Trí nhớ** nâng cấp thành **Cây Suy Ngẫm & Bài học từ CSKH/Phần mềm** (bấm vào đúc kết thấy ngay ký ức gốc dẫn ra nó) + thẻ đối chiếu **tỷ lệ giảm hỏi lặp CSKH** trên `Phòng Thí Nghiệm`. |
| **G3** *(6–8 tuần)* | Gate G2 PASS + 8 bộ synthetic lỗi + reference distributions | `agentsociety2/evaluation/` (8-Distortion, Say–Do, TVD/Bootstrap, Ablation CLI) + tích hợp Harness & UI | 8-fault synthetic injection + Full Ablation trên 3 Suites ($K\ge5..10$) + PO UAT trên Web UI | Bắt trúng 8/8 lỗi giả lập; ≥4/4 trụ cột G1–G2 vượt Ablation ($p<0,05$); 100% ghép cặp Say–Do Suite A | Bảng **8 Dạng Méo Mó Hành Vi** (đèn Xanh/Vàng/Đỏ) + **Ma trận Nói ↔ Làm (*Say–Do Gap*)** + thẻ **Kiểm chứng Cắt bỏ** trên `Phòng Thí Nghiệm`. |
| **G4** *(8–12 tuần)* | Gate G3 PASS + Tập đối chứng người thật (phi danh hóa + test–retest) | `LLMClients.behavior`, `dual_model_router.py`, `whisper.py`, `interview.py`, `empirical_calibration.py`, `training/behavior_lora/` + UI phòng lab | Trace audit CPU/GPU + UX friction stress test + Holdout validation vs. người thật + 0-byte mutation check + PO UAT | WebApp success sụt ≤3%; Méo mó ↓≥40%; Refusal ≥15%; Holdout TVD <0,20 (≥80% trần người thật); `interview()` 0-byte mutation | Nút **"Thì thầm ý nghĩ (*Whisper*)"** kiểm chứng kịch bản phản thực tế, khung **"Phỏng vấn nhanh nội tâm nhân vật"** (không làm bẩn ký ức), công tắc **GPU Hành vi** và huy hiệu **`CALIBRATED_EMPIRICAL` (Đã hiệu chỉnh người thật)** trên Web UI. |

---

## PHẦN V — QUY TẮC QUẢN TRỊ HIẾN PHÁP & VÙNG MÙ TRUNG THỰC

### 5.1. Quy tắc Sửa đổi Hiến pháp (*Constitutional Amendment Protocol*)
1. **Cấm hạ chuẩn im lặng:** Không ai (kể cả AI Agent thực thi lẫn kỹ sư) được phép tự ý sửa giảm ngưỡng PASS của bất kỳ Cổng `G0–G4` nào trong lúc chạy test cho dễ qua.
2. **Cơ chế Tu chính án có bằng chứng:** Nếu thực nghiệm cho thấy một ngưỡng (ví dụ TVD trên một domain hoàn toàn mới) bất khả thi về mặt khoa học ở công nghệ LLM hiện tại, phải mở một bản ghi **Amendment Record** gồm: (a) dữ liệu thực nghiệm gốc chứng minh giới hạn, (b) phân tích nguyên nhân gốc rễ, (c) sự phê duyệt tường minh của Chủ dự án (*Project Owner*).
3. **Nguyên tắc Cổng G3 có quyền Phủ quyết G1 & G2:** Nếu tại G3, `AblationRunner` chứng minh một tính năng đã nghiệm thu ở G1 hoặc G2 không còn tạo ra giá trị thống kê khi vận hành cùng hệ thống đầy đủ, Hiến pháp yêu cầu **đơn giản hóa hoặc thiết kế lại** tính năng đó — giữ mã nguồn tinh gọn, chống phình kiến trúc (*bloat*).

#### Bản ghi Tu chính án `AMENDMENT-V1.1` *(Phê chuẩn theo yêu cầu PO)*
- **Nội dung sửa đổi:** Khóa cứng Điều khoản bất biến **`INV-H08: Nghiệm Thu Thực Nghiệm Qua Web UI (PO-First Verifiability)`** và bổ sung cột **Trải Nghiệm PO Tự Bấm Kiểm Chứng Trên Web UI** cho toàn bộ các chặng `G0 → G4`.
- **Chuẩn giao tiếp PO bắt buộc:** Từ Giai đoạn 1 trở đi, mọi bản kế hoạch, bản tin tiến độ và báo cáo bàn giao gửi PO trên khung chat đều tách bạch ngôn ngữ sản phẩm khỏi phụ lục kỹ thuật, tuân thủ cấu trúc 3 câu hỏi *(Hôm nay nhân vật "người" hơn ở điểm nào? PO bấm màn hình nào trên Web UI để tự kiểm chứng? Giới hạn nào còn tồn tại & cần PO chốt gì?)*, và chỉ mời PO nghiệm thu sau khi hệ thống đã chạy xanh trên Docker Desktop local (`http://localhost:5173`).

### 5.2. Bốn Vùng Mù Tôi Phải Nói Thẳng Ngay Từ Đầu

Để Bản Hiến pháp này thực sự đáng tin, tôi muốn đặt sẵn 4 giới hạn mà cả tôi lẫn cộng đồng mô phỏng hành vi hôm nay vẫn chưa giải quyết xong — để bạn không kỳ vọng sai và luôn giữ thái độ khoa học lành mạnh:

1. **Bệnh siêu lý trí ở quyết định có tổn thất tiền thật cao vẫn chưa có thuốc chữa tuyệt đối:** Trong *1,000 People*, ngay cả phỏng vấn sâu 2 giờ và fine-tuning vẫn để lại khoảng cách ở các trò chơi kinh tế có rủi ro tiền thật. Giai đoạn 4 sẽ kéo TVD xuống đáng kể, nhưng **đừng bao giờ tin mù quáng vào mô phỏng như thay thế 100% thử nghiệm thị trường có dòng tiền thật**.
2. **Nghịch lý chi phí thu thập dữ liệu người thật:** Phỏng vấn sâu 2 giờ cho hàng trăm cư dân/nhân sự BQL rất tốn kém. Lối thoát thực tế cho AgentSociety là mô hình lai: dùng **nhóm nhỏ dữ liệu thật chất lượng cao (15–30 người)** làm *mỏ neo hiệu chỉnh* và *trần test–retest*, kết hợp với `persona_grounding.py` để nhân rộng có kiểm soát — và luôn ghi rõ phạm vi ngoại suy trên báo cáo.
3. **Thiên nga đen ngoài phân phối (*Out-of-Distribution Black Swans*):** Hệ thống dự đoán tốt nhất ở những biến thể hợp lý quanh kinh nghiệm con người (thay đổi giao diện phần mềm, thay đổi quy trình BQL, phản ứng trước tin đồn/sự cố quen thuộc). Với những cú sốc chưa từng có tiền lệ lịch sử, mô phỏng chỉ nên dùng để **khám phá dải kịch bản phản thực tế (*divergent scenario map*)**, tuyệt đối không dùng để chốt một con số dự báo duy nhất.
4. **Rủi ro lưỡng dụng khi tác tử ngày càng "người" và có quyền dùng phần mềm thật:** Khi bạn kết hợp **tính thuyết phục/cảm xúc giống người thật (Smallville's Soul)** với **khả năng thao tác trình duyệt và gọi API bên ngoài (AgentSociety's Open City)**, sức mạnh của hệ thống tăng gấp bội — và rủi ro nếu bị lạm dụng (tự động tạo tin giả, thao túng hệ thống thật, rò rỉ dữ liệu nhạy cảm) cũng tăng tương ứng. Vì vậy, **`guardrail_mode=SAFE_WRITE`, `tainted_untrusted.json`, và `INV-H07` không phải thủ tục hành chính — chúng là dây an toàn bắt buộc của nền tảng**.

---

## LỜI KẾT — TỪ BẢN VẼ TỚI CÔNG TRÌNH CÓ KIỂM CHỨNG

Nếu bạn dùng tài liệu này như Bản Hiến pháp cho từng chặng phát triển, điều quý nhất bạn nhận được không phải là danh sách 15 tính năng mới — mà là **kỷ luật không tự lừa mình**.

Mỗi khi bước qua một Cổng (`G0 → G1 → G2 → G3 → G4`), bạn sẽ trả lời được bằng con số chứ không bằng cảm giác:
- *Tác tử của chúng ta hôm nay đã bớt giống nhau hơn hôm qua bao nhiêu phần trăm?*
- *Khi nhân viên BQL ảo hỏi CSKH một lần rồi, ngày mai nó có thực sự nhớ bài học đó để tự thao tác phần mềm không?*
- *Giữa lời tác tử nói trong bảng khảo sát và hành vi thực tế của nó trên trình duyệt, khoảng cách là bao nhiêu?*
- *Và so với chính con người thật khi làm cùng bài toán đó, ta đang đứng cách trần thực tế bao xa?*

Khi AgentSociety trả lời được 4 câu hỏi ấy một cách tự động, minh bạch và tái lập được trên môi trường mở kết nối phần mềm & API thật — đó chính là lúc nó chạm tới đích đến chung mà cả bạn lẫn tôi đang đi tìm.


---

## PHỤ LỤC A — QUYẾT ĐỊNH PHÊ DUYỆT KHỞI ĐỘNG (`RATIFICATION DECISIONS`)

| Hạng mục | Quyết định đã phê duyệt | Ngày chốt |
|---|---|---|
| **Trạng thái Hiến pháp** | Phê duyệt chính thức (`APPROVED — V1.1`, bổ sung `INV-H08`) và lưu hành tại `docs/AGENTSOCIETY-HUMANITY-CHARTER.md` trên nhánh `feature/world`. | 2026-11-29 |
| **Kịch bản Chuẩn Vàng Suite A (Thành phố Mở)** | Khóa trên bộ dự án **MulberryLane QLTN (`WebAppBrowserEnv`) + EvidenceAtlas / `ExternalChannelGatewayEnv` + `SocialFabricEnv` + `HumanStateEnv`** (khởi tạo từ `seed_mulberrylane.py`). | 2026-11-29 |
| **Mô hình mốc & Trần ngân sách Giai đoạn 0 (`Gate G0`)** | Sử dụng cấu hình LLM mặc định hiện có trong `.env` local; áp trần ngân sách cứng **`max_cost_usd = 5.00 USD / đợt chạy G0`** (bắt buộc chạy kiểm tra `--mode dry-run` trước khi tiêu phí live). | 2026-11-29 |
| **Phê duyệt Giai đoạn 1 (`Gate G1`)** | PO phê duyệt triển khai trọn gói Lõi 3 lớp + 3 khu vực Web UI (`INV-H08`) + Deploy local; nâng trần ngân sách kiểm chứng sống lên **`max_cost_usd = 5.00 USD`** và dựng bộ hồ sơ sâu mẫu `UNVERIFIED_EXPLORATORY`. | 2026-11-29 |
