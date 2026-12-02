import type { RunPlaybackPayload } from "../../../services/urbanSimApi";
import type {
    IsoAgentMotionState,
    IsoRotationAngle,
    MapViewStyle,
} from "./isometricDioramaRenderer";
import { IsometricStampCache, preloadZoneAssetStamps } from "./isometricStampLoader";
import {
    CanvasRenderOptions,
    computePlaybackLayout,
    ExportLayoutMode,
    PlaybackImageCache,
    prerenderTerrainBitmaps,
    renderPlaybackFrameToCanvas,
    TerrainBitmapSet,
    ThreeVideoExportCameraConfig,
} from "./playbackCanvasRenderer";
import {
    advancePlayhead,
    BASE_SIM_MS_PER_REAL_SEC,
    buildPlaybackIndex,
    evaluatePlaybackFrame,
    getCueEpochMs,
    ReplayPacingMode,
} from "./playbackEngine";

export const MAX_EXPORT_SECONDS = 300;
export const WARN_EXPORT_SECONDS = 180;
export const MIN_EXPORT_SECONDS = 2;
export const EXPORT_FPS = 30;

export type ExportResolution = "720p" | "1080p";
export type ExportFormatPreference = "auto" | "mp4" | "webm";

export interface ExportDurationEstimate {
    estimatedSeconds: number;
    rawSeconds: number;
    exceedsMax: boolean;
    exceedsWarn: boolean;
    recommendedMinSpeed: number;
}

export interface SupportedVideoCodec {
    mimeType: string;
    extension: "mp4" | "webm";
}

export interface ExportVideoOptions {
    data: RunPlaybackPayload;
    resolution: ExportResolution;
    formatPreference?: ExportFormatPreference;
    layoutMode?: ExportLayoutMode;
    speed: number;
    pacingMode: ReplayPacingMode;
    skipIdle: boolean;
    showPip: boolean;
    showCommArcs: boolean;
    showTrails: boolean;
    showCheckpoints: boolean;
    showZoneLabels: boolean;
    showAgentNames: boolean;
    showBubbles?: boolean;
    showAmbience?: boolean;
    mapViewStyle?: MapViewStyle;
    isoRotation?: IsoRotationAngle;
    threeCameraConfig?: ThreeVideoExportCameraConfig;
    followAgentId: number | null;
    inspectedAgentId?: number | null;
    signal?: AbortSignal;
    onProgress?: (pct: number, statusText: string) => void;
    onVisibilityChange?: (isHidden: boolean) => void;
}

export interface ExportVideoResult {
    blob: Blob;
    mimeType: string;
    extension: "mp4" | "webm";
    filename: string;
    durationSec: number;
    frameCount: number;
    width: number;
    height: number;
}

export function estimateExportDurationSeconds(
    data: RunPlaybackPayload,
    speed: number,
    pacingMode: ReplayPacingMode,
    skipIdle: boolean
): ExportDurationEstimate {
    const startMs = Number(data.meta?.start_ms || 0);
    const endMs = Number(data.meta?.end_ms || startMs);
    const fullSpan = Math.max(1, endMs - startMs);
    let activeSimMs = fullSpan;

    if (skipIdle) {
        const intervals = data.active_intervals?.[pacingMode] || [];
        if (intervals.length > 0) {
            let sum = 0;
            for (const iv of intervals) {
                const s = Math.max(startMs, iv.start_ms);
                const e = Math.min(endMs, iv.end_ms);
                if (e > s) sum += e - s;
            }
            if (sum > 0) {
                activeSimMs = sum;
            }
        }
    }

    const safeSpeed = Math.max(0.1, speed);
    const rawSeconds = activeSimMs / (BASE_SIM_MS_PER_REAL_SEC * safeSpeed);
    const estimatedSeconds = Math.max(MIN_EXPORT_SECONDS, rawSeconds);
    const recommendedMinSpeed = Math.ceil(activeSimMs / (BASE_SIM_MS_PER_REAL_SEC * MAX_EXPORT_SECONDS));
    return {
        estimatedSeconds,
        rawSeconds,
        exceedsMax: rawSeconds > MAX_EXPORT_SECONDS,
        exceedsWarn: rawSeconds > WARN_EXPORT_SECONDS,
        recommendedMinSpeed: Math.max(1, recommendedMinSpeed),
    };
}

