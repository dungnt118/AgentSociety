"""Integration tests (L1 Local) for Phase 2: Generic WebAppBrowserEnv, SSOT WebAppProfile, Core Cognition & Security."""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from agentsociety2.agent.base.agent import AgentBase, ReactToolResult
from agentsociety2.backend.app import app
from agentsociety2.backend.services.system_backup import export_backup_zip, execute_restore
from agentsociety2.backend.services.urban_sim.competency import evaluate_run_competency
from agentsociety2.backend.services.urban_sim.compiler import (
    CANONICAL_WEB_APP_SKILL_ID,
    LEGACY_BQL_SKILL_ID,
    build_urban_sim_base_rules,
    compile_run_from_db,
)
from agentsociety2.backend.services.urban_sim.connectors.models import CONNECTOR_PRESETS
from agentsociety2.backend.services.urban_sim.crypto import encrypt_vault_blob
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.experiments_lab import evaluate_batch_admission
from agentsociety2.backend.services.urban_sim.timeline import build_agent_timeline
from agentsociety2.backend.services.urban_sim.web_app_presets import (
    WEB_APP_SKILL_IDS,
    WebAppProfile,
    is_web_app_skill,
)
from agentsociety2.contrib.env.demego_web_portal import DemegoWebPortalEnv
from agentsociety2.contrib.env.external_channel_gateway import ExternalChannelGatewayEnv
from agentsociety2.contrib.env.web_app_browser import WebAppBrowserEnv
from agentsociety2.env.base import EnvBase, tool
from agentsociety2.env.router_base import FASTPATH_BLOCKED_TOOLS
from agentsociety2.env.router_react import ReActRouter


def _start_p2_mock_server():
    """Spin up local HTTP server mocking Generic ERP Web App + Overlay Modal + EvidenceAtlas feedback."""
    state: dict = {
        "feedback_payloads": [],
        "ask_payloads": [],
        "selected_option": "",
        "key_pressed": [],
    }
    lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A003
            return

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _send_json(self, code: int, payload: dict):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, code: int, html: str):
            raw = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            if self.path == "/login":
                self._send_html(
                    200,
                    """<!doctype html><html><head><title>ERP Login</title></head><body>
                    <main><h1>Generic Warehouse ERP</h1>
                    <form id="f">
                      <input type="text" name="username" placeholder="Username" />
                      <input type="password" name="password" placeholder="Password" />
                      <button type="button" onclick="window.location='/erp/home'">Đăng nhập</button>
                    </form></main></body></html>""",
                )
                return

            if self.path in {"/erp/home", "/erp/overlay"}:
                bg_buttons = "\n".join(
                    f'<button type="button" id="bg-{i}">Mục nền {i}</button>'
                    for i in range(1, 96)
                )
                self._send_html(
                    200,
                    f"""<!doctype html><html><head><title>ERP Kho Vận</title></head><body>
                    <main>
                      <h1>Kho Vận Tổng Hợp - Thao Tác Mục Lục</h1>
                      <p>Mục nội dung chính đủ dài để vượt ngưỡng 150 ký tự splash detection trên giao diện thật của người dùng kho vận doanh nghiệp hiện đại.</p>
                      <select aria-label="Loại phiếu">
                        <option value="nhap">Phiếu nhập kho</option>
                        <option value="duyet">Duyệt phiếu xuất kho</option>
                      </select>
                      <input type="text" name="otp_code" value="492817" placeholder="Mã OTP" />
                      <input type="password" name="pin_secret" value="998877" placeholder="PIN" />
                      {bg_buttons}
                    </main>
                    <div role="dialog" aria-label="Hộp tìm nhanh" style="position:fixed;inset:40px;background:#fff;z-index:999;">
                      <h2 class="ant-modal-title">Hộp tìm nhanh chứng từ</h2>
                      <input type="text" placeholder="Tìm chứng từ" />
                      <button type="button" aria-label="Đóng" onclick="this.parentElement.style.display='none'">Đóng</button>
                      <button type="button" onclick="document.getElementById('status').innerText='OK_MODAL'">Xác nhận lớp phủ</button>
                    </div>
                    <div id="status">READY</div>
                    </body></html>""",
                )
                return

            if self.path == "/redirect-ssrf":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                self.end_headers()
                return

            self._send_html(200, "<html><body><p>Page loaded with sufficient text content for Playwright snapshot checks.</p></body></html>")

        def do_POST(self):  # noqa: N802
            body = self._read_json()
            if self.path == "/api/v1/project/qa-bot/ask":
                with lock:
                    state["ask_payloads"].append(body)
                self._send_json(
                    200,
                    {
                        "bot_session_id": "sess_p2_mock_999",
                        "assistant_message_id": "msg_p2_001",
                        "answer": "Vào mục Kho Vận -> Nhập Kho để kiểm tra phiếu.",
                    },
                )
                return
            if self.path == "/api/v1/project/agent-messages/feedback":
                with lock:
                    state["feedback_payloads"].append(body)
                self._send_json(200, {"status": "recorded", "ok": True})
                return
            self._send_json(404, {"error": "not found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, state


class _FailingEnv(EnvBase):
    @tool(readonly=False)
    def click_missing_button(self, agent_id: int, label: str) -> dict:
        return {
            "ok": False,
            "code": "ELEMENT_NOT_FOUND",
            "screen_digest": "URL=/erp/home | Title=ERP | ERR=ELEMENT_NOT_FOUND",
            "error": f"Không tìm thấy '{label}'",
        }


class _DummyBaseAgent(AgentBase):
    @classmethod
    def create(cls, workspace_path: Path, profile: dict, config: dict) -> None:
        return None

    @classmethod
    async def from_workspace(cls, workspace_path: Path, service_proxy):
        return cls()

    def to_workspace(self) -> dict:
        return {}

    async def ask(self, question: str, readonly: bool = True) -> str:
        return ""

    async def step(self, tick: int, t: datetime) -> str:
        return ""


def _make_fake_router_llm(responses: list[SimpleNamespace]):
    idx = {"i": 0}

    async def _acreate(*_args, **_kwargs):
        pos = min(idx["i"], len(responses) - 1)
        idx["i"] += 1
        return responses[pos]

    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(acreate=_acreate))
    )


