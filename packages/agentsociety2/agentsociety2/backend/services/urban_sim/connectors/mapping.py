"""Sandboxed Jinja2 request rendering, CRLF header defense, JMESPath deterministic mapping, and secret redaction."""

from __future__ import annotations

import json
import re
from typing import Any, Iterable
from urllib.parse import urljoin

import jmespath
from jinja2 import nodes
from jinja2.sandbox import SandboxedEnvironment

from agentsociety2.backend.services.urban_sim.connectors.models import ConnectorOperationSpec

_FORBIDDEN_TEMPLATE_SUBSTRINGS = (
    "__class__",
    "__mro__",
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "__import__",
    "__init__",
    "__dict__",
    "__code__",
    "__closure__",
    "lipsum",
    "cycler",
    "joiner",
    "namespace",
    "|attr(",
    "| attr(",
)
_FORBIDDEN_NODE_NAMES = {
    "lipsum",
    "cycler",
    "joiner",
    "namespace",
    "config",
    "__builtins__",
    "__import__",
    "eval",
    "exec",
    "open",
}
_SECRET_CONTEXT_KEYS = {
    "secret",
    "auth_secret",
    "auth_secret_enc",
    "api_key",
    "atlas_api_key",
    "password",
    "login_password",
    "login_password_enc",
    "token",
    "vault",
}

_SANDBOX_ENV = SandboxedEnvironment(
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
)
# Xóa bớt globals nguy hiểm khỏi SandboxedEnvironment mặc định của Jinja2
for _gname in ("lipsum", "cycler", "joiner", "namespace"):
    _SANDBOX_ENV.globals.pop(_gname, None)


class TemplateSecurityError(ValueError):
    """Phát hiện template chứa biểu thức SSTI hoặc truy cập thuộc tính nội bộ nguy hiểm."""


class HeaderInjectionError(ValueError):
    """Phát hiện ký tự xuống dòng CR/LF hoặc NUL trong HTTP header."""


def validate_no_crlf(key: str, value: str) -> None:
    """Chặn tuyệt đối CR, LF và ký tự NUL trong tên hoặc giá trị HTTP header."""
    for label, text in (("header name", key), ("header value", value)):
        s = str(text or "")
        if "\r" in s or "\n" in s or "\x00" in s:
            raise HeaderInjectionError(
                f"Phát hiện ký tự điều khiển không hợp lệ (CR/LF/NUL) trong {label}: {key!r}"
            )


def validate_template_safety(template_str: str) -> None:
    """Kiểm tra tĩnh chống SSTI trên biểu thức Jinja2 trước khi lưu DB hoặc render runtime."""
    raw = str(template_str or "")
    if not raw or ("{{" not in raw and "{%" not in raw):
        return

    low = raw.lower()
    for bad in _FORBIDDEN_TEMPLATE_SUBSTRINGS:
        if bad in low:
            raise TemplateSecurityError(
                f"Template chứa từ khóa/thuộc tính bị cấm vì lý do bảo mật SSTI: '{bad}'"
            )
    if re.search(r"\.__", raw):
        raise TemplateSecurityError("Template không được truy cập thuộc tính bắt đầu bằng '__'.")

    try:
        ast = _SANDBOX_ENV.parse(raw)
    except Exception as exc:
        raise TemplateSecurityError(f"Cú pháp template Jinja2 không hợp lệ: {exc}") from exc

    for node in ast.find_all((nodes.Getattr, nodes.Name, nodes.Filter)):
        if isinstance(node, nodes.Getattr):
            if str(node.attr).startswith("_"):
                raise TemplateSecurityError(
                    f"Template bị cấm truy cập thuộc tính nội bộ '{node.attr}'."
                )
        elif isinstance(node, nodes.Name):
            if node.name in _FORBIDDEN_NODE_NAMES or node.name.startswith("_"):
                raise TemplateSecurityError(
                    f"Template bị cấm tham chiếu định danh '{node.name}'."
                )
        elif isinstance(node, nodes.Filter):
            if node.name in {"attr"}:
                raise TemplateSecurityError(f"Template bị cấm dùng filter '{node.name}'.")


