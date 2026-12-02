import * as THREE from "three";
import { Line2 } from "three/examples/jsm/lines/Line2.js";
import { LineGeometry } from "three/examples/jsm/lines/LineGeometry.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import type { ReplayCommArc } from "./playbackEngine";

export const MAX_VISIBLE_COMM_ARCS = 6;
export const COMM_ARC_PULSE_CYCLE_SEC = 1.6;
export const COMM_ARC_DASH_FLOW_PX_PER_SEC = 14;

export interface CommArcPalette {
    lineColor: string;
    beadColor: string;
    beadHaloColor: string;
}

const STREAM_PALETTES: Record<string, CommArcPalette> = {
    INCIDENT: {
        lineColor: "#ea580c",
        beadColor: "#fde047",
        beadHaloColor: "#ffffff",
    },
    ATLAS: {
        lineColor: "#0891b2",
        beadColor: "#fbbf24",
        beadHaloColor: "#ffffff",
    },
    SOCIAL: {
        lineColor: "#db2777",
        beadColor: "#fbbf24",
        beadHaloColor: "#ffffff",
    },
    COMM: {
        lineColor: "#7c3aed",
        beadColor: "#fbbf24",
        beadHaloColor: "#ffffff",
    },
};

function clampNumber(value: number, min: number, max: number): number {
    return Math.max(min, Math.min(max, value));
}

/**
 * Single Source of Truth cho bảng màu Tia COMM trên 2D, 2.5D, 3D và Video Export.
 */
export function resolveCommArcPalette(stream: string): CommArcPalette {
    const key = (stream || "").trim().toUpperCase();
    return STREAM_PALETTES[key] || STREAM_PALETTES.COMM;
}

/**
 * Trả về màu nét chính của tia theo stream.
 */
export function resolveCommArcColor(stream: string): string {
    return resolveCommArcPalette(stream).lineColor;
}

/**
 * Ưu tiên các tia liên quan đến persona đang chọn/theo dõi và giới hạn tối đa `limit` tia.
 */
export function prioritizeCommArcs(
    arcs: ReplayCommArc[],
    focusedAgentId?: number | null,
    limit: number = MAX_VISIBLE_COMM_ARCS
): ReplayCommArc[] {
    if (!arcs || arcs.length === 0 || limit <= 0) return [];
    const hasFocus = focusedAgentId !== null && focusedAgentId !== undefined;
    return [...arcs]
        .sort((a, b) => {
            if (hasFocus) {
                const aFocused = a.fromAgentId === focusedAgentId || a.toAgentId === focusedAgentId ? 0 : 1;
                const bFocused = b.fromAgentId === focusedAgentId || b.toAgentId === focusedAgentId ? 0 : 1;
                if (aFocused !== bFocused) return aFocused - bFocused;
            }
            return b.seq - a.seq;
        })
        .slice(0, limit);
}

/**
 * Pha di chuyển tuần hoàn [0, 1) của hạt tín hiệu từ người gửi -> người nhận,
 * lệch pha nhẹ theo `seq` để nhiều tia không chạy đồng loạt.
 */
export function computeCommArcPulsePhase(timeSec: number, seq: number): number {
    const safeSec = Number.isFinite(timeSec) && timeSec >= 0 ? timeSec : 0;
    const seqOffset = (Math.abs(Number.isFinite(seq) ? seq : 0) * 0.23) % 1;
    const raw = (safeSec / COMM_ARC_PULSE_CYCLE_SEC + seqOffset) % 1;
    return raw < 0 ? raw + 1 : raw;
}

export interface CommArcScreenMetrics {
    lineWidthPx: number;
    dashPx: number;
    gapPx: number;
    dashOffsetPx: number;
    beadRadiusPx: number;
    beadStrokePx: number;
    opacity: number;
}

export interface CommArcScreenMetricOptions {
    isHighlighted?: boolean;
    timeSec?: number;
    scaleHint?: number;
}

/**
 * Screen-Space Clamped Sizing (gamma = 0.25):
 * giữ kích thước tia nét đứt và hạt tín hiệu ổn định trong khoảng min-max theo pixel màn hình khi zoom.
 */
