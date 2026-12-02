"""Real-Human Grounding Studio Service (Wave H4 Option 2).

Cung cấp:
- Mẫu phỏng vấn sâu 6 mô-đun, CSV 5 nhân sự thực địa mẫu, JSONL nhật ký thao tác thật (GUM-style)
  và mẫu khảo sát Wave 1 vs Wave 2 để PO tự kiểm chứng chất lượng đầu ra ngay trên Web UI.
- Bộ nạp hàng loạt CSV/JSONL kèm chấm điểm Grounding Quality Score (0..100) & PII Scrub Audit.
- Bộ trích xuất phân phối mô phỏng trực tiếp từ Run + Research Dashboard (H3.5) cho Cổng Hiệu chỉnh Thực nghiệm.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Literal

from agentsociety2.agent.persona_grounding import (
    GUIDED_INTERVIEW_MODULES_VI,
    compose_guided_interview_text,
    compute_grounding_quality_score,
    ground_persona,
)

SAMPLE_BATCH_CSV_VI = """agent_id,role_code,consent_id,work_context,software_habits,pain_triggers,conflict_style,trust_and_support,hypothetical_stance,holdout_score
1,BQL_DIRECTOR,CONSENT-ML-2026-001,"Tôi điều hành BQL MulberryLane, liên hệ 0912345678 hoặc giamdoc@mulberry.vn, sáng hay họp giao ban và rà 10 sự vụ tồn.","Tôi muốn xem nhanh dashboard tổng quan, nhưng nếu đăng nhập OTP lỗi quá 2 lần là tôi bực và gọi trực tiếp cho anh em.","Kẹt màn hình đăng nhập mà CSKH trả lời chung chung như máy là tôi mất kiên nhẫn ngay.","Ban đầu tôi lắng nghe nhưng nếu thiếu số liệu xác thực tôi yêu cầu dừng ngay.","Tin Kỹ sư trưởng và Trợ lý; chưa tin hoàn toàn phần mềm mới.","Nếu phần mềm bỏ bước OTP rườm rà tôi sẽ bắt buộc dùng 100%, còn không thì vẫn phải giữ báo cáo tay.",0.22
2,BQL_ASSISTANT,CONSENT-ML-2026-002,"Tôi tổng hợp phản ánh cư dân và công nợ ở văn phòng BQL, CCCD 012345678901, hay phải đối chiếu nhiều bảng cùng lúc.","Tôi dùng web khá quen nhưng danh sách căn hộ hay tải lâu, tôi hay mở song song file Excel.","Trang tải mãi không ra danh sách căn hộ trong khi sếp đang giục báo cáo.","Tôi thường chọn hòa giải và tìm cách xoay tạm để kịp việc.","Tin Lễ tân và Kế toán; hay hỏi CSKH khi không thấy menu.","Ủng hộ chuyển đổi số nếu trang tra cứu chạy nhanh và rõ quyền.",0.48
3,BQL_RECEPTIONIST,CONSENT-ML-2026-003,"Tôi trực sảnh chính tiếp cư dân từ 8h sáng, số nội bộ 0988777666, vừa nghe điện thoại vừa tạo phiếu sự vụ.","Tôi quen vào thẳng mục phiếu yêu cầu, gặp màn hình lạ thì hỏi CSKH trước để khỏi bấm sai.","Bấm tạo phiếu mà báo Không có loại phiếu trong khi cư dân đang đứng ngay quầy.","Tôi giữ thái độ mềm mỏng nhưng bên trong khá căng thẳng khi bị giục liên tục.","Tin các anh kỹ thuật và quản lý ca trực.","Sẵn sàng dùng phần mềm nếu nút tạo phiếu hoạt động mượt.",0.54
12,RESIDENT,CONSENT-ML-2026-012,"Tôi ở căn ZA12A01, hay đi bộ sáng và theo dõi tình hình điện nước hành lang, email thuy.za@gmail.com.","Tôi ít dùng app phức tạp, thích nhắn trực tiếp Lễ tân hoặc nhóm cư dân.","Báo áp lực nước yếu và đèn nhấp nháy mà không thấy ai hồi âm thời gian xử lý.","Tôi nói lịch sự lúc đầu nhưng chờ quá lâu sẽ phản ánh gắt lên nhóm tòa nhà.","Tin hàng xóm cùng tầng hơn là thông báo chung chung của BQL.","Nếu BQL phản hồi minh bạch tiến độ xử lý tôi sẽ rất yên tâm.",0.42
19,RESIDENT,CONSENT-ML-2026-019,"Tôi ở căn F2616, đi làm giờ hành chính nên rất quan tâm thang máy và hầm xe, ĐT 0909111222.","Tôi ủng hộ dùng ứng dụng nhưng ghét biểu mẫu bắt nhập quá nhiều ô.","Hỏi tiến độ thang máy mà chờ mãi không có cập nhật, app lại báo lỗi bất ngờ.","Tôi phản ánh thẳng thắn và yêu cầu cam kết thời hạn rõ ràng.","Tin vào kết quả kiểm tra an toàn thực tế hơn lời hứa miệng.","Sẵn sàng hợp tác nếu quy trình rõ ràng và giảm thủ tục thừa.",0.35
"""

SAMPLE_BEHAVIOR_LOG_JSONL = "\n".join(
    [
        json.dumps({"screen": "/login", "action": "login_web_app", "ok": False, "duration_sec": 35, "channel": "web", "abandoned": False}, ensure_ascii=False),
        json.dumps({"screen": "/login", "action": "login_web_app", "ok": False, "duration_sec": 42, "channel": "web", "abandoned": True}, ensure_ascii=False),
        json.dumps({"screen": "/support", "action": "ask_support", "ok": True, "duration_sec": 20, "channel": "support", "abandoned": False}, ensure_ascii=False),
        json.dumps({"screen": "/ext/ticket", "action": "view_tickets", "ok": True, "duration_sec": 18, "channel": "web", "abandoned": False}, ensure_ascii=False),
        json.dumps({"screen": "/apartments", "action": "load_apartment_list", "ok": False, "duration_sec": 55, "channel": "web", "abandoned": True}, ensure_ascii=False),
        json.dumps({"screen": "/internal-chat", "action": "message_colleague", "ok": True, "duration_sec": 12, "channel": "colleague", "abandoned": False}, ensure_ascii=False),
    ]
)

SAMPLE_TEST_RETEST_PAIRS: dict[str, Any] = {
    "title_vi": "Mẫu khảo sát Test–Retest 2 tuần (12 nhân sự BQL & Cư dân · thang 0..1)",
    "scale_min": 0.0,
    "scale_max": 1.0,
    "wave1": [0.22, 0.48, 0.55, 0.70, 0.62, 0.35, 0.44, 0.80, 0.28, 0.60, 0.50, 0.38],
    "wave2": [0.26, 0.42, 0.61, 0.66, 0.58, 0.41, 0.49, 0.74, 0.32, 0.55, 0.46, 0.44],
}


def get_grounding_studio_templates() -> dict[str, Any]:
    return {
        "guided_modules": GUIDED_INTERVIEW_MODULES_VI,
        "sample_guided_modules": {
            "work_context": "Tôi phụ trách điều hành BQL tòa nhà, liên hệ 0912345678 hoặc giamdoc@mulberrylane.vn, mỗi sáng phải rà 10 sự vụ tồn từ cư dân căn ZA12A01.",
            "software_habits": "Tôi muốn vào nhanh bảng điều khiển QLTN xem tổng quan, nhưng nếu kẹt đăng nhập OTP quá 2 lần là tôi chuyển sang gọi thẳng đồng nghiệp.",
            "pain_triggers": "Gặp lỗi màn hình đăng nhập mà CSKH chỉ trả lời mẫu chung chung khiến tôi rất bực vì công việc bị đình trệ.",
            "conflict_style": "Lúc đầu tôi trao đổi bình tĩnh, nhưng khi thiếu thông tin hiện trường và bị giục liên tục tôi sẽ phản ứng cứng rắn và yêu cầu báo cáo trực tiếp.",
            "trust_and_support": "Tôi tin Kỹ sư trưởng vì kiểm tra hiện trường kỹ; còn phần mềm mới thì phải chứng minh chạy ổn định tôi mới ép anh em dùng.",
            "hypothetical_stance": "Nếu bản cập nhật mới bỏ lỗi OTP và tải nhanh danh sách căn hộ tôi sẽ chuyển sang dùng 100%.",
        },
        "sample_batch_csv": SAMPLE_BATCH_CSV_VI.strip(),
        "sample_behavior_log_jsonl": SAMPLE_BEHAVIOR_LOG_JSONL,
        "sample_test_retest": SAMPLE_TEST_RETEST_PAIRS,
    }


def parse_real_human_batch_payload(
    raw_text: str,
    *,
    fmt: Literal["csv", "jsonl"] = "csv",
    personas_by_agent_id: dict[int, dict[str, Any]] | None = None,
    personas_by_role_code: dict[str, dict[str, Any]] | None = None,
    default_consent_id: str | None = None,
    scrub_apartment_codes: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Đọc CSV/JSONL hàng loạt người thật, ẩn danh PII, chưng cất 3 lớp & chấm Grounding Quality Score."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Nội dung CSV/JSONL không được để trống.")

    raw_rows: list[dict[str, Any]] = []
    if fmt == "jsonl":
        for idx, ln in enumerate(text.splitlines(), start=1):
            s = ln.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except ValueError as exc:
                raise ValueError(f"Dòng JSONL #{idx} không hợp lệ: {exc}") from exc
            if isinstance(obj, dict):
                raw_rows.append(obj)
    else:
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            if isinstance(row, dict) and any(str(v or "").strip() for v in row.values()):
                raw_rows.append(dict(row))

    if not raw_rows:
        raise ValueError("Không tìm thấy bản ghi hợp lệ nào trong dữ liệu tải lên.")

    by_aid = personas_by_agent_id or {}
    by_role = personas_by_role_code or {}
    parsed_items: list[dict[str, Any]] = []
    holdout_scores: list[float] = []
    total_redactions = {"phone": 0, "email": 0, "id_number": 0, "apartment_code": 0}
    valid_count = 0
    error_count = 0

    for row_idx, row in enumerate(raw_rows, start=1):
        consent = str(row.get("consent_id") or default_consent_id or "").strip()
        raw_aid = row.get("agent_id")
        aid: int | None = None
        if raw_aid is not None and str(raw_aid).strip().isdigit():
            aid = int(str(raw_aid).strip())
        role_code = str(row.get("role_code") or "").strip()

        matched_persona = (
            by_aid.get(aid)
            if aid is not None and aid in by_aid
            else (by_role.get(role_code) if role_code and role_code in by_role else None)
        )
        base_meta = dict(matched_persona or {})
        if not base_meta:
            base_meta = {
                "agent_id": aid or row_idx,
                "full_name": str(row.get("full_name") or f"Người tham gia #{row_idx}"),
                "role_code": role_code or "RESIDENT",
                "role_title": str(row.get("role_title") or role_code or "Người tham gia"),
                "group_type": "BQL" if role_code.startswith(("BQL", "SEC", "ENG")) else "RESIDENT",
                "home_zone": str(row.get("home_zone") or "LOBBY_MAIN"),
            }

        modules_dict = {m["key"]: str(row.get(m["key"]) or "").strip() for m in GUIDED_INTERVIEW_MODULES_VI}
        composed_txt, filled_cnt = compose_guided_interview_text(modules_dict)
        if not composed_txt:
            composed_txt = str(row.get("raw_interview_text") or row.get("interview_text") or "").strip()

        raw_holdout = row.get("holdout_score")
        has_holdout = False
        holdout_val: float | None = None
        if raw_holdout is not None and str(raw_holdout).strip() != "":
            try:
                holdout_val = float(str(raw_holdout).strip())
                has_holdout = True
                holdout_scores.append(holdout_val)
            except ValueError:
                pass

        try:
            spec, audit = ground_persona(
                "interview_import",
                base_meta=base_meta,
                raw_interview_text=composed_txt,
                consent_id=consent,
                seed=seed + row_idx,
                scrub_apartment_codes=scrub_apartment_codes,
            )
            red = audit.get("redaction_counts") or {}
            for k in total_redactions:
                total_redactions[k] += int(red.get(k, 0) or 0)
            q_score = compute_grounding_quality_score(
                consent_id=consent,
                redaction_counts=red,
                redacted_text=str(audit.get("redacted_preview") or ""),
                modules_filled=filled_cnt,
                total_modules=len(GUIDED_INTERVIEW_MODULES_VI),
                has_behavior_logs=False,
                has_holdout_answers=has_holdout,
            )
            valid_count += 1
            parsed_items.append(
                {
                    "row_index": row_idx,
                    "ok": True,
                    "matched_persona_db_id": matched_persona.get("id") if matched_persona else None,
                    "agent_id": int(base_meta.get("agent_id", row_idx)),
                    "full_name": base_meta.get("full_name"),
                    "role_code": base_meta.get("role_code"),
                    "consent_id": consent,
                    "redaction_counts": red,
                    "redacted_preview": str(audit.get("redacted_preview") or "")[:320],
                    "holdout_score": holdout_val,
                    "quality": q_score,
                    "identity_spec": spec.model_dump(mode="json"),
                }
            )
        except Exception as exc:
            error_count += 1
            parsed_items.append(
                {
                    "row_index": row_idx,
                    "ok": False,
                    "error": str(exc),
                    "agent_id": aid,
                    "role_code": role_code,
                    "consent_id": consent,
                    "quality": {
                        "score_0_100": 0,
                        "grade": "LOW",
                        "pii_residual_detected": False,
                        "modules_filled": filled_cnt,
                        "total_modules": len(GUIDED_INTERVIEW_MODULES_VI),
                        "checks": [],
                    },
                }
            )

    mean_quality = (
        round(
            sum(it["quality"]["score_0_100"] for it in parsed_items if it.get("ok")) / max(1, valid_count),
            1,
        )
        if valid_count > 0
        else 0.0
    )
    return {
        "total_rows": len(raw_rows),
        "valid_count": valid_count,
        "error_count": error_count,
        "mean_quality_score": mean_quality,
        "total_redactions": total_redactions,
        "holdout_distribution": holdout_scores,
        "items": parsed_items,
    }


def extract_sim_values_from_run_source(
    run_dir: Path,
    *,
    source_mode: Literal["run_research_dashboard", "run_scientific_features"],
    dashboard_id: str | None = None,
    metric_key: str = "overall_frustration_pct",
) -> dict[str, Any]:
    """Trích xuất trực tiếp mảng giá trị mô phỏng thực từ 1 Run (Research Dashboard hoặc State/Audit)."""
    run_dir = Path(run_dir)
    if source_mode == "run_research_dashboard":
        if not dashboard_id:
            raise ValueError("Cần chọn dashboard_id khi lấy phân phối từ Research Dashboard.")
        rd_path = run_dir / "research_dashboards" / f"{dashboard_id}.json"
        if not rd_path.is_file():
            raise FileNotFoundError(
                f"Run '{run_dir.name}' chưa có kết quả của Bộ Dashboard '{dashboard_id}'. Hãy chạy Dashboard trước."
            )
        data = json.loads(rd_path.read_text(encoding="utf-8"))
        matrix = data.get("persona_matrix") or []
        values: list[float] = []
        agent_ids: list[int] = []
        for row in matrix:
            if not isinstance(row, dict):
                continue
            val: float | None = None
            if metric_key == "overall_happy_pct" and row.get("overall_happy_pct") is not None:
                val = round(float(row["overall_happy_pct"]) / 100.0, 4)
            elif metric_key == "overall_frustration_pct" and row.get("overall_frustration_pct") is not None:
                val = round(float(row["overall_frustration_pct"]) / 100.0, 4)
            elif metric_key == "question_score_mean":
                scores = [float(a["score"]) for a in (row.get("answers") or []) if a.get("score") is not None]
                if scores:
                    # Normalize 1..7 Likert to 0..1
                    val = round(max(0.0, min(1.0, (sum(scores) / len(scores) - 1.0) / 6.0)), 4)
            if val is not None:
                values.append(val)
                if row.get("agent_id") is not None:
                    agent_ids.append(int(row["agent_id"]))
        return {
            "values": values,
            "agent_ids": agent_ids,
            "source_meta": {
                "source_mode": source_mode,
                "run_id": run_dir.name,
                "dashboard_id": dashboard_id,
                "dashboard_name": data.get("dashboard_name") or dashboard_id,
                "metric_key": metric_key,
                "sample_n": len(values),
                "source_label_vi": f"Run {run_dir.name} · {data.get('dashboard_name') or dashboard_id} ({metric_key}, n={len(values)})",
            },
        }

    # run_scientific_features: stress / mood from agent human_state.json
    values = []
    agent_ids = []
    agents_dir = run_dir / "agents"
    if agents_dir.is_dir():
        for adir in sorted(agents_dir.glob("agent_*")):
            hs_p = adir / "state" / "human_state.json"
            if not hs_p.is_file():
                continue
            try:
                hs = json.loads(hs_p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            field = "mood" if metric_key == "mood" else "stress"
            if hs.get(field) is not None:
                values.append(round(float(hs[field]), 4))
                if hs.get("agent_id") is not None:
                    agent_ids.append(int(hs["agent_id"]))
    return {
        "values": values,
        "agent_ids": agent_ids,
        "source_meta": {
            "source_mode": source_mode,
            "run_id": run_dir.name,
            "metric_key": metric_key,
            "sample_n": len(values),
            "source_label_vi": f"Run {run_dir.name} · Trạng thái nhân vật ({metric_key}, n={len(values)})",
        },
    }