def test_l1_p2_01_envmeta_mro_and_fastpath_blocklist():
    """Verify MRO @tool inheritance & _excluded_inherited_tools + FASTPATH_BLOCKED_TOOLS."""
    web_tools = set(WebAppBrowserEnv._registered_tools.keys())
    expected_web_tools = {
        "observe_web_app",
        "login_web_app",
        "click_web_element",
        "click_web_text",
        "fill_web_input",
        "select_web_option",
        "navigate_web_path",
        "press_web_key",
        "dismiss_web_overlay",
        "go_back_web",
    }
    assert web_tools == expected_web_tools
    assert WebAppBrowserEnv._readonly_tools.get("observe_web_app") is True
    assert WebAppBrowserEnv._readonly_tools.get("login_web_app") is False

    demego_tools = set(DemegoWebPortalEnv._registered_tools.keys())
    expected_demego_tools = (expected_web_tools - {"login_web_app", "observe_web_app"}) | {
        "login_qltn_portal",
        "observe_web_portal",
    }
    assert demego_tools == expected_demego_tools
    assert "login_web_app" not in demego_tools
    assert "observe_web_app" not in demego_tools
    assert DemegoWebPortalEnv._readonly_tools.get("observe_web_portal") is True

    # Ensure shared dict was copied rather than mutated on parent class
    assert "login_qltn_portal" not in WebAppBrowserEnv._registered_tools

    for tname in ("login_web_app", "dismiss_web_overlay", "go_back_web"):
        assert tname in FASTPATH_BLOCKED_TOOLS


