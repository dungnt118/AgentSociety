"""MCP JSON-RPC client with SHA-256 manifest pinning against mid-run tool poisoning."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from agentsociety2.backend.services.urban_sim.connectors.http_client import (
    execute_connector_http,
)


def compute_mcp_manifest_hash(tools: list[dict[str, Any]]) -> str:
    """Tính mã băm SHA-256 chuẩn tắc trên danh sách tool manifest của MCP server."""
    normalized = sorted(
        [
            {
                "name": str(t.get("name") or ""),
                "description": str(t.get("description") or ""),
                "inputSchema": t.get("inputSchema") if "inputSchema" in t else t.get("parameters", {}),
            }
            for t in (tools or [])
            if isinstance(t, dict)
        ],
        key=lambda item: item["name"],
    )
    canonical = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_mcp_manifest(
    expected_hash: str | None,
    live_tools: list[dict[str, Any]],
) -> tuple[bool, str]:
    """So khớp hash manifest hiện tại với giá trị đã pin; phát hiện drift khi có thay đổi."""
    actual = compute_mcp_manifest_hash(live_tools)
    exp = str(expected_hash or "").strip().lower()
    if not exp:
        return True, actual
    return actual.lower() == exp, actual


async def mcp_list_tools(
    *,
    base_url: str,
    auth_type: str = "NONE",
    auth_header_name: str = "Authorization",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | None = None,
    timeout_seconds: float = 20.0,
    max_response_bytes: int = 2_097_152,
    client_factory: Any = None,
) -> list[dict[str, Any]]:
    """Gọi MCP JSON-RPC ``tools/list`` thông qua HTTP client an toàn SSRF."""
    res = await execute_connector_http(
        method="POST",
        url=base_url,
        headers={"Content-Type": "application/json"},
        json_body={"jsonrpc": "2.0", "id": "tools-list", "method": "tools/list", "params": {}},
        auth_type=auth_type,
        auth_header_name=auth_header_name,
        auth_secret=auth_secret,
        allowed_hosts=allowed_hosts,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_response_bytes,
        client_factory=client_factory,
    )
    if res["status_code"] >= 400:
        raise RuntimeError(f"MCP tools/list HTTP {res['status_code']}: {res['body_text'][:200]}")
    body = res["body_json"] if isinstance(res["body_json"], dict) else {}
    result = body.get("result") if isinstance(body.get("result"), dict) else body
    tools = result.get("tools") if isinstance(result, dict) else []
    return list(tools) if isinstance(tools, list) else []


async def mcp_call_tool(
    *,
    base_url: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    auth_type: str = "NONE",
    auth_header_name: str = "Authorization",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | None = None,
    timeout_seconds: float = 30.0,
    max_response_bytes: int = 2_097_152,
    client_factory: Any = None,
) -> dict[str, Any]:
    """Gọi MCP JSON-RPC ``tools/call`` thông qua HTTP client an toàn SSRF."""
    res = await execute_connector_http(
        method="POST",
        url=base_url,
        headers={"Content-Type": "application/json"},
        json_body={
            "jsonrpc": "2.0",
            "id": "tools-call",
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": dict(arguments or {})},
        },
        auth_type=auth_type,
        auth_header_name=auth_header_name,
        auth_secret=auth_secret,
        allowed_hosts=allowed_hosts,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_response_bytes,
        client_factory=client_factory,
    )
    if res["status_code"] >= 400:
        raise RuntimeError(f"MCP tools/call HTTP {res['status_code']}: {res['body_text'][:200]}")
    return res
