#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

function getArg(flag, fallback) {
  const idx = process.argv.indexOf(flag);
  if (idx !== -1 && idx + 1 < process.argv.length) return process.argv[idx + 1];
  return fallback;
}

const phase = getArg('--phase', 'before');
if (phase !== 'before' && phase !== 'after') {
  console.error(`Invalid --phase: ${phase} (expected before|after)`);
  process.exit(2);
}

const artRoot = path.join(__dirname, 'artifacts', phase);
const logsDir = path.join(artRoot, 'logs');
const payloadsDir = path.join(artRoot, 'payloads');
const screenshotsDir = path.join(artRoot, 'screenshots');
fs.mkdirSync(logsDir, { recursive: true });
fs.mkdirSync(payloadsDir, { recursive: true });
fs.mkdirSync(screenshotsDir, { recursive: true });

const pyScript = `
import http.server
import json
import os
import shutil
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
import yaml
from sqlmodel import Session, select

PHASE = ${JSON.stringify(phase)}
WS_ROOT = Path("/workspace")
RUN_DIR = Path(f"/tmp/issue_repro_run9_{PHASE}")
SHOT_PATH = f"/tmp/issue_repro_shot_{PHASE}.png"

if RUN_DIR.exists():
    shutil.rmtree(RUN_DIR)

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
        tool_names = [
            ((t.get("function") or {}).get("name") or "")
            for t in tools
            if isinstance(t, dict)
        ]
        if "finish" in tool_names:
            msg = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_mock_finish_1",
                        "type": "function",
                        "function": {
                            "name": "finish",
                            "arguments": json.dumps({"status": "success", "summary": "Completed mock check."}),
                        },
                    }
                ],
            }
            finish_reason = "tool_calls"
        else:
            msg = {"role": "assistant", "content": "OK"}
            finish_reason = "stop"
        resp = {
            "id": "chatcmpl-repro-mock",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "gpt-4o-mini"),
            "choices": [{"index": 0, "message": msg, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        data = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

class ThreadedTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

srv = ThreadedTCPServer(("127.0.0.1", 0), MockOpenAIHandler)
srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
srv_thread.start()
mock_port = srv.server_address[1]

# Read-only capture of existing Run #9 in SQLite & output.log
con = sqlite3.connect("file:/workspace/.agentsociety/urban_sim.db?mode=ro", uri=True)
con.row_factory = sqlite3.Row
run9_row = dict(con.execute("SELECT id, project_id, run_number, status, step_count, total_steps, error_message, total_tokens FROM urban_sim_runs WHERE id='urbrun_009_09a20d'").fetchone() or {})
con.close()
run9_log_path = Path("/workspace/urban_sim_runs/mulberrylane/urbrun_009_09a20d/output.log")
run9_output_log = run9_log_path.read_text(encoding="utf-8", errors="replace") if run9_log_path.is_file() else ""

# Compile test run using real mulberrylane project & personas (read-only from DB)
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimCheckpoint,
    UrbanSimConnector,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimZone,
    get_engine,
)

engine = get_engine(WS_ROOT)
with Session(engine) as sess:
    proj = sess.get(UrbanSimProject, "proj_5737687c333e")
    assert proj is not None, "Missing mulberrylane project in DB"
    proj_copy = UrbanSimProject.model_validate(proj.model_dump())
    proj_copy.pilot_mode = True
    personas = list(sess.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id, UrbanSimPersona.agent_id.in_([1, 2]))).all())
    personas_copy = [UrbanSimPersona.model_validate({**p.model_dump(), "is_active": True, "is_pilot_member": True}) for p in personas]
    atlas = sess.get(UrbanSimAtlasConfig, proj.id)
    zones = list(sess.exec(select(UrbanSimZone).where(UrbanSimZone.project_id == proj.id)).all())
    checkpoints = list(sess.exec(select(UrbanSimCheckpoint).where(UrbanSimCheckpoint.project_id == proj.id)).all())
    connectors = list(sess.exec(select(UrbanSimConnector).where(UrbanSimConnector.project_id == proj.id)).all())

bundle = compile_run_from_db(
    project=proj_copy,
    personas=personas_copy,
    atlas=atlas,
    zones=zones,
    checkpoints=checkpoints,
    connectors=connectors,
    run_seed=42,
    disable_portal_env=True,
    run_dir=RUN_DIR,
    workspace_root=WS_ROOT,
)

# Minimal 1-tick steps.yaml to test startup guard cleanly without extra questionnaire overhead
steps_payload = {"start_t": proj_copy.start_time_iso, "steps": [{"type": "run", "num_steps": 1, "tick": 600}]}
bundle.steps_path.write_text(yaml.safe_dump(steps_payload, sort_keys=False, allow_unicode=True), encoding="utf-8")

agents_dir_exists_after_compile = (RUN_DIR / "agents").exists()
todo_pre_created_after_compile = (RUN_DIR / "agents" / "agent_0001" / "TODO.json").exists()
init_cfg = json.loads(bundle.config_path.read_text(encoding="utf-8"))
agent1_kw = next((a.get("kwargs") or {} for a in init_cfg.get("agents", []) if int(a.get("agent_id", -1)) == 1), {})
init_cfg_has_initial_todos = isinstance(agent1_kw.get("initial_todos"), list) and len(agent1_kw.get("initial_todos")) > 0

env = dict(os.environ)
env["AGENTSOCIETY_LLM_API_BASE"] = f"http://127.0.0.1:{mock_port}/v1"
env["AGENTSOCIETY_LLM_API_KEY"] = "sk-repro-local"
env["AGENTSOCIETY_LLM_MODEL"] = "gpt-4o-mini"
env["MEM0_TELEMETRY"] = "False"
env["ANONYMIZED_TELEMETRY"] = "False"
env["WORKSPACE_PATH"] = str(WS_ROOT)

proc = subprocess.run(
    [
        sys.executable,
        "-m",
        "agentsociety2.society.cli",
        "--config", str(bundle.config_path),
        "--steps", str(bundle.steps_path),
        "--run-dir", str(RUN_DIR),
        "--experiment-id", f"repro_run9_{PHASE}",
        "--log-level", "INFO",
        "--log-file", str(RUN_DIR / "output.log"),
    ],
    cwd=str(WS_ROOT),
    env=env,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=180,
)

repro_output_log = (RUN_DIR / "output.log").read_text(encoding="utf-8", errors="replace") if (RUN_DIR / "output.log").is_file() else ""
pid_json = json.loads((RUN_DIR / "pid.json").read_text(encoding="utf-8")) if (RUN_DIR / "pid.json").is_file() else {}
society_exists = (RUN_DIR / "SOCIETY.json").is_file()
todo1_path = RUN_DIR / "agents" / "agent_0001" / "TODO.json"
todo1_data = json.loads(todo1_path.read_text(encoding="utf-8")) if todo1_path.is_file() else {}
seeded_todos = [t for t in (todo1_data.get("todos") or []) if isinstance(t, dict) and t.get("created_by") == "seed"]

# Capture live UI screenshot of MulberryLane runs page via local forwarder 127.0.0.1:15173 -> gateway:5173
import asyncio, socket
from playwright.async_api import async_playwright

def start_tcp_forwarder(local_port: int, target_host: str, target_port: int, stop_ev: threading.Event):
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv_sock.bind(("127.0.0.1", local_port))
    srv_sock.listen(32)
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

async def snap_ui():
    stop_ev = threading.Event()
    th = start_tcp_forwarder(15174, "gateway", 5173, stop_ev)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.goto("http://127.0.0.1:15174/urban-sim/proj_5737687c333e", wait_until="networkidle", timeout=30000)
            await page.wait_for_timeout(1000)
            await page.screenshot(path=SHOT_PATH, full_page=False)
            await browser.close()
    finally:
        stop_ev.set()
        th.join(timeout=2.0)

try:
    asyncio.run(snap_ui())
    shot_ok = Path(SHOT_PATH).is_file()
except Exception as exc:
    shot_ok = False
    print("PLAYWRIGHT_SHOT_ERR:", exc, file=sys.stderr)

if RUN_DIR.exists():
    shutil.rmtree(RUN_DIR, ignore_errors=True)
srv.shutdown()

assertions = {
    "NO_PRE_CREATED_AGENTS_DIR": (not agents_dir_exists_after_compile) and init_cfg_has_initial_todos,
    "CLI_EXIT_ZERO": (proc.returncode == 0) and ("run_dir already contains previous run artifacts" not in (proc.stderr or "")),
    "SOCIETY_AND_SEEDED_TODO_CREATED": society_exists and (pid_json.get("status") in ("completed", "completed_with_errors")) and len(seeded_todos) > 0,
}

out = {
    "phase": PHASE,
    "run9_db_snapshot": run9_row,
    "run9_output_log": run9_output_log,
    "after_compile": {
        "agents_dir_exists": agents_dir_exists_after_compile,
        "todo_pre_created": todo_pre_created_after_compile,
        "init_cfg_has_initial_todos": init_cfg_has_initial_todos,
    },
    "cli_execution": {
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "output_log": repro_output_log,
        "pid_json": pid_json,
        "society_exists": society_exists,
        "seeded_todos_count": len(seeded_todos),
    },
    "assertions": assertions,
    "all_passed": all(assertions.values()),
    "shot_ok": shot_ok,
    "shot_container_path": SHOT_PATH,
}
print(json.dumps(out, ensure_ascii=False))
`;

