import { fetchCustom } from "../../../components/fetch";
import type { IsometricAssetStamp } from "./isometricDioramaRenderer";

export interface StampLoadableZone {
    zone_key: string;
    stamp_image_url?: string | null;
    stamp_angle_urls?: Record<string, string> | null;
    stamp_scale?: number | null;
    stamp_anchor_x?: number | null;
    stamp_anchor_y?: number | null;
    stamp_version?: number | null;
}

const MAX_STAMP_RENDER_DIM = 512;

function loadImageElement(src: string): Promise<HTMLImageElement> {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.decoding = "async";
        img.onload = () => resolve(img);
        img.onerror = () => reject(new Error("Không thể giải mã hình ảnh Landmark Stamp"));
        img.src = src;
    });
}

function drawImageBoundedCanvas(img: HTMLImageElement, maxDim = MAX_STAMP_RENDER_DIM): HTMLCanvasElement {
    const natW = Math.max(1, img.naturalWidth || img.width || 256);
    const natH = Math.max(1, img.naturalHeight || img.height || 256);
    const scale = Math.min(1, maxDim / Math.max(natW, natH));
    const w = Math.max(1, Math.round(natW * scale));
    const h = Math.max(1, Math.round(natH * scale));
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (ctx) {
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(img, 0, 0, w, h);
    }
    return canvas;
}

function colorDistSq(
    r1: number,
    g1: number,
    b1: number,
    r2: number,
    g2: number,
    b2: number
): number {
    const dr = r1 - r2;
    const dg = g1 - g2;
    const db = b1 - b2;
    return dr * dr + dg * dg + db * db;
}

/**
 * Nếu ảnh raster chưa có nền trong suốt (cả 4 góc đều đục > 240 và cùng một màu nền phẳng như trắng/kem/xám),
 * thực hiện BFS flood-fill từ 4 viền để gỡ nền đồng nhất thành alpha=0 và giữ nguyên lõi công trình.
 */
export function removeCornerFlatBackground(
    source: HTMLCanvasElement,
    tolerance = 32
): HTMLCanvasElement {
    const w = source.width;
    const h = source.height;
    if (w < 4 || h < 4) return source;
    const ctx = source.getContext("2d");
    if (!ctx) return source;

    const imgData = ctx.getImageData(0, 0, w, h);
    const data = imgData.data;

    const corners: Array<[number, number]> = [
        [0, 0],
        [w - 1, 0],
        [0, h - 1],
        [w - 1, h - 1],
    ];
    let sumR = 0;
    let sumG = 0;
    let sumB = 0;
    for (const [cx, cy] of corners) {
        const idx = (cy * w + cx) * 4;
        if (data[idx + 3] < 240) {
            return source;
        }
        sumR += data[idx];
        sumG += data[idx + 1];
        sumB += data[idx + 2];
    }
    const bgR = Math.round(sumR / 4);
    const bgG = Math.round(sumG / 4);
    const bgB = Math.round(sumB / 4);

    // Đảm bảo cả 4 góc thực sự đồng nhất màu nền
    const cornerTolSq = tolerance * tolerance * 1.4;
    for (const [cx, cy] of corners) {
        const idx = (cy * w + cx) * 4;
        if (colorDistSq(data[idx], data[idx + 1], data[idx + 2], bgR, bgG, bgB) > cornerTolSq) {
            return source;
        }
    }

    const total = w * h;
    const visited = new Uint8Array(total);
    const queue = new Int32Array(total);
    let head = 0;
    let tail = 0;
    const tolSq = tolerance * tolerance * 3;
    const softTolSq = Math.pow(tolerance * 1.55, 2) * 3;

    const tryEnqueue = (x: number, y: number) => {
        if (x < 0 || x >= w || y < 0 || y >= h) return;
        const p = y * w + x;
        if (visited[p]) return;
        const idx = p * 4;
        if (data[idx + 3] < 20) {
            visited[p] = 1;
            queue[tail++] = p;
            return;
        }
        const distSq = colorDistSq(data[idx], data[idx + 1], data[idx + 2], bgR, bgG, bgB);
        if (distSq <= tolSq) {
            visited[p] = 1;
            data[idx + 3] = 0;
            queue[tail++] = p;
        } else if (distSq <= softTolSq) {
            // Khử răng cưa rìa mảnh khi giao với nền trắng/xám
            visited[p] = 1;
            const ratio = Math.min(1, Math.max(0, (distSq - tolSq) / Math.max(1, softTolSq - tolSq)));
            data[idx + 3] = Math.round(data[idx + 3] * ratio * 0.65);
        }
    };

    for (let x = 0; x < w; x += 1) {
        tryEnqueue(x, 0);
        tryEnqueue(x, h - 1);
    }
    for (let y = 1; y < h - 1; y += 1) {
        tryEnqueue(0, y);
        tryEnqueue(w - 1, y);
    }

    while (head < tail) {
        const cur = queue[head++];
        const cx = cur % w;
        const cy = (cur - cx) / w;
        tryEnqueue(cx - 1, cy);
        tryEnqueue(cx + 1, cy);
        tryEnqueue(cx, cy - 1);
        tryEnqueue(cx, cy + 1);
    }

    const out = document.createElement("canvas");
    out.width = w;
    out.height = h;
    const outCtx = out.getContext("2d");
    if (outCtx) {
        outCtx.putImageData(imgData, 0, 0);
    }
    return out;
}

