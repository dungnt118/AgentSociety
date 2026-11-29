#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const beforeShotsDir = path.join(__dirname, 'artifacts', 'before', 'screenshots');
const artRoot = path.join(__dirname, 'artifacts', 'after');
const logsDir = path.join(artRoot, 'logs');
const payloadsDir = path.join(artRoot, 'payloads');
const screenshotsDir = path.join(artRoot, 'screenshots');
fs.mkdirSync(beforeShotsDir, { recursive: true });
fs.mkdirSync(logsDir, { recursive: true });
fs.mkdirSync(payloadsDir, { recursive: true });
fs.mkdirSync(screenshotsDir, { recursive: true });

const pyScript = `
import asyncio
import http.server
import json
import shutil
import socket
import socketserver
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from playwright.async_api import async_playwright

SHOT_BEFORE_PATH = "/tmp/run9_failed_before.png"
SHOT_MONITOR_PATH = "/tmp/human_like_run9_after.png"
SHOT_HISTORY_PATH = "/tmp/human_like_history_after.png"
WS_ROOT = Path("/workspace")
DB_PATH = "/workspace/.agentsociety/urban_sim.db"
LOCAL_PORT = 15175
BASE_URL = f"http://127.0.0.1:{LOCAL_PORT}"

def _cleanup_temp_records(pid_list=None, llm_id_list=None):
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    with con:
        stale_pids = [
            r[0] for r in con.execute("SELECT id FROM urban_sim_projects WHERE slug LIKE 'hl-run9-verify-%'").fetchall()
        ]
        all_pids = sorted(set((pid_list or []) + stale_pids) - {"proj_5737687c333e"})
        for pid in all_pids:
            con.execute("DELETE FROM urban_sim_runs WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_personas WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_zones WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_checkpoints WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_connectors WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_event_templates WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_event_schedules WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_experiment_batches WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_atlas_configs WHERE project_id = ?", (pid,))
            con.execute("DELETE FROM urban_sim_projects WHERE id = ?", (pid,))
        stale_llms = [
            r[0] for r in con.execute("SELECT id FROM platform_llm_configs WHERE name LIKE '__temp_hl_mock_%'").fetchall()
        ]
        all_llms = sorted(set((llm_id_list or []) + stale_llms))
        for lid in all_llms:
            con.execute("DELETE FROM platform_llm_configs WHERE id = ?", (lid,))
    con.close()

def _http_json(method: str, path_or_url: str, body=None):
    url = path_or_url if path_or_url.startswith("http") else f"{BASE_URL}{path_or_url}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "Origin": BASE_URL}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            payload = {"raw": raw.decode("utf-8", errors="replace")}
        return exc.code, payload

class MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        tools = body.get("tools") or []
        tool_names = [((t.get("function") or {}).get("name") or "") for t in tools if isinstance(t, dict)]
        if "finish" in tool_names:
            msg = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_hl_finish_1",
                        "type": "function",
                        "function": {
                            "name": "finish",
                            "arguments": json.dumps(
                                {
                                    "status": "success",
                                    "summary": "Hoan thanh kiem tra dau ca va ghi nhan bao cao.",
                                    "memories": ["Da kiem tra trang thai he thong va ghi nhan dau ca."],
                                },
                                ensure_ascii=False,
                            ),
                        },
                    }
                ],
            }
            finish_reason = "tool_calls"
        else:
            msg = {"role": "assistant", "content": "OK"}
            finish_reason = "stop"
        resp = {
            "id": "chatcmpl-hl-mock",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "gpt-4o-mini"),
            "choices": [{"index": 0, "message": msg, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
        }
        data = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

class ThreadedTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

def start_tcp_forwarder(local_port: int, target_host: str, target_port: int, stop_ev: threading.Event):
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv_sock.bind(("127.0.0.1", local_port))
    srv_sock.listen(64)
    srv_sock.settimeout(0.5)
    def pipe(src, dst):
        try:
            while not stop_ev.is_set():
                chunk = src.recv(65536)
                if not chunk:
                    break
                dst.sendall(chunk)
        except Exception:
            pass
        finally:
            try: src.close()
            except Exception: pass
            try: dst.close()
            except Exception: pass
    def accept_loop():
        while not stop_ev.is_set():
            try:
                client, _ = srv_sock.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            try:
                upstream = socket.create_connection((target_host, target_port), timeout=5.0)
                threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
                threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()
            except Exception:
                client.close()
        srv_sock.close()
    th = threading.Thread(target=accept_loop, daemon=True)
    th.start()
    return th

async def select_project(page, label_substr: str, expected_pid: str):
    sel = page.locator(".ant-select").filter(has=page.locator('[aria-label="Chọn dự án mô phỏng"]')).first
    await sel.wait_for(state="visible", timeout=15000)
    await sel.click()
    opt = page.locator(".ant-select-item-option").filter(has_text=label_substr).first
    await opt.wait_for(state="visible", timeout=10000)
    async with page.expect_response(lambda r: f"/projects/{expected_pid}/preflight" in r.url and r.status == 200, timeout=15000):
        await opt.click()
    await page.wait_for_timeout(400)

async def run_test():
    # Clean any stale leftover hl-run9-verify-* records before starting
    _cleanup_temp_records()
    for p_old in (WS_ROOT / "urban_sim_runs").glob("hl-run9-verify-*"):
        shutil.rmtree(p_old, ignore_errors=True)

    mock_srv = ThreadedTCPServer(("127.0.0.1", 0), MockOpenAIHandler)
    threading.Thread(target=mock_srv.serve_forever, daemon=True).start()
    mock_port = mock_srv.server_address[1]

    stop_ev = threading.Event()
    fwd_thread = start_tcp_forwarder(LOCAL_PORT, "gateway", 5173, stop_ev)
    await asyncio.sleep(0.3)

    temp_llm_id = None
    temp_pid = None
    temp_slug = f"hl-run9-verify-{int(time.time())}"
    temp_run_id = None
    console_errors = []
    page_errors = []
    http_errors = []

    try:
        # 1. Create temporary mock LLM config via backend HTTP API
        st_l, llm_res = _http_json(
            "POST",
            "/api/llm-configs",
            {
                "name": f"__temp_hl_mock_{int(time.time())}",
                "description": "Temporary local mock LLM for Run #9 issue verification",
                "config": [
                    {
                        "provider": "openai",
                        "model": "gpt-4o-mini",
                        "coder_model": "gpt-4o-mini",
                        "base_url": f"http://127.0.0.1:{mock_port}/v1",
                        "api_key": "sk-hl-local-mock",
                        "thinking": "off",
                        "reasoning_effort": "none",
                        "api_type": "openai",
                    }
                ],
            },
        )
        assert st_l == 200, f"Create LLM config failed: {st_l} {llm_res}"
        temp_llm_id = llm_res["data"]["id"]

        # 2. Create temp project (no_web_app, num_steps=1) + 1 zone + 1 persona with initial_tasks
        proj_label = "Kiểm chứng Khởi động Run (No Web App)"
        st, p_res = _http_json(
            "POST",
            "/api/v1/urban-sim/projects",
            {
                "slug": temp_slug,
                "name": proj_label,
                "web_app_preset": "no_web_app",
                "default_portal_url": "",
                "num_steps": 1,
                "pilot_mode": False,
                "enable_competency_prepost_quiz": False,
                "enable_sociological_debrief": False,
                "llm_config_id": temp_llm_id,
                "seed_mulberrylane_template": False,
            },
        )
        assert st == 200, f"Create project failed: {st} {p_res}"
        temp_pid = p_res["project"]["id"]

        st_z, z_res = _http_json(
            "POST",
            f"/api/v1/urban-sim/projects/{temp_pid}/zones",
            {"zone_key": "OPS_CENTER", "name": "Trung tâm Điều hành", "zone_type": "OFFICE"},
        )
        assert st_z == 200, f"Create zone failed: {st_z} {z_res}"

        st_a, a_res = _http_json(
            "POST",
            f"/api/v1/urban-sim/projects/{temp_pid}/personas",
            {
                "agent_id": 1,
                "slug": "ops_lead_1",
                "full_name": "NV Điều hành 1",
                "role_code": "BQL_STAFF",
                "role_title": "Điều hành viên",
                "group_type": "BQL",
                "home_zone": "OPS_CENTER",
                "software_access_enabled": False,
                "initial_tasks": ["Kiểm tra khởi động hệ thống", "Ghi nhận báo cáo đầu ca"],
            },
        )
        assert st_a == 200, f"Create persona failed: {st_a} {a_res}"

        # 3. Real Browser Human-Like flow on /urban-sim
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(viewport={"width": 1440, "height": 900})
            page = await context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: http_errors.append(f"{r.status} {r.url}") if r.status >= 400 and temp_pid in r.url else None)

            # 3a. Open /urban-sim showing MulberryLane & capture Run #9 FAILED history card
            await page.goto(f"{BASE_URL}/urban-sim", wait_until="networkidle", timeout=30000)
            history_card = page.locator(".ant-card").filter(has_text="Lịch sử các lần chạy").first
            await history_card.wait_for(state="visible", timeout=15000)
            await history_card.scroll_into_view_if_needed()
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_BEFORE_PATH, full_page=False)

            # 3b. Select temp project from project selector -> click "Bắt đầu Run mới (Start)"
            await page.evaluate("window.scrollTo(0, 0)")
            await select_project(page, proj_label, temp_pid)
            start_btn = page.get_by_role("button", name="Bắt đầu Run mới (Start)")
            await start_btn.wait_for(state="visible", timeout=15000)
            await start_btn.scroll_into_view_if_needed()
            for _ in range(30):
                if not await start_btn.is_disabled():
                    break
                await page.wait_for_timeout(300)
            assert not await start_btn.is_disabled(), "Start Run button stayed disabled!"
            async with page.expect_response(lambda r: f"/projects/{temp_pid}/runs/start" in r.url, timeout=15000) as start_resp_info:
                await start_btn.click()
            start_resp = await start_resp_info.value
            start_body = await start_resp.text()
            assert start_resp.status == 200, f"POST /runs/start returned {start_resp.status}: {start_body}"

            # 3c. Poll API until COMPLETED or FAILED
            run_row = None
            for _ in range(90):
                _, runs_res = _http_json("GET", f"/api/v1/urban-sim/projects/{temp_pid}/runs")
                runs_list = runs_res.get("items") or runs_res.get("runs") or []
                if runs_list:
                    run_row = runs_list[0]
                    temp_run_id = run_row["id"]
                    if run_row["status"] in ("COMPLETED", "COMPLETED_WITH_ERRORS", "FAILED"):
                        break
                await page.wait_for_timeout(1000)

            assert run_row is not None and run_row["status"] == "COMPLETED", f"Expected COMPLETED run, got: {run_row}"

            # 3d. Open Live Monitor, reload with F5 to confirm persistence, screenshot
            await page.goto(f"{BASE_URL}/urban-sim/{temp_pid}/runs/{temp_run_id}/monitor", wait_until="networkidle", timeout=30000)
            await page.reload(wait_until="networkidle", timeout=30000)
            await page.wait_for_timeout(1200)
            await page.screenshot(path=SHOT_MONITOR_PATH, full_page=False)

            # 3e. Return to /urban-sim, select temp project, scroll to history showing Run #1 COMPLETED 1 / 1 tick
            await page.goto(f"{BASE_URL}/urban-sim", wait_until="networkidle", timeout=30000)
            await select_project(page, proj_label, temp_pid)
            history_card2 = page.locator(".ant-card").filter(has_text="Lịch sử các lần chạy").first
            await history_card2.wait_for(state="visible", timeout=15000)
            await history_card2.scroll_into_view_if_needed()
            await page.wait_for_timeout(600)
            await page.screenshot(path=SHOT_HISTORY_PATH, full_page=False)
            await browser.close()

        # 4. Backstage DB + Disk Verification
        run_dir = WS_ROOT / "urban_sim_runs" / temp_slug / temp_run_id
        todo_path = run_dir / "agents" / "agent_0001" / "TODO.json"
        stderr_path = run_dir / "stderr.log"
        output_log_path = run_dir / "output.log"
        society_path = run_dir / "SOCIETY.json"
        todo_data = json.loads(todo_path.read_text(encoding="utf-8")) if todo_path.is_file() else {}
        seed_titles = [t.get("title") for t in (todo_data.get("todos") or []) if isinstance(t, dict) and t.get("created_by") == "seed"]
        stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.is_file() else ""
        output_text = output_log_path.read_text(encoding="utf-8", errors="replace") if output_log_path.is_file() else ""

        result = {
            "status": "PASS",
            "temp_pid": temp_pid,
            "temp_run_id": temp_run_id,
            "run_status": run_row["status"],
            "step_count": run_row["step_count"],
            "total_steps": run_row["total_steps"],
            "error_message": run_row.get("error_message"),
            "society_exists": society_path.is_file(),
            "todo_exists": todo_path.is_file(),
            "seed_titles": seed_titles,
            "stderr_len": len(stderr_text),
            "output_log_len": len(output_text),
            "stderr_tail": stderr_text[-1500:],
            "output_log_tail": output_text[-1500:],
            "console_errors": console_errors,
            "page_errors": page_errors,
            "http_errors": http_errors,
        }
        assert len(seed_titles) == 2, f"Expected 2 seed TODOs, got {seed_titles}"
        assert society_path.is_file()
        assert "run_dir already contains previous run artifacts" not in stderr_text
        assert not console_errors and not page_errors and not http_errors, f"UI errors: console={console_errors}, page={page_errors}, http={http_errors}"
        print(json.dumps(result, ensure_ascii=False))
    finally:
        try:
            _cleanup_temp_records(
                pid_list=[temp_pid] if temp_pid else [],
                llm_id_list=[temp_llm_id] if temp_llm_id else [],
            )
        except Exception as cleanup_exc:
            print("CLEANUP_ERR:", cleanup_exc)
        shutil.rmtree(WS_ROOT / "urban_sim_runs" / temp_slug, ignore_errors=True)
        stop_ev.set()
        fwd_thread.join(timeout=2.0)
        mock_srv.shutdown()

asyncio.run(run_test())
`;