const WEBM_CANDIDATES: SupportedVideoCodec[] = [
    { mimeType: "video/webm;codecs=vp9", extension: "webm" },
    { mimeType: "video/webm;codecs=vp8", extension: "webm" },
    { mimeType: "video/webm", extension: "webm" },
];

const MP4_CANDIDATES: SupportedVideoCodec[] = [
    { mimeType: "video/mp4;codecs=avc1.640028", extension: "mp4" },
    { mimeType: "video/mp4;codecs=avc1.4d4028", extension: "mp4" },
    { mimeType: "video/mp4;codecs=avc1.42E028", extension: "mp4" },
    { mimeType: "video/mp4;codecs=avc1", extension: "mp4" },
    { mimeType: "video/mp4", extension: "mp4" },
];

function isRecorderApiAvailable(): boolean {
    return (
        typeof MediaRecorder !== "undefined" &&
        typeof HTMLCanvasElement !== "undefined" &&
        typeof HTMLCanvasElement.prototype.captureStream === "function"
    );
}

function getAllSupportedCodecs(candidates: SupportedVideoCodec[]): SupportedVideoCodec[] {
    if (!isRecorderApiAvailable()) return [];
    const list: SupportedVideoCodec[] = [];
    for (const c of candidates) {
        try {
            if (typeof MediaRecorder.isTypeSupported === "function" && MediaRecorder.isTypeSupported(c.mimeType)) {
                list.push(c);
            }
        } catch {
            // ignore unsupported candidate
        }
    }
    return list;
}

export function getSupportedExportFormats(): {
    mp4: SupportedVideoCodec | null;
    webm: SupportedVideoCodec | null;
} {
    return {
        mp4: getAllSupportedCodecs(MP4_CANDIDATES)[0] || null,
        webm: getAllSupportedCodecs(WEBM_CANDIDATES)[0] || null,
    };
}

export function getOrderedVideoCodecs(
    preference: ExportFormatPreference = "mp4"
): SupportedVideoCodec[] {
    if (!isRecorderApiAvailable()) return [];
    const order =
        preference === "webm"
            ? [...WEBM_CANDIDATES, ...MP4_CANDIDATES]
            : [...MP4_CANDIDATES, ...WEBM_CANDIDATES];
    const supported = getAllSupportedCodecs(order);
    return supported.length > 0 ? supported : [{ mimeType: "video/webm", extension: "webm" }];
}

export function pickSupportedVideoMimeType(
    preference: ExportFormatPreference = "mp4"
): SupportedVideoCodec | null {
    const ordered = getOrderedVideoCodecs(preference);
    return ordered[0] || null;
}

function nextFramePause(signal?: AbortSignal): Promise<void> {
    return new Promise((resolve) => {
        if (signal?.aborted) {
            resolve();
            return;
        }
        if (typeof document !== "undefined" && document.visibilityState === "hidden") {
            const t = window.setTimeout(resolve, Math.round(1000 / EXPORT_FPS));
            signal?.addEventListener("abort", () => {
                window.clearTimeout(t);
                resolve();
            }, { once: true });
            return;
        }
        const t = window.setTimeout(resolve, Math.round(1000 / EXPORT_FPS));
        signal?.addEventListener("abort", () => {
            window.clearTimeout(t);
            resolve();
        }, { once: true });
    });
}