def _strip_secrets_from_context(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in _SECRET_CONTEXT_KEYS or "secret" in kl or "password" in kl:
                continue
            out[k] = _strip_secrets_from_context(v)
        return out
    if isinstance(obj, list):
        return [_strip_secrets_from_context(item) for item in obj]
    return obj


def render_sandboxed_template(template_str: str, context: dict[str, Any]) -> str:
    """Render một template Jinja2 trong môi trường sandbox sạch hoàn toàn khỏi secrets."""
    raw = str(template_str or "")
    validate_template_safety(raw)
    if "{{" not in raw and "{%" not in raw:
        return raw

    safe_ctx = _strip_secrets_from_context(
        {
            "args": context.get("args") or {},
            "persona": context.get("persona") or {},
            "session": context.get("session") or {},
            "sim_time": context.get("sim_time") or "",
            "mapped": context.get("mapped") or {},
        }
    )
    try:
        tpl = _SANDBOX_ENV.from_string(raw)
        return str(tpl.render(**safe_ctx))
    except TemplateSecurityError:
        raise
    except Exception as exc:
        raise TemplateSecurityError(f"Lỗi thực thi template trong sandbox: {exc}") from exc


def _render_recursive_json_template(obj: Any, context: dict[str, Any]) -> Any:
    if isinstance(obj, str):
        rendered = render_sandboxed_template(obj, context)
        # Preserve integer/float/bool type when a JSON leaf is strictly a Jinja expression
        stripped = rendered.strip()
        if obj.strip().startswith("{{") and obj.strip().endswith("}}"):
            if stripped in {"True", "true"}:
                return True
            if stripped in {"False", "false"}:
                return False
            if re.fullmatch(r"-?\d+", stripped):
                try:
                    return int(stripped)
                except ValueError:
                    pass
            if re.fullmatch(r"-?\d+\.\d+", stripped):
                try:
                    return float(stripped)
                except ValueError:
                    pass
        return rendered
    if isinstance(obj, dict):
        return {str(k): _render_recursive_json_template(v, context) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_render_recursive_json_template(item, context) for item in obj]
    return obj


def validate_operation_templates(op: ConnectorOperationSpec) -> None:
    """Kiểm tra an toàn SSTI/CRLF/JMESPath cho toàn bộ 1 ``ConnectorOperationSpec`` khi lưu CRUD."""
    validate_template_safety(op.path_template)
    for k, v in (op.headers_template or {}).items():
        validate_no_crlf(k, v)
        validate_template_safety(v)
    for k, v in (op.query_template or {}).items():
        validate_template_safety(k)
        validate_template_safety(v)
    if isinstance(op.body_template, str):
        validate_template_safety(op.body_template)
    elif isinstance(op.body_template, dict):
        for v in op.body_template.values():
            if isinstance(v, str):
                validate_template_safety(v)
    elif op.body_template is not None:
        validate_template_safety(json.dumps(op.body_template, ensure_ascii=False))
    if op.translator_template:
        validate_template_safety(op.translator_template)
    for field_name, expr in (op.response_mapping or {}).items():
        if expr:
            validate_jmespath_expr(expr, field_name=field_name)


def validate_jmespath_expr(expr: str, field_name: str = "") -> None:
    try:
        jmespath.compile(str(expr))
    except Exception as exc:
        label = f" cho trường '{field_name}'" if field_name else ""
        raise ValueError(f"Biểu thức JMESPath{label} không hợp lệ ({expr!r}): {exc}") from exc


def render_request_spec(
    op: ConnectorOperationSpec,
    *,
    base_url: str,
    args: dict[str, Any] | None = None,
    persona: dict[str, Any] | None = None,
    session_data: dict[str, Any] | None = None,
    sim_time: str = "",
) -> dict[str, Any]:
    """Biên dịch specification request HTTP (chưa gắn auth secret header)."""
    ctx = {
        "args": dict(args or {}),
        "persona": dict(persona or {}),
        "session": dict(session_data or {}),
        "sim_time": str(sim_time or ""),
    }

    rel_path = render_sandboxed_template(op.path_template or "", ctx).strip()
    base = str(base_url or "").strip().rstrip("/")
    if rel_path.startswith(("http://", "https://")):
        # Chỉ cho phép path tương đối — cấm template tự trỏ sang host lạ
        raise ValueError("path_template chỉ được chứa đường dẫn tương đối, không được chứa scheme http(s)://.")
    if rel_path:
        if not rel_path.startswith("/"):
            rel_path = "/" + rel_path
        target_url = f"{base}{rel_path}"
    else:
        target_url = base
    # Đảm bảo urljoin chuẩn hóa sạch
    target_url = urljoin(f"{base}/", target_url) if not rel_path else target_url

    headers: dict[str, str] = {}
    for hk, hv in (op.headers_template or {}).items():
        rendered_v = render_sandboxed_template(str(hv), ctx)
        validate_no_crlf(hk, rendered_v)
        headers[str(hk)] = rendered_v

    params: dict[str, str] = {}
    for qk, qv in (op.query_template or {}).items():
        rendered_qv = render_sandboxed_template(str(qv), ctx)
        validate_no_crlf(qk, rendered_qv)
        if rendered_qv != "":
            params[str(qk)] = rendered_qv

    json_body: Any = None
    text_body: str | None = None
    if op.method in {"POST", "PUT", "PATCH", "DELETE"} and op.body_template is not None:
        if isinstance(op.body_template, dict):
            json_body = _render_recursive_json_template(op.body_template, ctx)
        elif isinstance(op.body_template, str) and op.body_template.strip():
            rendered_body = render_sandboxed_template(op.body_template, ctx)
            try:
                json_body = json.loads(rendered_body)
            except ValueError:
                text_body = rendered_body

    return {
        "method": op.method,
        "url": target_url,
        "headers": headers,
        "params": params,
        "json_body": json_body,
        "text_body": text_body,
    }


def _evaluate_jmespath_or_fallback(raw_payload: Any, expr: str) -> Any:
    """Đánh giá JMESPath, hỗ trợ dạng chuỗi fallback ``path_a || path_b`` thân thiện."""
    cleaned = str(expr or "").strip()
    if not cleaned:
        return None
    if "||" in cleaned and "'" not in cleaned and '"' not in cleaned:
        for alt in cleaned.split("||"):
            sub_expr = alt.strip()
            if not sub_expr:
                continue
            val = jmespath.search(sub_expr, raw_payload)
            if val is not None and val != "":
                return val
        return None
    return jmespath.search(cleaned, raw_payload)


def map_response_deterministic(
    raw_payload: Any,
    response_mapping: dict[str, str] | None,
    required_fields: list[str] | None = None,
) -> dict[str, Any]:
    """Ánh xạ tất định từ phản hồi thô bằng JMESPath và kiểm tra đủ các trường ``required``."""
    mapping = dict(response_mapping or {})
    mapped: dict[str, Any] = {}
    if mapping:
        for field_name, expr in mapping.items():
            if not str(expr or "").strip():
                mapped[field_name] = raw_payload.get(field_name) if isinstance(raw_payload, dict) else None
            else:
                mapped[field_name] = _evaluate_jmespath_or_fallback(raw_payload, str(expr))
    elif isinstance(raw_payload, dict):
        mapped = dict(raw_payload)
    else:
        mapped = {"value": raw_payload}

    missing: list[str] = []
    for req in (required_fields or []):
        key = str(req).strip()
        if not key:
            continue
        val = mapped.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(key)

    if missing:
        return {
            "ok": False,
            "code": "MAPPING_ERROR",
            "missing_fields": missing,
            "mapped": mapped,
            "error": f"MAPPING_ERROR: Thiếu trường bắt buộc sau JMESPath mapping: {', '.join(missing)}",
        }
    return {
        "ok": True,
        "code": "OK",
        "missing_fields": [],
        "mapped": mapped,
    }


def redact_secrets(obj: Any, secrets: Iterable[str]) -> Any:
    """Thay thế đệ quy mọi chuỗi secret (dài >= 4 ký tự) thành ``[REDACTED]``."""
    secret_list = sorted({str(s) for s in secrets if s and len(str(s)) >= 4}, key=len, reverse=True)
    if not secret_list:
        return obj

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            res = node
            for sec in secret_list:
                if sec in res:
                    res = res.replace(sec, "[REDACTED]")
            return res
        if isinstance(node, dict):
            return { _walk(k) if isinstance(k, str) else k: _walk(v) for k, v in node.items() }
        if isinstance(node, list):
            return [_walk(item) for item in node]
        if isinstance(node, tuple):
            return tuple(_walk(item) for item in node)
        return node

    return _walk(obj)
