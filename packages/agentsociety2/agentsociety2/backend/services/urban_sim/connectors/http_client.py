"""SSRF-pinned HTTP execution client for UrbanSim connectors with strict auth-layer isolation."""

from __future__ import annotations

import base64
import os
from typing import Any
from urllib.parse import urlparse

from agentsociety2.backend.services.urban_sim.connectors.mapping import validate_no_crlf
from agentsociety2.backend.services.urban_sim.crypto import ssrf_safe_http_request


def build_auth_headers(
    auth_type: str,
    auth_header_name: str,
    auth_secret: str | None,
) -> dict[str, str]:
    """Tạo header xác thực chỉ ở tầng HTTP cuối cùng (tuyệt đối không lọt vào template/prompt)."""
    sec = str(auth_secret or "").strip()
    atype = str(auth_type or "NONE").strip().upper()
    if atype == "NONE" or not sec:
        return {}

    if atype == "API_KEY_HEADER":
        hname = str(auth_header_name or "X-API-KEY").strip() or "X-API-KEY"
        validate_no_crlf(hname, sec)
        return {hname: sec}

    if atype == "BEARER":
        validate_no_crlf("Authorization", sec)
        val = sec if sec.lower().startswith("bearer ") else f"Bearer {sec}"
        return {"Authorization": val}

    if atype == "BASIC":
        validate_no_crlf("Authorization", sec)
        if sec.lower().startswith("basic "):
            return {"Authorization": sec}
        if ":" in sec:
            encoded = base64.b64encode(sec.encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {encoded}"}
        return {"Authorization": f"Basic {sec}"}

    raise ValueError(f"auth_type không được hỗ trợ: {auth_type}")


def compute_effective_allow_local(
    url: str,
    allowed_hosts: list[str] | set[str] | None,
) -> bool:
    """Cho phép gọi URL local CHỈ KHI env ``URBAN_SIM_ALLOW_LOCAL_URLS=1`` VÀ host nằm trong ``allowed_hosts``."""
    if os.getenv("URBAN_SIM_ALLOW_LOCAL_URLS", "").strip() != "1":
        return False
    hosts = {str(h).strip().lower() for h in (allowed_hosts or []) if str(h).strip()}
    if not hosts:
        return False
    parsed = urlparse(str(url or "").strip())
    hostname = (parsed.hostname or "").strip().lower()
    return bool(hostname and hostname in hosts)


async def execute_connector_http(
    *,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    text_body: str | None = None,
    auth_type: str = "NONE",
    auth_header_name: str = "X-API-KEY",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    timeout_seconds: float = 30.0,
    max_response_bytes: int = 2_097_152,
    client_factory: Any = None,
) -> dict[str, Any]:
    """Thực thi HTTP request an toàn (DNS fail-closed, IP pinning, chống redirect SSRF, giới hạn kích thước)."""
    merged_headers: dict[str, str] = {}
    for hk, hv in (headers or {}).items():
        validate_no_crlf(hk, str(hv))
        merged_headers[str(hk)] = str(hv)

    auth_headers = build_auth_headers(auth_type, auth_header_name, auth_secret)
    merged_headers.update(auth_headers)

    allow_local = compute_effective_allow_local(url, allowed_hosts)
    normalized_hosts = [str(h).strip().lower() for h in (allowed_hosts or []) if str(h).strip()] or None

    content_bytes = text_body.encode("utf-8") if text_body is not None and json_body is None else None
    resp = await ssrf_safe_http_request(
        method,
        url,
        headers=merged_headers,
        params=params or None,
        json_body=json_body,
        data=content_bytes,
        timeout=max(1.0, float(timeout_seconds or 30.0)),
        max_response_bytes=max(1024, int(max_response_bytes or 2_097_152)),
        allow_local=allow_local,
        allowed_hosts=normalized_hosts,
        client_factory=client_factory,
    )

    body_text = resp.text
    body_json: Any = None
    try:
        body_json = resp.json()
    except ValueError:
        body_json = None

    return {
        "status_code": int(resp.status_code),
        "headers": dict(resp.headers),
        "body_json": body_json,
        "body_text": body_text,
        "raw_size_bytes": len(resp.content or b""),
        "final_url": str(resp.url),
    }
