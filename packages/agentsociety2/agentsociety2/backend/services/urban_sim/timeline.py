"""Tổng hợp dòng lịch sử nhận thức, hành động và bằng chứng theo từng Persona (Lớp 1 + Lớp 2)."""

from __future__ import annotations

import glob
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_TOOL_LABELS_VI: dict[str, str] = {
    "observe": "Quan sát môi trường & hộp thư",
    "ask_env": "Thao tác / hỏi môi trường",
    "read": "Đọc tệp ghi chú",
    "write": "Ghi / cập nhật sổ tay",
    "append": "Ghi bổ sung sổ tay",
    "list": "Xem danh sách tệp",
    "grep": "Tìm trong sổ tay",
    "todo_list": "Xem danh sách việc cần làm",
    "todo_add": "Thêm việc cần làm",
    "todo_start": "Bắt đầu xử lý việc",
    "todo_update": "Cập nhật việc cần làm",
    "todo_complete": "Hoàn thành việc",
    "todo_defer": "Hoãn việc",
    "memory_recent": "Nhớ lại ký ức gần đây",
    "memory_search": "Tìm kiếm ký ức",
    "memory_range": "Truy xuất ký ức theo bước",
    "memory_read": "Đọc chi tiết ký ức",
    "activate_skill": "Kích hoạt kỹ năng",
    "deactivate_skill": "Tắt kỹ năng",
    "execute_skill_script": "Chạy script kỹ năng",
    "finish": "Hoàn tất lượt",
}

_EPISODE_TYPE_LABELS_VI: dict[str, str] = {
    "observation": "Quan sát",
    "routine": "Thao tác",
    "goal": "Mục tiêu tiếp theo",
    "commitment": "Cam kết",
    "resolution": "Hướng giải quyết",
    "preference": "Thói quen / Sở thích",
    "identity": "Bản sắc / Vai trò",
    "conflict": "Vướng mắc / Xung đột",
    "relationship": "Quan hệ phối hợp",
    "decision": "Quyết định",
    "reflection": "Đúc kết",
}

LOADING_SPLASH_HEURISTIC_MAX_BYTES = 18_000


def classify_screenshot_file(
    screenshots_dir: Path,
    filename: str | None,
    details: dict[str, Any] | None = None,
) -> tuple[str | None, int | None]:
    """Phân loại độ tin cậy ảnh chụp QLTN không ghi sửa dữ liệu cũ (chống loading splash).

    - Run mới (có ``details.capture_status`` / ``meta.capture_status``): ưu tiên trạng thái runtime
      (``READY`` | ``LOADING_TIMEOUT``), chỉ chuyển ``MISSING`` nếu file rỗng/không tồn tại.
    - Run lịch sử #1/#2 (chưa có metadata): dùng heuristic an toàn ``< 18 KB`` -> ``LOADING_SPLASH_SUSPECTED``.
    """
    raw_name = str(filename or "").strip()
    if not raw_name:
        return None, None
    safe_name = Path(raw_name).name
    target = screenshots_dir / safe_name

    raw_status = ""
    raw_bytes: int | None = None
    if isinstance(details, dict):
        raw_status = str(details.get("capture_status") or "").strip().upper()
        if isinstance(details.get("screenshot_bytes"), int):
            raw_bytes = int(details["screenshot_bytes"])

    size_bytes: int | None = raw_bytes
    if not _is_within_root(target, screenshots_dir) or target.is_symlink() or not target.is_file():
        return "MISSING", size_bytes
    try:
        size_bytes = target.stat().st_size
    except OSError:
        return "MISSING", size_bytes

    if size_bytes <= 0:
        return "MISSING", 0
    if raw_status in {"READY", "LOADING_TIMEOUT", "LOADING_SPLASH_SUSPECTED"}:
        return raw_status, size_bytes
    if size_bytes < LOADING_SPLASH_HEURISTIC_MAX_BYTES:
        return "LOADING_SPLASH_SUSPECTED", size_bytes
    return "READY", size_bytes

_INCIDENT_ID_RE = re.compile(r"\bINC-\d+\b")
_TICKET_ID_RE = re.compile(r"\bATL-\d+\b")
_URL_RE = re.compile(r"https?://[^\s\"'<>\\}]+")
_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|pwd|pin|secret|token|api[_-]?key|authorization|cookie|credential)",
    re.IGNORECASE,
)


def _span_unix_ns(span: dict[str, Any], prefix: str) -> int:
    return int(span.get(f"{prefix}_time_unix_nano") or span.get(f"{prefix}_time_ns") or 0)


def _extract_json_str_field(text: str, field_name: str) -> str:
    m = re.search(rf'"{re.escape(field_name)}"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
    if not m:
        return ""
    raw = m.group(1)
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw


def _redact_args(value: Any, *, max_str: int = 500, depth: int = 0) -> Any:
    if depth >= 4:
        return str(value)[:max_str]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if _SENSITIVE_KEY_RE.search(ks):
                out[ks] = "***REDACTED***"
            else:
                out[ks] = _redact_args(v, max_str=max_str, depth=depth + 1)
        return out
    if isinstance(value, list):
        return [_redact_args(item, max_str=max_str, depth=depth + 1) for item in value[:20]]
    if isinstance(value, str):
        return value if len(value) <= max_str else value[:max_str] + "…"
    return value


def _parse_iso_ts(value: str | None) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).timestamp()


def _safe_read_text(path: Path, *, max_bytes: int) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    if len(raw) > max_bytes:
        raw = raw[:max_bytes]
    return raw.decode("utf-8", errors="replace")