/**
 * Cắt gọn vùng viền trong suốt thừa quanh công trình để chân đế bám khít điểm neo.
 */
export function trimCanvasAlpha(
    source: HTMLCanvasElement,
    padding = 2
): HTMLCanvasElement {
    const w = source.width;
    const h = source.height;
    const ctx = source.getContext("2d");
    if (!ctx || w === 0 || h === 0) return source;

    const data = ctx.getImageData(0, 0, w, h).data;
    let minX = w;
    let minY = h;
    let maxX = -1;
    let maxY = -1;

    for (let y = 0; y < h; y += 1) {
        const rowOffset = y * w * 4;
        for (let x = 0; x < w; x += 1) {
            if (data[rowOffset + x * 4 + 3] > 12) {
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
            }
        }
    }

    if (maxX < minX || maxY < minY) {
        return source;
    }

    const sx = Math.max(0, minX - padding);
    const sy = Math.max(0, minY - padding);
    const ex = Math.min(w - 1, maxX + padding);
    const ey = Math.min(h - 1, maxY + padding);
    const tw = Math.max(1, ex - sx + 1);
    const th = Math.max(1, ey - sy + 1);

    const out = document.createElement("canvas");
    out.width = tw;
    out.height = th;
    const outCtx = out.getContext("2d");
    if (outCtx) {
        outCtx.drawImage(source, sx, sy, tw, th, 0, 0, tw, th);
    }
    return out;
}

function canvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
    return new Promise((resolve, reject) => {
        canvas.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error("Không thể xuất PNG từ Canvas"));
        }, "image/png");
    });
}

function blobToDataUrl(blob: Blob): Promise<string> {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("Không đọc được dữ liệu Blob"));
        reader.readAsDataURL(blob);
    });
}

/**
 * Thu gọn ảnh chụp thực tế Landmark về cạnh dài <= maxDim (mặc định 1024px)
 * để gửi Vision / Image-Edits nhanh, nhẹ, không vượt trần payload.
 */
export async function prepareReferencePhotoDataUrl(
    fileOrBlob: Blob,
    maxDim = 1024
): Promise<{ dataUrl: string; width: number; height: number }> {
    const objectUrl = URL.createObjectURL(fileOrBlob);
    try {
        const img = await loadImageElement(objectUrl);
        const natW = Math.max(1, img.naturalWidth || img.width || 512);
        const natH = Math.max(1, img.naturalHeight || img.height || 512);
        const scale = Math.min(1, maxDim / Math.max(natW, natH));
        const w = Math.max(1, Math.round(natW * scale));
        const h = Math.max(1, Math.round(natH * scale));
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
            throw new Error("Không khởi tạo được Canvas2D để nén ảnh tham chiếu");
        }
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(img, 0, 0, w, h);
        const mime =
            fileOrBlob.type === "image/png" && w * h <= 450_000
                ? "image/png"
                : "image/jpeg";
        const dataUrl =
            mime === "image/png"
                ? canvas.toDataURL("image/png")
                : canvas.toDataURL("image/jpeg", 0.88);
        return { dataUrl, width: w, height: h };
    } finally {
        URL.revokeObjectURL(objectUrl);
    }
}

/**
 * Chuẩn hóa bản xem trước (data URL từ AI hoặc tệp upload) thành Blob sạch để lưu Backend.
 */
export async function processStampDataUrlToBlob(
    dataUrl: string,
    opts?: { removeFlatBg?: boolean }
): Promise<{ blob: Blob; filenameExt: "png" | "svg"; previewDataUrl: string }> {
    const trimmed = (dataUrl || "").trim();
    if (trimmed.startsWith("data:image/svg+xml")) {
        const resp = await fetch(trimmed);
        const blob = await resp.blob();
        return {
            blob,
            filenameExt: "svg",
            previewDataUrl: trimmed,
        };
    }

    const img = await loadImageElement(trimmed);
    let canvas = drawImageBoundedCanvas(img, MAX_STAMP_RENDER_DIM);
    if (opts?.removeFlatBg !== false) {
        canvas = removeCornerFlatBackground(canvas);
    }
    canvas = trimCanvasAlpha(canvas, 2);
    const blob = await canvasToPngBlob(canvas);
    const cleanUrl = await blobToDataUrl(blob);
    return {
        blob,
        filenameExt: "png",
        previewDataUrl: cleanUrl,
    };
}