export async function exportPlaybackVideo(options: ExportVideoOptions): Promise<ExportVideoResult> {
    const {
        data,
        resolution,
        formatPreference = "mp4",
        layoutMode = "dashboard",
        speed,
        pacingMode,
        skipIdle,
        showPip,
        showCommArcs,
        showTrails,
        showCheckpoints,
        showZoneLabels,
        showAgentNames,
        showBubbles = true,
        showAmbience = true,
        mapViewStyle = "topdown",
        isoRotation = 0,
        threeCameraConfig,
        followAgentId,
        inspectedAgentId = null,
        signal,
        onProgress,
        onVisibilityChange,
    } = options;

    if (!data.ticks || data.ticks.length === 0) {
        throw new Error("Run này chưa có dữ liệu tick để xuất Video.");
    }

    const est = estimateExportDurationSeconds(data, speed, pacingMode, skipIdle);
    if (est.exceedsMax) {
        throw new Error(
            `Thời lượng ước tính (${Math.round(est.rawSeconds)}s) vượt trần an toàn ${MAX_EXPORT_SECONDS}s. Vui lòng tăng tốc độ lên tối thiểu ${est.recommendedMinSpeed}x.`
        );
    }

    const orderedCodecs = getOrderedVideoCodecs(formatPreference);
    const codec = orderedCodecs[0] || null;
    if (!codec) {
        throw new Error("Trình duyệt hiện tại không hỗ trợ Canvas captureStream / MediaRecorder để xuất Video.");
    }

    const width = resolution === "1080p" ? 1920 : 1280;
    const height = resolution === "1080p" ? 1080 : 720;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
        throw new Error("Không khởi tạo được Canvas2D context.");
    }

    const imageCache = new PlaybackImageCache(16);
    const index = buildPlaybackIndex(data);
    const startMs = index.minPlayheadMs;
    const endMs = index.maxPlayheadMs;
    const totalSpanMs = Math.max(1, endMs - startMs);
    const ar = Number(data.map?.map_aspect_ratio || 1.6);
    const effectiveShowPip = layoutMode === "clean" ? false : showPip;
    const layout = computePlaybackLayout(width, height, ar, effectiveShowPip, layoutMode);
    let terrainBitmaps: TerrainBitmapSet = {};
    const isoMotionMap = new Map<number, IsoAgentMotionState>();
    const stampCache = new IsometricStampCache();
    let exportMapViewStyle: MapViewStyle = mapViewStyle;
    let threeSession: { renderFrame: NonNullable<CanvasRenderOptions["threeFrameRenderer"]>; dispose: () => void } | null = null;

    const renderOpts: CanvasRenderOptions = {
        speed,
        pacingMode,
        showPip: effectiveShowPip,
        showCommArcs,
        showTrails,
        showCheckpoints,
        showZoneLabels,
        showAgentNames,
        showBubbles,
        showAmbience,
        mapViewStyle: exportMapViewStyle,
        followAgentId,
        inspectedAgentId: followAgentId ?? inspectedAgentId,
        terrainBitmaps,
        isoMotionMap,
        isoRotation,
        threeFrameRenderer: null,
        exportElapsedSec: 0,
        exportDtSec: 1 / EXPORT_FPS,
        layoutMode,
    };

    const handleVisibility = () => {
        onVisibilityChange?.(document.visibilityState === "hidden");
    };
    if (typeof document !== "undefined") {
        document.addEventListener("visibilitychange", handleVisibility);
    }

    let stream: MediaStream | null = null;
    let recorder: MediaRecorder | null = null;

    try {
        if (data.map?.image_url) {
            onProgress?.(2, "Đang nạp ảnh bản đồ 2D & khung hình đầu...");
            await imageCache.load(data.map.image_url, signal);
        } else if (mapViewStyle === "3d") {
            onProgress?.(2, "Đang dựng cảnh 3D WebGL để xuất Video...");
            try {
                const { createThreeVideoExportSession } = await import("./threeVideoExportRenderer");
                threeSession = await createThreeVideoExportSession({
                    data,
                    mapW: layout.mapW,
                    mapH: layout.mapH,
                    showAmbience,
                    showCommArcs,
                    showCheckpoints,
                    showZoneLabels,
                    showAgentNames,
                    showBubbles,
                    followAgentId,
                    inspectedAgentId,
                    threeCameraConfig,
                    signal,
                });
                renderOpts.threeFrameRenderer = threeSession.renderFrame;
            } catch {
                exportMapViewStyle = "isometric";
                renderOpts.mapViewStyle = "isometric";
                onProgress?.(3, "WebGL bận — tự động chuyển sang dựng Video 2.5D Isometric...");
                renderOpts.isoAssetStamps = await preloadZoneAssetStamps(
                    data.zones || [],
                    stampCache,
                    signal,
                    isoRotation
                );
            }
        } else if (exportMapViewStyle === "isometric") {
            onProgress?.(2, "Đang nạp ảnh bản đồ 2.5D & khung hình đầu...");
            renderOpts.isoAssetStamps = await preloadZoneAssetStamps(
                data.zones || [],
                stampCache,
                signal,
                isoRotation
            );
        } else {
            onProgress?.(2, "Đang nạp bản đồ nền & khung hình đầu...");
            const rasterScale = followAgentId !== null ? 1.65 : 1;
            terrainBitmaps = await prerenderTerrainBitmaps(
                data,
                Math.round(layout.mapW * rasterScale),
                Math.round(layout.mapH * rasterScale),
                signal
            );
            renderOpts.terrainBitmaps = terrainBitmaps;
        }

        let playheadMs = startMs;
        const firstFrame = evaluatePlaybackFrame(data, index, playheadMs, {
            pacingMode,
            isMobile: false,
            followAgentId,
            selectedAgentId: "ALL",
        });
        if (firstFrame.activePipCue?.screenshot_url) {
            await imageCache.load(firstFrame.activePipCue.screenshot_url, signal);
        }
        if (signal?.aborted) {
            throw new DOMException("Đã hủy xuất Video", "AbortError");
        }

        // Pre-paint Frame 0 before starting MediaRecorder (FND-08)
        renderPlaybackFrameToCanvas(ctx, width, height, data, firstFrame, renderOpts, imageCache);

        stream = canvas.captureStream(EXPORT_FPS);
        const bps = resolution === "1080p" ? 8_000_000 : 4_000_000;
        for (const cand of orderedCodecs) {
            try {
                recorder = new MediaRecorder(stream, { mimeType: cand.mimeType, videoBitsPerSecond: bps });
                break;
            } catch {
                recorder = null;
            }
        }
        if (!recorder) {
            recorder = new MediaRecorder(stream);
        }

        const chunks: BlobPart[] = [];
        const recorderDone = new Promise<void>((resolve, reject) => {
            if (!recorder) {
                reject(new Error("MediaRecorder không khả dụng."));
                return;
            }
            recorder.ondataavailable = (ev: BlobEvent) => {
                if (ev.data && ev.data.size > 0) {
                    chunks.push(ev.data);
                }
            };
            recorder.onerror = () => {
                reject(new Error("Lỗi ghi hình MediaRecorder."));
            };
            recorder.onstop = () => resolve();
        });

        recorder.start(250);
        const startWallMs = performance.now();
        let lastWallMs = startWallMs;
        let frameCount = 1;
        let reachedEnd = false;
        let nextShotCursor = 0;

        while (!reachedEnd) {
            if (signal?.aborted) {
                throw new DOMException("Đã hủy xuất Video", "AbortError");
            }
            await nextFramePause(signal);
            if (signal?.aborted) {
                throw new DOMException("Đã hủy xuất Video", "AbortError");
            }

            const now = performance.now();
            const elapsedSec = (now - startWallMs) / 1000;
            const deltaWallMs = Math.min(250, Math.max(16, now - lastWallMs));
            lastWallMs = now;
            renderOpts.exportElapsedSec = elapsedSec;
            renderOpts.exportDtSec = deltaWallMs / 1000;

            const stepRes = advancePlayhead(data, playheadMs, deltaWallMs, speed, pacingMode, skipIdle);
            playheadMs = stepRes.nextMs;
            reachedEnd = stepRes.reachedEnd;

            const frame = evaluatePlaybackFrame(data, index, playheadMs, {
                pacingMode,
                isMobile: false,
                followAgentId,
                selectedAgentId: "ALL",
            });

            // Opportunistically preload active and upcoming screenshots asynchronously
            if (showPip && frame.activePipCue?.screenshot_url) {
                void imageCache.load(frame.activePipCue.screenshot_url, signal);
            }
            if (showPip && index.screenshotCues.length > 0) {
                while (
                    nextShotCursor < index.screenshotCues.length &&
                    getCueEpochMs(index.screenshotCues[nextShotCursor], pacingMode) < playheadMs
                ) {
                    nextShotCursor += 1;
                }
                for (let k = nextShotCursor; k < Math.min(index.screenshotCues.length, nextShotCursor + 2); k += 1) {
                    void imageCache.load(index.screenshotCues[k].screenshot_url, signal);
                }
            }

            renderPlaybackFrameToCanvas(ctx, width, height, data, frame, renderOpts, imageCache);
            frameCount += 1;

            const pct = Math.min(98, Math.max(3, Math.round(((playheadMs - startMs) / totalSpanMs) * 95) + 2));
            onProgress?.(pct, `Đang xuất khung #${frameCount} (${frame.clock.time})...`);

            // Hold last frame briefly to satisfy minimum clip duration >= 2s
            if (reachedEnd && elapsedSec < MIN_EXPORT_SECONDS) {
                const remainMs = Math.min(2000, Math.round((MIN_EXPORT_SECONDS - elapsedSec) * 1000));
                const holdSteps = Math.max(1, Math.ceil(remainMs / (1000 / EXPORT_FPS)));
                for (let h = 0; h < holdSteps && !signal?.aborted; h += 1) {
                    await nextFramePause(signal);
                    renderPlaybackFrameToCanvas(ctx, width, height, data, frame, renderOpts, imageCache);
                    frameCount += 1;
                }
            }

            if (elapsedSec >= MAX_EXPORT_SECONDS) {
                reachedEnd = true;
            }
        }

        if (recorder.state !== "inactive") {
            recorder.stop();
        }
        await recorderDone;

        if (signal?.aborted) {
            throw new DOMException("Đã hủy xuất Video", "AbortError");
        }

        const actualMime = recorder.mimeType || codec.mimeType || "video/webm";
        const ext: "mp4" | "webm" = actualMime.toLowerCase().includes("mp4") ? "mp4" : "webm";
        const blob = new Blob(chunks, { type: actualMime });
        if (blob.size <= 0) {
            throw new Error("Tệp Video xuất ra bị rỗng (0 bytes). Hãy thử trình duyệt Chrome/Edge Desktop hoặc tăng thời lượng clip.");
        }

        const durationSec = Math.max(MIN_EXPORT_SECONDS, (performance.now() - startWallMs) / 1000);
        const filename = `urbansim_${data.meta.run_id}_${resolution}_${speed}x.${ext}`;
        onProgress?.(100, `Hoàn tất (${width}×${height} · ${(blob.size / (1024 * 1024)).toFixed(2)} MB)`);
        return {
            blob,
            mimeType: actualMime,
            extension: ext,
            filename,
            durationSec,
            frameCount,
            width,
            height,
        };
    } finally {
        if (typeof document !== "undefined") {
            document.removeEventListener("visibilitychange", handleVisibility);
        }
        if (recorder && recorder.state !== "inactive") {
            try {
                recorder.stop();
            } catch {
                // ignore stop errors on abort
            }
        }
        if (stream) {
            stream.getTracks().forEach((tr) => {
                try {
                    tr.stop();
                } catch {
                    // ignore
                }
            });
        }
        for (const c of Object.values(terrainBitmaps)) {
            if (c) {
                c.width = 0;
                c.height = 0;
            }
        }
        threeSession?.dispose();
        isoMotionMap.clear();
        stampCache.dispose();
        imageCache.dispose();
        canvas.width = 0;
        canvas.height = 0;
    }
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(() => {
        URL.revokeObjectURL(url);
    }, 15_000);
}