const res = spawnSync('docker', ['exec', '-i', 'agentsociety-backend-1', 'python', '-'], {
  input: pyScript,
  encoding: 'utf-8',
  maxBuffer: 20 * 1024 * 1024,
});

if (res.status !== 0 && !res.stdout) {
  console.error('Docker python runner failed:', res.stderr);
  process.exit(2);
}

let parsed;
try {
  const lines = res.stdout.trim().split(/\r?\n/);
  parsed = JSON.parse(lines[lines.length - 1]);
} catch (err) {
  console.error('Failed to parse JSON output from backend runner:', err, '\nSTDOUT:\n', res.stdout, '\nSTDERR:\n', res.stderr);
  process.exit(2);
}

fs.writeFileSync(
  path.join(payloadsDir, 'repro-result.json'),
  JSON.stringify(parsed, null, 2),
  'utf-8',
);

const logContent = [
  `=== PHASE: ${phase} ===`,
  `=== RUN9 DB SNAPSHOT ===`,
  JSON.stringify(parsed.run9_db_snapshot, null, 2),
  `=== RUN9 OUTPUT.LOG ===`,
  parsed.run9_output_log,
  `=== REPRO CLI RETURNCODE: ${parsed.cli_execution.returncode} ===`,
  `=== REPRO CLI STDERR ===`,
  parsed.cli_execution.stderr,
  `=== REPRO CLI OUTPUT.LOG ===`,
  parsed.cli_execution.output_log,
  `=== ASSERTIONS ===`,
  JSON.stringify(parsed.assertions, null, 2),
].join('\n');

fs.writeFileSync(path.join(logsDir, 'cli-execution.log'), logContent, 'utf-8');

if (parsed.shot_ok && parsed.shot_container_path) {
  const hostShot = path.join(screenshotsDir, `urban-sim-runs-${phase}.png`);
  spawnSync('docker', ['cp', `agentsociety-backend-1:${parsed.shot_container_path}`, hostShot], { stdio: 'inherit' });
  spawnSync('docker', ['exec', 'agentsociety-backend-1', 'rm', '-f', parsed.shot_container_path]);
}

console.log(`REPRO[${phase}] all_passed=${parsed.all_passed}`, JSON.stringify(parsed.assertions));
process.exit(parsed.all_passed ? 0 : 1);