def _safe_read_json(path: Path) -> dict[str, Any]:
    txt = _safe_read_text(path, max_bytes=512 * 1024)
    if not txt:
        return {}
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _is_within_root(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _obs_to_text(obs_raw: Any, *, max_len: int = 500) -> str:
    if isinstance(obs_raw, dict):
        text = str(obs_raw.get("observation") or "")
        if not text:
            text = json.dumps(obs_raw, ensure_ascii=False)
    else:
        text = str(obs_raw or "")
    text = text.strip()
    return text if len(text) <= max_len else text[:max_len] + "…"


def _extract_observe_context(obs_text: str) -> dict[str, Any]:
    raw = obs_text.strip()
    if not raw.startswith("{"):
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    inbox = parsed.get("observe_urban_inbox")
    if not isinstance(inbox, dict):
        return {}
    bc = inbox.get("building_context") if isinstance(inbox.get("building_context"), dict) else {}
    unread = inbox.get("unread_messages")
    incidents = inbox.get("open_incidents")
    return {
        "current_zone": inbox.get("current_zone"),
        "time_band": bc.get("time_band"),
        "unread_messages": len(unread) if isinstance(unread, list) else None,
        "open_incidents_count": len(incidents) if isinstance(incidents, list) else None,
    }


def _describe_workspace_action(span_name: str, attrs: dict[str, Any]) -> str | None:
    rel_path = str(attrs.get("workspace.normalized_path") or attrs.get("workspace.path") or "").strip()
    if not rel_path:
        return None
    if span_name == "workspace.read_text":
        return f"Đã đọc sổ tay `{rel_path}`"
    if span_name == "workspace.write_text":
        return f"Đã ghi / cập nhật sổ tay `{rel_path}`"
    if span_name == "workspace.append_text":
        return f"Đã ghi bổ sung vào `{rel_path}`"
    if span_name == "workspace.grep":
        pat = str(attrs.get("grep.pattern") or "").strip()
        return f"Đã tìm kiếm `{pat}` trong `{rel_path}`" if pat else f"Đã tìm kiếm trong `{rel_path}`"
    return None


def _friendly_env_tool_label(action: str, obs_preview: str, args: Any = None) -> str:
    base_label = _TOOL_LABELS_VI.get(action, action)
    if action != "ask_env":
        return base_label
    instr_lower = str(args.get("instruction") or "").lower() if isinstance(args, dict) else ""
    ctx = args.get("ctx") if isinstance(args, dict) and isinstance(args.get("ctx"), dict) else {}

    # Hỗ trợ tool v3 ExternalChannelGatewayEnv & đánh giá CSKH
    if "rate_support_answer" in obs_preview or (
        "call_channel" in obs_preview and "rate_answer" in obs_preview
    ) or "rate_answer" in instr_lower:
        return "Đánh giá câu trả lời CSKH"
    if "call_channel" in obs_preview or "call_channel" in instr_lower:
        if (
            "evidence_atlas" in obs_preview
            or "ask_support" in obs_preview
            or "ask_support" in instr_lower
            or "cskh" in instr_lower
            or "hỗ trợ" in instr_lower
            or ctx.get("attach_screenshot")
        ):
            return "Nhắn hỏi CSKH Thần Nông"
        return "Gọi kênh dịch vụ bên ngoài"
    if "observe_channels" in obs_preview or "poll_channel_ticket" in obs_preview or "get_channel_history" in obs_preview:
        return "Quan sát kênh hỗ trợ & dịch vụ ngoài"
    if "observe_atlas_support" in obs_preview or "get_recent_support_qa" in obs_preview:
        return "Kiểm tra phản hồi hỗ trợ"

    # Ưu tiên nhận diện hành động thực tế trước login_qltn_portal/login_web_app (already_logged_in) và observe_*
    if "rate_support_answer" in obs_preview or "rate_answer" in obs_preview:
        return "Đánh giá câu trả lời hỗ trợ"
    if "ask_atlas_support" in obs_preview:
        return "Nhắn hỏi Đội ngũ hỗ trợ"
    if "dismiss_web_overlay" in obs_preview:
        return "Đóng lớp phủ màn hình Web"
    if "press_web_key" in obs_preview:
        return "Nhấn phím thao tác Web"
    if "go_back_web" in obs_preview:
        return "Quay lại trang Web trước"
    if "click_web_" in obs_preview:
        return (
            "Bấm thao tác trên QLTN"
            if ("login_qltn_portal" in obs_preview.lower() or "qltn" in instr_lower)
            else "Bấm thao tác trên Web"
        )
    if "fill_web_input" in obs_preview or "select_web_option" in obs_preview:
        return "Nhập liệu biểu mẫu Web"
    if "navigate_web_path" in obs_preview:
        return "Chuyển màn hình Web"
    if "report_resident_incident" in obs_preview:
        return "Gửi báo cáo sự cố cư dân"
    if "send_urban_message" in obs_preview:
        return "Gửi tin nhắn nội bộ / phản hồi"
    if "manage_incident" in obs_preview or "update_incident_status" in obs_preview:
        return "Cập nhật trạng thái sự vụ"
    if "move_to_checkpoint" in obs_preview:
        return "Di chuyển tới Chốt/Địa điểm trên Bản đồ Số"
    if "move_to_zone" in obs_preview:
        return "Di chuyển khu vực"
    if (
        ("login_qltn_portal" in obs_preview or "login_web_app" in obs_preview)
        and '"already_logged_in": true' not in obs_preview.lower()
    ):
        return "Đăng nhập Ứng dụng Web"

    # Nếu observation bị cắt ngắn hoặc bị shadowed bởi already_logged_in, suy từ instruction/ctx
    if isinstance(args, dict):
        if "rate_support_answer" in instr_lower or "rate_answer" in instr_lower or "đánh giá câu trả lời" in instr_lower:
            return "Đánh giá câu trả lời hỗ trợ"
        if ctx.get("attach_screenshot") or "ask_atlas_support" in instr_lower or "cskh" in instr_lower or "đội hỗ trợ" in instr_lower or "đội ngũ hỗ trợ" in instr_lower:
            if (
                "login_qltn_portal" in obs_preview.lower()
                or "qltn" in instr_lower
                or "thần nông" in instr_lower
                or "cskh" in instr_lower
            ):
                return "Nhắn hỏi CSKH Thần Nông"
            return "Nhắn hỏi Đội ngũ hỗ trợ"
        if "dismiss_web_overlay" in instr_lower or "đóng lớp phủ" in instr_lower:
            return "Đóng lớp phủ màn hình Web"
        if "press_web_key" in instr_lower or "escape" in instr_lower:
            return "Nhấn phím thao tác Web"
        if "go_back_web" in instr_lower or "quay lại trang" in instr_lower:
            return "Quay lại trang Web trước"
        if any(tok in instr_lower for tok in ("bấm [", "bấm mục", "mở mục", "mở phân hệ", "mở trang", "click")):
            return (
                "Bấm thao tác trên QLTN"
                if ("login_qltn_portal" in obs_preview.lower() or "qltn" in instr_lower)
                else "Bấm thao tác trên Web"
            )
        if "chuyển trang" in instr_lower or "điều hướng" in instr_lower:
            return "Chuyển màn hình Web"
        if "điền" in instr_lower or "chọn" in instr_lower:
            return "Nhập liệu biểu mẫu Web"
        if '"already_logged_in": true' in obs_preview.lower() and ("qltn" in instr_lower or "web" in instr_lower) and "đăng nhập" not in instr_lower:
            return (
                "Bấm thao tác trên QLTN"
                if ("login_qltn_portal" in obs_preview.lower() or "qltn" in instr_lower)
                else "Bấm thao tác trên Web"
            )

    if "observe_web_portal" in obs_preview or "observe_web_app" in obs_preview:
        return "Quan sát màn hình Web"
    if "observe_urban_inbox" in obs_preview:
        return "Quan sát hộp thư & bối cảnh"
    if "login_qltn_portal" in obs_preview or "login_web_app" in obs_preview:
        return "Đăng nhập Ứng dụng Web"
    return base_label


def _summarize_tool_outcome(
    action: str,
    label_vi: str,
    ok: bool,
    obs_preview: str,
    args: Any = None,
) -> tuple[str, str, dict[str, Any] | None]:
    """Tạo tóm tắt kết quả công cụ bằng tiếng Việt tự nhiên + trích ticket_ref nếu có."""
    text = str(obs_preview or "").strip()
    tid_match = _TICKET_ID_RE.search(text)
    tid = tid_match.group(0) if tid_match else None
    url_match = _URL_RE.search(text)
    url = url_match.group(0).rstrip(".,;\"'") if url_match else ""
    text_lower = text.lower()

    if "ALREADY_PENDING" in text:
        msg = (
            f"Đã gửi câu hỏi tới CSKH nhưng bị chặn trùng vì phiếu {tid} vẫn đang chờ phản hồi nền (ALREADY_PENDING)."
            if tid
            else "Đã gửi câu hỏi tới CSKH nhưng phiếu trước đó vẫn đang chờ phản hồi nền (ALREADY_PENDING)."
        )
        return "pending", msg, {"ticket_id": tid, "status": "ALREADY_PENDING"} if tid else {"status": "ALREADY_PENDING"}

    if "QUEUED_AWAITING_REPLY" in text:
        msg = (
            f"Đã gửi phiếu {tid} tới CSKH và xếp hàng chờ phản hồi nền (nhân vật chuyển sang việc khác trong lúc chờ)."
            if tid
            else "Đã gửi câu hỏi tới CSKH và xếp hàng chờ phản hồi nền."
        )
        return "pending", msg, {"ticket_id": tid, "status": "QUEUED_AWAITING_REPLY"} if tid else {"status": "QUEUED_AWAITING_REPLY"}

    if label_vi == "Nhắn hỏi CSKH Thần Nông" or "ask_atlas_support" in text:
        is_err = (
            not ok
            or '"ok": false' in text_lower
            or "http 502" in text_lower
            or "http 504" in text_lower
            or "atlas_http_" in text_lower
            or "timeout" in text_lower
        )
        if is_err:
            msg = f"Hỏi CSKH ({tid or 'Atlas'}) gặp lỗi từ máy chủ hỗ trợ."
            return "error", msg, {"ticket_id": tid, "status": "ERROR"} if tid else None
        if tid or "bot_session_id" in text or "assistant_message_id" in text:
            msg = f"CSKH đã trả lời đồng bộ phiếu {tid}." if tid else "CSKH đã trả lời đồng bộ."
            return "ok", msg, {"ticket_id": tid, "status": "REPLIED"} if tid else None

    if "move_to_checkpoint" in text:
        cp_name = _extract_json_str_field(text, "checkpoint_name") or _extract_json_str_field(text, "checkpoint_key")
        act_txt = _extract_json_str_field(text, "activity")
        if "ALREADY_HERE" in text or '"moved": false' in text_lower:
            return "warn", f"Đang ở sẵn tại {cp_name or 'chốt hiện tại'} (không đổi vị trí).", None
        base = f"Đã di chuyển tới {cp_name}" if cp_name else "Đã di chuyển tới chốt an ninh"
        return ("ok" if ok else "warn"), (f"{base} ({act_txt})." if act_txt else f"{base}."), None

    if "move_to_zone" in text:
        z_name = _extract_json_str_field(text, "zone_name") or _extract_json_str_field(text, "current_zone")
        act_txt = _extract_json_str_field(text, "activity")
        base = f"Đã di chuyển tới khu vực {z_name}" if z_name else "Đã di chuyển sang khu vực khác"
        return ("ok" if ok else "warn"), (f"{base} ({act_txt})." if act_txt else f"{base}."), None

    if action in {"write", "append", "read", "list", "grep"}:
        rel_path = str(args.get("path") or "").strip() if isinstance(args, dict) else ""
        if action in {"write", "append"}:
            return ("ok" if ok else "error"), (f"Đã ghi/cập nhật tệp `{rel_path}`." if rel_path else "Đã cập nhật tệp ghi chú."), None
        if action == "list":
            return "ok", (f"Đã kiểm tra thư mục `{rel_path}`." if rel_path else "Đã kiểm tra danh sách tệp."), None
        return ("ok" if ok else "warn"), (f"Đã đọc/tìm trong `{rel_path}`." if rel_path else "Đã đọc tệp ghi chú."), None

    if "observe_urban_inbox" in text:
        cp = _extract_json_str_field(text, "current_checkpoint_key")
        zone = _extract_json_str_field(text, "current_zone")
        loc = cp or zone or "hệ thống"
        return "ok", f"Đã kiểm tra hộp thư & bối cảnh khu vực ({loc}).", None

    if (
        any(
            tok in text
            for tok in (
                "login_qltn_portal",
                "login_web_app",
                "observe_web_portal",
                "observe_web_app",
                "click_web_",
                "fill_web_",
                "select_web_",
                "navigate_web_",
                "press_web_key",
                "dismiss_web_overlay",
                "go_back_web",
            )
        )
        or "QLTN" in label_vi
        or "Web" in label_vi
    ):
        is_fail = (not ok) or ('"status": "fail"' in text_lower) or ('"ok": false' in text_lower)
        is_timeout = "LOADING_TIMEOUT" in text
        has_search_overlay = (
            "Không tìm thấy kết quả phù hợp" in text
            or "ACTIVE_OVERLAY_BLOCKING" in text
        )
        if is_fail and has_search_overlay:
            return "error", f"Thao tác Web thất bại tại {url or 'ứng dụng Web'} — lớp phủ tìm nhanh/modal đang che màn hình.", None
        if is_fail:
            return "error", f"Thao tác Web thất bại tại {url or 'ứng dụng Web'} (không tìm thấy mục hoặc bị chặn).", None
        if is_timeout:
            return "warn", f"Màn hình Web tải quá thời gian (LOADING_TIMEOUT) tại {url or 'ứng dụng Web'}.", None
        if '"already_logged_in": true' in text_lower:
            return "ok", f"Đã thao tác/kiểm tra màn hình Web ({url or 'ứng dụng Web'}).", None
        return "ok", f"Đã thao tác trên ứng dụng Web ({url or 'ứng dụng Web'}).", None

    if any(tok in text for tok in ("send_urban_message", "report_resident_incident", "manage_incident", "update_incident_status")):
        return ("ok" if ok else "error"), (f"{label_vi} thành công." if ok else f"{label_vi} thất bại."), None

    if "observe_channels" in text or "observe_atlas_support" in text:
        return "ok", "Đã kiểm tra hộp thư hỗ trợ & các kênh dịch vụ ngoài.", None

    err_txt = _extract_json_str_field(text, "error")
    if err_txt:
        return "error", err_txt[:180], None
    sum_txt = _extract_json_str_field(text, "summary") or _extract_json_str_field(text, "message")
    if sum_txt:
        return ("ok" if ok else "warn"), sum_txt[:180], None
    return ("ok" if ok else "error"), (f"{label_vi} hoàn tất." if ok else f"{label_vi} gặp lỗi."), None


def _event_wall_ns(ev: dict[str, Any]) -> int | None:
    ts = _parse_iso_ts(ev.get("wall_time"))
    if ts is None:
        return None
    return int(ts * 1_000_000_000)


def _match_action_group(stream: str, action: str, label_vi: str, act_name: str) -> int:
    """Trả về điểm ưu tiên (0..3) mức độ khớp giữa event và tool call trong cùng lượt."""
    s = stream.upper()
    act_l = f"{act_name} {label_vi}".lower()
    ev_act = action.lower()
    if s == "WEB" and ("qltn" in act_l or "web" in act_l or "login" in act_l or "bấm" in act_l or "nhập" in act_l or "chuyển màn hình" in act_l):
        return 3
    if s == "ATLAS" and ("cskh" in act_l or "atlas" in act_l or "kênh" in act_l):
        return 3
    if s in {"COMM", "INCIDENT"}:
        if "move_to_" in ev_act and ("chốt" in act_l or "khu vực" in act_l or "di chuyển" in act_l):
            return 3
        if ("tin nhắn" in act_l or "sự vụ" in act_l or "cư dân" in act_l) and "move_to_" not in ev_act:
            return 3
        if "chốt" in act_l or "khu vực" in act_l or "tin nhắn" in act_l or "sự vụ" in act_l:
            return 2
    if act_name == "ask_env":
        return 1
    return 0


def _enrich_and_link_step_events(
    *,
    step_idx: int,
    next_step_idx: int | None,
    step_end_ns: int,
    tech_turns: list[dict[str, Any]],
    w_evs: list[dict[str, Any]],
    a_evs: list[dict[str, Any]],
    c_evs: list[dict[str, Any]],
    ticket_origin_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Gắn event vào đúng action trong từng lượt (`causal_turns`) và tách phản hồi đến sau bước (`post_step_events`)."""
    causal_turns: list[dict[str, Any]] = []
    action_slots: list[dict[str, Any]] = []

    for t in tech_turns:
        tno = int(t.get("turn") or 0)
        if tno <= 0:
            continue
        actions_out: list[dict[str, Any]] = []
        for a in (t.get("actions") or []):
            act_copy = {
                "action": a.get("action"),
                "label_vi": a.get("label_vi"),
                "ok": bool(a.get("ok", True)),
                "outcome_status": a.get("outcome_status") or ("ok" if a.get("ok", True) else "error"),
                "outcome_summary_vi": a.get("outcome_summary_vi") or "",
                "ticket_ref": dict(a["ticket_ref"]) if isinstance(a.get("ticket_ref"), dict) else None,
                "linked_events": [],
            }
            actions_out.append(act_copy)
            action_slots.append(
                {
                    "action_obj": act_copy,
                    "start_ns": int(a.get("_start_ns") or t.get("_start_ns") or 0),
                    "end_ns": int(a.get("_end_ns") or t.get("_end_ns") or 0),
                    "turn": tno,
                }
            )
        if t.get("thought") or actions_out:
            causal_turns.append(
                {
                    "turn": tno,
                    "thought": t.get("thought"),
                    "actions": actions_out,
                }
            )

    post_step_events: list[dict[str, Any]] = []
    all_step_evs = [*w_evs, *a_evs, *c_evs]
    all_step_evs.sort(key=lambda e: int(e.get("seq") or 0))
    window_pad_ns = 2_000_000_000

    for ev in all_step_evs:
        stream = str(ev.get("stream") or "").upper()
        ev_act = str(ev.get("action") or "")
        details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
        wall_ns = _event_wall_ns(ev)

        if stream == "ATLAS":
            tid = str(details.get("ticket_id") or "").strip()
            origin = ticket_origin_map.get(tid) if tid else None
            asked_step = details.get("asked_step") or (origin.get("asked_step") if origin else None)
            asked_sim = details.get("asked_sim_time") or (origin.get("asked_sim_time") if origin else None)
            if asked_step is not None:
                ev["asked_step"] = asked_step
            if asked_sim:
                ev["asked_sim_time"] = asked_sim

            arrived_after = bool(
                ev_act == "ask_atlas_support"
                and step_end_ns > 0
                and wall_ns is not None
                and wall_ns > step_end_ns + 1_000_000_000
            )
            has_atlas_ask_in_step = any(
                "cskh" in str(sl["action_obj"].get("label_vi") or "").lower()
                for sl in action_slots
            )
            is_delayed_async = bool(
                ev_act == "ask_atlas_support"
                and (arrived_after or (asked_step is not None and asked_step != step_idx and not has_atlas_ask_in_step))
            )
            if arrived_after:
                ev["arrived_after_step_finished"] = True
                if next_step_idx is not None:
                    ev["read_in_step"] = next_step_idx
            elif is_delayed_async:
                ev["arrived_after_step_finished"] = False
                if ev.get("ok") is True:
                    ev["read_in_step"] = step_idx

            if is_delayed_async:
                post_step_events.append(dict(ev))
                continue

        # Ghép event phát sinh TRONG khi bước đang chạy vào đúng Lượt/Hành động
        best_slot: dict[str, Any] | None = None
        best_score = -1
        for sl in action_slots:
            s_ns = sl["start_ns"]
            e_ns = sl["end_ns"]
            type_score = _match_action_group(
                stream,
                ev_act,
                str(sl["action_obj"].get("label_vi") or ""),
                str(sl["action_obj"].get("action") or ""),
            )
            if wall_ns is not None and s_ns > 0 and e_ns >= s_ns:
                in_window = (s_ns - window_pad_ns) <= wall_ns <= (e_ns + window_pad_ns)
                score = (100 if in_window else 0) + type_score * 10
            else:
                score = type_score * 10
            if score > best_score and (type_score > 0 or (wall_ns is not None and s_ns > 0 and (s_ns - window_pad_ns) <= wall_ns <= (e_ns + window_pad_ns))):
                best_score = score
                best_slot = sl

        if best_slot is not None:
            best_slot["action_obj"]["linked_events"].append(dict(ev))
        elif ev_act == "ask_atlas_support" and stream == "ATLAS":
            post_step_events.append(dict(ev))

    return causal_turns, post_step_events


def _build_support_threads(
    steps_out: list[dict[str, Any]],
    traces_rate_hits: set[str],
    ticket_origin_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Tổng hợp toàn bộ vòng đời hỏi CSKH -> Chờ -> Phản hồi -> Ghi sổ tay -> Kiểm chứng QLTN -> Đánh giá."""
    ordered_indices = [int(s["step_index"]) for s in steps_out]
    step_map = {int(s["step_index"]): s for s in steps_out}

    rate_hits: set[str] = set(traces_rate_hits)
    for st_obj in steps_out:
        for ev in (st_obj.get("atlas_events") or []):
            ev_act = str(ev.get("action") or "")
            if ev_act in {"rate_support_answer", "rate_answer"} and bool(ev.get("ok", True)):
                details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
                r_msg_id = str(details.get("message_id") or "").strip()
                rate_hits.add(r_msg_id or "*")

    threads: dict[str, dict[str, Any]] = {}
    for tid, orig in ticket_origin_map.items():
        threads[tid] = {
            "ticket_id": tid,
            "bot_session_id": orig.get("bot_session_id") or "",
            "asked_step": orig.get("asked_step"),
            "asked_sim_time": orig.get("asked_sim_time"),
            "question": orig.get("question") or "",
            "pending_blocked_steps": [],
            "reply_step": None,
            "reply_sim_time": None,
            "reply_seq": None,
            "reply_ok": None,
            "reply_arrived_after_step": False,
            "read_and_applied_step": None,
            "saved_to_notes": False,
            "qltn_verification_status": "AWAITING_REPLY",
            "verification_step": None,
            "verification_events": [],
            "feedback_rated": False,
            "answer_preview": "",
            "error": "",
        }

    # Ghi nhận các bước gặp ALREADY_PENDING & bot_session_id từ technical_turns
    for st_obj in steps_out:
        st_idx = int(st_obj["step_index"])
        for t in (st_obj.get("technical_turns") or []):
            for a in (t.get("actions") or []):
                tref = a.get("ticket_ref") if isinstance(a.get("ticket_ref"), dict) else None
                if tref and tref.get("ticket_id"):
                    tid = str(tref["ticket_id"])
                    th = threads.setdefault(
                        tid,
                        {
                            "ticket_id": tid,
                            "bot_session_id": "",
                            "asked_step": st_idx,
                            "asked_sim_time": st_obj.get("sim_time"),
                            "question": "",
                            "pending_blocked_steps": [],
                            "reply_step": None,
                            "reply_sim_time": None,
                            "reply_seq": None,
                            "reply_ok": None,
                            "reply_arrived_after_step": False,
                            "read_and_applied_step": None,
                            "saved_to_notes": False,
                            "qltn_verification_status": "AWAITING_REPLY",
                            "verification_step": None,
                            "verification_events": [],
                            "feedback_rated": False,
                            "answer_preview": "",
                            "error": "",
                        },
                    )
                    if tref.get("status") == "ALREADY_PENDING" and st_idx not in th["pending_blocked_steps"]:
                        th["pending_blocked_steps"].append(st_idx)

        for ev in (st_obj.get("atlas_events") or []):
            details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            ev_act = str(ev.get("action") or "")
            if ev_act == "ask_atlas_support_pending":
                for pt in (details.get("pending_tickets") or []):
                    tid = str(pt.get("ticket_id") or "").strip() if isinstance(pt, dict) else ""
                    if tid and tid in threads and st_idx not in threads[tid]["pending_blocked_steps"]:
                        threads[tid]["pending_blocked_steps"].append(st_idx)
                continue
            if ev_act in {"ask_atlas_support_queued"}:
                continue
            if ev_act in {"rate_support_answer", "rate_answer"}:
                if bool(ev.get("ok", True)):
                    r_msg_id = str(details.get("message_id") or "").strip()
                    rate_hits.add(r_msg_id or "*")
                continue

            tid = str(details.get("ticket_id") or "").strip()
            if not tid:
                continue
            th = threads.setdefault(
                tid,
                {
                    "ticket_id": tid,
                    "bot_session_id": str(details.get("bot_session_id") or ""),
                    "asked_step": details.get("asked_step") or st_idx,
                    "asked_sim_time": details.get("asked_sim_time") or st_obj.get("sim_time"),
                    "question": str(details.get("question") or ""),
                    "pending_blocked_steps": [],
                    "reply_step": None,
                    "reply_sim_time": None,
                    "reply_seq": None,
                    "reply_ok": None,
                    "reply_arrived_after_step": False,
                    "read_and_applied_step": None,
                    "saved_to_notes": False,
                    "qltn_verification_status": "AWAITING_REPLY",
                    "verification_step": None,
                    "verification_events": [],
                    "feedback_rated": False,
                    "answer_preview": "",
                    "error": "",
                },
            )
            if not th["question"] and details.get("question"):
                th["question"] = str(details["question"])
            if details.get("bot_session_id"):
                th["bot_session_id"] = str(details["bot_session_id"])
            th["reply_step"] = st_idx
            th["reply_sim_time"] = ev.get("sim_time")
            th["reply_seq"] = ev.get("seq")
            th["reply_ok"] = bool(ev.get("ok", True))
            arrived_after = bool(ev.get("arrived_after_step_finished"))
            th["reply_arrived_after_step"] = arrived_after
            if details.get("answer"):
                th["answer_preview"] = str(details["answer"])[:600]
            if details.get("error"):
                th["error"] = str(details["error"])[:300]

            if th["reply_ok"] is False:
                th["qltn_verification_status"] = "BLOCKED_BY_CSKH_ERROR"
            else:
                read_step = ev.get("read_in_step")
                if not read_step:
                    if arrived_after:
                        pos = ordered_indices.index(st_idx) if st_idx in ordered_indices else -1
                        read_step = ordered_indices[pos + 1] if (0 <= pos + 1 < len(ordered_indices)) else st_idx
                    else:
                        read_step = st_idx
                th["read_and_applied_step"] = read_step

            msg_id = str(details.get("assistant_message_id") or "")
            if (msg_id and msg_id in rate_hits) or ("*" in rate_hits):
                th["feedback_rated"] = True

    # Kiểm tra bước đọc/áp dụng có ghi sổ tay & thao tác kiểm chứng lại trên QLTN hay không
    for th in threads.values():
        th["pending_blocked_steps"].sort()
        if th["reply_ok"] is not True:
            continue
        read_st = int(th.get("read_and_applied_step") or th.get("reply_step") or 1)
        pos = ordered_indices.index(read_st) if read_st in ordered_indices else -1
        other_reply_steps = {
            int(oth["reply_step"])
            for oid, oth in threads.items()
            if (
                oid != th["ticket_id"]
                and oth.get("reply_ok") is True
                and oth.get("reply_step") is not None
                and int(oth["reply_step"]) > read_st
            )
        }
        check_steps: list[int] = []
        for cs in (ordered_indices[pos : pos + 3] if pos >= 0 else [read_st]):
            if cs > read_st and cs in other_reply_steps:
                break
            check_steps.append(cs)

        for cs in check_steps[:2]:
            cs_obj = step_map.get(cs) or {}
            for wa in (cs_obj.get("workspace_actions") or []):
                if str(wa.get("action") or "") in {"workspace.write_text", "workspace.append_text"} and "notes/" in str(wa.get("path") or ""):
                    th["saved_to_notes"] = True
                    break

        verif_events: list[dict[str, Any]] = []
        has_ok_nav = False
        for cs in check_steps:
            cs_obj = step_map.get(cs) or {}
            for wev in (cs_obj.get("web_events") or []):
                w_act = str(wev.get("action") or "")
                if w_act in {"login_qltn_portal", "login_web_app"}:
                    continue
                if th["verification_step"] is None:
                    th["verification_step"] = cs
                verif_events.append(
                    {
                        "seq": wev.get("seq"),
                        "step_index": cs,
                        "ok": bool(wev.get("ok", True)),
                        "action": w_act,
                        "summary": str(wev.get("summary") or "")[:180],
                    }
                )
                if bool(wev.get("ok")) and w_act in {
                    "click_web_text",
                    "click_web_element",
                    "navigate_web_path",
                    "dismiss_web_overlay",
                    "press_web_key",
                    "go_back_web",
                }:
                    has_ok_nav = True
        th["verification_events"] = verif_events[:4]
        if has_ok_nav:
            th["qltn_verification_status"] = "VERIFIED_OK"
        elif verif_events:
            th["qltn_verification_status"] = "VERIFIED_FAILED"
        else:
            th["qltn_verification_status"] = "NOT_ATTEMPTED"

    # Gắn ngược liên kết reply_step / asked_step vào các ticket_ref trong causal_turns
    for st_obj in steps_out:
        for ct in (st_obj.get("causal_turns") or []):
            for a in (ct.get("actions") or []):
                tref = a.get("ticket_ref")
                if isinstance(tref, dict) and tref.get("ticket_id"):
                    th = threads.get(str(tref["ticket_id"]))
                    if th:
                        tref["asked_step"] = th.get("asked_step")
                        tref["reply_step"] = th.get("reply_step")
                        tref["reply_seq"] = th.get("reply_seq")
                        tref["reply_ok"] = th.get("reply_ok")

    return sorted(
        threads.values(),
        key=lambda item: (int(item.get("asked_step") or 999999), str(item.get("ticket_id") or "")),
    )


def _resolve_event_step(
    ev_sim_time: str | None,
    step_slots: list[tuple[int, float]],
    sim_time_to_step: dict[str, int],
) -> int:
    if not step_slots:
        return 1
    if ev_sim_time and ev_sim_time in sim_time_to_step:
        return sim_time_to_step[ev_sim_time]
    ev_ts = _parse_iso_ts(ev_sim_time)
    if ev_ts is None:
        return step_slots[0][0]
    for idx, (step_idx, start_ts) in enumerate(step_slots):
        if idx + 1 < len(step_slots):
            next_ts = step_slots[idx + 1][1]
            if start_ts <= ev_ts < next_ts:
                return step_idx
    if ev_ts < step_slots[0][1]:
        return step_slots[0][0]
    return step_slots[-1][0]


def build_agent_timeline(
    *,
    run_dir: Path,
    persona: dict[str, Any],
    max_steps: int = 200,
) -> dict[str, Any]:
    """Hợp nhất trace, ký ức episodes, sổ tay, replay và sự kiện thành dòng lịch sử thống nhất cho 1 Persona."""
    aid = int(persona["agent_id"])
    agent_root = (run_dir / "agents" / f"agent_{aid:04d}").resolve()

    # 1. Hồ sơ trí nhớ dài hạn, việc cần làm, sổ tay tự học & trạng thái Bản sắc / Tri thức (G1)
    memory_md = ""
    todos: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    episodes_by_step: dict[int, list[dict[str, Any]]] = {}
    all_episodes_count = 0
    identity_spec: dict[str, Any] | None = None
    identity_l2_current: dict[str, Any] | None = None
    identity_l2_history: list[dict[str, Any]] = []
    epistemic_map_data: dict[str, Any] | None = None
    routine_disruptions: list[dict[str, Any]] = []
    reflections_list: list[dict[str, Any]] = []
    attention_events: list[dict[str, Any]] = []
    attention_by_step: dict[int, dict[str, Any]] = {}
    episodes_flat: list[dict[str, Any]] = []

    if agent_root.is_dir() and not agent_root.is_symlink():
        agent_json_path = agent_root / "AGENT.json"
        if _is_within_root(agent_json_path, agent_root):
            aj = _safe_read_json(agent_json_path)
            aj_prof = aj.get("profile") if isinstance(aj.get("profile"), dict) else {}
            if isinstance(aj_prof.get("identity_spec"), dict):
                identity_spec = aj_prof["identity_spec"]

        l2_path = agent_root / "state" / "identity_l2.json"
        if _is_within_root(l2_path, agent_root):
            l2_obj = _safe_read_json(l2_path)
            if l2_obj:
                identity_l2_current = l2_obj

        l2_hist_path = agent_root / "state" / "identity_l2_history.jsonl"
        if _is_within_root(l2_hist_path, agent_root) and l2_hist_path.is_file() and not l2_hist_path.is_symlink():
            for line in _safe_read_text(l2_hist_path, max_bytes=512 * 1024).splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                    if isinstance(rec, dict):
                        identity_l2_history.append(rec)
                except ValueError:
                    continue

        ep_map_path = agent_root / "state" / "epistemic_map.json"
        if _is_within_root(ep_map_path, agent_root):
            em_obj = _safe_read_json(ep_map_path)
            if em_obj:
                epistemic_map_data = em_obj

        disrupt_path = agent_root / "state" / "routine_disruptions.jsonl"
        if _is_within_root(disrupt_path, agent_root) and disrupt_path.is_file() and not disrupt_path.is_symlink():
            for line in _safe_read_text(disrupt_path, max_bytes=256 * 1024).splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                    if isinstance(rec, dict):
                        routine_disruptions.append(rec)
                except ValueError:
                    continue

        att_path = agent_root / "state" / "attention_events.jsonl"
        if _is_within_root(att_path, agent_root) and att_path.is_file() and not att_path.is_symlink():
            for line in _safe_read_text(att_path, max_bytes=256 * 1024).splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                    if isinstance(rec, dict):
                        attention_events.append(rec)
                        st_att = rec.get("step")
                        if isinstance(st_att, int) and st_att > 0:
                            attention_by_step[st_att] = rec
                except ValueError:
                    continue

        ref_path = agent_root / "memory" / "reflections.jsonl"
        if _is_within_root(ref_path, agent_root) and ref_path.is_file() and not ref_path.is_symlink():
            for line in _safe_read_text(ref_path, max_bytes=512 * 1024).splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                    if isinstance(rec, dict):
                        reflections_list.append(rec)
                except ValueError:
                    continue

        mem_path = agent_root / "MEMORY.md"
        if _is_within_root(mem_path, agent_root):
            memory_md = _safe_read_text(mem_path, max_bytes=64 * 1024)

        todo_path = agent_root / "TODO.json"
        if _is_within_root(todo_path, agent_root):
            todo_data = _safe_read_json(todo_path)
            raw_todos = todo_data.get("todos")
            if isinstance(raw_todos, list):
                todos = [t for t in raw_todos if isinstance(t, dict)]

        ep_path = agent_root / "memory" / "episodes.jsonl"
        if _is_within_root(ep_path, agent_root) and ep_path.is_file() and not ep_path.is_symlink():
            for line in _safe_read_text(ep_path, max_bytes=2 * 1024 * 1024).splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    ep = json.loads(s)
                except ValueError:
                    continue
                if not isinstance(ep, dict):
                    continue
                step_idx = int(ep.get("step_index") or ep.get("step_count") or 1)
                ep_type = str(ep.get("type") or "observation").strip()
                ep_item = {
                    "id": str(ep.get("id") or ""),
                    "step_index": step_idx,
                    "time": ep.get("time"),
                    "type": ep_type,
                    "type_label": _EPISODE_TYPE_LABELS_VI.get(ep_type, ep_type),
                    "importance": ep.get("importance"),
                    "keywords": list(ep.get("keywords") or [])[:8],
                    "text": str(ep.get("text") or "").strip(),
                }
                episodes_by_step.setdefault(step_idx, []).append(ep_item)
                episodes_flat.append(ep_item)
                all_episodes_count += 1

        notes_dir = agent_root / "notes"
        if notes_dir.is_dir() and not notes_dir.is_symlink() and _is_within_root(notes_dir, agent_root):
            for fp in sorted(notes_dir.rglob("*"))[:20]:
                if not fp.is_file() or fp.is_symlink() or not _is_within_root(fp, agent_root):
                    continue
                if fp.suffix.lower() not in {".md", ".txt", ".json", ".yaml", ".yml", ""}:
                    continue
                content = _safe_read_text(fp, max_bytes=24 * 1024)
                rel = fp.relative_to(agent_root).as_posix()
                notes.append(
                    {
                        "path": rel,
                        "size_bytes": len(content.encode("utf-8")),
                        "content": content,
                    }
                )

    # 2. Quét trace/trace_*.jsonl với pre-filter chuỗi nhanh cho đúng agent.id
    needle_a = f'"agent.id": {aid}'
    needle_b = f'"agent.id":{aid}'
    spans_by_trace: dict[str, list[dict[str, Any]]] = {}
    trace_files = sorted(glob.glob(str(run_dir / "trace" / "trace_*.jsonl")))
    for fp in trace_files:
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if needle_a not in line and needle_b not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    res = rec.get("resource") if isinstance(rec.get("resource"), dict) else {}
                    if res.get("agent.id") != aid:
                        continue
                    tid = str(rec.get("trace_id") or "")
                    if tid:
                        spans_by_trace.setdefault(tid, []).append(rec)
        except OSError:
            continue

    step_data: dict[int, dict[str, Any]] = {}
    traces_rate_hits: set[str] = set()
    agent_step_traces: list[tuple[int, int, str, dict[str, Any]]] = []
    for tid, spans in spans_by_trace.items():
        for sp in spans:
            if sp.get("name") == "agent.step":
                attrs = sp.get("attributes") if isinstance(sp.get("attributes"), dict) else {}
                step_idx = int(attrs.get("step.count") or 0)
                start_ns = _span_unix_ns(sp, "start")
                agent_step_traces.append((step_idx, start_ns, tid, sp))

    agent_step_traces.sort(key=lambda item: (item[0] if item[0] > 0 else 999999, item[1]))
    for idx_pos, (raw_step, step_start_ns, tid, root_sp) in enumerate(agent_step_traces, start=1):
        step_idx = raw_step if raw_step > 0 else idx_pos
        root_attrs = root_sp.get("attributes") if isinstance(root_sp.get("attributes"), dict) else {}
        in_sum = root_attrs.get("input.summary") if isinstance(root_attrs.get("input.summary"), dict) else {}
        out_sum = root_attrs.get("output.summary") if isinstance(root_attrs.get("output.summary"), dict) else {}

        sim_time = str(in_sum.get("time") or "").strip() or None
        step_summary = str(out_sum.get("result") or "").strip()
        step_end_ns = _span_unix_ns(root_sp, "end")
        end_reason = ""

        child_spans = sorted(
            spans_by_trace.get(tid, []),
            key=lambda s: (
                int((s.get("attributes") or {}).get("event.sequence") or 0),
                _span_unix_ns(s, "start"),
            ),
        )

        # Ánh xạ span_id -> turn number để gom react.tool về đúng react.turn
        turn_spans_map: dict[str, dict[str, Any]] = {}
        turns_order: list[dict[str, Any]] = []
        observe_tools: list[dict[str, Any]] = []
        workspace_actions: list[dict[str, Any]] = []
        seen_ws: set[str] = set()
        thoughts: list[str] = []
        observe_ctx: dict[str, Any] = {}

        for sp in child_spans:
            nm = str(sp.get("name") or "")
            attrs = sp.get("attributes") if isinstance(sp.get("attributes"), dict) else {}
            if nm == "react.loop":
                end_reason = str(attrs.get("react.end_reason") or end_reason)
                if not step_summary:
                    loop_out = attrs.get("output.summary") if isinstance(attrs.get("output.summary"), dict) else {}
                    step_summary = str(loop_out.get("final") or "").strip()
            elif nm == "react.turn":
                turn_no = int(attrs.get("react.turn") or (len(turns_order) + 1))
                thought = str(attrs.get("react.thought") or "").strip()
                if thought and thought not in thoughts:
                    thoughts.append(thought)
                turn_obj = {
                    "turn": turn_no,
                    "thought": thought or None,
                    "actions": [],
                    "_start_ns": _span_unix_ns(sp, "start"),
                    "_end_ns": _span_unix_ns(sp, "end"),
                }
                turn_spans_map[str(sp.get("span_id") or "")] = turn_obj
                turns_order.append(turn_obj)
            elif nm.startswith("workspace."):
                desc = _describe_workspace_action(nm, attrs)
                rel_p = str(attrs.get("workspace.normalized_path") or attrs.get("workspace.path") or "").strip()
                if desc and desc not in seen_ws:
                    seen_ws.add(desc)
                    workspace_actions.append({"action": nm, "path": rel_p, "summary_vi": desc})

        for sp in child_spans:
            if sp.get("name") != "react.tool":
                continue
            attrs = sp.get("attributes") if isinstance(sp.get("attributes"), dict) else {}
            act = str(attrs.get("react.action") or "tool")
            obs_prev = _obs_to_text(attrs.get("output.summary"), max_len=500)
            if act == "observe" and not observe_ctx:
                observe_ctx = _extract_observe_context(obs_prev)
            raw_args = attrs.get("input.args")
            clean_args = _redact_args(raw_args) if isinstance(raw_args, (dict, list)) else raw_args
            label_vi = _friendly_env_tool_label(act, obs_prev, raw_args)
            ok_flag = bool(attrs.get("result.ok", True))
            sub_args = (
                raw_args.get("args")
                if isinstance(raw_args, dict) and isinstance(raw_args.get("args"), dict)
                else {}
            )
            is_rate_action = (
                act in {"rate_support_answer", "rate_answer"}
                or (
                    act == "call_channel"
                    and isinstance(raw_args, dict)
                    and str(raw_args.get("operation") or "") == "rate_answer"
                )
                or "rate_support_answer" in obs_prev
                or "rate_answer" in obs_prev
            )
            if is_rate_action and ok_flag:
                msg_id = ""
                if isinstance(raw_args, dict):
                    sub_vars = raw_args.get("variables") if isinstance(raw_args.get("variables"), dict) else {}
                    msg_id = str(
                        raw_args.get("message_id")
                        or sub_args.get("message_id")
                        or sub_vars.get("message_id")
                        or ""
                    ).strip()
                if not msg_id:
                    msg_id = _extract_json_str_field(str(raw_args or ""), "message_id")
                traces_rate_hits.add(msg_id or "*")
            out_status, out_summary_vi, ticket_ref = _summarize_tool_outcome(
                act, label_vi, ok_flag, obs_prev, raw_args
            )
            tool_item = {
                "action": act,
                "label_vi": label_vi,
                "ok": ok_flag,
                "args": clean_args,
                "observation_preview": obs_prev,
                "outcome_status": out_status,
                "outcome_summary_vi": out_summary_vi,
                "ticket_ref": ticket_ref,
                "_start_ns": _span_unix_ns(sp, "start"),
                "_end_ns": _span_unix_ns(sp, "end"),
            }
            parent_id = str(sp.get("parent_span_id") or "")
            if parent_id in turn_spans_map:
                turn_spans_map[parent_id]["actions"].append(tool_item)
            elif act == "observe":
                observe_tools.append(tool_item)
            elif turns_order:
                turns_order[-1]["actions"].append(tool_item)
            else:
                observe_tools.append(tool_item)

        technical_turns: list[dict[str, Any]] = []
        if observe_tools:
            technical_turns.append({"turn": 0, "thought": None, "actions": observe_tools})
        technical_turns.extend(turns_order)

        step_data[step_idx] = {
            "step_index": step_idx,
            "sim_time": sim_time,
            "zone": observe_ctx.get("current_zone"),
            "time_band": observe_ctx.get("time_band"),
            "unread_messages": observe_ctx.get("unread_messages"),
            "open_incidents_owned": observe_ctx.get("open_incidents_count"),
            "step_summary": step_summary,
            "end_reason": end_reason,
            "thoughts": thoughts,
            "workspace_actions": workspace_actions,
            "technical_turns": technical_turns,
            "_start_ns": step_start_ns,
            "_end_ns": step_end_ns,
        }

    # 3. Hợp nhất dữ liệu replay/urban_comm_and_incident_agent_state.*.jsonl (zone theo từng step)
    replay_state_by_step: dict[int, dict[str, Any]] = {}
    for fp in sorted(glob.glob(str(run_dir / "replay" / "urban_comm_and_incident_agent_state.*.jsonl"))):
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        row = json.loads(s)
                    except ValueError:
                        continue
                    if int(row.get("agent_id") or -1) != aid:
                        continue
                    st = int(row.get("step") or 0)
                    if st > 0:
                        replay_state_by_step[st] = row
        except OSError:
            continue

    for st, row in replay_state_by_step.items():
        slot = step_data.setdefault(
            st,
            {
                "step_index": st,
                "sim_time": row.get("t"),
                "zone": None,
                "time_band": None,
                "unread_messages": None,
                "open_incidents_owned": None,
                "step_summary": "",
                "end_reason": "",
                "thoughts": [],
                "workspace_actions": [],
                "technical_turns": [],
                "_start_ns": 0,
                "_end_ns": 0,
            },
        )
        if row.get("t") and not slot.get("sim_time"):
            slot["sim_time"] = row.get("t")
        if row.get("current_zone"):
            slot["zone"] = row.get("current_zone")
        if row.get("unread_messages") is not None:
            slot["unread_messages"] = int(row.get("unread_messages") or 0)
        if row.get("open_incidents_owned") is not None:
            slot["open_incidents_owned"] = int(row.get("open_incidents_owned") or 0)

    # Bảo đảm mọi step có episode đều xuất hiện
    for st, eps in episodes_by_step.items():
        slot = step_data.setdefault(
            st,
            {
                "step_index": st,
                "sim_time": eps[0].get("time") if eps else None,
                "zone": None,
                "time_band": None,
                "unread_messages": None,
                "open_incidents_owned": None,
                "step_summary": "",
                "end_reason": "",
                "thoughts": [],
                "workspace_actions": [],
                "technical_turns": [],
                "_start_ns": 0,
                "_end_ns": 0,
            },
        )
        if not slot.get("sim_time") and eps and eps[0].get("time"):
            slot["sim_time"] = eps[0]["time"]

    # Xây dựng bảng tra thời gian từng bước
    ordered_steps = sorted(step_data.keys())
    step_slots: list[tuple[int, float]] = []
    sim_time_to_step: dict[str, int] = {}
    for st in ordered_steps:
        st_time = step_data[st].get("sim_time")
        if st_time and st_time not in sim_time_to_step:
            sim_time_to_step[str(st_time)] = st
        ts = _parse_iso_ts(st_time)
        if ts is not None:
            step_slots.append((st, ts))

    # 4. Đọc urban_events.jsonl & ENV_STATE.json để ghép bằng chứng Web / Atlas / Giao tiếp / Sự vụ
    web_by_step: dict[int, list[dict[str, Any]]] = {}
    atlas_by_step: dict[int, list[dict[str, Any]]] = {}
    comm_by_step: dict[int, list[dict[str, Any]]] = {}
    web_count = 0
    loading_shots_count = 0
    atlas_count = 0
    comm_count = 0
    screenshots_dir = run_dir / "artifacts" / "screenshots"

    events_path = run_dir / "urban_events.jsonl"
    if events_path.is_file():
        for line in _safe_read_text(events_path, max_bytes=16 * 1024 * 1024).splitlines():
            s = line.strip()
            if not s:
                continue
            try:
                ev = json.loads(s)
            except ValueError:
                continue
            details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            ev_aid = ev.get("agent_id")
            rec_id = details.get("recipient_id")
            is_sender = ev_aid == aid
            is_recipient = rec_id == aid
            if not is_sender and not is_recipient:
                continue

            stream = str(ev.get("stream") or "").upper()
            ev_sim = str(ev.get("sim_time") or "").strip() or None
            if not step_slots:
                step_data.setdefault(
                    1,
                    {
                        "step_index": 1,
                        "sim_time": ev_sim,
                        "zone": persona.get("home_zone"),
                        "time_band": None,
                        "unread_messages": None,
                        "open_incidents_owned": None,
                        "step_summary": "",
                        "end_reason": "",
                        "thoughts": [],
                        "workspace_actions": [],
                        "technical_turns": [],
                        "_start_ns": 0,
                        "_end_ns": 0,
                    },
                )
                step_ts = _parse_iso_ts(ev_sim) or 0.0
                step_slots = [(1, step_ts)]
                ordered_steps = sorted(step_data.keys())
                if ev_sim:
                    sim_time_to_step[ev_sim] = 1

            target_step = _resolve_event_step(ev_sim, step_slots, sim_time_to_step)
            if stream == "WEB" and is_sender:
                shot_status, shot_bytes = classify_screenshot_file(
                    screenshots_dir, ev.get("screenshot_file"), details
                )
                if shot_status is not None:
                    ev["screenshot_status"] = shot_status
                if shot_bytes is not None:
                    ev["screenshot_bytes"] = shot_bytes
                if shot_status in {"LOADING_TIMEOUT", "LOADING_SPLASH_SUSPECTED"}:
                    loading_shots_count += 1
                web_by_step.setdefault(target_step, []).append(ev)
                web_count += 1
            elif stream == "ATLAS" and is_sender:
                atlas_by_step.setdefault(target_step, []).append(ev)
                atlas_count += 1
            elif stream in {"COMM", "INCIDENT"}:
                comm_by_step.setdefault(target_step, []).append(ev)
                comm_count += 1

    # Xây bảng truy xuất gốc phiếu CSKH (asked_step, asked_sim_time, question) trên toàn run
    ticket_origin_map: dict[str, dict[str, Any]] = {}
    for st in ordered_steps:
        base = step_data[st]
        for t in (base.get("technical_turns") or []):
            for a in (t.get("actions") or []):
                tref = a.get("ticket_ref") if isinstance(a.get("ticket_ref"), dict) else None
                tid_val = str(tref.get("ticket_id") or "").strip() if tref else ""
                if not tid_val:
                    continue
                if tref and tref.get("status") in {"QUEUED_AWAITING_REPLY", "REPLIED", "ERROR"}:
                    q_txt = ""
                    raw_args = a.get("args")
                    if isinstance(raw_args, dict):
                        q_txt = str(raw_args.get("instruction") or "")
                        if not q_txt and isinstance(raw_args.get("args"), dict):
                            q_txt = str(raw_args["args"].get("question") or "")
                    ticket_origin_map.setdefault(
                        tid_val,
                        {
                            "asked_step": st,
                            "asked_sim_time": base.get("sim_time"),
                            "question": q_txt[:300],
                            "bot_session_id": _extract_json_str_field(str(a.get("observation_preview") or ""), "bot_session_id"),
                        },
                    )
        for ev in atlas_by_step.get(st, []):
            details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            ev_act = str(ev.get("action") or "")
            tid_val = str(details.get("ticket_id") or "").strip()
            if tid_val and ev_act == "ask_atlas_support_queued":
                ticket_origin_map[tid_val] = {
                    "asked_step": int(details.get("asked_step") or st),
                    "asked_sim_time": details.get("asked_sim_time") or ev.get("sim_time") or base.get("sim_time"),
                    "question": str(details.get("question") or "")[:300],
                    "bot_session_id": str(details.get("bot_session_id") or ""),
                }
            elif tid_val and ev_act == "ask_atlas_support" and tid_val not in ticket_origin_map:
                if details.get("asked_step"):
                    ticket_origin_map[tid_val] = {
                        "asked_step": int(details["asked_step"]),
                        "asked_sim_time": details.get("asked_sim_time") or ev.get("sim_time"),
                        "question": str(details.get("question") or "")[:300],
                        "bot_session_id": str(details.get("bot_session_id") or ""),
                    }

    comm_state = _safe_read_json(run_dir / "env" / "UrbanCommAndIncidentEnv" / "state" / "ENV_STATE.json")
    incidents_map = comm_state.get("incidents") if isinstance(comm_state.get("incidents"), dict) else {}
    mailboxes = comm_state.get("mailboxes") if isinstance(comm_state.get("mailboxes"), dict) else {}
    agent_mail_inc_ids: set[str] = set()
    for msg in mailboxes.get(str(aid), []) if isinstance(mailboxes.get(str(aid)), list) else []:
        if isinstance(msg, dict) and msg.get("incident_id"):
            agent_mail_inc_ids.add(str(msg["incident_id"]))

    # Gắn sự vụ liên quan theo từng step & tổng hợp toàn run
    all_related_ids: set[str] = set()
    for iid, inc in incidents_map.items():
        if not isinstance(inc, dict):
            continue
        if (
            inc.get("reporter_id") == aid
            or inc.get("assigned_to_id") == aid
            or iid in agent_mail_inc_ids
        ):
            all_related_ids.add(str(iid))

    sorted_keys = sorted(step_data.keys())[:max_steps]
    steps_out: list[dict[str, Any]] = []
    for pos_idx, st in enumerate(sorted_keys):
        base = step_data[st]
        next_step_idx = sorted_keys[pos_idx + 1] if (pos_idx + 1 < len(sorted_keys)) else None
        eps = episodes_by_step.get(st, [])
        w_evs = web_by_step.get(st, [])
        a_evs = atlas_by_step.get(st, [])
        c_evs = comm_by_step.get(st, [])

        # Phát hiện mã sự vụ INC-xxxx xuất hiện trong bước này
        step_inc_ids: set[str] = set()
        text_blobs = [base.get("step_summary") or "", *base.get("thoughts", [])]
        text_blobs.extend(ep.get("text") or "" for ep in eps)
        text_blobs.extend(ev.get("summary") or "" for ev in [*w_evs, *a_evs, *c_evs])
        for blob in text_blobs:
            for m in _INCIDENT_ID_RE.findall(str(blob)):
                step_inc_ids.add(m)
                all_related_ids.add(m)
        for ev in c_evs:
            iid_ev = (ev.get("details") or {}).get("incident_id")
            if iid_ev:
                step_inc_ids.add(str(iid_ev))
                all_related_ids.add(str(iid_ev))

        related_incs = [
            incidents_map[iid]
            for iid in sorted(step_inc_ids)
            if isinstance(incidents_map.get(iid), dict)
        ]

        tech_turns = base.get("technical_turns") or []
        causal_turns, post_step_events = _enrich_and_link_step_events(
            step_idx=st,
            next_step_idx=next_step_idx,
            step_end_ns=int(base.get("_end_ns") or 0),
            tech_turns=tech_turns,
            w_evs=w_evs,
            a_evs=a_evs,
            c_evs=c_evs,
            ticket_origin_map=ticket_origin_map,
        )

        # Dọn các field _start_ns / _end_ns nội bộ trước khi xuất technical_turns
        for t in tech_turns:
            t.pop("_start_ns", None)
            t.pop("_end_ns", None)
            for a in (t.get("actions") or []):
                a.pop("_start_ns", None)
                a.pop("_end_ns", None)

        raw_summary = str(base.get("step_summary") or "").strip()
        if (
            eps
            and raw_summary
            and len(raw_summary) >= 80
            and len(eps[0].get("text") or "") > len(raw_summary)
            and str(eps[0].get("text") or "").startswith(raw_summary[:80])
        ):
            raw_summary = str(eps[0]["text"]).strip()
        step_summary_matches_first_ep = bool(
            eps and raw_summary and raw_summary == str(eps[0].get("text") or "").strip()
        )

        tool_call_count = sum(len(t.get("actions") or []) for t in tech_turns)
        turn_thoughts = [
            {
                "turn": int(t.get("turn") or 0),
                "thought": t["thought"],
                "action_labels": [
                    str(a.get("label_vi") or a.get("action") or "")
                    for a in (t.get("actions") or [])
                    if a.get("label_vi") or a.get("action")
                ],
            }
            for t in tech_turns
            if t.get("thought")
        ]

        att_ev = attention_by_step.get(st)
        steps_out.append(
            {
                "step_index": st,
                "sim_time": base.get("sim_time"),
                "zone": base.get("zone") or persona.get("home_zone"),
                "time_band": base.get("time_band"),
                "unread_messages": base.get("unread_messages"),
                "open_incidents_owned": base.get("open_incidents_owned"),
                "step_summary": raw_summary,
                "step_summary_matches_first_episode": step_summary_matches_first_ep,
                "end_reason": base.get("end_reason") or "",
                "thoughts": base.get("thoughts") or [],
                "turn_thoughts": turn_thoughts,
                "episodes": eps,
                "workspace_actions": base.get("workspace_actions") or [],
                "web_events": w_evs,
                "atlas_events": a_evs,
                "comm_events": c_evs,
                "causal_turns": causal_turns,
                "post_step_events": post_step_events,
                "related_incidents": related_incs,
                "technical_turns": tech_turns,
                "technical_turn_count": len([t for t in tech_turns if int(t.get("turn") or 0) > 0]),
                "technical_tool_count": tool_call_count,
                "attention_narrowed": bool(att_ev and att_ev.get("attention_narrowed")),
                "attention_event": att_ev,
            }
        )

    support_threads = _build_support_threads(steps_out, traces_rate_hits, ticket_origin_map)

    all_related_incidents = sorted(
        [incidents_map[iid] for iid in all_related_ids if isinstance(incidents_map.get(iid), dict)],
        key=lambda x: str(x.get("incident_id") or ""),
    )

    init_cfg_tl = _safe_read_json(run_dir / "init" / "init_config.json")
    v3_man_path = run_dir / "init" / "v3_manifest.json"
    web_app_name = "Ứng dụng Web"
    if v3_man_path.is_file():
        try:
            v3m = json.loads(v3_man_path.read_text(encoding="utf-8"))
            if isinstance(v3m, dict) and str(v3m.get("web_app_name") or "").strip():
                web_app_name = str(v3m["web_app_name"]).strip()
        except Exception:
            pass
    elif any(
        isinstance(mod, dict) and mod.get("module_type") == "DemegoWebPortalEnv"
        for mod in (init_cfg_tl.get("env_modules") or [])
    ):
        web_app_name = "Demego QLTN"

    ep_counts = {"mastered": 0, "learned": 0, "unknown": 0}
    if isinstance(epistemic_map_data, dict):
        for bucket_name in ("spatial_zones", "web_routes", "external_channels", "procedures"):
            b = epistemic_map_data.get(bucket_name)
            if isinstance(b, dict):
                for entry in b.values():
                    if isinstance(entry, dict):
                        st_k = str(entry.get("status") or "unknown")
                        if st_k in ep_counts:
                            ep_counts[st_k] += 1

    from agentsociety2.backend.services.urban_sim.research_dashboards import (
        compute_live_activity_sentiments,
        extract_persona_dashboard_highlights,
    )

    live_act = compute_live_activity_sentiments(run_dir, [aid])
    agent_mind_pulses = (live_act.get("by_agent") or {}).get(aid, [])
    activity_sentiment_summary = live_act.get("categories") or []
    research_dashboard_answers = extract_persona_dashboard_highlights(run_dir, aid)

    debrief_summary: dict[str, Any] | None = None
    art_dir = run_dir / "artifacts"
    if art_dir.is_dir():
        for qf in sorted(art_dir.glob("questionnaire_step_*.json"), reverse=True):
            qdata = _safe_read_json(qf)
            if str(qdata.get("questionnaire_id") or "") == "bql_sociological_debrief":
                resp_row = next(
                    (r for r in (qdata.get("responses") or []) if isinstance(r, dict) and r.get("agent_id") == aid),
                    None,
                )
                if resp_row:
                    parsed_metrics: dict[str, Any] = {}
                    parsed_incidents: list[dict[str, Any]] = []
                    reflection_txt = ""
                    for ans in (resp_row.get("answers") or []):
                        qid = str(ans.get("question_id") or "")
                        raw_txt = str(ans.get("raw_text") or "").strip()
                        if qid == "q_debrief_metrics":
                            try:
                                parsed_metrics = json.loads(raw_txt)
                            except ValueError:
                                pass
                        elif qid == "q_debrief_incidents":
                            try:
                                inc_obj = json.loads(raw_txt)
                                if isinstance(inc_obj, dict) and isinstance(inc_obj.get("incidents"), list):
                                    parsed_incidents = inc_obj["incidents"]
                            except ValueError:
                                pass
                        elif qid == "q_debrief_reflection":
                            reflection_txt = raw_txt
                    debrief_summary = {
                        "metrics": parsed_metrics,
                        "incidents": parsed_incidents,
                        "reflection": reflection_txt,
                    }
                break

    return {
        "web_app_name": web_app_name,
        "agent": {
            "agent_id": aid,
            "full_name": persona.get("full_name", f"Tác nhân #{aid}"),
            "role_code": persona.get("role_code", ""),
            "role_title": persona.get("role_title", ""),
            "department": persona.get("department", ""),
            "group_type": persona.get("group_type", "BQL"),
            "home_zone": persona.get("home_zone", ""),
            "software_access_enabled": bool(persona.get("software_access_enabled")),
        },
        "summary": {
            "total_steps": len(steps_out),
            "thoughts_steps_count": sum(1 for s in steps_out if s.get("thoughts")),
            "episodes_count": all_episodes_count,
            "web_events_count": web_count,
            "loading_screenshots_count": loading_shots_count,
            "atlas_events_count": atlas_count,
            "comm_events_count": comm_count,
            "support_threads_count": len(support_threads),
            "related_incidents_count": len(all_related_incidents),
            "notes_count": len(notes),
            "todos_count": len(todos),
            "identity_revisions_count": len(identity_l2_history),
            "epistemic_known_count": ep_counts["mastered"],
            "epistemic_learned_count": ep_counts["learned"],
            "epistemic_unknown_count": ep_counts["unknown"],
            "routine_disruptions_count": len(routine_disruptions),
            "reflections_count": len(reflections_list),
            "max_reflection_depth": max((int(r.get("depth") or 1) for r in reflections_list), default=0),
            "post_tool_lessons_count": sum(1 for r in reflections_list if r.get("kind") == "post_tool_lesson"),
            "attention_narrowed_count": sum(1 for a in attention_events if a.get("attention_narrowed")),
        },
        "steps": steps_out,
        "support_threads": support_threads,
        "memory_md": memory_md,
        "episodes": episodes_flat,
        "reflections": reflections_list,
        "attention_events": attention_events,
        "todos": todos,
        "notes": notes,
        "all_related_incidents": all_related_incidents,
        "identity_spec": identity_spec,
        "identity_l2_current": identity_l2_current,
        "identity_l2_history": identity_l2_history,
        "epistemic_map": epistemic_map_data,
        "routine_disruptions": routine_disruptions,
        "mind_pulses": agent_mind_pulses,
        "activity_sentiment_summary": activity_sentiment_summary,
        "debrief_summary": debrief_summary,
        "research_dashboard_answers": research_dashboard_answers,
    }
