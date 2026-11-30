import { fetchCustom } from "../../../components/fetch";
import type {
    PlaybackEventCue,
    RunPlaybackPayload,
} from "../../../services/urbanSimApi";
import {
    clampPct,
    EvaluatedPlaybackFrame,
    formatShortAgentName,
    ReplayPacingMode,
} from "./playbackEngine";
import { compileUrbanWorldScene, routePolylineThroughCorridors } from "./urbanWorldScene";

const FONT_FAMILY =
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', sans-serif";

const ZONE_PALETTE = [
    "#0ea5e9",
    "#6366f1",
    "#64748b",
    "#f59e0b",
    "#3b82f6",
    "#2563eb",
    "#8b5cf6",
    "#10b981",
    "#14b8a6",
    "#ec4899",
];

const MOVEMENT_STATUS_COLORS: Record<string, string> = {
    patrolling: "#fa8c16",
    working: "#1677ff",
    leisure: "#13c2c2",
    errand: "#2f54eb",
    visiting: "#eb2f96",
    evacuating: "#ff4d4f",
    trapped: "#cf1322",
    dwelling: "#52c41a",
    moving: "#722ed1",
    idle: "#8c8c8c",
};

export interface CanvasRenderOptions {
    speed: number;
    pacingMode: ReplayPacingMode;
    showPip: boolean;
    showCommArcs: boolean;
    showTrails: boolean;
    showCheckpoints: boolean;
    showZoneLabels: boolean;
    showAgentNames: boolean;
    followAgentId: number | null;
}

/**
 * Auth-safe & Origin-clean ImageBitmap LRU cache (FND-06).
 * Uses fetchCustom -> Blob -> createImageBitmap so Canvas2D is never tainted and respects Bearer auth.
 */
export class PlaybackImageCache {
    private maxEntries: number;
    private cache = new Map<string, ImageBitmap>();
    private inflight = new Map<string, Promise<ImageBitmap | null>>();

    constructor(maxEntries = 16) {
        this.maxEntries = Math.max(4, maxEntries);
    }

    getCached(url: string | null | undefined): ImageBitmap | null {
        if (!url) return null;
        const hit = this.cache.get(url);
        if (!hit) return null;
        this.cache.delete(url);
        this.cache.set(url, hit);
        return hit;
    }

    async load(url: string | null | undefined, signal?: AbortSignal): Promise<ImageBitmap | null> {
        if (!url || signal?.aborted) return null;
        const existing = this.getCached(url);
        if (existing) return existing;

        const running = this.inflight.get(url);
        if (running) return running;

        const task = (async () => {
            try {
                const res = await fetchCustom(url, signal ? { signal } : {});
                if (!res.ok) return null;
                const blob = await res.blob();
                if (signal?.aborted || blob.size <= 0) return null;
                const bmp = await createImageBitmap(blob);
                if (signal?.aborted) {
                    bmp.close();
                    return null;
                }
                this.cache.set(url, bmp);
                while (this.cache.size > this.maxEntries) {
                    const oldestKey = this.cache.keys().next().value;
                    if (!oldestKey) break;
                    const oldBmp = this.cache.get(oldestKey);
                    this.cache.delete(oldestKey);
                    try {
                        oldBmp?.close();
                    } catch {
                        // ignore closed bitmap error
                    }
                }
                return bmp;
            } catch {
                return null;
            } finally {
                this.inflight.delete(url);
            }
        })();

        this.inflight.set(url, task);
        return task;
    }

    dispose(): void {
        this.inflight.clear();
        for (const bmp of this.cache.values()) {
            try {
                bmp.close();
            } catch {
                // ignore
            }
        }
        this.cache.clear();
    }
}

/**
 * Safari < 15.4 compatible rounded rectangle path helper (FND-11).
 */
