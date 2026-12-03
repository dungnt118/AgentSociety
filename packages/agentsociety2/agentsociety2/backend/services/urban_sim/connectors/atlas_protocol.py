"""Shared EvidenceAtlas QA API protocol helper (Sync + Prefer: respond-async + SSE/ETag Poll)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from urllib.parse import urljoin, urlparse

import httpx

from agentsociety2.backend.services.urban_sim.connectors.http_client import (
    build_auth_headers,
    compute_effective_allow_local,
    execute_connector_http,
)
from agentsociety2.backend.services.urban_sim.crypto import resolve_and_pin_url

QaProtocolMode = Literal["auto", "sync", "async_sse"]


def normalize_qa_protocol_mode(raw: str | None) -> QaProtocolMode:
    val = str(raw or "auto").strip().lower()
    if val in {"sync", "async_sse", "auto"}:
        return val  # type: ignore[return-value]
    return "auto"


def _get_header_ci(headers: dict[str, Any] | None, name: str) -> str | None:
    if not headers:
        return None
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target:
            return str(v)
    return None


def parse_retry_after_seconds(
    headers: dict[str, Any] | None,
    body_json: Any = None,
    *,
    default_sec: float = 2.0,
    max_sec: float = 30.0,
) -> float:
    raw = _get_header_ci(headers, "retry-after")
    if raw is not None:
        try:
            parsed = float(raw.strip())
            if parsed >= 0:
                return min(parsed, max_sec)
        except (TypeError, ValueError):
            pass
    if isinstance(body_json, dict):
        details = body_json.get("details")
        if isinstance(details, dict) and details.get("retry_after_sec") is not None:
            try:
                parsed = float(details["retry_after_sec"])
                if parsed >= 0:
                    return min(parsed, max_sec)
            except (TypeError, ValueError):
                pass
    return min(max(0.0, float(default_sec)), max_sec)


def is_atlas_concurrency_overload_429(
    status_code: int,
    body_json: Any = None,
    body_text: str = "",
) -> bool:
    if int(status_code) != 429:
        return False
    if isinstance(body_json, dict):
        details = body_json.get("details")
        if isinstance(details, dict):
            subcode = str(details.get("error_subcode") or "").strip().upper()
            if subcode == "CONCURRENCY_LIMIT_EXCEEDED":
                return True
            if details.get("recommended_async_endpoint"):
                return True
    lowered = str(body_text or "").lower()
    return ("concurrency_limit_exceeded" in lowered) or ("prefer: respond-async" in lowered)


def _resolve_same_origin_url(base_url: str, raw_target: str | None) -> str | None:
    raw = str(raw_target or "").strip()
    if not raw:
        return None
    base_clean = str(base_url or "").strip().rstrip("/")
    resolved = urljoin(base_clean + "/", raw)
    p_base = urlparse(base_clean)
    p_res = urlparse(resolved)
    if p_res.scheme.lower() != p_base.scheme.lower() or p_res.netloc.lower() != p_base.netloc.lower():
        return None
    return resolved


def _extract_job_error_message(job_payload: dict[str, Any]) -> str:
    err = job_payload.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "QA_JOB_FAILED")
        msg = str(err.get("message") or "Tác vụ QA thất bại.")
        return f"ATLAS_JOB_{code}: {msg}"
    status = str(job_payload.get("status") or "FAILED").upper()
    return f"ATLAS_JOB_{status}: Tác vụ QA kết thúc với trạng thái {status}."


async def _perform_http_request(
    *,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    auth_type: str = "API_KEY_HEADER",
    auth_header_name: str = "X-API-KEY",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    timeout_seconds: float = 30.0,
    max_response_bytes: int = 2_097_152,
    client_factory: Any = None,
    use_ssrf_http: bool = True,
) -> dict[str, Any]:
    if use_ssrf_http:
        return await execute_connector_http(
            method=method,
            url=url,
            headers=headers,
            json_body=json_body,
            auth_type=auth_type,
            auth_header_name=auth_header_name,
            auth_secret=auth_secret,
            allowed_hosts=allowed_hosts,
            timeout_seconds=timeout_seconds,
            max_response_bytes=max_response_bytes,
            client_factory=client_factory,
        )

    merged_headers = dict(headers or {})
    merged_headers.update(build_auth_headers(auth_type, auth_header_name, auth_secret))
    factory = client_factory or (lambda **kw: httpx.AsyncClient(**kw))
    async with factory(timeout=max(1.0, float(timeout_seconds or 30.0))) as client:
        resp = await client.request(
            method.upper(),
            url,
            headers=merged_headers,
            json=json_body,
        )
    body_text = resp.text
    try:
        body_json = resp.json()
    except ValueError:
        body_json = None
    return {
        "status_code": int(resp.status_code),
        "headers": dict(resp.headers),
        "body_json": body_json,
        "body_text": body_text,
    }


async def _stream_qa_job_sse(
    *,
    events_url: str,
    auth_type: str,
    auth_header_name: str,
    auth_secret: str | None,
    allowed_hosts: list[str] | set[str] | None,
    remaining_seconds: float,
    client_factory: Any = None,
    use_ssrf_http: bool = True,
) -> dict[str, Any] | None:
    """Subscribe to EvidenceAtlas job SSE stream; returns terminal outcome dict or None to trigger poll fallback."""
    headers = {
        "Accept": "text/event-stream",
        "Cache-Control": "no-cache",
    }
    headers.update(build_auth_headers(auth_type, auth_header_name, auth_secret))

    target_url = events_url
    extensions: dict[str, Any] = {}
    if use_ssrf_http:
        allow_local = compute_effective_allow_local(events_url, allowed_hosts)
        norm_hosts = [str(h).strip().lower() for h in (allowed_hosts or []) if str(h).strip()] or None
        validated_url, pinned_ip, orig_host = await resolve_and_pin_url(
            events_url, allow_local=allow_local, allowed_hosts=norm_hosts
        )
        parsed = urlparse(validated_url)
        ip_host = f"[{pinned_ip}]" if ":" in pinned_ip and not pinned_ip.startswith("[") else pinned_ip
        netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
        target_url = parsed._replace(netloc=netloc).geturl()
        headers["Host"] = parsed.netloc
        if parsed.scheme.lower() == "https":
            extensions = {"sni_hostname": orig_host}

    stream_timeout = httpx.Timeout(
        connect=min(15.0, max(2.0, remaining_seconds)),
        read=max(5.0, remaining_seconds),
        write=10.0,
        pool=10.0,
    )
    factory = client_factory or (lambda **kw: httpx.AsyncClient(**kw))
    cur_event = ""
    data_lines: list[str] = []

    def _consume_frame() -> dict[str, Any] | None:
        nonlocal cur_event, data_lines
        if not data_lines:
            cur_event = ""
            return None
        raw_data = "\n".join(data_lines).strip()
        evt_name = cur_event.strip().lower()
        cur_event = ""
        data_lines = []
        if not raw_data:
            return None
        try:
            parsed_obj = json.loads(raw_data)
        except ValueError:
            return None
        if not isinstance(parsed_obj, dict):
            return None
        status = str(parsed_obj.get("status") or "").strip().upper()
        if evt_name == "done" or status == "COMPLETED":
            res_payload = parsed_obj.get("result")
            return {
                "ok": True,
                "data": res_payload if isinstance(res_payload, dict) else parsed_obj,
                "transport": "async_sse",
                "job_id": str(parsed_obj.get("job_id") or ""),
                "cache_hit": bool(parsed_obj.get("cache_hit")),
            }
        if evt_name == "error" or status in {"FAILED", "CANCELLED", "EXPIRED"}:
            return {
                "ok": False,
                "error": _extract_job_error_message(parsed_obj),
                "transport": "async_sse",
                "job_id": str(parsed_obj.get("job_id") or ""),
            }
        return None

    try:
        async with factory(timeout=stream_timeout, follow_redirects=False) as client:
            req_kwargs: dict[str, Any] = {"headers": headers}
            if extensions:
                req_kwargs["extensions"] = extensions
            async with client.stream("GET", target_url, **req_kwargs) as resp:
                if resp.status_code != 200:
                    return None
                async for raw_line in resp.aiter_lines():
                    line = raw_line.rstrip("\r\n")
                    if line == "":
                        terminal = _consume_frame()
                        if terminal is not None:
                            return terminal
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        cur_event = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                terminal = _consume_frame()
                if terminal is not None:
                    return terminal
    except Exception:
        return None
    return None


async def wait_for_qa_job_sse_or_poll(
    *,
    base_url: str,
    job_id: str,
    events_url: str | None,
    poll_url: str | None,
    initial_etag: str | None = None,
    initial_retry_after: float = 2.0,
    auth_type: str = "API_KEY_HEADER",
    auth_header_name: str = "X-API-KEY",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    max_wait_seconds: float = 210.0,
    max_response_bytes: int = 2_097_152,
    on_rate_limit_retry: Callable[[], None] | None = None,
    client_factory: Any = None,
    use_ssrf_http: bool = True,
    fast_test_mode: bool = False,
) -> dict[str, Any]:
    deadline = time.monotonic() + max(5.0, float(max_wait_seconds or 210.0))
    resolved_events = _resolve_same_origin_url(base_url, events_url)
    resolved_poll = _resolve_same_origin_url(base_url, poll_url)

    # 1. Prefer single-connection SSE stream (avoids consuming RPM quota per poll)
    if resolved_events:
        rem = deadline - time.monotonic()
        if rem > 1.0:
            sse_res = await _stream_qa_job_sse(
                events_url=resolved_events,
                auth_type=auth_type,
                auth_header_name=auth_header_name,
                auth_secret=auth_secret,
                allowed_hosts=allowed_hosts,
                remaining_seconds=rem,
                client_factory=client_factory,
                use_ssrf_http=use_ssrf_http,
            )
            if sse_res is not None:
                return sse_res

    # 2. Fallback: ETag conditional polling (If-None-Match -> 304 Not Modified)
    if not resolved_poll:
        return {
            "ok": False,
            "error": f"ATLAS_JOB_POLL_UNAVAILABLE: Không có poll_url hợp lệ cho job {job_id}.",
            "job_id": job_id,
        }

    last_etag = str(initial_etag or "").strip()
    next_delay = 0.05 if fast_test_mode else max(2.0, min(float(initial_retry_after or 2.0), 6.0))
    while time.monotonic() < deadline:
        poll_headers: dict[str, str] = {"Accept": "application/json"}
        if last_etag:
            poll_headers["If-None-Match"] = last_etag
        rem = max(2.0, deadline - time.monotonic())
        try:
            http_res = await _perform_http_request(
                method="GET",
                url=resolved_poll,
                headers=poll_headers,
                auth_type=auth_type,
                auth_header_name=auth_header_name,
                auth_secret=auth_secret,
                allowed_hosts=allowed_hosts,
                timeout_seconds=min(30.0, rem),
                max_response_bytes=max_response_bytes,
                client_factory=client_factory,
                use_ssrf_http=use_ssrf_http,
            )
        except Exception as exc:
            if time.monotonic() + next_delay >= deadline:
                return {
                    "ok": False,
                    "error": f"Lỗi khi theo dõi tiến độ QA Job {job_id}: {exc}",
                    "job_id": job_id,
                }
            await asyncio.sleep(next_delay)
            continue

        sc = int(http_res["status_code"])
        etag_hdr = _get_header_ci(http_res.get("headers"), "etag")
        if etag_hdr:
            last_etag = etag_hdr.strip()

        if sc == 304:
            await asyncio.sleep(0.05 if fast_test_mode else max(next_delay, 4.0))
            next_delay = 0.05 if fast_test_mode else min(next_delay + 1.0, 6.0)
            continue

        if sc == 429:
            if on_rate_limit_retry is not None:
                on_rate_limit_retry()
            delay = parse_retry_after_seconds(
                http_res.get("headers"), http_res.get("body_json"), default_sec=5.0, max_sec=30.0
            )
            await asyncio.sleep(min(delay, 0.2) if fast_test_mode else max(delay, 4.0))
            continue

        if sc >= 500:
            await asyncio.sleep(0.05 if fast_test_mode else 4.0)
            continue

        if sc >= 400:
            return {
                "ok": False,
                "status_code": sc,
                "error": f"ATLAS_JOB_HTTP_{sc}: {str(http_res.get('body_text') or '')[:300]}",
                "job_id": job_id,
            }

        body = http_res.get("body_json") if isinstance(http_res.get("body_json"), dict) else {}
        if body.get("etag"):
            last_etag = str(body["etag"]).strip()
        status = str(body.get("status") or "").strip().upper()
        if status == "COMPLETED":
            res_payload = body.get("result")
            return {
                "ok": True,
                "data": res_payload if isinstance(res_payload, dict) else body,
                "transport": "async_poll",
                "job_id": str(body.get("job_id") or job_id),
                "cache_hit": bool(body.get("cache_hit")),
            }
        if status in {"FAILED", "CANCELLED", "EXPIRED"}:
            return {
                "ok": False,
                "error": _extract_job_error_message(body),
                "transport": "async_poll",
                "job_id": str(body.get("job_id") or job_id),
            }
        await asyncio.sleep(0.05 if fast_test_mode else max(next_delay, 4.0))
        next_delay = 0.05 if fast_test_mode else min(next_delay + 1.0, 6.0)

    return {
        "ok": False,
        "error": f"EvidenceAtlas QA Job {job_id} quá thời gian chờ ({int(max_wait_seconds)}s).",
        "job_id": job_id,
    }


async def _submit_and_await_async_qa_job(
    *,
    base_url: str,
    endpoint: str,
    payload: dict[str, Any],
    idempotency_key: str | None,
    auth_type: str,
    auth_header_name: str,
    auth_secret: str | None,
    allowed_hosts: list[str] | set[str] | None,
    timeout_seconds: float,
    max_response_bytes: int,
    acquire_rate_slot: Callable[[], Awaitable[None]] | None,
    on_rate_limit_retry: Callable[[], None] | None,
    client_factory: Any,
    use_ssrf_http: bool,
    fast_test_mode: bool,
) -> dict[str, Any]:
    req_payload = dict(payload)
    drop_attachments_next = False
    last_error = ""
    submit_timeout = min(max(10.0, float(timeout_seconds or 150.0)), 45.0)
    max_wait = max(float(timeout_seconds or 150.0), 210.0)

    for attempt in range(3):
        if drop_attachments_next and "attachments" in req_payload:
            req_payload.pop("attachments", None)
        if acquire_rate_slot is not None:
            await acquire_rate_slot()
        req_headers = {
            "Content-Type": "application/json",
            "Prefer": "respond-async",
        }
        if idempotency_key:
            req_headers["Idempotency-Key"] = str(idempotency_key).strip()[:160]
        try:
            http_res = await _perform_http_request(
                method="POST",
                url=endpoint,
                headers=req_headers,
                json_body=req_payload,
                auth_type=auth_type,
                auth_header_name=auth_header_name,
                auth_secret=auth_secret,
                allowed_hosts=allowed_hosts,
                timeout_seconds=submit_timeout,
                max_response_bytes=max_response_bytes,
                client_factory=client_factory,
                use_ssrf_http=use_ssrf_http,
            )
        except httpx.TimeoutException:
            last_error = f"EvidenceAtlas async submit timeout sau {int(submit_timeout)}s"
            drop_attachments_next = True
            if attempt < 2:
                await asyncio.sleep(0.1 if fast_test_mode else 2.0)
                continue
            return {"ok": False, "error": last_error}
        except httpx.RequestError as exc:
            return {"ok": False, "error": f"Lỗi mạng kết nối EvidenceAtlas: {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi kết nối EvidenceAtlas: {exc}"}

        sc = int(http_res["status_code"])
        if sc == 429 or sc >= 500:
            if on_rate_limit_retry is not None:
                on_rate_limit_retry()
            if sc in (502, 504):
                drop_attachments_next = True
            delay = parse_retry_after_seconds(
                http_res.get("headers"), http_res.get("body_json"), default_sec=2.0, max_sec=30.0
            )
            if fast_test_mode:
                delay = min(delay, 0.2)
            last_error = f"HTTP {sc}: {str(http_res.get('body_text') or '')[:250]}"
            if attempt < 2:
                await asyncio.sleep(delay)
                continue
            return {"ok": False, "status_code": sc, "error": last_error}

        if sc in (401, 403):
            return {
                "ok": False,
                "status_code": sc,
                "error": f"ATLAS_AUTH_ERROR HTTP {sc}: {str(http_res.get('body_text') or '')[:300]}",
            }
        if sc >= 400:
            return {
                "ok": False,
                "status_code": sc,
                "error": f"ATLAS_HTTP_{sc}: {str(http_res.get('body_text') or '')[:300]}",
            }

        body = http_res.get("body_json") if isinstance(http_res.get("body_json"), dict) else {}
        # RFC 7240 graceful backward compatibility: older Atlas servers ignore Prefer and return 200 directly
        if sc == 200 and not body.get("job_id"):
            return {
                "ok": True,
                "data": body,
                "transport": "sync",
                "job_id": "",
                "cache_hit": bool(body.get("cache_hit")),
            }

        job_id = str(body.get("job_id") or "")
        status = str(body.get("status") or "").strip().upper()
        if status == "COMPLETED" and isinstance(body.get("result"), dict):
            return {
                "ok": True,
                "data": body["result"],
                "transport": "async_cache_hit" if body.get("cache_hit") else "async_sse",
                "job_id": job_id,
                "cache_hit": bool(body.get("cache_hit")),
            }
        if status in {"FAILED", "CANCELLED", "EXPIRED"}:
            return {
                "ok": False,
                "error": _extract_job_error_message(body),
                "transport": "async_sse",
                "job_id": job_id,
            }

        loc_hdr = _get_header_ci(http_res.get("headers"), "location")
        poll_url = str(body.get("poll_url") or loc_hdr or (f"/api/v1/project/qa-bot/jobs/{job_id}" if job_id else ""))
        events_url = str(body.get("events_url") or (f"{poll_url.rstrip('/')}/events" if poll_url else ""))
        retry_after = parse_retry_after_seconds(http_res.get("headers"), body, default_sec=2.0, max_sec=10.0)
        initial_etag = str(body.get("etag") or _get_header_ci(http_res.get("headers"), "etag") or "")

        return await wait_for_qa_job_sse_or_poll(
            base_url=base_url,
            job_id=job_id,
            events_url=events_url,
            poll_url=poll_url,
            initial_etag=initial_etag,
            initial_retry_after=retry_after,
            auth_type=auth_type,
            auth_header_name=auth_header_name,
            auth_secret=auth_secret,
            allowed_hosts=allowed_hosts,
            max_wait_seconds=max_wait,
            max_response_bytes=max_response_bytes,
            on_rate_limit_retry=on_rate_limit_retry,
            client_factory=client_factory,
            use_ssrf_http=use_ssrf_http,
            fast_test_mode=fast_test_mode,
        )

    return {"ok": False, "error": last_error or "EvidenceAtlas async submit thất bại."}


async def execute_atlas_qa_ask(
    *,
    base_url: str,
    endpoint: str,
    payload: dict[str, Any],
    auth_type: str = "API_KEY_HEADER",
    auth_header_name: str = "X-API-KEY",
    auth_secret: str | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    timeout_seconds: float = 150.0,
    max_response_bytes: int = 2_097_152,
    protocol_mode: str = "auto",
    idempotency_key: str | None = None,
    bypass_cache: bool = False,
    acquire_rate_slot: Callable[[], Awaitable[None]] | None = None,
    on_rate_limit_retry: Callable[[], None] | None = None,
    client_factory: Any = None,
    use_ssrf_http: bool = True,
    max_sync_attempts: int = 3,
    fast_test_mode: bool | None = None,
) -> dict[str, Any]:
    """Execute EvidenceAtlas QA ask supporting auto (Sync-first + Async SSE fallback), sync, and async_sse."""
    mode = normalize_qa_protocol_mode(protocol_mode)
    is_fast = bool(client_factory is not None) if fast_test_mode is None else bool(fast_test_mode)

    req_payload = dict(payload)
    if bypass_cache and "bypass_cache" not in req_payload:
        req_payload["bypass_cache"] = True

    if mode == "async_sse":
        return await _submit_and_await_async_qa_job(
            base_url=base_url,
            endpoint=endpoint,
            payload=req_payload,
            idempotency_key=idempotency_key,
            auth_type=auth_type,
            auth_header_name=auth_header_name,
            auth_secret=auth_secret,
            allowed_hosts=allowed_hosts,
            timeout_seconds=timeout_seconds,
            max_response_bytes=max_response_bytes,
            acquire_rate_slot=acquire_rate_slot,
            on_rate_limit_retry=on_rate_limit_retry,
            client_factory=client_factory,
            use_ssrf_http=use_ssrf_http,
            fast_test_mode=is_fast,
        )

    last_error = ""
    drop_attachments_next = False
    eff_timeout = max(5.0, float(timeout_seconds or 150.0))
    attempts = max(1, int(max_sync_attempts or 3))

    for attempt in range(attempts):
        if drop_attachments_next and "attachments" in req_payload:
            req_payload.pop("attachments", None)
        if acquire_rate_slot is not None:
            await acquire_rate_slot()
        try:
            http_res = await _perform_http_request(
                method="POST",
                url=endpoint,
                headers={"Content-Type": "application/json"},
                json_body=req_payload,
                auth_type=auth_type,
                auth_header_name=auth_header_name,
                auth_secret=auth_secret,
                allowed_hosts=allowed_hosts,
                timeout_seconds=eff_timeout,
                max_response_bytes=max_response_bytes,
                client_factory=client_factory,
                use_ssrf_http=use_ssrf_http,
            )
        except httpx.TimeoutException:
            last_error = f"EvidenceAtlas timeout sau {int(eff_timeout)}s"
            drop_attachments_next = True
            if attempt < attempts - 1:
                await asyncio.sleep(0.2 if is_fast else 2.0)
                continue
            return {"ok": False, "error": last_error}
        except httpx.RequestError as exc:
            return {"ok": False, "error": f"Lỗi mạng kết nối EvidenceAtlas: {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi kết nối EvidenceAtlas: {exc}"}

        sc = int(http_res["status_code"])
        if sc == 429 or sc >= 500:
            if on_rate_limit_retry is not None:
                on_rate_limit_retry()
            if mode == "auto" and is_atlas_concurrency_overload_429(
                sc, http_res.get("body_json"), str(http_res.get("body_text") or "")
            ):
                return await _submit_and_await_async_qa_job(
                    base_url=base_url,
                    endpoint=endpoint,
                    payload=req_payload,
                    idempotency_key=idempotency_key,
                    auth_type=auth_type,
                    auth_header_name=auth_header_name,
                    auth_secret=auth_secret,
                    allowed_hosts=allowed_hosts,
                    timeout_seconds=eff_timeout,
                    max_response_bytes=max_response_bytes,
                    acquire_rate_slot=acquire_rate_slot,
                    on_rate_limit_retry=on_rate_limit_retry,
                    client_factory=client_factory,
                    use_ssrf_http=use_ssrf_http,
                    fast_test_mode=is_fast,
                )
            if sc in (502, 504):
                drop_attachments_next = True
            delay = parse_retry_after_seconds(
                http_res.get("headers"), http_res.get("body_json"), default_sec=2.0, max_sec=30.0
            )
            if is_fast:
                delay = min(delay, 0.2)
            last_error = f"HTTP {sc}: {str(http_res.get('body_text') or '')[:250]}"
            if attempt < attempts - 1:
                await asyncio.sleep(delay)
                continue
            return {"ok": False, "status_code": sc, "error": last_error}

        if sc in (401, 403):
            return {
                "ok": False,
                "status_code": sc,
                "error": f"ATLAS_AUTH_ERROR HTTP {sc}: {str(http_res.get('body_text') or '')[:300]}",
            }
        if sc >= 400:
            return {
                "ok": False,
                "status_code": sc,
                "error": f"ATLAS_HTTP_{sc}: {str(http_res.get('body_text') or '')[:300]}",
            }

        body = http_res.get("body_json") if isinstance(http_res.get("body_json"), dict) else {}
        return {
            "ok": True,
            "data": body,
            "transport": "sync",
            "job_id": "",
            "cache_hit": bool(body.get("cache_hit")),
        }

    return {"ok": False, "error": last_error or "EvidenceAtlas QA request thất bại."}
