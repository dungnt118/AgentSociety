import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { fetchCustom } from "../../../components/fetch";
import type {
    AgentStatusRow,
    PlaybackEventCue,
    RunPlaybackPayload,
} from "../../../services/urbanSimApi";
import { UrbanWorldTerrainSvg } from "../components/UrbanWorldTerrainSvg";
import {
    computeCommArcPulsePhase,
    computeCommArcScreenMetrics,
    prioritizeCommArcs,
    resolveCommArcPalette,
} from "./commArcVisuals";
import {
    IsoAgentMotionState,
    IsometricAssetStamp,
    IsoRotationAngle,
    MapViewStyle,
    renderIsometricDioramaFrame,
} from "./isometricDioramaRenderer";
import {
    clampPct,
    EvaluatedPlaybackFrame,
    formatShortAgentName,
    ReplayPacingMode,
} from "./playbackEngine";
import {
    compileUrbanWorldScene,
    resolveSpriteAppearance,
    routePolylineThroughCorridors,
} from "./urbanWorldScene";

const FONT_FAMILY =
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif, 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji'";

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

export type TerrainLightingBucket = "day" | "dusk" | "night";
export type TerrainBitmapSet = Partial<Record<TerrainLightingBucket, HTMLCanvasElement>>;
export type ExportLayoutMode = "dashboard" | "clean";

export interface ThreeCameraPose {
    position: [number, number, number];
    target: [number, number, number];
    azimuthDeg: number;
    polarRad: number;
    distance: number;
}

export type ThreeVideoCameraMode = "current" | "follow" | "preset" | "orbit";
export type ThreeFollowDistancePreset = "keep" | "closeup" | "medium";

export interface ThreeVideoExportCameraConfig {
    mode: ThreeVideoCameraMode;
    currentPose?: ThreeCameraPose | null;
    presetAngle?: IsoRotationAngle;
    presetTilt?: "perspective" | "birdseye";
    followDistance?: ThreeFollowDistancePreset;
    orbitSpeedDegPerSec?: number;
}

export type ThreeExportFrameRenderer = (
    frame: EvaluatedPlaybackFrame,
    elapsedSec: number,
    dtSec: number
) => HTMLCanvasElement | null;

export interface CanvasRenderOptions {
    speed: number;
    pacingMode: ReplayPacingMode;
    showPip: boolean;
    showCommArcs: boolean;
    showTrails: boolean;
    showCheckpoints: boolean;
    showZoneLabels: boolean;
    showAgentNames: boolean;
    showBubbles?: boolean;
    showAmbience?: boolean;
    mapViewStyle?: MapViewStyle;
    followAgentId: number | null;
    inspectedAgentId?: number | null;
    terrainBitmaps?: TerrainBitmapSet;
    isoMotionMap?: Map<number, IsoAgentMotionState>;
    isoAssetStamps?: Record<string, IsometricAssetStamp>;
    isoRotation?: IsoRotationAngle;
    threeFrameRenderer?: ThreeExportFrameRenderer | null;
    exportElapsedSec?: number;
    exportDtSec?: number;
    layoutMode?: ExportLayoutMode;
}

export interface PlaybackCanvasLayout {
    s: number;
    hudH: number;
    bottomH: number;
    pad: number;
    mainY: number;
    mainH: number;
    rightPanelW: number;
    mapX: number;
    mapY: number;
    mapW: number;
    mapH: number;
}

export function computePlaybackLayout(
    width: number,
    height: number,
    aspectRatio: number,
    showPip: boolean,
    layoutMode: ExportLayoutMode = "dashboard"
): PlaybackCanvasLayout {
    const s = width / 1280;
    if (layoutMode === "clean") {
        return {
            s,
            hudH: 0,
            bottomH: 0,
            pad: 0,
            mainY: 0,
            mainH: height,
            rightPanelW: 0,
            mapX: 0,
            mapY: 0,
            mapW: width,
            mapH: height,
        };
    }

    const hudH = Math.round(54 * s);
    const bottomH = Math.round(32 * s);
    const pad = Math.round(12 * s);
    const mainY = hudH + pad;
    const mainH = height - hudH - bottomH - pad * 2;
    const rightPanelW = showPip ? Math.round(355 * s) : 0;
    const mapAvailW = width - pad * 2 - (showPip ? rightPanelW + pad : 0);

    const ar = Number(aspectRatio || 1.6);
    let mapW = mapAvailW;
    let mapH = mapW / ar;
    if (mapH > mainH) {
        mapH = mainH;
        mapW = mapH * ar;
    }
    mapW = Math.round(mapW);
    mapH = Math.round(mapH);
    const mapX = Math.round(pad + (mapAvailW - mapW) / 2);
    const mapY = Math.round(mainY + (mainH - mapH) / 2);
    return { s, hudH, bottomH, pad, mainY, mainH, rightPanelW, mapX, mapY, mapW, mapH };
}