export function drawRoundedRect(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    r: number
): void {
    const radius = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.arcTo(x + w, y, x + w, y + radius, radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.arcTo(x + w, y + h, x + w - radius, y + h, radius);
    ctx.lineTo(x + radius, y + h);
    ctx.arcTo(x, y + h, x, y + h - radius, radius);
    ctx.lineTo(x, y + radius);
    ctx.arcTo(x, y, x + radius, y, radius);
    ctx.closePath();
}

function drawTruncatedText(
    ctx: CanvasRenderingContext2D,
    text: string,
    x: number,
    y: number,
    maxWidth: number
): void {
    if (!text) return;
    if (ctx.measureText(text).width <= maxWidth) {
        ctx.fillText(text, x, y);
        return;
    }
    let out = text;
    while (out.length > 2 && ctx.measureText(`${out}…`).width > maxWidth) {
        out = out.slice(0, -1);
    }
    ctx.fillText(`${out}…`, x, y);
}

function getStreamBadgeColor(stream: string, ok: boolean): string {
    const st = (stream || "").toUpperCase();
    if (st === "WORLD") return "#ef4444";
    if (st === "INCIDENT") return "#f97316";
    if (st === "WEB") return ok ? "#3b82f6" : "#dc2626";
    if (st === "ATLAS") return "#06b6d4";
    if (st === "COMM") return "#8b5cf6";
    return "#64748b";
}

function drawPipScreenshotBox(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    s: number,
    data: RunPlaybackPayload,
    frame: EvaluatedPlaybackFrame,
    imageCache: PlaybackImageCache
): void {
    drawRoundedRect(ctx, x, y, w, h, 10 * s);
    ctx.fillStyle = "#ffffff";
    ctx.fill();
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1.5 * s;
    ctx.stroke();

    const headerH = 34 * s;
    ctx.save();
    drawRoundedRect(ctx, x, y, w, headerH, 10 * s);
    ctx.clip();
    ctx.fillStyle = "#f1f5f9";
    ctx.fillRect(x, y, w, headerH);
    ctx.restore();

    ctx.fillStyle = "#0f172a";
    ctx.font = `600 ${12 * s}px ${FONT_FAMILY}`;
    const cue = frame.activePipCue;
    if (!data.meta.web_app_enabled) {
        drawTruncatedText(ctx, "Tâm-Sinh lý & Tình huống Nhân vật", x + 10 * s, y + 21 * s, w - 20 * s);
        const target = frame.followedAgent?.agent || frame.positionedAgents[0]?.agent;
        if (!target) {
            ctx.fillStyle = "#64748b";
            ctx.font = `400 ${12 * s}px ${FONT_FAMILY}`;
            ctx.fillText("Chưa có dữ liệu tác nhân", x + 12 * s, y + 66 * s);
            return;
        }
        ctx.fillStyle = "#1e293b";
        ctx.font = `700 ${13 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, `#${target.agent_id} ${target.full_name}`, x + 12 * s, y + 58 * s, w - 24 * s);
        ctx.fillStyle = "#475569";
        ctx.font = `400 ${11 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, target.role_title || target.current_zone, x + 12 * s, y + 76 * s, w - 24 * s);

        const hs = target.human_state;
        const bars: Array<{ label: string; val: number; color: string }> = hs
            ? [
                  { label: "Sức khỏe", val: hs.health, color: "#10b981" },
                  { label: "Năng lượng", val: hs.energy, color: "#3b82f6" },
                  { label: "Stress", val: hs.stress, color: "#f97316" },
                  { label: "Tâm trạng", val: hs.mood, color: "#8b5cf6" },
              ]
            : [];
        bars.forEach((b, idx) => {
            const by = y + 98 * s + idx * 32 * s;
            ctx.fillStyle = "#334155";
            ctx.font = `500 ${11 * s}px ${FONT_FAMILY}`;
            ctx.fillText(`${b.label}: ${Math.round(b.val * 100)}%`, x + 12 * s, by);
            drawRoundedRect(ctx, x + 12 * s, by + 6 * s, w - 24 * s, 8 * s, 4 * s);
            ctx.fillStyle = "#e2e8f0";
            ctx.fill();
            drawRoundedRect(
                ctx,
                x + 12 * s,
                by + 6 * s,
                Math.max(4 * s, (w - 24 * s) * Math.max(0, Math.min(1, b.val))),
                8 * s,
                4 * s
            );
            ctx.fillStyle = b.color;
            ctx.fill();
        });
        return;
    }

    const titleText = cue
        ? `🌐 ${data.meta.web_app_name} · ${cue.agent_name}`
        : `🌐 PiP ${data.meta.web_app_name}`;
    drawTruncatedText(ctx, titleText, x + 10 * s, y + 21 * s, w - 20 * s);

    if (!cue) {
        ctx.fillStyle = "#64748b";
        ctx.font = `400 ${12 * s}px ${FONT_FAMILY}`;
        ctx.fillText("Chưa có thao tác Web App trước mốc này.", x + 12 * s, y + h / 2);
        return;
    }

    const urlBarY = y + headerH + 6 * s;
    const urlBarH = 22 * s;
    drawRoundedRect(ctx, x + 8 * s, urlBarY, w - 16 * s, urlBarH, 5 * s);
    ctx.fillStyle = "#f8fafc";
    ctx.fill();
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1 * s;
    ctx.stroke();
    ctx.fillStyle = "#475569";
    ctx.font = `400 ${10.5 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, cue.url || "(Trang nội bộ Web App)", x + 14 * s, urlBarY + 15 * s, w - 28 * s);

    const imgAreaY = urlBarY + urlBarH + 6 * s;
    const footerH = 44 * s;
    const imgAreaH = Math.max(60 * s, h - (imgAreaY - y) - footerH);
    const imgAreaX = x + 8 * s;
    const imgAreaW = w - 16 * s;

    ctx.fillStyle = "#0f172a";
    drawRoundedRect(ctx, imgAreaX, imgAreaY, imgAreaW, imgAreaH, 6 * s);
    ctx.fill();

    const bmp = imageCache.getCached(cue.screenshot_url);
    if (bmp) {
        const scale = Math.min(imgAreaW / bmp.width, imgAreaH / bmp.height);
        const dw = bmp.width * scale;
        const dh = bmp.height * scale;
        const dx = imgAreaX + (imgAreaW - dw) / 2;
        const dy = imgAreaY + (imgAreaH - dh) / 2;
        ctx.drawImage(bmp, dx, dy, dw, dh);
    } else {
        ctx.fillStyle = "#94a3b8";
        ctx.font = `500 ${11 * s}px ${FONT_FAMILY}`;
        ctx.fillText("Đang nạp ảnh màn hình Web...", imgAreaX + 12 * s, imgAreaY + imgAreaH / 2);
    }

    if (cue.screenshot_status && cue.screenshot_status !== "READY") {
        const badgeW = Math.min(180 * s, imgAreaW - 12 * s);
        drawRoundedRect(ctx, imgAreaX + 6 * s, imgAreaY + 6 * s, badgeW, 18 * s, 4 * s);
        ctx.fillStyle = "rgba(234, 88, 12, 0.92)";
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.font = `600 ${10 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, `⚠ ${cue.screenshot_status}`, imgAreaX + 12 * s, imgAreaY + 18 * s, badgeW - 10 * s);
    }

    const capY = imgAreaY + imgAreaH + 16 * s;
    ctx.fillStyle = cue.ok ? "#0f172a" : "#b91c1c";
    ctx.font = `600 ${11 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, `#${cue.seq} ${cue.action}`, x + 10 * s, capY, w - 20 * s);
    ctx.fillStyle = "#475569";
    ctx.font = `400 ${10.5 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, cue.summary, x + 10 * s, capY + 15 * s, w - 20 * s);
}

function drawRecentCuesList(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    s: number,
    cues: PlaybackEventCue[]
): void {
    drawRoundedRect(ctx, x, y, w, h, 10 * s);
    ctx.fillStyle = "#ffffff";
    ctx.fill();
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1.2 * s;
    ctx.stroke();

    ctx.fillStyle = "#0f172a";
    ctx.font = `700 ${12 * s}px ${FONT_FAMILY}`;
    ctx.fillText("Diễn biến trực tiếp tại mốc", x + 10 * s, y + 20 * s);

    const rowH = 38 * s;
    const maxRows = Math.max(1, Math.floor((h - 30 * s) / rowH));
    cues.slice(0, maxRows).forEach((c, idx) => {
        const ry = y + 30 * s + idx * rowH;
        const badgeColor = getStreamBadgeColor(c.stream, c.ok);
        drawRoundedRect(ctx, x + 10 * s, ry + 3 * s, 52 * s, 16 * s, 4 * s);
        ctx.fillStyle = badgeColor;
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.font = `700 ${9.5 * s}px ${FONT_FAMILY}`;
        ctx.fillText(c.stream.slice(0, 8), x + 14 * s, ry + 14 * s);

        ctx.fillStyle = "#0f172a";
        ctx.font = `600 ${10.5 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, c.agent_name, x + 68 * s, ry + 14 * s, w - 80 * s);

        ctx.fillStyle = "#475569";
        ctx.font = `400 ${10 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, c.summary, x + 10 * s, ry + 30 * s, w - 20 * s);
    });
}

export function renderPlaybackFrameToCanvas(
    ctx: CanvasRenderingContext2D,
    width: number,
    height: number,
    data: RunPlaybackPayload,
    frame: EvaluatedPlaybackFrame,
    opts: CanvasRenderOptions,
    imageCache: PlaybackImageCache
): void {
    const s = width / 1280;
    ctx.save();
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#eef2f6";
    ctx.fillRect(0, 0, width, height);

    // 1. Top Cinema HUD
    const hudH = 54 * s;
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, width, hudH);

    ctx.fillStyle = "#f8fafc";
    ctx.font = `700 ${15 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, data.meta.project_name || "UrbanSim Replay", 16 * s, 24 * s, 440 * s);

    ctx.fillStyle = "#94a3b8";
    ctx.font = `500 ${11.5 * s}px ${FONT_FAMILY}`;
    ctx.fillText(
        `Bước ${frame.metrics.stepIndex}/${frame.metrics.totalTicks} · Tốc độ ${opts.speed}x · ${opts.pacingMode === "paced" ? "Nhịp điện ảnh" : "1:1 Sim-Time"}`,
        16 * s,
        43 * s
    );

    // Center Digital Clock Pill
    const clockBoxW = 240 * s;
    const clockBoxX = (width - clockBoxW) / 2;
    drawRoundedRect(ctx, clockBoxX, 8 * s, clockBoxW, 38 * s, 8 * s);
    ctx.fillStyle = frame.clock.isDaytime ? "#fef3c7" : "#1e1b4b";
    ctx.fill();
    ctx.fillStyle = frame.clock.isDaytime ? "#78350f" : "#e0e7ff";
    ctx.font = `700 ${15 * s}px ${FONT_FAMILY}`;
    ctx.textAlign = "center";
    ctx.fillText(
        `${frame.clock.isDaytime ? "☀" : "🌙"} ${frame.clock.time} · ${frame.clock.date}`,
        width / 2,
        32 * s
    );
    ctx.textAlign = "left";

    // Right KPI summary
    ctx.fillStyle = "#cbd5e1";
    ctx.font = `600 ${11.5 * s}px ${FONT_FAMILY}`;
    ctx.textAlign = "right";
    ctx.fillText(
        `COMM ${frame.metrics.commCount} · Sự vụ ${frame.metrics.incidentCount} · Web ${frame.metrics.webCount} · Atlas ${frame.metrics.atlasCount}`,
        width - 16 * s,
        32 * s
    );
    ctx.textAlign = "left";

    // 2. Main Area Layout
    const bottomH = 44 * s;
    const pad = 12 * s;
    const mainY = hudH + pad;
    const mainH = height - hudH - bottomH - pad * 2;
    const rightPanelW = opts.showPip ? Math.round(355 * s) : 0;
    const mapAvailW = width - pad * 2 - (opts.showPip ? rightPanelW + pad : 0);

    const ar = Number(data.map?.map_aspect_ratio || 1.6);
    let mapW = mapAvailW;
    let mapH = mapW / ar;
    if (mapH > mainH) {
        mapH = mainH;
        mapW = mapH * ar;
    }
    const mapX = pad + (mapAvailW - mapW) / 2;
    const mapY = mainY + (mainH - mapH) / 2;

    // 3. Draw Map Container with optional Follow Camera transform
    ctx.save();
    drawRoundedRect(ctx, mapX, mapY, mapW, mapH, 10 * s);
    ctx.fillStyle = "#ffffff";
    ctx.fill();
    ctx.clip();

    let camZoom = 1;
    let camCenterX = mapW / 2;
    let camCenterY = mapH / 2;
    if (opts.followAgentId !== null && frame.followedAgent) {
        camZoom = 1.65;
        const targetPxX = (frame.followedAgent.renderX / 100) * mapW;
        const targetPxY = (frame.followedAgent.renderY / 100) * mapH;
        const halfViewW = mapW / (2 * camZoom);
        const halfViewH = mapH / (2 * camZoom);
        camCenterX = Math.max(halfViewW, Math.min(mapW - halfViewW, targetPxX));
        camCenterY = Math.max(halfViewH, Math.min(mapH - halfViewH, targetPxY));
    }

    ctx.translate(mapX + mapW / 2, mapY + mapH / 2);
    ctx.scale(camZoom, camZoom);
    ctx.translate(-camCenterX, -camCenterY);

    const toPxX = (pct: number) => (clampPct(pct, 0, 100) / 100) * mapW;
    const toPxY = (pct: number) => (clampPct(pct, 0, 100) / 100) * mapH;

    // 3a. Background Map Image OR 2.5D Procedural Campus Terrain + Soft Day/Night Ambience
    const worldScene = compileUrbanWorldScene(data.zones || [], data.checkpoints || [], ar);
    const mapBmp = imageCache.getCached(data.map?.image_url);
    const isNight = !frame.clock.isDaytime;
    const isDuskOrDawn = frame.clock.isDaytime && (frame.clock.hour >= 17 || frame.clock.hour < 7);
    if (mapBmp) {
        ctx.drawImage(mapBmp, 0, 0, mapW, mapH);
        if (isNight) {
            ctx.fillStyle = "rgba(15, 23, 42, 0.16)";
            ctx.fillRect(0, 0, mapW, mapH);
        } else if (isDuskOrDawn) {
            ctx.fillStyle = "rgba(245, 158, 11, 0.06)";
            ctx.fillRect(0, 0, mapW, mapH);
        }
    } else {
        ctx.fillStyle = isNight ? "#243140" : isDuskOrDawn ? "#e4e3d4" : "#e7efe3";
        ctx.fillRect(0, 0, mapW, mapH);

        // Paved Campus Walkways
        for (const w of worldScene.walkways) {
            const wPx = (w.width / 100) * mapH;
            ctx.lineCap = "round";
            ctx.beginPath();
            ctx.moveTo(toPxX(w.x1), toPxY(w.y1));
            ctx.lineTo(toPxX(w.x2), toPxY(w.y2));
            ctx.strokeStyle = isNight ? "#475569" : "#c7d0c0";
            ctx.lineWidth = wPx + 4 * s;
            ctx.stroke();

            ctx.beginPath();
            ctx.moveTo(toPxX(w.x1), toPxY(w.y1));
            ctx.lineTo(toPxX(w.x2), toPxY(w.y2));
            ctx.strokeStyle = isNight ? "#64748b" : "#efeadf";
            ctx.lineWidth = wPx;
            ctx.stroke();
        }
    }

    // 3b. 2.5D Building Zones, Landmarks & World Hazards
    const compiledZoneMap = new Map(worldScene.zones.map((cz) => [cz.zoneKey, cz]));
    (data.zones || []).forEach((z, idx) => {
        const pts = z.polygon_points;
        if (!Array.isArray(pts) || pts.length < 3) return;
        const cz = compiledZoneMap.get(z.zone_key);
        const color = z.fill_color || ZONE_PALETTE[idx % ZONE_PALETTE.length];
        const hz = frame.worldEvents.zone_hazards?.[z.zone_key];
        const hzLvl = Number(hz?.hazard_level || 0);
        const isBlocked = Boolean(hz?.block_zone || frame.worldEvents.blocked_zones?.includes(z.zone_key));

        if (!mapBmp) {
            // 2.5D Soft Building Drop Shadow
            ctx.beginPath();
            pts.forEach((pt, i) => {
                const px = toPxX(Number(pt[0]) + 1.0);
                const py = toPxY(Number(pt[1]) + 1.4);
                if (i === 0) ctx.moveTo(px, py);
                else ctx.lineTo(px, py);
            });
            ctx.closePath();
            ctx.fillStyle = "rgba(15, 23, 42, 0.14)";
            ctx.fill();
        }

        ctx.beginPath();
        pts.forEach((pt, i) => {
            const px = toPxX(Number(pt[0]));
            const py = toPxY(Number(pt[1]));
            if (i === 0) ctx.moveTo(px, py);
            else ctx.lineTo(px, py);
        });
        ctx.closePath();

        if (hzLvl > 0) {
            ctx.fillStyle = isBlocked ? "#dc2626" : "#ea580c";
            ctx.globalAlpha = Math.min(0.42, 0.2 + hzLvl * 0.22);
            ctx.fill();
            ctx.globalAlpha = 1;
        } else if (!mapBmp && cz) {
            ctx.fillStyle = isNight ? "#334155" : cz.material.floorFill;
            ctx.fill();
        } else {
            ctx.fillStyle = color;
            ctx.globalAlpha = 0.16;
            ctx.fill();
            ctx.globalAlpha = 1;
        }
        ctx.strokeStyle = isBlocked ? "#dc2626" : hzLvl > 0 ? "#ea580c" : (!mapBmp && cz ? cz.material.wallStroke : color);
        ctx.lineWidth = (hzLvl > 0 ? 2.4 : 1.5) * s;
        ctx.stroke();

        if (opts.showZoneLabels) {
            let minX = 100;
            let minY = 100;
            for (const p of pts) {
                if (p[0] < minX) minX = p[0];
                if (p[1] < minY) minY = p[1];
            }
            const lx = toPxX(minX + 1.2);
            const ly = toPxY(minY + 1.5);
            const label = `${hzLvl > 0 ? (isBlocked ? "🚫 " : "⚠️ ") : ""}${z.name}${hzLvl > 0 ? ` · ${Math.round(hzLvl * 100)}%` : ""}`;
            ctx.font = `600 ${10 * s}px ${FONT_FAMILY}`;
            const tw = Math.min(175 * s, ctx.measureText(label).width + 10 * s);
            drawRoundedRect(ctx, lx, ly, tw, 17 * s, 4 * s);
            ctx.fillStyle = hzLvl > 0 ? "rgba(254,242,242,0.95)" : "rgba(255,255,255,0.92)";
            ctx.fill();
            ctx.strokeStyle = hzLvl > 0 ? "#ef4444" : "rgba(148,163,184,0.65)";
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.fillStyle = hzLvl > 0 ? "#991b1b" : "#0f172a";
            drawTruncatedText(ctx, label, lx + 5 * s, ly + 12 * s, tw - 10 * s);
        }
    });

    // Procedural Landmarks & Campus Trees when no custom background image
    if (!mapBmp) {
        for (const lm of worldScene.landmarks) {
            const lx = toPxX(lm.x);
            const ly = toPxY(lm.y);
            if (lm.kind === "pool") {
                drawRoundedRect(ctx, lx - 36 * s, ly - 15 * s, 72 * s, 30 * s, 9 * s);
                ctx.fillStyle = "#38bdf8";
                ctx.fill();
                ctx.strokeStyle = "#0284c7";
                ctx.lineWidth = 1.4 * s;
                ctx.stroke();
            } else if (lm.kind === "gate_barie") {
                drawRoundedRect(ctx, lx - 22 * s, ly - 6 * s, 44 * s, 12 * s, 3 * s);
                ctx.fillStyle = "#334155";
                ctx.fill();
            }
        }
        for (const tr of worldScene.trees) {
            const tx = toPxX(tr.x);
            const ty = toPxY(tr.y);
            const r = (tr.radius / 100) * mapH;
            ctx.beginPath();
            ctx.arc(tx + 2 * s, ty + 3 * s, r, 0, Math.PI * 2);
            ctx.fillStyle = "rgba(15,23,42,0.16)";
            ctx.fill();
            ctx.beginPath();
            ctx.arc(tx, ty, r, 0, Math.PI * 2);
            ctx.fillStyle = isNight ? "#1e4620" : "#7cb369";
            ctx.fill();
        }
    }

    // 3c. Checkpoints (compact icon badges matching Calm Stage)
    if (opts.showCheckpoints) {
        const closedSet = new Set(frame.worldEvents.closed_checkpoints || []);
        for (const cp of data.checkpoints || []) {
            const cx = toPxX(cp.x_pct);
            const cy = toPxY(cp.y_pct);
            const isClosed = closedSet.has((cp.checkpoint_key || "").toUpperCase());
            if (isClosed) {
                const text = `🚫 ${cp.name} (Đóng)`;
                ctx.font = `600 ${9 * s}px ${FONT_FAMILY}`;
                const tw = Math.min(130 * s, ctx.measureText(text).width + 10 * s);
                drawRoundedRect(ctx, cx - tw / 2, cy - 8 * s, tw, 16 * s, 8 * s);
                ctx.fillStyle = "#fef2f2";
                ctx.fill();
                ctx.strokeStyle = "#dc2626";
                ctx.lineWidth = 1;
                ctx.stroke();
                ctx.fillStyle = "#991b1b";
                ctx.textAlign = "center";
                drawTruncatedText(ctx, text, cx, cy + 3 * s, tw - 8 * s);
                ctx.textAlign = "left";
            } else {
                ctx.beginPath();
                ctx.arc(cx, cy, 9 * s, 0, Math.PI * 2);
                ctx.fillStyle = "rgba(255,255,255,0.9)";
                ctx.fill();
                ctx.strokeStyle = "rgba(100,116,139,0.65)";
                ctx.lineWidth = 1 * s;
                ctx.stroke();
                ctx.font = `${10 * s}px ${FONT_FAMILY}`;
                ctx.textAlign = "center";
                ctx.fillText(cp.icon_emoji || "📍", cx, cy + 3.5 * s);
                ctx.textAlign = "left";
            }
        }
    }

    // 3d. Corridor-Routed Trails & Focused Active Walk Polylines
    for (const { agent, inTransit } of frame.positionedAgents) {
        const isFocused = opts.followAgentId === agent.agent_id;
        if (opts.showTrails) {
            const trail = agent.recent_trail || [];
            if (trail.length >= 2) {
                ctx.beginPath();
                let started = false;
                for (let idx = 0; idx < trail.length; idx += 1) {
                    const curPt: [number, number] = [trail[idx].x_pct, trail[idx].y_pct];
                    const segPts =
                        idx === 0
                            ? [curPt]
                            : routePolylineThroughCorridors(
                                  [[trail[idx - 1].x_pct, trail[idx - 1].y_pct], curPt],
                                  worldScene
                              ).slice(1);
                    for (const pt of segPts) {
                        const px = toPxX(pt[0]);
                        const py = toPxY(pt[1]);
                        if (!started) {
                            ctx.moveTo(px, py);
                            started = true;
                        } else {
                            ctx.lineTo(px, py);
                        }
                    }
                }
                ctx.setLineDash([4 * s, 4 * s]);
                ctx.strokeStyle = agent.group_type === "BQL" ? "rgba(37,99,235,0.4)" : "rgba(124,58,237,0.4)";
                ctx.lineWidth = 1.4 * s;
                ctx.stroke();
                ctx.setLineDash([]);
            }
        }
        const poly = agent.active_segment?.polyline;
        if ((opts.showTrails || isFocused) && inTransit && Array.isArray(poly) && poly.length >= 2) {
            ctx.beginPath();
            poly.forEach((pt, i) => {
                const px = toPxX(Number(pt[0]));
                const py = toPxY(Number(pt[1]));
                if (i === 0) ctx.moveTo(px, py);
                else ctx.lineTo(px, py);
            });
            ctx.setLineDash([5 * s, 4 * s]);
            ctx.strokeStyle = "rgba(245,158,11,0.82)";
            ctx.lineWidth = 2.0 * s;
            ctx.stroke();
            ctx.setLineDash([]);
        }
    }

    // 3e. COMM / Incident Bezier Arcs
    if (opts.showCommArcs) {
        for (const arc of frame.activeCommArcs.slice(0, 4)) {
            const fx = toPxX(arc.fromX);
            const fy = toPxY(arc.fromY);
            const tx = toPxX(arc.toX);
            const ty = toPxY(arc.toY);
            const mx = (fx + tx) / 2;
            const my = (fy + ty) / 2;
            const dx = tx - fx;
            const dy = ty - fy;
            const len = Math.max(1, Math.hypot(dx, dy));
            const curveOff = Math.min(48 * s, len * 0.2);
            const cx = mx - (dy / len) * curveOff;
            const cy = my + (dx / len) * curveOff;

            ctx.beginPath();
            ctx.moveTo(fx, fy);
            ctx.quadraticCurveTo(cx, cy, tx, ty);
            ctx.strokeStyle = arc.color;
            ctx.globalAlpha = 0.68;
            ctx.lineWidth = 1.6 * s;
            ctx.stroke();
            ctx.globalAlpha = 1;

            const t = arc.progress;
            const px = (1 - t) * (1 - t) * fx + 2 * (1 - t) * t * cx + t * t * tx;
            const py = (1 - t) * (1 - t) * fy + 2 * (1 - t) * t * cy + t * t * ty;
            ctx.beginPath();
            ctx.arc(px, py, 3.2 * s, 0, Math.PI * 2);
            ctx.fillStyle = arc.color;
            ctx.fill();
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 1 * s;
            ctx.stroke();
        }
    }

    // 3f. Embodied 2D Character Sprites + Ground Names
    for (const { agent, renderX, renderY, facingLeft } of frame.positionedAgents) {
        const ax = toPxX(renderX);
        const ay = toPxY(renderY);
        const isBql = agent.group_type === "BQL";
        const isFollowed = opts.followAgentId === agent.agent_id;
        const mvColor = MOVEMENT_STATUS_COLORS[agent.movement_status || "idle"] || "#722ed1";

        if (isFollowed) {
            ctx.beginPath();
            ctx.arc(ax, ay, 17 * s, 0, Math.PI * 2);
            ctx.strokeStyle = "#f59e0b";
            ctx.lineWidth = 2.4 * s;
            ctx.stroke();
        }

        // Contact shadow
        ctx.beginPath();
        ctx.ellipse(ax, ay + 12 * s, 7.5 * s, 2.5 * s, 0, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(15,23,42,0.24)";
        ctx.fill();

        // Embodied body torso
        const shirtColor = isBql ? "#1d4ed8" : "#0ea5e9";
        drawRoundedRect(ctx, ax - 6.5 * s, ay - 1 * s, 13 * s, 11 * s, 4 * s);
        ctx.fillStyle = (agent.incidents_open_count || 0) > 0 ? "#ef4444" : shirtColor;
        ctx.fill();
        ctx.strokeStyle = mvColor;
        ctx.lineWidth = 1.2 * s;
        ctx.stroke();

        // Head
        ctx.beginPath();
        ctx.arc(ax, ay - 6.5 * s, 5.5 * s, 0, Math.PI * 2);
        ctx.fillStyle = "#f5ceb0";
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 1 * s;
        ctx.stroke();

        // Directional eyes
        const eyeOff = facingLeft ? -2.2 * s : 2.2 * s;
        ctx.beginPath();
        ctx.arc(ax + eyeOff, ay - 6.2 * s, 1 * s, 0, Math.PI * 2);
        ctx.fillStyle = "#0f172a";
        ctx.fill();

        if (opts.showAgentNames) {
            const shortName = formatShortAgentName(agent.full_name, agent.agent_id);
            ctx.font = `600 ${8.5 * s}px ${FONT_FAMILY}`;
            const nw = Math.min(80 * s, ctx.measureText(shortName).width + 8 * s);
            drawRoundedRect(ctx, ax - nw / 2, ay + 14 * s, nw, 12.5 * s, 4 * s);
            ctx.fillStyle = isFollowed ? "#d97706" : "rgba(255,255,255,0.92)";
            ctx.fill();
            ctx.strokeStyle = isBql ? "rgba(37,99,235,0.55)" : "rgba(124,58,237,0.5)";
            ctx.lineWidth = 0.8;
            ctx.stroke();
            ctx.fillStyle = isFollowed ? "#ffffff" : "#0f172a";
            ctx.textAlign = "center";
            drawTruncatedText(ctx, shortName, ax, ay + 23 * s, nw - 6 * s);
            ctx.textAlign = "left";
        }
    }

    // 3g. Capped Event Badges
    for (const badge of frame.activeEventBadges) {
        const bx = toPxX(badge.x);
        const by = toPxY(badge.y) - 28 * s;
        ctx.font = `600 ${9 * s}px ${FONT_FAMILY}`;
        const bw = Math.min(130 * s, ctx.measureText(badge.text).width + 12 * s);
        drawRoundedRect(ctx, bx - bw / 2, Math.max(4 * s, by), bw, 15 * s, 4 * s);
        ctx.fillStyle = badge.color;
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.textAlign = "center";
        drawTruncatedText(ctx, badge.text, bx, Math.max(15 * s, by + 11 * s), bw - 8 * s);
        ctx.textAlign = "left";
    }

    ctx.restore();

    // Map border stroke
    drawRoundedRect(ctx, mapX, mapY, mapW, mapH, 10 * s);
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1.2 * s;
    ctx.stroke();

    // Scientific Truthfulness Badge inside exported video
    const truthLabel = data.meta.scientific_truth?.calibration_disclaimer || "Khám phá · Chưa hiệu chỉnh thực địa";
    ctx.font = `600 ${9.5 * s}px ${FONT_FAMILY}`;
    const truthW = Math.min(280 * s, ctx.measureText(`⚠ ${truthLabel}`).width + 14 * s);
    drawRoundedRect(ctx, mapX + 10 * s, mapY + mapH - 26 * s, truthW, 18 * s, 5 * s);
    ctx.fillStyle = "rgba(255, 251, 235, 0.92)";
    ctx.fill();
    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = "#92400e";
    drawTruncatedText(ctx, `⚠ ${truthLabel}`, mapX + 16 * s, mapY + mapH - 14 * s, truthW - 12 * s);

    // 4. Right Column: PiP Web App + Live Events
    if (opts.showPip) {
        const rx = width - pad - rightPanelW;
        const pipH = Math.round(mainH * 0.57);
        drawPipScreenshotBox(ctx, rx, mainY, rightPanelW, pipH, s, data, frame, imageCache);
        drawRecentCuesList(
            ctx,
            rx,
            mainY + pipH + 10 * s,
            rightPanelW,
            mainH - pipH - 10 * s,
            s,
            frame.recentCues
        );
    }

    // 5. Bottom Progress Scrubber & Live Ticker Bar
    const barY = height - bottomH;
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, barY, width, bottomH);

    const progX = 16 * s;
    const progW = width - 32 * s;
    const progY = barY + 10 * s;
    const totalSpan = Math.max(1, data.meta.end_ms - data.meta.start_ms);
    const pct = Math.max(0, Math.min(1, (frame.playheadMs - data.meta.start_ms) / totalSpan));

    drawRoundedRect(ctx, progX, progY, progW, 6 * s, 3 * s);
    ctx.fillStyle = "#334155";
    ctx.fill();
    drawRoundedRect(ctx, progX, progY, Math.max(6 * s, progW * pct), 6 * s, 3 * s);
    ctx.fillStyle = "#38bdf8";
    ctx.fill();

    const latestHeadline = frame.recentCues[0]
        ? `${frame.recentCues[0].agent_name}: ${frame.recentCues[0].summary}`
        : `Đang phát lại mô phỏng ${data.meta.project_name}`;
    ctx.fillStyle = "#e2e8f0";
    ctx.font = `500 ${11.5 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, latestHeadline, progX, barY + 34 * s, progW);

    ctx.restore();
}