export function computeCommArcScreenMetrics(
    zoomFactor: number,
    options?: CommArcScreenMetricOptions
): CommArcScreenMetrics {
    const safeZoom = clampNumber(Number.isFinite(zoomFactor) ? zoomFactor : 1, 0.25, 8);
    const scaleHint = clampNumber(
        options?.scaleHint !== undefined && Number.isFinite(options.scaleHint) ? options.scaleHint : 1,
        0.75,
        1.6
    );
    const damp = Math.pow(safeZoom, 0.25);
    const hl = Boolean(options?.isHighlighted);

    const lineWidthPx = clampNumber(2.0 * damp + (hl ? 0.4 : 0), 1.5, hl ? 3.0 : 2.6) * scaleHint;
    const dashPx = clampNumber(7.0 * damp, 5.5, 9.0) * scaleHint;
    const gapPx = clampNumber(5.0 * damp, 4.0, 6.5) * scaleHint;
    const periodPx = dashPx + gapPx;
    const safeTime = options?.timeSec !== undefined && Number.isFinite(options.timeSec) ? Math.max(0, options.timeSec) : 0;
    const dashOffsetPx = -((safeTime * COMM_ARC_DASH_FLOW_PX_PER_SEC * scaleHint) % periodPx);
    const beadRadiusPx = clampNumber(3.8 * damp + (hl ? 0.6 : 0), 3.0, hl ? 5.4 : 4.8) * scaleHint;
    const beadStrokePx = clampNumber(1.3 * scaleHint, 1.0, 2.0);
    const opacity = hl ? 0.88 : 0.68;

    return {
        lineWidthPx,
        dashPx,
        gapPx,
        dashOffsetPx,
        beadRadiusPx,
        beadStrokePx,
        opacity,
    };
}

/**
 * Quy đổi 1 CSS pixel màn hình tại `worldPoint` ra world units của Three.js PerspectiveCamera.
 */
export function computeWorldUnitsPerCssPx(
    camera: THREE.PerspectiveCamera,
    worldPoint: THREE.Vector3,
    viewportHeightPx: number
): number {
    const dist = Math.max(6, camera.position.distanceTo(worldPoint));
    const fovRad = (camera.fov * Math.PI) / 180;
    return (2 * dist * Math.tan(fovRad * 0.5)) / Math.max(240, viewportHeightPx);
}

/**
 * Quy đổi khoảng cách camera 3D sang hệ số zoom tương đương với 2D/2.5D để áp dụng chung dải Min-Max.
 */
export function compute3DCommZoomFactor(
    camera: THREE.PerspectiveCamera,
    worldPoint: THREE.Vector3,
    refDistance: number = 110
): number {
    const dist = Math.max(8, camera.position.distanceTo(worldPoint));
    return clampNumber(refDistance / dist, 0.45, 5.5);
}

const ARC_CURVE_SEGMENTS = 24;

interface ThreeArcSlot {
    line: Line2;
    material: LineMaterial;
    bead: THREE.Mesh;
    beadMat: THREE.MeshBasicMaterial;
    halo: THREE.Mesh;
    haloMat: THREE.MeshBasicMaterial;
    curve: THREE.QuadraticBezierCurve3;
    lastP0: THREE.Vector3;
    lastP2: THREE.Vector3;
    mid: THREE.Vector3;
    initialized: boolean;
}

export interface ThreeCommArcUpdateParams {
    arcs: ReplayCommArc[];
    showCommArcs: boolean;
    camera: THREE.PerspectiveCamera;
    viewportWidth: number;
    viewportHeight: number;
    timeSec: number;
    focusedAgentId?: number | null;
    resolveEndpoint: (agentId: number, fallbackX: number, fallbackY: number, out: THREE.Vector3) => void;
    scaleHint?: number;
}

function updateLineGeometryInPlace(
    line: Line2,
    points: THREE.Vector3[],
    flatScratch: Float32Array
): boolean {
    const geom = line.geometry;
    const startAttr = geom.getAttribute("instanceStart") as THREE.InterleavedBufferAttribute | undefined;
    const distAttr = geom.getAttribute("instanceDistanceStart") as THREE.InterleavedBufferAttribute | undefined;
    const expectedSegments = points.length - 1;
    if (
        !startAttr ||
        !distAttr ||
        startAttr.count !== expectedSegments ||
        !(startAttr.data?.array instanceof Float32Array) ||
        !(distAttr.data?.array instanceof Float32Array)
    ) {
        for (let i = 0; i < points.length; i++) {
            const p = points[i];
            flatScratch[i * 3] = p.x;
            flatScratch[i * 3 + 1] = p.y;
            flatScratch[i * 3 + 2] = p.z;
        }
        geom.setPositions(flatScratch);
        line.computeLineDistances();
        return true;
    }

    const segArr = startAttr.data.array as Float32Array;
    const distArr = distAttr.data.array as Float32Array;
    if (segArr.length < expectedSegments * 6 || distArr.length < expectedSegments * 2) {
        return false;
    }

    let cumDist = 0;
    for (let i = 0; i < expectedSegments; i++) {
        const a = points[i];
        const b = points[i + 1];
        const base6 = i * 6;
        segArr[base6] = a.x;
        segArr[base6 + 1] = a.y;
        segArr[base6 + 2] = a.z;
        segArr[base6 + 3] = b.x;
        segArr[base6 + 4] = b.y;
        segArr[base6 + 5] = b.z;

        const segLen = a.distanceTo(b);
        const base2 = i * 2;
        distArr[base2] = cumDist;
        cumDist += segLen;
        distArr[base2 + 1] = cumDist;
    }

    startAttr.data.needsUpdate = true;
    distAttr.data.needsUpdate = true;
    geom.computeBoundingBox();
    geom.computeBoundingSphere();
    return true;
}

