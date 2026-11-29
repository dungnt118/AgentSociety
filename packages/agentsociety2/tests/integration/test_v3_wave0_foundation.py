"""Wave 0 Foundation tests (WI-F1, WI-F2, WI-F3, WI-F6, WI-F7) for AgentSociety v3."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from agentsociety2.backend.app import app
from agentsociety2.backend.services.urban_sim.crypto import ssrf_safe_http_request
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.state_registry import (
    GLOBAL_EVENTS_INDEX,
    load_registered_env_states,
)
from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    reset_seq_cache,
)
from agentsociety2.env.base import EnvBase, tool
from agentsociety2.env.router_base import RouterBase
from agentsociety2.env.router_codegen import CodeGenRouter
from agentsociety2.env.router_react import ReActRouter
from agentsociety2.society.society import AgentSociety


# ---------------------------------------------------------------------------
# Helpers & dummy test classes
# ---------------------------------------------------------------------------


class _ZeroCallLLM:
    """Mock LLM client that tracks invocation count and fails if called accidentally."""

    def __init__(self) -> None:
        self.calls = 0

    async def acompletion(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("LLM must NOT be invoked on structured fast-path")


class _EnvAlpha(EnvBase):
    FASTPATH_ALLOWED_TOOLS = frozenset({"write_allowed"})

    def __init__(self) -> None:
        super().__init__()
        self.last_calls: list[tuple[str, dict[str, Any]]] = []

    @tool(readonly=True)
    async def ping_ro(self, agent_id: int, count: int = 1, note: str = "ok") -> dict[str, Any]:
        """Read-only ping tool."""
        self.last_calls.append(("ping_ro", {"agent_id": agent_id, "count": count, "note": note}))
        return {"ok": True, "caller": agent_id, "count": count, "note": note}

    @tool(readonly=False)
    async def write_allowed(self, agent_id: int, value: str) -> dict[str, Any]:
        """Allowlisted write tool."""
        self.last_calls.append(("write_allowed", {"agent_id": agent_id, "value": value}))
        return {"ok": True, "caller": agent_id, "written": value}

    @tool(readonly=False)
    async def write_blocked(self, agent_id: int, value: str) -> dict[str, Any]:
        """Non-allowlisted write tool."""
        return {"ok": True, "caller": agent_id, "written": value}

    @tool(readonly=False)
    async def login_qltn_portal(self, agent_id: int) -> dict[str, Any]:
        """Blocked portal tool."""
        return {"ok": True}

    async def step(self, tick: int, t: datetime) -> None:
        self.t = t


class _EnvDuplicate(EnvBase):
    @tool(readonly=True)
    async def ping_ro(self, agent_id: int) -> dict[str, Any]:
        """Duplicate tool name colliding with _EnvAlpha."""
        return {"ok": True}

    async def step(self, tick: int, t: datetime) -> None:
        self.t = t


class _DummyEnvRouter:
    """Lightweight in-memory EnvRouter stand-in for AgentSociety step policy tests."""

    def __init__(self) -> None:
        self.t = datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)
        self.step_calls = 0
        self.tool_logs: dict[int, list[dict[str, Any]]] = {}

    def set_current_time(self, t: datetime) -> None:
        self.t = t

    async def init(self, start_t: datetime) -> None:
        self.t = start_t

    async def step(self, tick: int, t: datetime) -> None:
        self.step_calls += 1
        self.t = t

    async def to_workspaces(self) -> None:
        return None

    async def pop_agent_tick_tool_log(self, agent_id: int) -> list[dict[str, Any]]:
        return list(self.tool_logs.pop(int(agent_id), []))

    async def close(self) -> None:
        return None


# ---------------------------------------------------------------------------
# WI-F3: SSRF-hardened HTTP client
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wi_f3_ssrf_hardening_blocks_private_dns_crlf_redirect_and_host_spoof(monkeypatch):
    monkeypatch.setenv("URBAN_SIM_ALLOW_LOCAL_URLS", "0")

    for bad_url in (
        "http://127.0.0.1:8001/health",
        "http://[::ffff:127.0.0.1]/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://2130706433/",
        "http://0177.0.0.1/",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            await ssrf_safe_http_request("GET", bad_url)

    # DNS failure must fail closed
    def _fail_dns(*args, **kwargs):
        raise OSError("simulated NXDOMAIN")

    monkeypatch.setattr("socket.getaddrinfo", _fail_dns)
    with pytest.raises(ValueError, match="DNS"):
        await ssrf_safe_http_request("GET", "https://nonexistent.invalid/api")

    # Public DNS resolution stub + custom MockTransport
    def _public_dns(host, port, *args, **kwargs):
        return [(2, 1, 6, "", ("93.184.216.34", int(port or 443)))]

    monkeypatch.setattr("socket.getaddrinfo", _public_dns)

    # CRLF header injection must be blocked
    with pytest.raises(ValueError, match="header"):
        await ssrf_safe_http_request(
            "GET",
            "https://api.example.com/data",
            headers={"X-Custom": "good\r\nX-Injected: evil"},
        )

    # allowed_hosts enforcement
    with pytest.raises(ValueError, match="allowlist"):
        await ssrf_safe_http_request(
            "GET",
            "https://evil.example.org/steal",
            allowed_hosts=["api.example.com"],
        )

    # Redirect to loopback must be blocked
    seen_requests: list[httpx.Request] = []

    async def _redirect_to_loopback(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/internal"})

    orig_async_client = httpx.AsyncClient

    class _PatchedClient(orig_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(_redirect_to_loopback), **kwargs)

    monkeypatch.setattr("httpx.AsyncClient", _PatchedClient)
    with pytest.raises(ValueError):
        await ssrf_safe_http_request("GET", "https://api.example.com/start")

    # Redirect to allowed public host: verify Host spoof stripped, per-hop Host updated,
    # query params NOT re-appended on redirect hop 1.
    hop_records: list[dict[str, Any]] = []

    async def _redirect_public(request: httpx.Request) -> httpx.Response:
        hop_records.append(
            {
                "url": str(request.url),
                "host_header": request.headers.get("host"),
                "query": request.url.query.decode("utf-8"),
            }
        )
        if len(hop_records) == 1:
            return httpx.Response(302, headers={"Location": "https://cdn.example.com/final?token=abc"})
        return httpx.Response(200, json={"ok": True, "hop": len(hop_records)})

    class _PublicRedirectClient(orig_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(_redirect_public), **kwargs)

    monkeypatch.setattr("httpx.AsyncClient", _PublicRedirectClient)
    res = await ssrf_safe_http_request(
        "GET",
        "https://api.example.com/v1/items",
        params={"q": "gold"},
        headers={"hOsT": "169.254.169.254", "X-Trace": "1"},
        allowed_hosts=["api.example.com", "cdn.example.com"],
    )
    assert res.status_code == 200
    assert len(hop_records) == 2
    assert hop_records[0]["host_header"] == "api.example.com"
    assert "q=gold" in hop_records[0]["query"]
    assert hop_records[1]["host_header"] == "cdn.example.com"
    assert hop_records[1]["query"] == "token=abc"

    # Response size limit enforcement
    async def _huge_response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 2048)

    class _HugeClient(orig_async_client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("transport", None)
            super().__init__(*args, transport=httpx.MockTransport(_huge_response), **kwargs)

    monkeypatch.setattr("httpx.AsyncClient", _HugeClient)
    with pytest.raises(ValueError, match="vượt giới hạn"):
        await ssrf_safe_http_request("GET", "https://api.example.com/huge", max_response_bytes=512)


# ---------------------------------------------------------------------------
# WI-F2 & WI-F1: O(1) append + IncrementalEventsIndex + 1000-persona /state delta
# ---------------------------------------------------------------------------


def test_wi_f2_append_urban_event_o1_latency_and_tail_recovery(tmp_path: Path):
    events_path = tmp_path / "urban_events.jsonl"
    reset_seq_cache(events_path)
    # Seed 2000 lines directly (simulating historical large log without sidecar)
    with open(events_path, "w", encoding="utf-8") as fh:
        for i in range(1, 2001):
            fh.write(json.dumps({"seq": i, "stream": "COMM", "action": "move_to_zone", "agent_id": (i % 50) + 1}) + "\n")

    # Sidecar absent: first append must recover tail seq=2001 cleanly
    ev_first = append_urban_event(
        events_path,
        stream="WORLD",
        agent_id=None,
        action="weather_shift",
    )
    assert ev_first is not None
    assert ev_first["seq"] == 2001

    latencies_ms: list[float] = []
    for k in range(200):
        t0 = time.perf_counter()
        ev = append_urban_event(
            events_path,
            stream="SOCIAL",
            agent_id=(k % 20) + 1,
            action="chat",
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert ev is not None
        assert ev["seq"] == 2002 + k

    latencies_ms.sort()
    p95_idx = int(len(latencies_ms) * 0.95) - 1
    p95_ms = latencies_ms[max(0, p95_idx)]
    assert p95_ms <= 5.0, f"append_urban_event P95={p95_ms:.3f}ms > 5.0ms"


def test_wi_f1_delta_state_and_1000_persona_benchmark(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    monkeypatch.setenv("WORKSPACE_PATH", str(ws))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    init_urban_sim_db(ws)

    run_dir = ws / "urban_sim_runs" / "proj_bench" / "run_1k"
    run_dir.mkdir(parents=True)

    # Create 1000 personas & zones in SQLite matching SQLModel columns
    engine = get_engine(ws)
    with Session(engine) as session:
        session.add(
            UrbanSimProject(
                id="proj_bench",
                slug="proj_bench",
                name="Benchmark 1k",
                num_steps=10,
                tick_seconds=300,
            )
        )
        session.flush()
        for z_idx in range(1, 11):
            session.add(
                UrbanSimZone(
                    project_id="proj_bench",
                    zone_key=f"ZONE_{z_idx}",
                    name=f"Khu vực {z_idx}",
                    zone_type="OTHER",
                    center_x_pct=10.0 + z_idx * 7.0,
                    center_y_pct=20.0 + (z_idx % 4) * 15.0,
                )
            )
        for p_idx in range(1, 1001):
            session.add(
                UrbanSimPersona(
                    project_id="proj_bench",
                    agent_id=p_idx,
                    full_name=f"Cư dân #{p_idx}",
                    role_title="Resident",
                    role_code="RESIDENT",
                    department="Cư dân",
                    group_type="RESIDENT",
                    home_zone=f"ZONE_{((p_idx - 1) % 10) + 1}",
                )
            )
        session.add(
            UrbanSimRun(
                id="run_1k",
                project_id="proj_bench",
                run_number=1,
                status="RUNNING",
                run_dir=str(run_dir),
                total_steps=10,
                active_agent_count=1000,
            )
        )
        session.commit()

    # Seed registered env states in state_registry
    sp_state_dir = run_dir / "env" / "UrbanSpatialEnv" / "state"
    sp_state_dir.mkdir(parents=True)
    (sp_state_dir / "ENV_STATE.json").write_text(
        json.dumps({"world_width_m": 300.0, "active_routes": 12}), encoding="utf-8"
    )
    loaded_states = load_registered_env_states(run_dir)
    assert "UrbanSpatialEnv" in loaded_states
    assert loaded_states["UrbanSpatialEnv"]["world_width_m"] == 300.0

    # Emit 120 events across new Wave 0 streams (agents 901..920 modified after seq 100)
    events_path = run_dir / "urban_events.jsonl"
    reset_seq_cache(events_path)
    GLOBAL_EVENTS_INDEX.clear(events_path)
    for i in range(1, 101):
        append_urban_event(
            events_path,
            stream="COMM",
            agent_id=((i - 1) % 800) + 1,
            action="move_to_zone",
            details={"to_zone": f"ZONE_{((i - 1) % 10) + 1}"},
        )
    for i in range(101, 121):
        append_urban_event(
            events_path,
            stream="CHANNEL" if i % 2 == 0 else "SOCIAL",
            agent_id=900 + (i - 100),
            action="channel_read" if i % 2 == 0 else "chat_turn",
        )

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        # Legacy full call (since_seq omitted) preserves existing shape
        full_resp = client.get("/api/v1/urban-sim/projects/proj_bench/runs/run_1k/state")
        assert full_resp.status_code == 200
        full_body = full_resp.json()
        assert full_body["delta_mode"] is False
        assert full_body["latest_seq"] == 120
        assert len(full_body["agent_statuses"]) == 1000
        assert "UrbanSpatialEnv" in full_body["env_states"]

        # Delta poll (since_seq=100) must return only the 20 changed agents, empty zones/checkpoints, <= 200KB, <= 150ms P95
        latencies_ms: list[float] = []
        payload_bytes = 0
        for _ in range(20):
            t0 = time.perf_counter()
            delta_resp = client.get("/api/v1/urban-sim/projects/proj_bench/runs/run_1k/state?since_seq=100")
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            assert delta_resp.status_code == 200
            payload_bytes = len(delta_resp.content)
            body = delta_resp.json()
            assert body["delta_mode"] is True
            assert body["delta_since_seq"] == 100
            assert body["latest_seq"] == 120
            assert len(body["agent_statuses"]) == 20
            assert body["zones"] == []
            assert body["checkpoints"] == []
            assert "UrbanSpatialEnv" in body["env_states"]

        latencies_ms.sort()
        p95_ms = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
        assert payload_bytes <= 200 * 1024, f"Delta payload={payload_bytes}B > 200KB"
        assert p95_ms <= 150.0, f"1000-persona delta /state P95={p95_ms:.2f}ms > 150ms"


# ---------------------------------------------------------------------------
# WI-F6: Configurable fail_fast vs degrade + recovery notice + auto-PAUSE
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wi_f6_agent_failure_policies_recovery_and_auto_pause(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("agentsociety2.society.society.step_agent_batch", SimpleNamespace(
        options=lambda **kw: SimpleNamespace(remote=lambda *args, **kwargs: None)
    ))

    specs = [{"id": i, "profile": {"id": i, "name": f"Agent {i}"}} for i in range(1, 11)]

    # Helper to patch step_agent_batch results per tick
    current_results: list[dict[str, Any]] = []

    class _FakeTask:
        def options(self, **kwargs):
            return self

        def remote(self, ids, *args, **kwargs):
            return {"results": [r for r in current_results if r["id"] in ids], "token_stats": {}}

    monkeypatch.setattr("agentsociety2.society.society.step_agent_batch", _FakeTask())

    async def _direct_await(ref):
        return ref

    monkeypatch.setattr(AgentSociety, "_await_ref", staticmethod(_direct_await))

    # 1. Default policy = fail_fast -> raises RuntimeError
    run_ff = tmp_path / "run_ff"
    run_ff.mkdir(parents=True)
    router_ff = _DummyEnvRouter()
    soc_ff = AgentSociety(
        specs,
        "PersonAgent",
        router_ff,
        datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc),
        run_dir=run_ff,
        enable_replay=False,
        env_module_types=["UrbanCommAndIncidentEnv"],
    )
    soc_ff._agents_created = True
    soc_ff._agent_profiles_persisted = True
    soc_ff._society_json_written = True
    soc_ff._simulation_timeline_ready = True
    current_results[:] = [{"id": i, "ok": (i != 1), "error": "boom" if i == 1 else ""} for i in range(1, 11)]
    with pytest.raises(RuntimeError, match="Agent step failures"):
        await soc_ff.step(300)

    # 2. Opt-in degrade -> saves state/last_failed_step.json + emits SYSTEM step_failed + continues tick
    run_deg = tmp_path / "run_deg"
    run_deg.mkdir(parents=True)
    router_deg = _DummyEnvRouter()
    router_deg.tool_logs[1] = [{"tool": "move_to_zone", "ok": True, "args": {"target_zone": "LOBBY"}}]
    soc_deg = AgentSociety(
        specs,
        "PersonAgent",
        router_deg,
        datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc),
        run_dir=run_deg,
        enable_replay=False,
        env_module_types=["UrbanCommAndIncidentEnv"],
        agent_failure_policy="degrade",
        max_tick_failure_ratio=0.20,
        consecutive_failure_ratio=0.10,
        max_consecutive_degraded_ticks=3,
    )
    soc_deg._agents_created = True
    soc_deg._agent_profiles_persisted = True
    soc_deg._society_json_written = True
    soc_deg._simulation_timeline_ready = True
    (run_deg / "agents" / "agent_0001" / "state").mkdir(parents=True, exist_ok=True)

    # Tick 1: 1/10 fails (= 10%, <= consecutive 10% and <= max 20%)
    current_results[:] = [{"id": i, "ok": (i != 1), "error": "transient timeout" if i == 1 else ""} for i in range(1, 11)]
    await soc_deg.step(300)
    assert router_deg.step_calls == 1
    assert soc_deg._should_terminate is False

    fail_json_path = run_deg / "agents" / "agent_0001" / "state" / "last_failed_step.json"
    assert fail_json_path.is_file()
    fail_data = json.loads(fail_json_path.read_text(encoding="utf-8"))
    assert fail_data["completed_tools"][0]["tool"] == "move_to_zone"

    events_lines = [
        json.loads(line)
        for line in (run_deg / "urban_events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(ev.get("stream") == "SYSTEM" and ev.get("action") == "step_failed" and ev.get("agent_id") == 1 for ev in events_lines)

    # Verify PersonAgent recovery notice injects completed_tools into initial_obs & archives file
    from contextlib import nullcontext
    from agentsociety2.agent.person import PersonAgent

    p_agent = PersonAgent()
    p_agent._id = 1
    p_agent._step_count = 0
    p_agent._idle_skip_enabled = False
    p_agent._trace_sink = None
    p_agent._workspace_root = run_deg / "agents" / "agent_0001"
    p_agent._env = None
    p_agent._initialized = True
    captured_obs: list[Any] = []

    async def _noop():
        return None

    async def _fake_pre(*args, **kwargs):
        return []

    async def _fake_after(**kwargs):
        return []

    async def _fake_react(*, tick, t, observations, skill_hooks=None):
        captured_obs.extend(observations)
        return "recovered_ok"

    p_agent._ensure_initialized = _noop  # type: ignore[method-assign]
    p_agent.trace_span = lambda *a, **kw: nullcontext(SimpleNamespace(attributes={}))  # type: ignore[method-assign]
    p_agent._refresh_visible_skills = lambda: None  # type: ignore[method-assign]
    p_agent.skill_runtime = SimpleNamespace(visible_skill_count=lambda: 0)  # type: ignore[assignment]
    p_agent.run_lifecycle_hooks = _fake_pre  # type: ignore[method-assign]
    p_agent.run_react_loop = _fake_react  # type: ignore[method-assign]
    p_agent._last_finish_memories = []
    p_agent._memory_runtime = SimpleNamespace(after_step=_fake_after)  # type: ignore[assignment]

    res_step = await p_agent.step(300, datetime(2026, 11, 27, 8, 5, tzinfo=timezone.utc))
    assert res_step == "recovered_ok"
    assert any(o.get("action") == "recovery_notice" and "move_to_zone" in str(o.get("observation")) for o in captured_obs)
    assert not fail_json_path.is_file()
    assert fail_json_path.with_name("last_failed_step.prev.json").is_file()

    # Consecutive >10% (2/10 = 20%): 2 failing ticks, 1 clean tick (resets streak), then 3 failing ticks -> auto-PAUSE
    two_fail = [{"id": i, "ok": (i > 2), "error": "err"} for i in range(1, 11)]
    all_ok = [{"id": i, "ok": True, "error": ""} for i in range(1, 11)]
    for aid in (1, 2):
        (run_deg / "agents" / f"agent_{aid:04d}" / "state").mkdir(parents=True, exist_ok=True)

    current_results[:] = two_fail
    await soc_deg.step(300)
    await soc_deg.step(300)
    assert soc_deg._consecutive_degraded_ticks == 2
    assert soc_deg._should_terminate is False

    current_results[:] = all_ok
    await soc_deg.step(300)
    assert soc_deg._consecutive_degraded_ticks == 0

    current_results[:] = two_fail
    await soc_deg.step(300)
    await soc_deg.step(300)
    assert soc_deg._should_terminate is False
    await soc_deg.step(300)
    assert soc_deg._should_terminate is True
    assert "degrade_consecutive_failures_exceeded" in str(soc_deg._pause_reason)

    # Single-tick >20% (3/10 = 30%) -> immediate auto-PAUSE
    soc_deg2 = AgentSociety(
        specs,
        "PersonAgent",
        _DummyEnvRouter(),
        datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc),
        run_dir=tmp_path / "run_deg2",
        enable_replay=False,
        agent_failure_policy="degrade",
    )
    (tmp_path / "run_deg2").mkdir(parents=True)
    soc_deg2._agents_created = True
    soc_deg2._agent_profiles_persisted = True
    soc_deg2._society_json_written = True
    soc_deg2._simulation_timeline_ready = True
    current_results[:] = [{"id": i, "ok": (i > 3), "error": "err"} for i in range(1, 11)]
    await soc_deg2.step(300)
    assert soc_deg2._should_terminate is True
    assert "degrade_tick_failure_ratio_exceeded" in str(soc_deg2._pause_reason)


# ---------------------------------------------------------------------------
# WI-F7: Tool uniqueness check & fast-path bypass on ReActRouter + CodeGenRouter
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wi_f7_tool_uniqueness_and_fastpath_across_routers():
    llm_zero = _ZeroCallLLM()
    clients_spec = {"coder": llm_zero, "default": llm_zero}

    # Duplicate tool names across composed modules must fail cleanly
    with pytest.raises(ValueError, match="ping_ro"):
        RouterBase.validate_unique_tool_names([_EnvAlpha(), _EnvDuplicate()])

    with pytest.raises(ValueError, match="ping_ro"):
        ReActRouter(env_modules=[_EnvAlpha(), _EnvDuplicate()], llm_clients_spec=clients_spec)

    with pytest.raises(ValueError, match="ping_ro"):
        CodeGenRouter(env_modules=[_EnvAlpha(), _EnvDuplicate()], llm_clients_spec=clients_spec)

    for router_cls in (ReActRouter, CodeGenRouter):
        llm = _ZeroCallLLM()
        env_mod = _EnvAlpha()
        router = router_cls(env_modules=[env_mod], llm_clients_spec={"coder": llm, "default": llm})

        # 1. Readonly fast-path + caller ACL binding override
        ctx, ans = await router.ask(
            {"id": 42},
            json.dumps({"tool": "ping_ro", "args": {"agent_id": 999, "count": 3, "note": "hello"}}),
            readonly=True,
        )
        assert llm.calls == 0
        assert ctx["fast_path"] is True
        assert ctx["result"]["caller"] == 42
        assert ctx["result"]["count"] == 3
        assert '"caller": 42' in ans
        assert any(h.get("tool") == "ping_ro" for h in env_mod.get_tool_call_history())
        tick_log = router.pop_agent_tick_tool_log(42)
        assert len(tick_log) == 1 and tick_log[0]["tool"] == "ping_ro"

        # 2. Allowlisted write fast-path succeeds when readonly=False
        ctx_w, _ = await router.ask(
            {"id": 42},
            json.dumps({"tool": "write_allowed", "args": {"value": "saved"}}),
            readonly=False,
        )
        assert ctx_w["status"] == "success"
        assert ctx_w["result"]["caller"] == 42

        # 3. Write tool rejected when readonly=True
        ctx_ro_block, _ = await router.ask(
            {"id": 42},
            json.dumps({"tool": "write_allowed", "args": {"value": "x"}}),
            readonly=True,
        )
        assert ctx_ro_block["status"] == "fail"

        # 4. Non-allowlisted write tool, portal tool, and connector WRITE op blocked
        for tool_nm, args in (
            ("write_blocked", {"value": "x"}),
            ("login_qltn_portal", {}),
            ("ping_ro", {"operation_kind": "WRITE"}),
        ):
            ctx_blk, ans_blk = await router.ask(
                {"id": 42},
                json.dumps({"tool": tool_nm, "args": args}),
                readonly=False,
            )
            assert ctx_blk["status"] == "fail"
            assert "FASTPATH_NOT_ALLOWED" in ans_blk

        # 5. Argument type validation via Pydantic TypeAdapter
        ctx_bad_arg, ans_bad_arg = await router.ask(
            {"id": 42},
            json.dumps({"tool": "ping_ro", "args": {"count": "not_an_int"}}),
            readonly=True,
        )
        assert ctx_bad_arg["status"] == "fail"
        assert "FASTPATH_ARG_VALIDATION_ERROR" in ans_bad_arg
        assert llm.calls == 0