export class IsometricStampCache {
    private readonly resolved = new Map<string, HTMLCanvasElement>();
    private readonly inflight = new Map<string, Promise<HTMLCanvasElement | null>>();
    private readonly failed = new Set<string>();

    getCached(url: string): HTMLCanvasElement | null {
        return this.resolved.get(url) ?? null;
    }

    async load(url: string, signal?: AbortSignal): Promise<HTMLCanvasElement | null> {
        const cleanUrl = (url || "").trim();
        if (!cleanUrl || signal?.aborted) return null;
        const cached = this.resolved.get(cleanUrl);
        if (cached) return cached;
        if (this.failed.has(cleanUrl)) return null;

        const existing = this.inflight.get(cleanUrl);
        if (existing) {
            const res = await existing;
            return signal?.aborted ? null : res;
        }

        const promise = (async () => {
            let objectUrl: string | null = null;
            try {
                // Không truyền AbortSignal của một effect riêng lẻ vào shared fetch để tránh
                // cleanup của render cũ làm hỏng request mà render mới đang chờ dùng chung.
                const resp = await fetchCustom(cleanUrl);
                if (!resp.ok) {
                    this.failed.add(cleanUrl);
                    return null;
                }
                const blob = await resp.blob();
                if (!blob || blob.size === 0) {
                    this.failed.add(cleanUrl);
                    return null;
                }
                const isSvg = blob.type.includes("svg") || cleanUrl.toLowerCase().includes(".svg");
                objectUrl = URL.createObjectURL(blob);
                const img = await loadImageElement(objectUrl);

                let canvas = drawImageBoundedCanvas(img, MAX_STAMP_RENDER_DIM);
                if (!isSvg) {
                    canvas = removeCornerFlatBackground(canvas);
                }
                canvas = trimCanvasAlpha(canvas, 2);
                this.resolved.set(cleanUrl, canvas);
                return canvas;
            } catch {
                this.failed.add(cleanUrl);
                return null;
            } finally {
                if (objectUrl) {
                    URL.revokeObjectURL(objectUrl);
                }
                this.inflight.delete(cleanUrl);
            }
        })();

        this.inflight.set(cleanUrl, promise);
        const result = await promise;
        return signal?.aborted ? null : result;
    }

    dispose(): void {
        this.resolved.clear();
        this.inflight.clear();
        this.failed.clear();
    }
}

export function resolveZoneStampUrlForAngle(
    z: StampLoadableZone,
    rotation: 0 | 90 | 180 | 270 = 0
): string {
    const angleUrl = z.stamp_angle_urls?.[String(rotation)];
    if (typeof angleUrl === "string" && angleUrl.trim()) {
        return angleUrl.trim();
    }
    return (z.stamp_image_url || "").trim();
}

export function buildSyncStampsFromCache(
    zones: StampLoadableZone[],
    cache: IsometricStampCache,
    rotation: 0 | 90 | 180 | 270 = 0
): Record<string, IsometricAssetStamp> {
    const map: Record<string, IsometricAssetStamp> = {};
    for (const z of zones) {
        const url = resolveZoneStampUrlForAngle(z, rotation);
        if (!url) continue;
        const canvas = cache.getCached(url);
        if (!canvas) continue;
        map[z.zone_key] = {
            image: canvas,
            scale: typeof z.stamp_scale === "number" && z.stamp_scale > 0 ? z.stamp_scale : 1.0,
            footAnchorX:
                typeof z.stamp_anchor_x === "number" ? z.stamp_anchor_x : 0.5,
            footAnchorY:
                typeof z.stamp_anchor_y === "number" ? z.stamp_anchor_y : 0.85,
        };
    }
    return map;
}

export async function preloadZoneAssetStamps(
    zones: StampLoadableZone[],
    cache: IsometricStampCache,
    signal?: AbortSignal,
    rotation: 0 | 90 | 180 | 270 = 0
): Promise<Record<string, IsometricAssetStamp>> {
    const urls = Array.from(
        new Set(
            zones
                .map((z) => resolveZoneStampUrlForAngle(z, rotation))
                .filter((u) => u.length > 0)
        )
    );
    if (urls.length > 0) {
        await Promise.all(urls.map((u) => cache.load(u, signal)));
    }
    return buildSyncStampsFromCache(zones, cache, rotation);
}