/**
 * Bộ điều khiển lớp Tia COMM 3D dùng pool cố định (zero-reallocation ở 60fps):
 * - Dùng Line2 + LineMaterial (worldUnits: false) để nét đứt có bề rộng pixel thật trên mọi GPU.
 * - Dùng UnitSphereGeometry dùng chung và scale theo worldPerPx tại vị trí tức thời của quả cầu.
 */
export class ThreeCommArcLayerController {
    private readonly parentGroup: THREE.Group;
    private readonly sharedBeadGeo: THREE.SphereGeometry;
    private readonly slots: ThreeArcSlot[] = [];
    private readonly tmpP0 = new THREE.Vector3();
    private readonly tmpP2 = new THREE.Vector3();
    private readonly tmpBeadPos = new THREE.Vector3();
    private readonly samplePoints: THREE.Vector3[];
    private readonly flatScratch: Float32Array;
    private disposed = false;

    constructor(parentGroup: THREE.Group) {
        this.parentGroup = parentGroup;
        this.sharedBeadGeo = new THREE.SphereGeometry(1, 14, 12);
        this.samplePoints = Array.from({ length: ARC_CURVE_SEGMENTS + 1 }, () => new THREE.Vector3());
        this.flatScratch = new Float32Array((ARC_CURVE_SEGMENTS + 1) * 3);

        for (let i = 0; i < MAX_VISIBLE_COMM_ARCS; i++) {
            const material = new LineMaterial({
                color: 0x7c3aed,
                linewidth: 2,
                worldUnits: false,
                dashed: true,
                dashScale: 1,
                dashSize: 1,
                gapSize: 0.7,
                transparent: true,
                opacity: 0.68,
                depthWrite: false,
                alphaToCoverage: false,
            });
            const geometry = new LineGeometry();
            const line = new Line2(geometry, material);
            line.frustumCulled = false;
            line.visible = false;
            line.renderOrder = 3;

            const beadMat = new THREE.MeshBasicMaterial({
                color: 0xfbbf24,
                depthTest: true,
            });
            const bead = new THREE.Mesh(this.sharedBeadGeo, beadMat);
            bead.visible = false;
            bead.renderOrder = 4;

            const haloMat = new THREE.MeshBasicMaterial({
                color: 0xffffff,
                transparent: true,
                opacity: 0.42,
                depthWrite: false,
            });
            const halo = new THREE.Mesh(this.sharedBeadGeo, haloMat);
            halo.visible = false;
            halo.renderOrder = 3;

            this.parentGroup.add(line, halo, bead);
            this.slots.push({
                line,
                material,
                bead,
                beadMat,
                halo,
                haloMat,
                curve: new THREE.QuadraticBezierCurve3(),
                lastP0: new THREE.Vector3(),
                lastP2: new THREE.Vector3(),
                mid: new THREE.Vector3(),
                initialized: false,
            });
        }
    }

