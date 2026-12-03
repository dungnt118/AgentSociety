"""Integration tests for EvidenceAtlas extensible QA protocol (auto Sync/Async SSE, ETag poll, v2 & v3)."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import httpx

from agentsociety2.backend.services.urban_sim.connectors import (
    execute_atlas_qa_ask,
    get_connector_preset,
)
from agentsociety2.backend.services.urban_sim.crypto import encrypt_vault_blob
from agentsociety2.contrib.env.evidence_atlas_support import EvidenceAtlasSupportEnv
from agentsociety2.contrib.env.external_channel_gateway import ExternalChannelGatewayEnv


def _make_mock_factory(handler):
    def _factory(**kwargs):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            timeout=kwargs.get("timeout", 30.0),
        )

    return _factory


async def test_auto_mode_sync_200() -> None:
    calls: list[dict] = []

    async def _handler(req: httpx.Request) -> httpx.Response:
        calls.append({"method": req.method, "path": req.url.path, "prefer": req.headers.get("prefer")})
        return httpx.Response(
            200,
            json={
                "bot_session_id": "sess_sync_1",
                "assistant_message_id": "msg_sync_1",
                "assistant_message": {"question_or_answer_markdown": "Trả lời sync chuẩn"},
            },
        )

    res = await execute_atlas_qa_ask(
        base_url="https://atlas.demego.vn",
        endpoint="https://atlas.demego.vn/api/v1/project/qa-bot/ask",
        payload={"question": "Test sync"},
        auth_secret="sk-test",
        protocol_mode="auto",
        client_factory=_make_mock_factory(_handler),
        use_ssrf_http=False,
    )
    assert res["ok"] is True
    assert res["transport"] == "sync"
    assert res["data"]["bot_session_id"] == "sess_sync_1"
    assert len(calls) == 1 and calls[0]["prefer"] is None


async def test_auto_mode_429_concurrency_fallback_to_async_sse() -> None:
    calls: list[dict] = []
    retries = 0

    async def _handler(req: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "method": req.method,
                "path": req.url.path,
                "prefer": req.headers.get("prefer"),
                "idem": req.headers.get("idempotency-key"),
            }
        )
        if req.method == "POST" and req.url.path == "/api/v1/project/qa-bot/ask":
            if req.headers.get("prefer") == "respond-async":
                return httpx.Response(
                    202,
                    headers={"Location": "/api/v1/project/qa-bot/jobs/qajob_001", "Retry-After": "2", "ETag": "e1"},
                    json={
                        "job_id": "qajob_001",
                        "status": "QUEUED",
                        "etag": "e1",
                        "poll_url": "/api/v1/project/qa-bot/jobs/qajob_001",
                        "events_url": "/api/v1/project/qa-bot/jobs/qajob_001/events",
                    },
                )
            return httpx.Response(
                429,
                headers={"Retry-After": "5"},
                json={
                    "code": "LIMIT_EXCEEDED",
                    "details": {
                        "error_subcode": "CONCURRENCY_LIMIT_EXCEEDED",
                        "retry_after_sec": 5,
                        "recommended_async_endpoint": "/api/v1/project/qa-bot/jobs",
                    },
                },
            )
        if req.method == "GET" and req.url.path == "/api/v1/project/qa-bot/jobs/qajob_001/events":
            sse_body = (
                "id: 1\nevent: status\ndata: "
                + json.dumps({"job_id": "qajob_001", "status": "RUNNING", "progress_percent": 40})
                + "\n\n: heartbeat\n\nid: 2\nevent: done\ndata: "
                + json.dumps(
                    {
                        "job_id": "qajob_001",
                        "status": "COMPLETED",
                        "cache_hit": False,
                        "result": {
                            "bot_session_id": "sess_async_1",
                            "assistant_message_id": "msg_async_1",
                            "assistant_message": {"question_or_answer_markdown": "Trả lời qua SSE thành công"},
                        },
                    }
                )
                + "\n\n"
            )
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse_body.encode("utf-8"))
        return httpx.Response(404, text="not found")

    def _on_rl():
        nonlocal retries
        retries += 1

    res = await execute_atlas_qa_ask(
        base_url="https://atlas.demego.vn",
        endpoint="https://atlas.demego.vn/api/v1/project/qa-bot/ask",
        payload={"question": "Câu hỏi bị 429 sync"},
        auth_secret="sk-test",
        protocol_mode="auto",
        idempotency_key="idem-auto-1",
        on_rate_limit_retry=_on_rl,
        client_factory=_make_mock_factory(_handler),
        use_ssrf_http=False,
    )
    assert res["ok"] is True
    assert res["transport"] == "async_sse"
    assert res["data"]["assistant_message_id"] == "msg_async_1"
    assert retries == 1
    assert calls[0]["prefer"] is None
    assert calls[1]["prefer"] == "respond-async" and calls[1]["idem"] == "idem-auto-1"
    assert calls[2]["path"].endswith("/jobs/qajob_001/events")


async def test_async_sse_backward_compat_old_server_200() -> None:
    async def _handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("prefer") == "respond-async"
        return httpx.Response(
            200,
            json={
                "bot_session_id": "sess_old_1",
                "assistant_message_id": "msg_old_1",
                "assistant_message": {"question_or_answer_markdown": "Server cũ trả 200 trực tiếp"},
            },
        )

    res = await execute_atlas_qa_ask(
        base_url="https://atlas.demego.vn",
        endpoint="https://atlas.demego.vn/api/v1/project/qa-bot/ask",
        payload={"question": "Old server"},
        auth_secret="sk-test",
        protocol_mode="async_sse",
        idempotency_key="idem-old-1",
        client_factory=_make_mock_factory(_handler),
        use_ssrf_http=False,
    )
    assert res["ok"] is True
    assert res["transport"] == "sync"
    assert res["data"]["bot_session_id"] == "sess_old_1"


async def test_async_sse_fallback_to_etag_poll_304_then_200() -> None:
    poll_count = 0

    async def _handler(req: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if req.method == "POST":
            return httpx.Response(
                202,
                headers={"Location": "/api/v1/project/qa-bot/jobs/qajob_poll", "ETag": "etag-1", "Retry-After": "1"},
                json={
                    "job_id": "qajob_poll",
                    "status": "QUEUED",
                    "etag": "etag-1",
                    "poll_url": "/api/v1/project/qa-bot/jobs/qajob_poll",
                    "events_url": "/api/v1/project/qa-bot/jobs/qajob_poll/events",
                },
            )
        if req.url.path.endswith("/events"):
            return httpx.Response(503, text="sse temporarily unavailable")
        if req.url.path.endswith("/jobs/qajob_poll"):
            poll_count += 1
            if poll_count == 1:
                assert req.headers.get("if-none-match") == "etag-1"
                return httpx.Response(304, headers={"ETag": "etag-1"})
            return httpx.Response(
                200,
                headers={"ETag": "etag-2"},
                json={
                    "job_id": "qajob_poll",
                    "status": "COMPLETED",
                    "cache_hit": True,
                    "etag": "etag-2",
                    "result": {
                        "bot_session_id": "sess_poll_1",
                        "assistant_message_id": "msg_poll_1",
                        "assistant_message": {"question_or_answer_markdown": "Trả lời qua ETag poll"},
                    },
                },
            )
        return httpx.Response(404)

    res = await execute_atlas_qa_ask(
        base_url="https://atlas.demego.vn",
        endpoint="https://atlas.demego.vn/api/v1/project/qa-bot/ask",
        payload={"question": "Poll fallback", "bypass_cache": False},
        auth_secret="sk-test",
        protocol_mode="async_sse",
        bypass_cache=True,
        client_factory=_make_mock_factory(_handler),
        use_ssrf_http=False,
    )
    assert res["ok"] is True
    assert res["transport"] == "async_poll"
    assert res["cache_hit"] is True
    assert poll_count == 2
    assert res["data"]["assistant_message_id"] == "msg_poll_1"


async def test_v2_and_v3_envs_parity_with_429_and_502_drop_attachments() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        run_dir = ws / "run_1"
        run_dir.mkdir()
        shots = run_dir / "screenshots"
        shots.mkdir()
        (shots / "agent_1_latest.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"A" * 20_000)
        (shots / "agent_1_latest.meta.json").write_text(
            json.dumps({"capture_status": "READY", "latest_image_route_path": "/tickets"}),
            encoding="utf-8",
        )
        vault = run_dir / ".run_secrets.enc"
        vault.write_text(
            encrypt_vault_blob(
                {"atlas": {"atlas_api_key": "sk-secret-12345"}, "connectors": {"evidence_atlas": {"auth_secret": "sk-secret-12345"}}},
                ws,
            ),
            encoding="utf-8",
        )

        # v2 EvidenceAtlasSupportEnv with max_concurrency=6 & auto 429 fallback
        v2_calls: list[dict] = []

        async def _v2_handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST" and req.url.path.endswith("/ask"):
                body = json.loads(req.content.decode("utf-8"))
                v2_calls.append({"body": body, "prefer": req.headers.get("prefer")})
                if len(v2_calls) == 1:
                    return httpx.Response(429, headers={"Retry-After": "0"}, text="rate limited")
                if len(v2_calls) == 2:
                    return httpx.Response(502, text="bad gateway with image")
                return httpx.Response(
                    200,
                    json={
                        "bot_session_id": "sess_v2",
                        "assistant_message_id": "msg_v2",
                        "assistant_message": {"question_or_answer_markdown": "OK v2"},
                    },
                )
            return httpx.Response(200, json={"status": "ok"})

        shim = EvidenceAtlasSupportEnv(
            allowed_agent_ids=[1],
            secrets_vault_path=str(vault),
            screenshots_dir=str(shots),
            events_log_path=str(run_dir / "urban_events.jsonl"),
            max_concurrency=6,
            timeout_seconds=180.0,
            qa_protocol_mode="auto",
            bypass_cache=True,
            personas_meta={"1": {"full_name": "Lan", "role_title": "Lễ tân"}},
            client_factory=_make_mock_factory(_v2_handler),
        )
        assert shim._max_concurrency == 6
        assert shim._inflight_sem._value == 6
        shim.t = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
        r_v2 = await shim.ask_atlas_support(
            agent_id=1,
            question="Cách tạo phiếu yêu cầu mới?",
            current_url="/tickets",
            attach_screenshot=True,
        )
        assert r_v2["ok"] is True
        assert r_v2["bot_session_id"] == "sess_v2"
        assert "attachments" in v2_calls[0]["body"]
        assert "attachments" not in v2_calls[-1]["body"]
        assert v2_calls[0]["body"].get("bypass_cache") is True

        # v3 ExternalChannelGatewayEnv with ATLAS_PRESET & async_sse
        preset = get_connector_preset("evidence_atlas")
        assert preset is not None
        preset["qa_protocol_mode"] = "async_sse"
        preset["max_concurrency"] = 6
        preset["allowed_hosts"] = ["atlas.demego.vn"]

        async def _v3_handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST" and req.url.path.endswith("/ask"):
                return httpx.Response(
                    202,
                    json={
                        "job_id": "qajob_v3",
                        "status": "COMPLETED",
                        "cache_hit": True,
                        "result": {
                            "bot_session_id": "sess_v3",
                            "assistant_message_id": "msg_v3",
                            "assistant_message": {"question_or_answer_markdown": "OK v3 cache hit"},
                        },
                    },
                )
            return httpx.Response(200, json={"status": "ok"})

        gw = ExternalChannelGatewayEnv(
            connectors=[preset],
            personas=[{"agent_id": 1, "full_name": "Lan", "role_title": "Lễ tân", "group_type": "BQL", "software_access_enabled": True}],
            secrets_vault_path=str(vault),
            events_log_path=str(run_dir / "urban_events_v3.jsonl"),
            run_dir=str(run_dir),
            client_factory=_make_mock_factory(_v3_handler),
        )
        gw.t = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
        r_v3 = await gw.call_channel(
            agent_id=1,
            connector_key="evidence_atlas",
            operation="ask_support",
            args={"question": "Cách tra cứu công nợ?"},
        )
        assert r_v3["ok"] is True
        assert r_v3["bot_session_id"] == "sess_v3"
        assert r_v3["assistant_message_id"] == "msg_v3"


async def run_all() -> None:
    tests = [
        test_auto_mode_sync_200,
        test_auto_mode_429_concurrency_fallback_to_async_sse,
        test_async_sse_backward_compat_old_server_200,
        test_async_sse_fallback_to_etag_poll_304_then_200,
        test_v2_and_v3_envs_parity_with_429_and_502_drop_attachments,
    ]
    for fn in tests:
        await fn()
        print(f"PASS: {fn.__name__}")
    print(f"ALL {len(tests)} TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(run_all())