const res = spawnSync('docker', ['exec', '-i', 'agentsociety-backend-1', 'python', '-'], {
  input: pyScript,
  encoding: 'utf-8',
  maxBuffer: 20 * 1024 * 1024,
});

if (res.status !== 0) {
  console.error('Human-like verification failed:', res.stderr, res.stdout);
  process.exit(1);
}

const lines = res.stdout.trim().split(/\r?\n/);
const parsed = JSON.parse(lines[lines.length - 1]);
fs.writeFileSync(path.join(payloadsDir, 'human-like-result.json'), JSON.stringify(parsed, null, 2), 'utf-8');
fs.writeFileSync(
  path.join(logsDir, 'human-like-backstage.log'),
  [
    `status=${parsed.status} run_status=${parsed.run_status} step=${parsed.step_count}/${parsed.total_steps}`,
    `seed_titles=${JSON.stringify(parsed.seed_titles)}`,
    `=== STDERR.LOG ===`,
    parsed.stderr_tail,
    `=== OUTPUT.LOG ===`,
    parsed.output_log_tail,
  ].join('\n'),
  'utf-8',
);

spawnSync('docker', ['cp', 'agentsociety-backend-1:/tmp/run9_failed_before.png', path.join(beforeShotsDir, 'run9-failed-history-before.png')], { stdio: 'inherit' });
spawnSync('docker', ['cp', 'agentsociety-backend-1:/tmp/human_like_run9_after.png', path.join(screenshotsDir, 'human-like-run-completed-after.png')], { stdio: 'inherit' });
spawnSync('docker', ['cp', 'agentsociety-backend-1:/tmp/human_like_history_after.png', path.join(screenshotsDir, 'human-like-history-after.png')], { stdio: 'inherit' });
spawnSync('docker', ['exec', 'agentsociety-backend-1', 'rm', '-f', '/tmp/run9_failed_before.png', '/tmp/human_like_run9_after.png', '/tmp/human_like_history_after.png']);

console.log('HUMAN_LIKE_PASS', JSON.stringify({ run_status: parsed.run_status, step_count: parsed.step_count, seed_titles: parsed.seed_titles }));
