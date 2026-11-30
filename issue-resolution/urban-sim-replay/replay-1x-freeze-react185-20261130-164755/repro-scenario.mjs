import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);
const phaseIdx = args.indexOf("--phase");
const phase = phaseIdx >= 0 && args[phaseIdx + 1] ? args[phaseIdx + 1] : "before";
if (!["before", "after"].includes(phase)) {
  console.error("Invalid --phase, expected before|after");
  process.exit(2);
}

const runDir = path.resolve(import.meta.dirname);
const envPath = path.join(runDir, "issue.env");
const envMap = {};
if (fs.existsSync(envPath)) {
  for (const line of fs.readFileSync(envPath, "utf8").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const eq = trimmed.indexOf("=");
    if (eq > 0) envMap[trimmed.slice(0, eq).trim()] = trimmed.slice(eq + 1).trim();
  }
}

const projectId = envMap.PROJECT_ID || "proj_5737687c333e";
const runId = envMap.RUN_ID || "urbrun_021_1b4efa";
const internalUrl = envMap.INTERNAL_GATEWAY_URL || "http://gateway:5173";
const backendContainer = envMap.BACKEND_CONTAINER || "agentsociety-backend-1";
const gatewayContainer = envMap.GATEWAY_CONTAINER || "agentsociety-gateway-1";

const artDir = path.join(runDir, "artifacts", phase);
const shotDir = path.join(artDir, "screenshots");
const payloadDir = path.join(artDir, "payloads");
const logDir = path.join(artDir, "logs");
fs.mkdirSync(shotDir, { recursive: true });
fs.mkdirSync(payloadDir, { recursive: true });
fs.mkdirSync(logDir, { recursive: true });

const pyScript = `
import json
from playwright.sync_api import sync_playwright

URL = "${internalUrl}/urban-sim/${projectId}/runs/${runId}/monitor?tab=replay"
report = {
    "url": URL,
    "phase": "${phase}",
    "page_errors": [],
    "console_errors": [],
    "samples_after_slider": [],
    "samples_after_replay": [],
    "reached_end": False,
    "replay_restart_ok": False,
    "freeze_detected": False,
    "passed": False,
    "failure_reasons": [],
}

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: report["page_errors"].append(str(e)))
    page.on("console", lambda m: report["console_errors"].append(m.text) if m.type == "error" else None)

    page.goto(URL, wait_until="networkidle", timeout=45000)
    rp = page.locator('[data-testid="run-cinema-replay-player"]')
    rp.wait_for(state="visible", timeout=20000)

    btn = rp.locator('[data-testid="replay-play-pause-btn"]')
    clk = rp.locator('[data-testid="replay-clock-display"]')

    # 1. Select exact "1x" speed (avoid selecting "0.1x")
    rp.locator('[data-testid="replay-speed-select"]').click()
    page.locator('.ant-select-item-option').filter(has_text="1x").nth(1).click()
    page.wait_for_timeout(200)
    report["selected_speed"] = rp.locator('[data-testid="replay-speed-select"]').inner_text().strip()

    # 2. Scrub/click Slider around 40% (~08:08) leaving pointer/tooltip active just like a real user
    slider = rp.locator('.ant-slider')
    box = slider.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.4, box["y"] + box["height"] / 2)
    page.wait_for_timeout(250)
    report["clock_after_slider_click"] = clk.inner_text().strip()

    # 3. Click Play and monitor continuously up to 15s (30 x 500ms) -> passes well beyond 50 rAF frames
    btn.click()
    stagnant_streak = 0
    prev_clk = ""
    for i in range(30):
        page.wait_for_timeout(500)
        cur_clk = clk.inner_text().strip()
        cur_btn = btn.inner_text().strip()
        report["samples_after_slider"].append({
            "t_sec": round((i + 1) * 0.5, 1),
            "clock": cur_clk,
            "btn": cur_btn,
        })
        if cur_btn == "Phát lại" or cur_clk.startswith("08:20:00"):
            report["reached_end"] = True
            break
        if cur_clk == prev_clk and cur_btn == "Tạm dừng":
            stagnant_streak += 1
            if stagnant_streak >= 3:
                report["freeze_detected"] = True
        else:
            stagnant_streak = 0
        prev_clk = cur_clk

    # Capture screenshot right at freeze or completion state
    page.screenshot(path="/tmp/repro_replay_1x_state.png", full_page=False)

    # 4. If reached end cleanly, click "Phát lại" and verify continuous playback past 08:03:00
    if report["reached_end"] and len(report["page_errors"]) == 0:
        btn.click()
        for j in range(10):
            page.wait_for_timeout(500)
            c2 = clk.inner_text().strip()
            b2 = btn.inner_text().strip()
            report["samples_after_replay"].append({
                "t_sec": round((j + 1) * 0.5, 1),
                "clock": c2,
                "btn": b2,
            })
        last_c2 = report["samples_after_replay"][-1]["clock"]
        if not last_c2.startswith("08:00:") and not last_c2.startswith("08:01:"):
            report["replay_restart_ok"] = True

    ctx.close()
    browser.close()

# Healthy Oracle Assertions
if report["page_errors"]:
    report["failure_reasons"].append(f"Uncaught page errors ({len(report['page_errors'])})")
if report["console_errors"]:
    report["failure_reasons"].append(f"Console errors ({len(report['console_errors'])})")
if report["freeze_detected"]:
    report["failure_reasons"].append("Playback froze mid-run while button remained 'Tạm dừng'")
if not report["reached_end"]:
    report["failure_reasons"].append("1x playback did not reach end (08:20:00 / 'Phát lại')")
if not report["replay_restart_ok"]:
    report["failure_reasons"].append("Restart via 'Phát lại' at 1x failed to advance continuously")

report["passed"] = len(report["failure_reasons"]) == 0
print(json.dumps(report, indent=2, ensure_ascii=False))
`;

const execRes = spawnSync(
  "docker",
  ["exec", "-i", backendContainer, "python", "-"],
  { input: pyScript, encoding: "utf8", maxBuffer: 10 * 1024 * 1024 }
);

if (execRes.status !== 0) {
  console.error("Docker Playwright invocation error:", execRes.stderr || execRes.stdout);
  process.exit(1);
}

const tracePath = path.join(payloadDir, "repro-trace.json");
fs.writeFileSync(tracePath, execRes.stdout, "utf8");

spawnSync("docker", [
  "cp",
  `${backendContainer}:/tmp/repro_replay_1x_state.png`,
  path.join(shotDir, "replay-1x-state.png"),
]);

const gwLogs = spawnSync("docker", ["logs", "--tail", "30", gatewayContainer], { encoding: "utf8" });
const beLogs = spawnSync("docker", ["logs", "--tail", "30", backendContainer], { encoding: "utf8" });
fs.writeFileSync(
  path.join(logDir, "gateway-backend-logs.txt"),
  `=== GATEWAY LOGS ===\n${gwLogs.stdout}\n${gwLogs.stderr}\n\n=== BACKEND LOGS ===\n${beLogs.stdout}\n${beLogs.stderr}\n`,
  "utf8"
);

const parsed = JSON.parse(execRes.stdout);
console.log(JSON.stringify({
  phase,
  passed: parsed.passed,
  reached_end: parsed.reached_end,
  freeze_detected: parsed.freeze_detected,
  replay_restart_ok: parsed.replay_restart_ok,
  page_errors: parsed.page_errors,
  failure_reasons: parsed.failure_reasons,
  last_sample: parsed.samples_after_slider[parsed.samples_after_slider.length - 1] || null,
}, null, 2));

process.exit(parsed.passed ? 0 : 1);