def test_l1_p2_02_web_app_presets_ssot_sync_and_no_web_app_compile(tmp_path: Path, monkeypatch):
    """Verify WebAppProfile presets, 2-way SSOT sync (/web-app-profile <-> /atlas), no_web_app compile, and DB migration."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setenv("URBAN_SIM_ALLOW_LOCAL_URLS", "1")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        presets_res = client.get("/api/v1/urban-sim/projects/web-app-presets")
        assert presets_res.status_code == 200
        presets = presets_res.json()["presets"]
        assert {"generic_web_app", "demego_qltn_pilot", "no_web_app"}.issubset(set(presets.keys()))

        create_res = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "erp-warehouse-p2",
                "name": "Mô phỏng Kho vận ERP",
                "web_app_preset": "generic_web_app",
                "default_portal_url": "https://erp.example.com",
                "seed_mulberrylane_template": False,
            },
        )
        assert create_res.status_code == 200
        proj_data = create_res.json()["project"]
        pid = proj_data["id"]
        assert proj_data["web_app_profile"]["preset_key"] == "generic_web_app"
        assert "Demego" not in proj_data["web_app_profile"]["app_name"]

        # Update via /web-app-profile -> verify synced to /atlas & GET /projects/{id}
        put_prof = client.put(
            f"/api/v1/urban-sim/projects/{pid}/web-app-profile",
            json={
                "app_name": "Kho vận ERP Pro",
                "default_url": "https://wms.example.com",
                "guardrail_mode": "SAFE_WRITE",
                "record_prefix": "[WMS]",
                "blocked_keywords": ["xóa lô hàng", "hủy tồn"],
            },
        )
        assert put_prof.status_code == 200
        prof_out = put_prof.json()["web_app_profile"]
        assert prof_out["app_name"] == "Kho vận ERP Pro"
        assert prof_out["default_url"] == "https://wms.example.com"
        assert prof_out["guardrail_mode"] == "SAFE_WRITE"

        atlas_get = client.get(f"/api/v1/urban-sim/projects/{pid}/atlas")
        assert atlas_get.status_code == 200
        assert atlas_get.json()["atlas"]["guardrail_mode"] == "SAFE_WRITE"
        assert atlas_get.json()["atlas"]["record_prefix"] == "[WMS]"

        # Update via /atlas -> verify synced 2-way back to /web-app-profile
        put_atlas = client.put(
            f"/api/v1/urban-sim/projects/{pid}/atlas",
            json={
                "guardrail_mode": "READ_ONLY",
                "record_prefix": "[AT-RO]",
                "blocked_keywords": ["xóa sạch"],
            },
        )
        assert put_atlas.status_code == 200
        prof_after = client.get(f"/api/v1/urban-sim/projects/{pid}/web-app-profile").json()["web_app_profile"]
        assert prof_after["guardrail_mode"] == "READ_ONLY"
        assert prof_after["record_prefix"] == "[AT-RO]"
        assert prof_after["blocked_keywords"] == ["xóa sạch"]

        # Create no_web_app project and verify compile mounts 0 WebAppBrowserEnv
        noweb_res = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "survey-only-p2",
                "name": "Khảo sát Cộng đồng Không Web",
                "web_app_preset": "no_web_app",
                "default_portal_url": "",
                "seed_mulberrylane_template": False,
            },
        )
        assert noweb_res.status_code == 200
        nw_id = noweb_res.json()["project"]["id"]

        client.post(
            f"/api/v1/urban-sim/projects/{nw_id}/personas",
            json={
                "agent_id": 1,
                "slug": "ops_1",
                "full_name": "Điều phối viên",
                "role_code": "BQL_STAFF",
                "role_title": "Điều phối",
                "group_type": "BQL",
                "software_access_enabled": True,
                "is_active": True,
                "is_pilot": True,
            },
        )

    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        nw_proj = sess.get(UrbanSimProject, nw_id)
        nw_personas = list(sess.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == nw_id)).all())
        nw_atlas = sess.get(UrbanSimAtlasConfig, nw_id)
        nw_zones = list(sess.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == nw_id)).all())
        bundle = compile_run_from_db(
            project=nw_proj,
            personas=nw_personas,
            atlas=nw_atlas,
            zones=nw_zones,
            run_dir=tmp_path / "runs" / "noweb_run",
            workspace_root=tmp_path,
        )
    init_cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
    mod_types = [m["module_type"] for m in init_cfg["env_modules"]]
    assert "WebAppBrowserEnv" not in mod_types
    assert "DemegoWebPortalEnv" not in mod_types
    manifest = json.loads((tmp_path / "runs" / "noweb_run" / "init" / "v3_manifest.json").read_text(encoding="utf-8"))
    assert manifest["web_app_enabled"] is False

    # DB Migration idempotent backfill check on legacy SQLite row
    ws_mig = tmp_path / "mig_ws"
    init_urban_sim_db(ws_mig)
    eng_mig = get_engine(ws_mig)
    with Session(eng_mig) as sess:
        sess.add(
            UrbanSimProject(
                id="p_legacy",
                slug="mulberrylane",
                name="MulberryLane",
                default_portal_url="https://mulberrylane.sandbox.demego.vn",
                web_app_profile_json=None,
            )
        )
        sess.commit()
    db_file = ws_mig / ".agentsociety" / "urban_sim.db"
    conn = sqlite3.connect(db_file)
    conn.execute("ALTER TABLE urban_sim_projects DROP COLUMN web_app_profile_json")
    conn.commit()
    conn.close()

    init_urban_sim_db(ws_mig)
    with Session(eng_mig) as sess:
        sess.expire_all()
        migrated = sess.get(UrbanSimProject, "p_legacy")
        assert migrated is not None
        assert migrated.web_app_profile_json
        prof = json.loads(migrated.web_app_profile_json)
        assert prof["preset_key"] == "demego_qltn_pilot"


@pytest.mark.asyncio
async def test_l1_p2_03_ssrf_2tier_validators_guardrail_otp_and_life_state(tmp_path: Path, monkeypatch):
    """Verify WebAppProfile validators, 2-tier SSRF, DNS cache, READ_ONLY guardrails, OTP masking, and life-state gate."""
    with pytest.raises(ValueError):
        WebAppProfile(username_selectors=["javascript:alert(1)"])
    with pytest.raises(ValueError):
        WebAppProfile(locale="invalid_locale_$$$")
    with pytest.raises(ValueError):
        WebAppProfile(default_url="https://erp.example.com/" + ("a" * 33000))

    env_ssrf = WebAppBrowserEnv(
        allowed_agent_ids=[1],
        default_portal_url="https://erp.example.com/login",
    )
    monkeypatch.delenv("URBAN_SIM_ALLOW_LOCAL_URLS", raising=False)

    # Mock getaddrinfo to count calls and avoid external DNS lookup
    dns_calls = {"n": 0}

    def _fake_getaddrinfo(host, port=None, *args, **kwargs):
        dns_calls["n"] += 1
        if host == "cdn.jsdelivr.net" or host == "erp.example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)

    # Tier 1 + 2 SSRF checks
    ok_meta, reason_meta = await env_ssrf._evaluate_route_policy(
        "http://169.254.169.254/latest/meta-data",
        is_navigation=False,
        resource_type="fetch",
        allowed_hosts={"erp.example.com"},
    )
    assert ok_meta is False and "169.254.169.254" in reason_meta

    ok_local, _ = await env_ssrf._evaluate_route_policy(
        "http://127.0.0.1:8080/internal",
        is_navigation=True,
        resource_type="document",
        allowed_hosts={"erp.example.com"},
    )
    assert ok_local is False

    ok_v6, _ = await env_ssrf._evaluate_route_policy(
        "http://[::1]/internal",
        is_navigation=True,
        resource_type="document",
        allowed_hosts={"erp.example.com"},
    )
    assert ok_v6 is False

    # Tier 2 blocks cross-domain navigation, allows public CDN static script
    ok_cross, r_cross = await env_ssrf._evaluate_route_policy(
        "https://cdn.jsdelivr.net/evil-nav",
        is_navigation=True,
        resource_type="document",
        allowed_hosts={"erp.example.com"},
    )
    assert ok_cross is False and "CROSS_DOMAIN_NAVIGATION" in r_cross

    ok_cdn1, _ = await env_ssrf._evaluate_route_policy(
        "https://cdn.jsdelivr.net/npm/app.js",
        is_navigation=False,
        resource_type="script",
        allowed_hosts={"erp.example.com"},
    )
    ok_cdn2, _ = await env_ssrf._evaluate_route_policy(
        "https://cdn.jsdelivr.net/npm/app2.js",
        is_navigation=False,
        resource_type="script",
        allowed_hosts={"erp.example.com"},
    )
    assert ok_cdn1 is True and ok_cdn2 is True
    assert dns_calls["n"] == 1  # DNS TTL cache hit on 2nd evaluation

    # Live Playwright test for OTP masking + READ_ONLY guardrails + Life-state gate
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("URBAN_SIM_ALLOW_LOCAL_URLS", "1")
    server, _ = _start_p2_mock_server()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        run_dir = (tmp_path / "runs" / "p2_guardrail_run").resolve()
        shots_dir = run_dir / "artifacts" / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        vault_path = run_dir / ".run_secrets.enc"
        vault_path.write_text(
            encrypt_vault_blob(
                {"portal_credentials": {"2": {"portal_url": f"{base_url}/login", "username": "ops", "password": "pw"}}},
                tmp_path,
            ),
            encoding="utf-8",
        )
        env_ro = WebAppBrowserEnv(
            allowed_agent_ids=[2],
            web_app_profile={
                "preset_key": "generic_web_app",
                "app_name": "Kho vận ERP",
                "default_url": f"{base_url}/login",
                "guardrail_mode": "READ_ONLY",
                "hover_reset_xy": None,
            },
            secrets_vault_path=str(vault_path),
            screenshots_dir=str(shots_dir),
            events_log_path=str(run_dir / "urban_events.jsonl"),
            run_dir=str(run_dir),
        )
        env_ro._bind_workspace(run_dir / "env" / "WebAppBrowserEnv")
        try:
            login_res = await env_ro.login_web_app(agent_id=2)
            assert login_res["ok"] is True
            elems = login_res["snapshot"]["elements"]
            otp_items = [e for e in elems if "otp" in (e.get("name") or "").lower() or "pin" in (e.get("name") or "").lower()]
            assert otp_items and all(e["value_preview"] == "***" for e in otp_items)

            # READ_ONLY allows Escape, blocks Enter & select_web_option
            esc_res = await env_ro.press_web_key(agent_id=2, key="Escape")
            assert esc_res["ok"] is True
            enter_res = await env_ro.press_web_key(agent_id=2, key="Enter")
            assert enter_res["ok"] is False and "READ_ONLY" in enter_res["error"]

            sel_refs = [e["ref_id"] for e in elems if e.get("tag") == "select"]
            if sel_refs:
                sel_res = await env_ro.select_web_option(agent_id=2, ref_id=sel_refs[0], option_text="Duyệt phiếu xuất kho")
                assert sel_res["ok"] is False and "READ_ONLY" in sel_res["error"]

            # Life-state gate blocks HOSPITALIZED persona (agents/agent_0002/state/life.json)
            life_dir = run_dir / "agents" / "agent_0002" / "state"
            life_dir.mkdir(parents=True, exist_ok=True)
            (life_dir / "life.json").write_text(
                json.dumps({"life_state": "HOSPITALIZED"}),
                encoding="utf-8",
            )
            obs_life = await env_ro.observe_web_app(agent_id=2)
            assert obs_life["life_state_blocked"] is True
            assert obs_life["life_state"] == "HOSPITALIZED"
            blocked_life = await env_ro.click_web_text(agent_id=2, text="Mục nền 1")
            assert blocked_life["ok"] is False
            assert blocked_life["code"] == "LIFE_STATE_BLOCKED"
        finally:
            await env_ro.close()
    finally:
        server.shutdown()


@pytest.mark.asyncio
async def test_l1_p2_04_cognition_overlay_react_failure_todo_seed_and_rate_answer(tmp_path: Path, monkeypatch):
    """Verify overlay DOM priority, ok=False propagation, TODO seed, rate_answer telemetry, competency & timeline."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("URBAN_SIM_ALLOW_LOCAL_URLS", "1")
    server, srv_state = _start_p2_mock_server()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        run_dir = (tmp_path / "runs" / "p2_cognition_run").resolve()
        shots_dir = run_dir / "artifacts" / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        vault_path = run_dir / ".run_secrets.enc"
        vault_path.write_text(
            encrypt_vault_blob(
                {
                    "portal_credentials": {"3": {"portal_url": f"{base_url}/login", "username": "ops", "password": "pw"}},
                    "connectors": {"evidence_atlas": {"auth_secret": "k-123"}},
                    "atlas": {"atlas_api_key": "k-123"},
                },
                tmp_path,
            ),
            encoding="utf-8",
        )
        web_env = WebAppBrowserEnv(
            allowed_agent_ids=[3],
            web_app_profile={
                "preset_key": "generic_web_app",
                "app_name": "Kho vận ERP",
                "default_url": f"{base_url}/login",
                "guardrail_mode": "SAFE_WRITE",
            },
            secrets_vault_path=str(vault_path),
            screenshots_dir=str(shots_dir),
            events_log_path=str(run_dir / "urban_events.jsonl"),
        )
        web_env._bind_workspace(run_dir / "env" / "WebAppBrowserEnv")
        try:
            login_res = await web_env.login_web_app(agent_id=3)
            assert login_res["ok"] is True
            nav_ov = await web_env.navigate_web_path(agent_id=3, path="/erp/overlay")
            assert nav_ov["ok"] is True
            snap = nav_ov["snapshot"]
            # Page has 95 background buttons + dialog modal -> modal elements must come FIRST (< MAX_ELEMS=85)
            assert snap["active_overlay"]["detected"] is True
            assert len(snap["active_overlay"]["close_ref_ids"]) >= 1
            first_labels = [e["label"] for e in snap["elements"][:5]]
            assert any("Xác nhận lớp phủ" in lb or "Đóng" in lb for lb in first_labels)

            nf_res = await web_env.click_web_text(agent_id=3, text="NutKhongTonTai")
            assert nf_res["ok"] is False
            assert nf_res["code"] == "TEXT_NOT_FOUND"
            assert "URL=" in (nf_res.get("screen_digest") or "")

            nf_elem_res = await web_env.click_web_element(agent_id=3, ref_id="e999")
            assert nf_elem_res["ok"] is False
            assert nf_elem_res["code"] == "ELEMENT_NOT_FOUND"
            assert "URL=" in (nf_elem_res.get("screen_digest") or "")

            dis_res = await web_env.dismiss_web_overlay(agent_id=3)
            assert dis_res["ok"] is True
            assert dis_res["snapshot"]["active_overlay"]["detected"] is False
        finally:
            await web_env.close()

        # ReActRouter + AgentBase ok=False propagation (both final_summary_enabled False and True)
        failing_env = _FailingEnv()
        tc_call = SimpleNamespace(
            id="tc_1",
            function=SimpleNamespace(
                name="click_missing_button",
                arguments=json.dumps({"agent_id": 3, "label": "Phiếu yêu cầu"}),
            ),
        )
        fake_msg_tool = SimpleNamespace(content="Thử bấm", tool_calls=[tc_call])
        fake_msg_done = SimpleNamespace(content='{"status":"success"}', tool_calls=[])

        for final_sum in (False, True):
            router = ReActRouter(
                env_modules=[failing_env],
                max_steps=1,
                final_summary_enabled=final_sum,
            )
            monkeypatch.setattr(
                router,
                "acompletion_with_system_prompt",
                AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=fake_msg_tool)])),
            )
            if final_sum:
                monkeypatch.setattr(
                    router,
                    "generate_final_answer",
                    AsyncMock(return_value=("Đã hoàn tất (summary mock)", "success")),
                )
            res_ctx, res_ans = await router.ask({"agent_id": 3}, "Bấm nút Phiếu yêu cầu", readonly=False)
            assert res_ctx["status"] == "fail"
            assert res_ans

            agent = _DummyBaseAgent()
            agent.ask_env = AsyncMock(return_value=(res_ctx, res_ans))
            tool_res: ReactToolResult = await agent.dispatch_react_tool(
                "ask_env", {"instruction": "Bấm nút Phiếu yêu cầu", "readonly": False}
            )
            assert tool_res.ok is False
            assert tool_res.observation
            assert tool_res.data.get("env_status") == "fail"

        # ExternalChannelGatewayEnv ATLAS_PRESET ask_support -> rate_answer
        atlas_spec = dict(CONNECTOR_PRESETS["evidence_atlas"])
        atlas_spec["base_url"] = base_url
        atlas_spec["allowed_hosts"] = ["127.0.0.1"]
        atlas_spec["operations"] = [
            {**op, "allow_any_authorized_caller": True}
            for op in atlas_spec["operations"]
        ]
        gw = ExternalChannelGatewayEnv(
            connectors=[atlas_spec],
            personas=[
                {
                    "agent_id": 3,
                    "full_name": "NV Kho",
                    "role_code": "BQL_STAFF",
                    "role_title": "Thủ kho",
                    "group_type": "BQL",
                    "software_access_enabled": True,
                }
            ],
            secrets_vault_path=str(vault_path),
            events_log_path=str(run_dir / "urban_events.jsonl"),
        )
        try:
            ask_r = await gw.call_channel(
                agent_id=3,
                connector_key="evidence_atlas",
                operation="ask_support",
                args={"question": "Cách xem phiếu nhập kho?"},
            )
            assert ask_r["ok"] is True
            rate_r = await gw.call_channel(
                agent_id=3,
                connector_key="evidence_atlas",
                operation="rate_answer",
                args={
                    "message_id": "msg_p2_001",
                    "vote": "DISLIKE",
                    "reason": "Thiếu hướng dẫn nút lọc",
                    "category": "MISSING_STEPS",
                },
            )
            assert rate_r["ok"] is True
            assert len(srv_state["feedback_payloads"]) == 1
            fb = srv_state["feedback_payloads"][0]
            assert fb["session_id"] == "sess_p2_mock_999"
            assert fb["category"] == "MISSING_STEPS"
        finally:
            await gw.close()

        # Verify urban_events.jsonl emitted unified stream='ATLAS', action='rate_support_answer'
        ev_lines = [
            json.loads(line)
            for line in (run_dir / "urban_events.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        rate_events = [e for e in ev_lines if e.get("action") == "rate_support_answer"]
        assert len(rate_events) == 1
        assert rate_events[0]["stream"] == "ATLAS"
        assert rate_events[0]["details"]["vote"] == "DISLIKE"

        # Timeline & Competency check: rate_support_answer doesn't inflate atlas_asks_total and sets feedback_rated=True
        (run_dir / "init").mkdir(parents=True, exist_ok=True)
        (run_dir / "init" / "v3_manifest.json").write_text(
            json.dumps({"web_app_name": "Kho vận ERP", "is_demego_pilot": False}),
            encoding="utf-8",
        )
        (run_dir / "init" / "init_config.json").write_text(
            json.dumps(
                {
                    "env_modules": [{"module_type": "WebAppBrowserEnv", "kwargs": {"web_app_profile": {"preset_key": "generic_web_app", "app_name": "Kho vận ERP"}}}],
                    "agents": [{"agent_id": 3, "kwargs": {"id": 3, "profile": {"agent_id": 3, "full_name": "NV Kho", "role_code": "BQL_STAFF", "role_title": "Thủ kho", "group_type": "BQL", "software_access_enabled": True}}}],
                }
            ),
            encoding="utf-8",
        )
        tl = build_agent_timeline(
            run_dir=run_dir,
            persona={"agent_id": 3, "full_name": "NV Kho", "role_code": "BQL_STAFF", "group_type": "BQL", "software_access_enabled": True},
        )
        assert tl["web_app_name"] == "Kho vận ERP"
        assert tl["support_threads"] and tl["support_threads"][0]["feedback_rated"] is True

        comp = evaluate_run_competency(run_dir=run_dir, bypass_cache=True)
        row3 = [r for r in comp["agents"] if r["agent_id"] == 3][0]
        assert row3["activity"]["atlas_asks_total"] == 1
        assert row3["activity"]["atlas_ratings_count"] == 1
    finally:
        server.shutdown()


def test_l1_p2_05_zero_demego_leakage_todo_seed_resident_acl_and_backup(tmp_path: Path, monkeypatch):
    """Verify Zero-Demego leakage in generic projects, TODO.json seeding, Resident Web ACL, and Backup/Restore."""
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")
    monkeypatch.setenv("URBAN_SIM_ALLOW_LOCAL_URLS", "1")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_KEY", "sk-test-env")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_BASE", "https://api.openai.com/v1")

    rules = build_urban_sim_base_rules(
        project_name="Kho vận ERP",
        web_app_profile=WebAppProfile(
            preset_key="generic_web_app",
            app_name="ERP Kho Vận",
            default_url="https://erp.example.com",
        ),
        has_support_channel=True,
        support_channel_label="Trợ lý Kho Vận",
        is_demego_pilot=False,
    )
    for forbidden in ("demego", "qltn", "mulberrylane", "thần nông"):
        assert forbidden not in rules.lower()

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        proj_res = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "erp-zero-demego",
                "name": "ERP Zero Demego",
                "web_app_preset": "generic_web_app",
                "default_portal_url": "https://erp.example.com",
                "seed_mulberrylane_template": False,
            },
        )
        assert proj_res.status_code == 200
        pid = proj_res.json()["project"]["id"]

        # Resident ACL strips both canonical and legacy Web App skill IDs on API create/update and disables on compile
        for idx_r, blocked_skill in enumerate(sorted(WEB_APP_SKILL_IDS), start=9):
            res_acl = client.post(
                f"/api/v1/urban-sim/projects/{pid}/personas",
                json={
                    "agent_id": idx_r,
                    "slug": f"res_acl_{idx_r}",
                    "full_name": f"Cư dân Test ACL {idx_r}",
                    "role_code": "RESIDENT",
                    "role_title": "Khách hàng",
                    "group_type": "RESIDENT",
                    "software_access_enabled": True,
                    "default_activated_skill_ids": [blocked_skill],
                },
            )
            assert res_acl.status_code == 200
            p_created = res_acl.json()["persona"]
            assert p_created["software_access_enabled"] is False
            assert p_created["default_activated_skill_ids"] == []
            assert is_web_app_skill(blocked_skill)

        # Create valid operator persona with initial_tasks & test TODO.json seeding
        op_res = client.post(
            f"/api/v1/urban-sim/projects/{pid}/personas",
            json={
                "agent_id": 1,
                "slug": "op_1",
                "full_name": "NV Kho 1",
                "role_code": "BQL_STAFF",
                "role_title": "Thủ kho",
                "group_type": "BQL",
                "software_access_enabled": True,
                "login_username": "op1",
                "login_password": "pw1",
                "initial_tasks": ["Kiểm tra phiếu nhập số 01", "Đối chiếu tồn kho A2"],
                "default_activated_skill_ids": [LEGACY_BQL_SKILL_ID],
            },
        )
        assert op_res.status_code == 200

        # Project with no_web_app backup/restore keeps empty default_portal_url (never forced to Demego)
        nw_res = client.post(
            "/api/v1/urban-sim/projects",
            json={
                "slug": "community-noweb",
                "name": "Khảo sát Xã hội",
                "web_app_preset": "no_web_app",
                "default_portal_url": "",
                "seed_mulberrylane_template": False,
            },
        )
        assert nw_res.status_code == 200

    engine = get_engine(tmp_path)
    with Session(engine) as sess:
        proj = sess.get(UrbanSimProject, pid)
        personas = list(sess.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == pid)).all())
        atlas = sess.get(UrbanSimAtlasConfig, pid)
        zones = list(sess.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == pid)).all())
        run_dir = tmp_path / "runs" / "erp_compile"
        bundle = compile_run_from_db(
            project=proj,
            personas=personas,
            atlas=atlas,
            zones=zones,
            run_dir=run_dir,
            workspace_root=tmp_path,
        )

    from agentsociety2.agent.person import PersonAgent
    from agentsociety2.skills.experiment.models import split_agent_kwargs
    from agentsociety2.society.cli import _guard_fresh_run

    init_cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
    op_cfg = next(a for a in init_cfg["agents"] if a["kwargs"]["id"] == 1)
    assert CANONICAL_WEB_APP_SKILL_ID in op_cfg["kwargs"]["default_activated_skill_ids"]
    res_cfg = next(a for a in init_cfg["agents"] if a["kwargs"]["id"] == 9)
    assert CANONICAL_WEB_APP_SKILL_ID not in res_cfg["kwargs"]["default_activated_skill_ids"]
    assert CANONICAL_WEB_APP_SKILL_ID in res_cfg["kwargs"]["disabled_skill_ids"]
    assert LEGACY_BQL_SKILL_ID in res_cfg["kwargs"]["disabled_skill_ids"]

    # compile_run_from_db must NOT pre-create run_dir/agents/ (which trips _guard_fresh_run);
    # instead initial_todos travels via kwargs -> split_agent_kwargs -> PersonAgent.create().
    assert not (run_dir / "agents").exists()
    _guard_fresh_run(run_dir, resume=False, overwrite=False)
    initial_todos = op_cfg["kwargs"].get("initial_todos") or []
    assert any(
        "Kiểm tra phiếu nhập số 01" in t.get("title", "") and t.get("created_by") == "seed"
        for t in initial_todos
    )
    op_profile, op_runtime_cfg = split_agent_kwargs(1, op_cfg["kwargs"])
    assert "initial_todos" in op_runtime_cfg
    PersonAgent.create(run_dir / "agents" / "agent_0001", op_profile, op_runtime_cfg)
    todo_file = run_dir / "agents" / "agent_0001" / "TODO.json"
    assert todo_file.is_file()
    todo_items = json.loads(todo_file.read_text(encoding="utf-8"))["todos"]
    assert any(
        "Kiểm tra phiếu nhập số 01" in t.get("title", "")
        and t.get("status") == "pending"
        and t.get("created_by") == "seed"
        for t in todo_items
    )

    # Experiments Lab: web_app_enabled=False permits parallel admission even when disable_portal_env=False
    adm = evaluate_batch_admission(
        connectors=[],
        atlas=None,
        software_ids=[1, 2],
        requested_parallel_k=2,
        disable_portal_env=False,
        web_app_enabled=False,
    )
    assert adm["portal_isolation_ok"] is True

    # Backup & Restore preserves web_app_profile_json & empty URL on community-noweb
    zip_bytes, _ = export_backup_zip(
        tmp_path,
        scopes=["urban_sim_projects"],
        include_secrets=False,
    )
    restore_ws = tmp_path / "restore_ws"
    restore_ws.mkdir()
    execute_restore(
        restore_ws,
        zip_bytes=zip_bytes,
        selected_scopes=["urban_sim_projects"],
        create_pre_restore_snapshot=False,
    )
    eng2 = get_engine(restore_ws)
    with Session(eng2) as sess2:
        restored_nw = sess2.exec(select(UrbanSimProject).where(UrbanSimProject.slug == "community-noweb")).first()
        assert restored_nw is not None
        assert restored_nw.default_portal_url == ""
        prof_nw = json.loads(restored_nw.web_app_profile_json)
        assert prof_nw["preset_key"] == "no_web_app"
        assert prof_nw["enabled"] is False