    update(params: ThreeCommArcUpdateParams): void {
        if (this.disposed) return;
        const {
            arcs,
            showCommArcs,
            camera,
            viewportWidth,
            viewportHeight,
            timeSec,
            focusedAgentId,
            resolveEndpoint,
            scaleHint,
        } = params;

        if (!showCommArcs || arcs.length === 0) {
            for (const slot of this.slots) {
                slot.line.visible = false;
                slot.bead.visible = false;
                slot.halo.visible = false;
            }
            return;
        }

        const safeW = Math.max(240, viewportWidth);
        const safeH = Math.max(240, viewportHeight);
        const visibleArcs = prioritizeCommArcs(arcs, focusedAgentId, MAX_VISIBLE_COMM_ARCS);

        for (let i = 0; i < this.slots.length; i++) {
            const slot = this.slots[i];
            if (i >= visibleArcs.length) {
                slot.line.visible = false;
                slot.bead.visible = false;
                slot.halo.visible = false;
                continue;
            }

            const arc = visibleArcs[i];
            resolveEndpoint(arc.fromAgentId, arc.fromX, arc.fromY, this.tmpP0);
            resolveEndpoint(arc.toAgentId, arc.toX, arc.toY, this.tmpP2);

            slot.mid.copy(this.tmpP0).add(this.tmpP2).multiplyScalar(0.5);
            slot.mid.y += Math.max(4.5, this.tmpP0.distanceTo(this.tmpP2) * 0.28);

            const endpointsChanged =
                !slot.initialized ||
                this.tmpP0.distanceToSquared(slot.lastP0) > 0.001 ||
                this.tmpP2.distanceToSquared(slot.lastP2) > 0.001;

            if (endpointsChanged) {
                slot.lastP0.copy(this.tmpP0);
                slot.lastP2.copy(this.tmpP2);
                slot.curve.v0.copy(this.tmpP0);
                slot.curve.v1.copy(slot.mid);
                slot.curve.v2.copy(this.tmpP2);

                for (let k = 0; k <= ARC_CURVE_SEGMENTS; k++) {
                    slot.curve.getPoint(k / ARC_CURVE_SEGMENTS, this.samplePoints[k]);
                }

                if (!slot.initialized) {
                    for (let k = 0; k <= ARC_CURVE_SEGMENTS; k++) {
                        const pt = this.samplePoints[k];
                        this.flatScratch[k * 3] = pt.x;
                        this.flatScratch[k * 3 + 1] = pt.y;
                        this.flatScratch[k * 3 + 2] = pt.z;
                    }
                    slot.line.geometry.setPositions(this.flatScratch);
                    slot.line.computeLineDistances();
                    slot.initialized = true;
                } else {
                    const updated = updateLineGeometryInPlace(slot.line, this.samplePoints, this.flatScratch);
                    if (!updated) {
                        for (let k = 0; k <= ARC_CURVE_SEGMENTS; k++) {
                            const pt = this.samplePoints[k];
                            this.flatScratch[k * 3] = pt.x;
                            this.flatScratch[k * 3 + 1] = pt.y;
                            this.flatScratch[k * 3 + 2] = pt.z;
                        }
                        slot.line.geometry.setPositions(this.flatScratch);
                        slot.line.computeLineDistances();
                    }
                }
            }

            const isHighlighted =
                focusedAgentId !== null &&
                focusedAgentId !== undefined &&
                (arc.fromAgentId === focusedAgentId || arc.toAgentId === focusedAgentId);
            const zoomFactor = compute3DCommZoomFactor(camera, slot.mid);
            const metrics = computeCommArcScreenMetrics(zoomFactor, {
                isHighlighted,
                timeSec,
                scaleHint,
            });
            const palette = resolveCommArcPalette(arc.stream);
            const worldPerPxMid = computeWorldUnitsPerCssPx(camera, slot.mid, safeH);

            slot.material.color.set(palette.lineColor);
            slot.material.opacity = metrics.opacity;
            slot.material.linewidth = metrics.lineWidthPx;
            slot.material.resolution.set(safeW, safeH);
            slot.material.dashSize = Math.max(0.08, metrics.dashPx * worldPerPxMid);
            slot.material.gapSize = Math.max(0.06, metrics.gapPx * worldPerPxMid);
            slot.material.dashOffset = metrics.dashOffsetPx * worldPerPxMid;

            const phase = computeCommArcPulsePhase(timeSec, arc.seq);
            slot.curve.getPoint(phase, this.tmpBeadPos);
            const worldPerPxBead = computeWorldUnitsPerCssPx(camera, this.tmpBeadPos, safeH);
            const beadRadiusWorld = clampNumber(metrics.beadRadiusPx * worldPerPxBead, 0.05, 1.6);

            slot.beadMat.color.set(palette.beadColor);
            slot.bead.position.copy(this.tmpBeadPos);
            slot.bead.scale.setScalar(beadRadiusWorld);

            slot.haloMat.color.set(palette.beadHaloColor);
            slot.halo.position.copy(this.tmpBeadPos);
            slot.halo.scale.setScalar(beadRadiusWorld * 1.32);

            slot.line.visible = true;
            slot.bead.visible = true;
            slot.halo.visible = true;
        }
    }

    dispose(): void {
        if (this.disposed) return;
        this.disposed = true;
        for (const slot of this.slots) {
            this.parentGroup.remove(slot.line, slot.halo, slot.bead);
            slot.line.geometry.dispose();
            slot.material.dispose();
            slot.beadMat.dispose();
            slot.haloMat.dispose();
        }
        this.slots.length = 0;
        this.sharedBeadGeo.dispose();
    }
}