function rasterizeSvgMarkupToCanvas(
    svgMarkup: string,
    pixelW: number,
    pixelH: number,
    signal?: AbortSignal
): Promise<HTMLCanvasElement | null> {
    if (typeof document === "undefined" || typeof Image === "undefined") {
        return Promise.resolve(null);
    }
    const w = Math.max(64, Math.round(pixelW));
    const h = Math.max(64, Math.round(pixelH));
    return new Promise((resolve) => {
        if (signal?.aborted) {
            resolve(null);
            return;
        }
        const blob = new Blob([svgMarkup], { type: "image/svg+xml;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const img = new Image();
        let settled = false;
        const finish = (canvas: HTMLCanvasElement | null) => {
            if (settled) return;
            settled = true;
            URL.revokeObjectURL(url);
            resolve(canvas);
        };
        const onAbort = () => finish(null);
        signal?.addEventListener("abort", onAbort, { once: true });
        img.onload = () => {
            signal?.removeEventListener("abort", onAbort);
            if (signal?.aborted) {
                finish(null);
                return;
            }
            try {
                const off = document.createElement("canvas");
                off.width = w;
                off.height = h;
                const octx = off.getContext("2d");
                if (!octx) {
                    finish(null);
                    return;
                }
                octx.drawImage(img, 0, 0, w, h);
                finish(off);
            } catch {
                finish(null);
            }
        };
        img.onerror = () => {
            signal?.removeEventListener("abort", onAbort);
            finish(null);
        };
        img.src = url;
    });
}

/**
 * Pre-renders Website UrbanWorldTerrainSvg (SSOT) into offscreen origin-clean canvases
 * once per lighting bucket (day/dusk/night) before recording starts (0 per-frame SVG overhead).
 */
export async function prerenderTerrainBitmaps(
    data: RunPlaybackPayload,
    pixelW: number,
    pixelH: number,
    signal?: AbortSignal
): Promise<TerrainBitmapSet> {
    const out: TerrainBitmapSet = {};
    if (data.map?.image_url) {
        return out;
    }
    const ar = Number(data.map?.map_aspect_ratio || 1.6);
    const scene = compileUrbanWorldScene(data.zones || [], data.checkpoints || [], ar);
    const buckets: Array<{ key: TerrainLightingBucket; hour: number }> = [
        { key: "day", hour: 10 },
        { key: "dusk", hour: 18 },
        { key: "night", hour: 22 },
    ];
    const w = Math.max(64, Math.round(pixelW));
    const h = Math.max(64, Math.round(pixelH));

    await Promise.all(
        buckets.map(async ({ key, hour }) => {
            if (signal?.aborted) return;
            try {
                const svgStr = renderToStaticMarkup(
                    React.createElement(UrbanWorldTerrainSvg, {
                        scene,
                        zones: data.zones || [],
                        hasBgImage: false,
                        clockHour: hour,
                        showAmbience: true,
                        mode: "live",
                        idPrefix: `exp_${key}`,
                        widthPx: w,
                        heightPx: h,
                    })
                );
                if (!svgStr || !svgStr.includes("<svg")) return;
                const canvas = await rasterizeSvgMarkupToCanvas(svgStr, w, h, signal);
                if (canvas) {
                    out[key] = canvas;
                }
            } catch {
                // fallback to procedural Canvas2D if SVG rasterization fails
            }
        })
    );
    return out;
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

function wrapTextLines(
    ctx: CanvasRenderingContext2D,
    text: string,
    maxWidth: number,
    maxLines: number
): string[] {
    const clean = (text || "").replace(/\s+/g, " ").trim();
    if (!clean) return [];
    const words = clean.split(" ");
    const lines: string[] = [];
    let cur = "";
    for (let i = 0; i < words.length; i += 1) {
        const w = words[i];
        const candidate = cur ? `${cur} ${w}` : w;
        if (ctx.measureText(candidate).width <= maxWidth) {
            cur = candidate;
            continue;
        }
        if (lines.length + 1 >= maxLines) {
            let trimmed = cur || w;
            while (trimmed.length > 2 && ctx.measureText(`${trimmed}…`).width > maxWidth) {
                trimmed = trimmed.slice(0, -1);
            }
            lines.push(`${trimmed}…`);
            return lines;
        }
        if (cur) {
            lines.push(cur);
            cur = w;
        } else {
            let chunk = w;
            while (chunk.length > 2 && ctx.measureText(`${chunk}…`).width > maxWidth) {
                chunk = chunk.slice(0, -1);
            }
            lines.push(`${chunk}…`);
            cur = "";
        }
    }
    if (cur && lines.length < maxLines) {
        lines.push(cur);
    }
    return lines;
}

function resolveMindXRayAgent(
    frame: EvaluatedPlaybackFrame,
    opts: CanvasRenderOptions
): AgentStatusRow | null {
    const pickById = (id: number | null | undefined): AgentStatusRow | null => {
        if (id == null) return null;
        return frame.positionedAgents.find((p) => p.agent.agent_id === id)?.agent || null;
    };
    const followed = pickById(opts.followAgentId) || frame.followedAgent?.agent || null;
    if (followed) return followed;
    const inspected = pickById(opts.inspectedAgentId);
    if (inspected) return inspected;
    const thoughtAgentId = frame.activeThoughtBubbles[0]?.agentId ?? frame.activeSpeechBubbles[0]?.agentId;
    const activeThinker = pickById(thoughtAgentId);
    if (activeThinker) return activeThinker;
    const gpuOrWhisper = frame.positionedAgents.find(
        (p) => p.agent.whisper_flash || p.agent.active_llm_role === "behavior" || p.agent.inner_thought
    );
    return gpuOrWhisper?.agent || frame.positionedAgents[0]?.agent || null;
}

function drawMiniMindXRayCard(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    s: number,
    agent: AgentStatusRow | null
): void {
    drawRoundedRect(ctx, x, y, w, h, 10 * s);
    ctx.fillStyle = "#ffffff";
    ctx.fill();
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1.4 * s;
    ctx.stroke();

    const headerH = 28 * s;
    ctx.save();
    drawRoundedRect(ctx, x, y, w, headerH, 10 * s);
    ctx.clip();
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(x, y, w, headerH);
    ctx.restore();

    ctx.fillStyle = "#0f172a";
    ctx.font = `700 ${11.5 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, "🩻 Kính X-Quang Nội tâm", x + 10 * s, y + 18 * s, w - 95 * s);

    if (!agent) {
        ctx.fillStyle = "#64748b";
        ctx.font = `400 ${11 * s}px ${FONT_FAMILY}`;
        ctx.fillText("Chưa có nhân vật hoạt động.", x + 10 * s, y + 52 * s);
        return;
    }

    // CPU / GPU route badge
    const isGpu = agent.active_llm_role === "behavior";
    const tierLabel = isGpu ? "GPU Hành vi" : "CPU Công cụ";
    ctx.font = `700 ${9 * s}px ${FONT_FAMILY}`;
    const tierW = Math.min(82 * s, ctx.measureText(tierLabel).width + 12 * s);
    drawRoundedRect(ctx, x + w - tierW - 8 * s, y + 6 * s, tierW, 16 * s, 5 * s);
    ctx.fillStyle = isGpu ? "#f3e8ff" : "#eff6ff";
    ctx.fill();
    ctx.strokeStyle = isGpu ? "#c084fc" : "#93c5fd";
    ctx.lineWidth = 0.8 * s;
    ctx.stroke();
    ctx.fillStyle = isGpu ? "#6b21a8" : "#1d4ed8";
    ctx.textAlign = "center";
    drawTruncatedText(ctx, tierLabel, x + w - 8 * s - tierW / 2, y + 17 * s, tierW - 6 * s);
    ctx.textAlign = "left";

    // Agent Name + Role/Zone
    ctx.fillStyle = "#0f172a";
    ctx.font = `700 ${11.5 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(ctx, `#${agent.agent_id} ${agent.full_name}`, x + 10 * s, y + 43 * s, w - 20 * s);
    ctx.fillStyle = "#475569";
    ctx.font = `500 ${9.8 * s}px ${FONT_FAMILY}`;
    drawTruncatedText(
        ctx,
        `${agent.role_title || agent.group_type} · ${agent.current_checkpoint_name || agent.current_zone}`,
        x + 10 * s,
        y + 57 * s,
        w - 20 * s
    );

    // Compact 3 horizontal bars (Health / Energy / Stress)
    const hs = agent.human_state;
    const barRowY = y + 66 * s;
    const gap = 8 * s;
    const barW = (w - 20 * s - gap * 2) / 3;
    const metrics = [
        { label: "Sức khỏe", val: Number(hs?.health ?? 0.9), color: "#10b981" },
        { label: "Năng lượng", val: Number(hs?.energy ?? 0.85), color: "#3b82f6" },
        { label: "Stress", val: Number(hs?.stress ?? 0.15), color: "#f97316" },
    ];
    metrics.forEach((m, idx) => {
        const bx = x + 10 * s + idx * (barW + gap);
        const clamped = Math.max(0, Math.min(1, m.val));
        ctx.fillStyle = "#475569";
        ctx.font = `600 ${8.8 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, `${m.label} ${Math.round(clamped * 100)}%`, bx, barRowY + 9 * s, barW);
        drawRoundedRect(ctx, bx, barRowY + 13 * s, barW, 5 * s, 2.5 * s);
        ctx.fillStyle = "#e2e8f0";
        ctx.fill();
        drawRoundedRect(ctx, bx, barRowY + 13 * s, Math.max(3 * s, barW * clamped), 5 * s, 2.5 * s);
        ctx.fillStyle = m.color;
        ctx.fill();
    });

    // Inner thought / reflection / activity quote box
    const quoteY = barRowY + 24 * s;
    const quoteH = Math.max(26 * s, h - (quoteY - y) - 8 * s);
    drawRoundedRect(ctx, x + 10 * s, quoteY, w - 20 * s, quoteH, 6 * s);
    ctx.fillStyle = agent.whisper_flash
        ? "#ecfeff"
        : agent.reflection_flash || isGpu
          ? "#faf5ff"
          : "#f8fafc";
    ctx.fill();
    ctx.strokeStyle = agent.whisper_flash
        ? "#a5f3fc"
        : agent.reflection_flash || isGpu
          ? "#e9d5ff"
          : "#e2e8f0";
    ctx.lineWidth = 0.9 * s;
    ctx.stroke();

    const quotePrefix = agent.whisper_flash
        ? "🩵 Thì thầm: "
        : isGpu
          ? "🧠 Lập trường: "
          : agent.reflection_flash
            ? "💡 Chiêm nghiệm: "
            : "💭 ";
    const thoughtText = agent.inner_thought || agent.current_activity || "Đang quan sát & vận hành khu vực.";
    ctx.fillStyle = "#1e293b";
    ctx.font = `italic 500 ${9.6 * s}px ${FONT_FAMILY}`;
    const qLines = wrapTextLines(ctx, `${quotePrefix}${thoughtText}`, w - 32 * s, quoteH > 42 * s ? 3 : 2);
    qLines.forEach((line, li) => {
        ctx.fillText(line, x + 16 * s, quoteY + 14 * s + li * 12 * s);
    });
}

function drawEmbodiedCharacterSprite(
    ctx: CanvasRenderingContext2D,
    ax: number,
    ay: number,
    s: number,
    playheadMs: number,
    agent: AgentStatusRow,
    inTransit: boolean,
    facingLeft: boolean,
    isFocused: boolean,
    showAgentName: boolean
): void {
    const app = resolveSpriteAppearance(agent);
    const isBql = agent.group_type === "BQL";
    const lifeState = (agent.life_state || "ACTIVE").toUpperCase();
    const hs = agent.human_state;
    const stressVal = Number(hs?.stress ?? 0);
    const hasInc = (agent.incidents_open_count || 0) > 0;
    const hasWhisper = Boolean(agent.whisper_flash);
    const hasDeepReflection = Boolean(agent.reflection_flash && (agent.reflection_flash.depth || 1) >= 2);
    const hasSayDoGap = Boolean(agent.say_do_flag);
    const isAttNarrowed = Boolean(agent.attention_narrowed);

    // G1–G4 Ambient Halos & Focus Rings
    if (hasWhisper) {
        ctx.beginPath();
        ctx.arc(ax, ay, 19 * s, 0, Math.PI * 2);
        ctx.strokeStyle = "#06b6d4";
        ctx.lineWidth = 2 * s;
        ctx.stroke();
    }
    if (isAttNarrowed) {
        ctx.save();
        ctx.setLineDash([3 * s, 2.5 * s]);
        ctx.beginPath();
        ctx.arc(ax, ay, 17 * s, 0, Math.PI * 2);
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 1.6 * s;
        ctx.stroke();
        ctx.restore();
    }
    if (isFocused || hasInc || stressVal >= 0.45) {
        ctx.beginPath();
        ctx.arc(ax, ay, 15.5 * s, 0, Math.PI * 2);
        ctx.strokeStyle = isFocused
            ? "#f59e0b"
            : hasInc
              ? "#ff4d4f"
              : stressVal >= 0.72
                ? "rgba(239, 68, 68, 0.75)"
                : "rgba(245, 158, 11, 0.65)";
        ctx.lineWidth = (isFocused ? 2.4 : 1.8) * s;
        ctx.stroke();
    }

    // SVG 32x37 viewBox mapped cleanly around (ax, ay)
    const unit = 0.92 * s;
    const bobOffset = inTransit ? Math.abs(Math.sin(playheadMs / 110 + agent.agent_id)) * -1.8 * s : 0;
    const strideAngle = inTransit ? Math.sin(playheadMs / 95 + agent.agent_id) * 0.24 : 0;

    ctx.save();
    ctx.translate(ax, ay + bobOffset);
    if (lifeState === "HOSPITALIZED" || lifeState === "INCAPACITATED") {
        ctx.globalAlpha = 0.68;
    }
    if (facingLeft) {
        ctx.scale(-1, 1);
    }

    const ux = (vx: number) => (vx - 16) * unit;
    const uy = (vy: number) => (vy - 18.5) * unit;

    // Contact shadow
    ctx.beginPath();
    ctx.ellipse(ux(16), uy(34.5) - bobOffset * 0.5, 7.5 * unit, 2.2 * unit, 0, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(15,23,42,0.22)";
    ctx.fill();

    // Left leg
    ctx.save();
    ctx.translate(ux(13), uy(26));
    ctx.rotate(strideAngle);
    drawRoundedRect(ctx, -2.2 * unit, -0.5 * unit, 4.2 * unit, 8.0 * unit, 2.0 * unit);
    ctx.fillStyle = app.pants;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 0.7 * unit;
    ctx.stroke();
    ctx.restore();

    // Right leg
    ctx.save();
    ctx.translate(ux(19), uy(26));
    ctx.rotate(-strideAngle);
    drawRoundedRect(ctx, -2.0 * unit, -0.5 * unit, 4.2 * unit, 8.0 * unit, 2.0 * unit);
    ctx.fillStyle = app.pants;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 0.7 * unit;
    ctx.stroke();
    ctx.restore();

    // Torso
    drawRoundedRect(ctx, ux(8.2), uy(15.2), 15.6 * unit, 12.0 * unit, 5.0 * unit);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 0.9 * unit;
    ctx.stroke();

    // Collar V highlight
    ctx.beginPath();
    ctx.moveTo(ux(13.5), uy(15.6));
    ctx.lineTo(ux(16), uy(18.8));
    ctx.lineTo(ux(18.5), uy(15.6));
    ctx.strokeStyle = "rgba(255,255,255,0.88)";
    ctx.lineWidth = 1.1 * unit;
    ctx.lineCap = "round";
    ctx.stroke();

    // Arms & hands
    drawRoundedRect(ctx, ux(5.4), uy(16.5), 3.4 * unit, 8.2 * unit, 1.7 * unit);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 0.75 * unit;
    ctx.stroke();

    drawRoundedRect(ctx, ux(23.2), uy(16.5), 3.4 * unit, 8.2 * unit, 1.7 * unit);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(ux(7.1), uy(24.8), 1.45 * unit, 0, Math.PI * 2);
    ctx.fillStyle = app.skin;
    ctx.fill();
    ctx.lineWidth = 0.65 * unit;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(ux(24.9), uy(24.8), 1.45 * unit, 0, Math.PI * 2);
    ctx.fillStyle = app.skin;
    ctx.fill();
    ctx.stroke();

    // Female long hair back layer
    if (app.longHair) {
        ctx.beginPath();
        ctx.ellipse(ux(15.4), uy(11.5), 7.4 * unit, 6.5 * unit, 0, 0, Math.PI * 2);
        ctx.fillStyle = app.hair;
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 0.75 * unit;
        ctx.stroke();
    }

    // Head
    ctx.beginPath();
    ctx.arc(ux(16), uy(9.6), 6.3 * unit, 0, Math.PI * 2);
    ctx.fillStyle = app.skin;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 0.9 * unit;
    ctx.stroke();

    // Hair crown
    ctx.beginPath();
    ctx.moveTo(ux(9.9), uy(8.6));
    ctx.bezierCurveTo(ux(10.2), uy(3.8), ux(21.8), uy(3.8), ux(22.1), uy(8.6));
    ctx.bezierCurveTo(ux(19.8), uy(6.4), ux(12.6), uy(6.4), ux(9.9), uy(8.6));
    ctx.closePath();
    ctx.fillStyle = app.hair;
    ctx.fill();

    // Role headwear
    if (app.hatKind === "security_cap") {
        ctx.beginPath();
        ctx.moveTo(ux(9.6), uy(7.0));
        ctx.bezierCurveTo(ux(10.5), uy(2.8), ux(21.5), uy(2.8), ux(22.4), uy(7.0));
        ctx.closePath();
        ctx.fillStyle = "#1e3a8a";
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 0.75 * unit;
        ctx.stroke();
        drawRoundedRect(ctx, ux(15.2), uy(6.2), 8.4 * unit, 1.9 * unit, 0.9 * unit);
        ctx.fillStyle = "#0f172a";
        ctx.fill();
    } else if (app.hatKind === "hardhat") {
        ctx.beginPath();
        ctx.moveTo(ux(9.3), uy(7.2));
        ctx.bezierCurveTo(ux(9.8), uy(2.2), ux(22.2), uy(2.2), ux(22.7), uy(7.2));
        ctx.closePath();
        ctx.fillStyle = "#facc15";
        ctx.fill();
        ctx.strokeStyle = "#854d0e";
        ctx.lineWidth = 0.8 * unit;
        ctx.stroke();
        drawRoundedRect(ctx, ux(8.6), uy(6.5), 14.8 * unit, 1.6 * unit, 0.8 * unit);
        ctx.fillStyle = "#eab308";
        ctx.fill();
    }

    // Directional eyes
    ctx.beginPath();
    ctx.arc(ux(17.3), uy(10.2), 0.95 * unit, 0, Math.PI * 2);
    ctx.arc(ux(20.2), uy(10.2), 0.95 * unit, 0, Math.PI * 2);
    ctx.fillStyle = "#0f172a";
    ctx.fill();

    ctx.restore();

    // Unflipped micro-badges (LifeState / Say-Do / Whisper / Reflection / Attention / CPU-GPU dot)
    const lifeEmoji =
        lifeState === "HOSPITALIZED"
            ? "🏥"
            : lifeState === "INCAPACITATED"
              ? "⚠️"
              : lifeState === "SICK" || lifeState === "INJURED"
                ? "🤒"
                : null;
    if (lifeEmoji) {
        ctx.font = `${10.5 * s}px ${FONT_FAMILY}`;
        ctx.fillText(lifeEmoji, ax - 16 * s, ay - 10 * s);
    } else if (hasSayDoGap) {
        ctx.font = `${10 * s}px ${FONT_FAMILY}`;
        ctx.fillText("⚡", ax - 15 * s, ay - 10 * s);
    }

    if (hasWhisper || hasDeepReflection || isAttNarrowed) {
        ctx.font = `${10 * s}px ${FONT_FAMILY}`;
        ctx.fillText(hasWhisper ? "🩵" : hasDeepReflection ? "💡" : "🎯", ax + 7 * s, ay - 10 * s);
    }

    if (agent.active_llm_role) {
        ctx.beginPath();
        ctx.arc(ax - 9.5 * s, ay + 12 * s, 3.2 * s, 0, Math.PI * 2);
        ctx.fillStyle = agent.active_llm_role === "behavior" ? "#9333ea" : "#1677ff";
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.1 * s;
        ctx.stroke();
    }

    if (showAgentName) {
        const shortName = formatShortAgentName(agent.full_name, agent.agent_id);
        ctx.font = `600 ${8.5 * s}px ${FONT_FAMILY}`;
        const nw = Math.min(82 * s, ctx.measureText(shortName).width + 8 * s);
        drawRoundedRect(ctx, ax - nw / 2, ay + 16.5 * s, nw, 12.5 * s, 4 * s);
        ctx.fillStyle = isFocused ? "#d97706" : "rgba(255,255,255,0.92)";
        ctx.fill();
        ctx.strokeStyle = isFocused ? "#b45309" : isBql ? "rgba(37,99,235,0.55)" : "rgba(124,58,237,0.45)";
        ctx.lineWidth = 0.85 * s;
        ctx.stroke();
        ctx.fillStyle = isFocused ? "#ffffff" : "#0f172a";
        ctx.textAlign = "center";
        drawTruncatedText(ctx, shortName, ax, ay + 25.5 * s, nw - 6 * s);
        ctx.textAlign = "left";
    }
}

function drawBubblesLayer(
    ctx: CanvasRenderingContext2D,
    mapW: number,
    mapH: number,
    s: number,
    frame: EvaluatedPlaybackFrame
): void {
    const toPxX = (pct: number) => (clampPct(pct, 0, 100) / 100) * mapW;
    const toPxY = (pct: number) => (clampPct(pct, 0, 100) / 100) * mapH;

    // 1. Speech Bubbles (💬)
    for (const sb of frame.activeSpeechBubbles) {
        const maxBoxW = 195 * s;
        ctx.font = `600 ${10 * s}px ${FONT_FAMILY}`;
        const lines = wrapTextLines(ctx, `💬 ${sb.text}`, maxBoxW - 14 * s, 2);
        if (lines.length === 0) continue;
        const maxLineW = Math.max(...lines.map((l) => ctx.measureText(l).width));
        const boxW = Math.min(maxBoxW, Math.max(70 * s, maxLineW + 14 * s));
        const boxH = lines.length * 13 * s + 10 * s;

        const cx = toPxX(sb.x);
        const cy = toPxY(sb.y);
        const placeBelow = sb.y < 20;
        const bx = Math.max(6 * s, Math.min(mapW - boxW - 6 * s, cx - boxW / 2));
        const by = placeBelow
            ? Math.min(mapH - boxH - 6 * s, cy + 26 * s)
            : Math.max(6 * s, cy - 26 * s - boxH);

        ctx.save();
        ctx.shadowColor = "rgba(15, 23, 42, 0.18)";
        ctx.shadowBlur = 8 * s;
        ctx.shadowOffsetY = 2 * s;
        drawRoundedRect(ctx, bx, by, boxW, boxH, 9 * s);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.restore();

        drawRoundedRect(ctx, bx, by, boxW, boxH, 9 * s);
        ctx.strokeStyle = sb.color || "#3b82f6";
        ctx.lineWidth = 1.4 * s;
        ctx.stroke();

        ctx.fillStyle = "#0f172a";
        ctx.font = `600 ${10 * s}px ${FONT_FAMILY}`;
        lines.forEach((line, i) => {
            ctx.fillText(line, bx + 7 * s, by + 14 * s + i * 13 * s);
        });
    }

    // 2. Thought / Whisper / GPU Stance / Reflection Cloud Bubbles
    for (const tb of frame.activeThoughtBubbles) {
        const maxBoxW = 205 * s;
        ctx.font = `italic 500 ${9.8 * s}px ${FONT_FAMILY}`;
        const lines = wrapTextLines(ctx, `${tb.icon} ${tb.text}`, maxBoxW - 16 * s, 2);
        if (lines.length === 0) continue;
        const maxLineW = Math.max(...lines.map((l) => ctx.measureText(l).width));
        const boxW = Math.min(maxBoxW, Math.max(76 * s, maxLineW + 16 * s));
        const boxH = lines.length * 12.5 * s + 10 * s;

        const cx = toPxX(tb.x);
        const cy = toPxY(tb.y);
        const placeAbove = tb.y > 76;
        const bx = Math.max(6 * s, Math.min(mapW - boxW - 6 * s, cx - boxW / 2));
        const by = placeAbove
            ? Math.max(6 * s, cy - 28 * s - boxH)
            : Math.min(mapH - boxH - 6 * s, cy + 28 * s);

        ctx.save();
        ctx.shadowColor = "rgba(15, 23, 42, 0.14)";
        ctx.shadowBlur = 6 * s;
        ctx.shadowOffsetY = 2 * s;
        drawRoundedRect(ctx, bx, by, boxW, boxH, 10 * s);
        ctx.fillStyle =
            tb.source === "whisper" ? "rgba(236, 254, 255, 0.96)" : "rgba(250, 245, 255, 0.96)";
        ctx.fill();
        ctx.restore();

        ctx.save();
        drawRoundedRect(ctx, bx, by, boxW, boxH, 10 * s);
        ctx.setLineDash([4 * s, 2.5 * s]);
        ctx.strokeStyle = tb.accentColor || "#9333ea";
        ctx.lineWidth = 1.4 * s;
        ctx.stroke();
        ctx.restore();

        ctx.fillStyle = "#1e293b";
        ctx.font = `italic 500 ${9.8 * s}px ${FONT_FAMILY}`;
        lines.forEach((line, i) => {
            ctx.fillText(line, bx + 8 * s, by + 13.5 * s + i * 12.5 * s);
        });
    }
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
    const ar = Number(data.map?.map_aspect_ratio || 1.6);
    const layoutMode: ExportLayoutMode = opts.layoutMode || "dashboard";
    const effectiveShowPip = layoutMode === "clean" ? false : opts.showPip;
    const { s, hudH, bottomH, pad, mainY, mainH, rightPanelW, mapX, mapY, mapW, mapH } =
        computePlaybackLayout(width, height, ar, effectiveShowPip, layoutMode);

    ctx.save();
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = layoutMode === "clean" ? "#0f172a" : "#eef2f6";
    ctx.fillRect(0, 0, width, height);

    if (layoutMode === "dashboard") {
        // 1. Top Cinema HUD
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

        // Center Digital Clock Pill (dynamically sized to prevent clipping across OS fonts)
        const clockText = `${frame.clock.isDaytime ? "☀" : "🌙"} ${frame.clock.time} · ${frame.clock.date}`;
        ctx.font = `700 ${14.5 * s}px ${FONT_FAMILY}`;
        const clockBoxW = Math.min(340 * s, Math.max(240 * s, ctx.measureText(clockText).width + 32 * s));
        const clockBoxX = (width - clockBoxW) / 2;
        drawRoundedRect(ctx, clockBoxX, 8 * s, clockBoxW, 38 * s, 8 * s);
        ctx.fillStyle = frame.clock.isDaytime ? "#fef3c7" : "#1e1b4b";
        ctx.fill();
        ctx.fillStyle = frame.clock.isDaytime ? "#78350f" : "#e0e7ff";
        ctx.textAlign = "center";
        ctx.fillText(clockText, width / 2, 32 * s);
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
    }

    // 3. Draw Map Container (Unified 3D WebGL OR 2.5D Isometric Diorama OR Top-Down)
    const worldScene = compileUrbanWorldScene(data.zones || [], data.checkpoints || [], ar);
    const mapBmp = imageCache.getCached(data.map?.image_url);

    ctx.save();
    if (layoutMode === "clean") {
        ctx.beginPath();
        ctx.rect(mapX, mapY, mapW, mapH);
    } else {
        drawRoundedRect(ctx, mapX, mapY, mapW, mapH, 10 * s);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
    }
    ctx.clip();

    let drawnThreeFrame: HTMLCanvasElement | null = null;
    if (opts.mapViewStyle === "3d" && opts.threeFrameRenderer && !mapBmp) {
        drawnThreeFrame = opts.threeFrameRenderer(
            frame,
            opts.exportElapsedSec ?? 0,
            opts.exportDtSec ?? 1 / 30
        );
    }

    if (drawnThreeFrame) {
        ctx.drawImage(drawnThreeFrame, mapX, mapY, mapW, mapH);
    } else if ((opts.mapViewStyle === "isometric" || opts.mapViewStyle === "3d") && !mapBmp) {
        ctx.translate(mapX, mapY);
        renderIsometricDioramaFrame(ctx, mapW, mapH, {
            worldScene,
            checkpoints: data.checkpoints || [],
            positionedAgents: frame.positionedAgents,
            commArcs: frame.activeCommArcs,
            eventBadges: frame.activeEventBadges,
            speechBubbles: frame.activeSpeechBubbles,
            thoughtBubbles: frame.activeThoughtBubbles,
            worldEvents: frame.worldEvents,
            clockHour: frame.clock.hour,
            showAmbience: opts.showAmbience !== false,
            showCommArcs: opts.showCommArcs,
            showTrails: opts.showTrails,
            showCheckpoints: opts.showCheckpoints,
            showZoneLabels: opts.showZoneLabels,
            showAgentNames: opts.showAgentNames,
            showBubbles: opts.showBubbles !== false,
            followAgentId: opts.followAgentId,
            selectedAgentId: opts.inspectedAgentId ?? null,
            hoveredAgentId: null,
            scientificTruth: data.meta.scientific_truth,
            motionMap: opts.isoMotionMap,
            assetStamps: opts.isoAssetStamps,
            rotation: opts.isoRotation ?? 0,
            wallTimeMs: opts.exportElapsedSec !== undefined ? opts.exportElapsedSec * 1000 : frame.playheadMs,
            hideTruthBadge: true,
        });
    } else {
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

        // 3a. Background Map Image OR SSOT Website 2.5D Terrain Canvas
        const h = frame.clock.hour;
        const isNight = h >= 19 || h < 5;
        const isDuskOrDawn = !isNight && ((h >= 17 && h < 19) || (h >= 5 && h < 7));
        const bucket: TerrainLightingBucket = isNight ? "night" : isDuskOrDawn ? "dusk" : "day";
        const terrainBmp = !mapBmp ? opts.terrainBitmaps?.[bucket] || opts.terrainBitmaps?.day : undefined;

        if (mapBmp) {
        ctx.drawImage(mapBmp, 0, 0, mapW, mapH);
        if (isNight) {
            ctx.fillStyle = "rgba(15, 23, 42, 0.16)";
            ctx.fillRect(0, 0, mapW, mapH);
        } else if (isDuskOrDawn) {
            ctx.fillStyle = "rgba(245, 158, 11, 0.06)";
            ctx.fillRect(0, 0, mapW, mapH);
        }
    } else if (terrainBmp) {
        ctx.drawImage(terrainBmp, 0, 0, mapW, mapH);
    } else {
        ctx.fillStyle = isNight ? "#243140" : isDuskOrDawn ? "#e4e3d4" : "#e7efe3";
        ctx.fillRect(0, 0, mapW, mapH);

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

    // 3b. Dynamic World Hazards & Zone Labels (skip solid fill when SSOT terrainBmp already rendered)
    const compiledZoneMap = new Map(worldScene.zones.map((cz) => [cz.zoneKey, cz]));
    (data.zones || []).forEach((z, idx) => {
        const pts = z.polygon_points;
        if (!Array.isArray(pts) || pts.length < 3) return;
        const cz = compiledZoneMap.get(z.zone_key);
        const color = z.fill_color || ZONE_PALETTE[idx % ZONE_PALETTE.length];
        const hz = frame.worldEvents.zone_hazards?.[z.zone_key];
        const hzLvl = Number(hz?.hazard_level || 0);
        const isBlocked = Boolean(hz?.block_zone || frame.worldEvents.blocked_zones?.includes(z.zone_key));

        if (!terrainBmp || hzLvl > 0) {
            if (!mapBmp && !terrainBmp) {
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
        }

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

    // Procedural Landmarks & Campus Trees fallback only when terrainBmp is unavailable
    if (!mapBmp && !terrainBmp) {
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
        const isFocused = opts.followAgentId === agent.agent_id || opts.inspectedAgentId === agent.agent_id;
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

    // 3e. COMM / Incident Bezier Arcs (Dashed + Screen-Space Clamped Sizing)
    if (opts.showCommArcs && frame.activeCommArcs.length > 0) {
        const focusedCommAgentId = opts.followAgentId ?? opts.inspectedAgentId ?? null;
        const visibleArcs = prioritizeCommArcs(frame.activeCommArcs, focusedCommAgentId);
        const timeSec = opts.exportElapsedSec !== undefined ? opts.exportElapsedSec : frame.playheadMs / 1000;
        const scaleHint = Math.max(0.85, Math.min(1.5, s));

        for (const arc of visibleArcs) {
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

            const isRelated =
                focusedCommAgentId !== null &&
                (arc.fromAgentId === focusedCommAgentId || arc.toAgentId === focusedCommAgentId);
            const m = computeCommArcScreenMetrics(camZoom, {
                isHighlighted: isRelated,
                timeSec,
                scaleHint,
            });
            const palette = resolveCommArcPalette(arc.stream);

            ctx.save();
            ctx.beginPath();
            ctx.moveTo(fx, fy);
            ctx.quadraticCurveTo(cx, cy, tx, ty);
            ctx.strokeStyle = palette.lineColor;
            ctx.globalAlpha = m.opacity;
            ctx.lineWidth = m.lineWidthPx / camZoom;
            ctx.lineCap = "round";
            ctx.setLineDash([m.dashPx / camZoom, m.gapPx / camZoom]);
            ctx.lineDashOffset = m.dashOffsetPx / camZoom;
            ctx.stroke();

            const t = computeCommArcPulsePhase(timeSec, arc.seq);
            const px = (1 - t) * (1 - t) * fx + 2 * (1 - t) * t * cx + t * t * tx;
            const py = (1 - t) * (1 - t) * fy + 2 * (1 - t) * t * cy + t * t * ty;
            ctx.setLineDash([]);
            ctx.globalAlpha = 1;
            ctx.beginPath();
            ctx.arc(px, py, m.beadRadiusPx / camZoom, 0, Math.PI * 2);
            ctx.fillStyle = palette.beadColor;
            ctx.fill();
            ctx.strokeStyle = palette.beadHaloColor;
            ctx.lineWidth = m.beadStrokePx / camZoom;
            ctx.stroke();
            ctx.restore();
        }
    }

    // 3f. Embodied 2D Character Sprites + G1–G4 Badges + Ground Names
    const sortedAgents = [...frame.positionedAgents].sort((a, b) => a.renderY - b.renderY);
    for (const { agent, renderX, renderY, inTransit, facingLeft } of sortedAgents) {
        const ax = toPxX(renderX);
        const ay = toPxY(renderY);
        const isFocused = opts.followAgentId === agent.agent_id || opts.inspectedAgentId === agent.agent_id;
        drawEmbodiedCharacterSprite(
            ctx,
            ax,
            ay,
            s,
            frame.playheadMs,
            agent,
            inTransit,
            Boolean(facingLeft),
            isFocused,
            opts.showAgentNames
        );
    }

    // 3g. Speech & Thought Bubbles (Calm Stage Spotlight Budget <= 2)
    if (opts.showBubbles !== false) {
        drawBubblesLayer(ctx, mapW, mapH, s, frame);
    }

    // 3h. Capped Event Badges
    for (const badge of frame.activeEventBadges) {
        const bx = toPxX(badge.x);
        const by = toPxY(badge.y) - 30 * s;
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
    }

    ctx.restore();

    if (layoutMode === "clean") {
        // Minimal translucent clock pill top-left in clean fullscreen mode
        const cleanClockText = `${frame.clock.isDaytime ? "☀" : "🌙"} ${frame.clock.time} · ${frame.clock.date} · B${frame.metrics.stepIndex}/${frame.metrics.totalTicks}`;
        ctx.font = `700 ${12.5 * s}px ${FONT_FAMILY}`;
        const pillW = Math.min(360 * s, ctx.measureText(cleanClockText).width + 26 * s);
        const pillH = Math.round(30 * s);
        drawRoundedRect(ctx, 14 * s, 14 * s, pillW, pillH, 8 * s);
        ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
        ctx.fill();
        ctx.fillStyle = "#f8fafc";
        ctx.textAlign = "center";
        ctx.fillText(cleanClockText, 14 * s + pillW / 2, 14 * s + 19.5 * s);
        ctx.textAlign = "left";

        if (opts.followAgentId != null && frame.followedAgent?.agent) {
            const followTxt = `🎯 Theo chân: #${frame.followedAgent.agent.agent_id} ${frame.followedAgent.agent.full_name}`;
            const fPillW = Math.min(340 * s, ctx.measureText(followTxt).width + 24 * s);
            const fX = 14 * s + pillW + 8 * s;
            drawRoundedRect(ctx, fX, 14 * s, fPillW, pillH, 8 * s);
            ctx.fillStyle = "rgba(37, 99, 235, 0.88)";
            ctx.fill();
            ctx.fillStyle = "#ffffff";
            drawTruncatedText(ctx, followTxt, fX + 12 * s, 14 * s + 19.5 * s, fPillW - 24 * s);
        }
    } else {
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

        // 4. Right Column: Mini Kính X-Quang + PiP Web App + Live Events
        if (effectiveShowPip) {
            const rx = width - pad - rightPanelW;
            const gapY = 8 * s;
            const xrayH = Math.round(mainH * 0.27);
            const pipH = Math.round(mainH * 0.43);
            const cuesY = mainY + xrayH + gapY + pipH + gapY;
            const cuesH = Math.max(80 * s, mainH - xrayH - pipH - gapY * 2);

            const targetAgent = resolveMindXRayAgent(frame, opts);
            drawMiniMindXRayCard(ctx, rx, mainY, rightPanelW, xrayH, s, targetAgent);
            drawPipScreenshotBox(ctx, rx, mainY + xrayH + gapY, rightPanelW, pipH, s, data, frame, imageCache);
            drawRecentCuesList(ctx, rx, cuesY, rightPanelW, cuesH, s, frame.recentCues);
        }

        // 5. Compact Bottom Event Subtitle Bar (no fake browser scrubber!)
        const barY = height - bottomH;
        ctx.fillStyle = "#0f172a";
        ctx.fillRect(0, barY, width, bottomH);

        const progX = 16 * s;
        const progW = width - 32 * s;
        const latestHeadline = frame.recentCues[0]
            ? `${frame.recentCues[0].agent_name}: ${frame.recentCues[0].summary}`
            : `Mô phỏng ${data.meta.project_name}`;
        ctx.fillStyle = "#e2e8f0";
        ctx.font = `500 ${11.5 * s}px ${FONT_FAMILY}`;
        drawTruncatedText(ctx, latestHeadline, progX, barY + Math.round(20 * s), progW);
    }

    ctx.restore();
}
