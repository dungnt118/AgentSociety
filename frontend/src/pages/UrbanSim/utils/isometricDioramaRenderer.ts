import type {
    AgentStatusRow,
    PhysicalAssetsLiveSnapshot,
    RunScientificTruthSummary,
    UrbanSimCheckpoint,
    UrbanSimPlacedAsset,
    UrbanSimVehicle,
    WorldEventsState,
} from "../../../services/urbanSimApi";
import {
    computeCommArcPulsePhase,
    computeCommArcScreenMetrics,
    prioritizeCommArcs,
    resolveCommArcPalette,
} from "./commArcVisuals";
import {
    CanvasSpeechBubble,
    CanvasThoughtBubble,
    clampPct,
    formatShortAgentName,
    PositionedAgent,
    ReplayCommArc,
    ReplayEventBadge,
} from "./playbackEngine";
import {
    CheckpointLandmark,
    CompiledUrbanWorldScene,
    CompiledZoneScene,
    LampProp,
    resolveSpriteAppearance,
    resolveTreePalette,
    routePolylineThroughCorridors,
    TreeProp,
} from "./urbanWorldScene";

export type MapViewStyle = "isometric" | "3d" | "topdown";
export type IsoFacingDir = "SE" | "SW" | "NE" | "NW";
export type IsoRotationAngle = 0 | 90 | 180 | 270;

export function rotateIsoUV(
    u: number,
    v: number,
    rotation: IsoRotationAngle = 0
): { u: number; v: number } {
    if (rotation === 90) return { u: 100 - v, v: u };
    if (rotation === 180) return { u: 100 - u, v: 100 - v };
    if (rotation === 270) return { u: v, v: 100 - u };
    return { u, v };
}

export function unrotateIsoUV(
    u: number,
    v: number,
    rotation: IsoRotationAngle = 0
): { u: number; v: number } {
    if (rotation === 90) return { u: v, v: 100 - u };
    if (rotation === 180) return { u: 100 - u, v: 100 - v };
    if (rotation === 270) return { u: 100 - v, v: u };
    return { u, v };
}

function rotateIsoDelta(
    du: number,
    dv: number,
    rotation: IsoRotationAngle = 0
): { du: number; dv: number } {
    if (rotation === 90) return { du: -dv, dv: du };
    if (rotation === 180) return { du: -du, dv: -dv };
    if (rotation === 270) return { du: dv, dv: -du };
    return { du, dv };
}

function rotateCompiledWorldScene(
    scene: CompiledUrbanWorldScene,
    rotation: IsoRotationAngle
): CompiledUrbanWorldScene {
    if (rotation === 0) return scene;
    const zones = scene.zones.map((cz) => {
        const pts = cz.points.map((pt) => {
            const rp = rotateIsoUV(Number(pt[0]), Number(pt[1]), rotation);
            return [rp.u, rp.v] as [number, number];
        });
        let minX = 100;
        let minY = 100;
        let maxX = 0;
        let maxY = 0;
        for (const p of pts) {
            if (p[0] < minX) minX = p[0];
            if (p[1] < minY) minY = p[1];
            if (p[0] > maxX) maxX = p[0];
            if (p[1] > maxY) maxY = p[1];
        }
        const rd = rotateIsoUV(cz.door.x, cz.door.y, rotation);
        const rw = rotateIsoUV(cz.door.walkX, cz.door.walkY, rotation);
        return {
            ...cz,
            points: pts,
            bbox: {
                minX,
                minY,
                maxX,
                maxY,
                w: Math.max(1, maxX - minX),
                h: Math.max(1, maxY - minY),
                cx: (minX + maxX) * 0.5,
                cy: (minY + maxY) * 0.5,
            },
            door: {
                ...cz.door,
                x: rd.u,
                y: rd.v,
                walkX: rw.u,
                walkY: rw.v,
            },
        };
    });
    const walkways = scene.walkways.map((seg) => {
        const p1 = rotateIsoUV(seg.x1, seg.y1, rotation);
        const p2 = rotateIsoUV(seg.x2, seg.y2, rotation);
        return { ...seg, x1: p1.u, y1: p1.v, x2: p2.u, y2: p2.v };
    });
    const trees = scene.trees.map((tr) => {
        const p = rotateIsoUV(tr.x, tr.y, rotation);
        return { ...tr, x: p.u, y: p.v };
    });
    const lamps = scene.lamps.map((lp) => {
        const p = rotateIsoUV(lp.x, lp.y, rotation);
        return { ...lp, x: p.u, y: p.v };
    });
    const landmarks = scene.landmarks.map((lm) => {
        const p = rotateIsoUV(lm.x, lm.y, rotation);
        return { ...lm, x: p.u, y: p.v };
    });
    return {
        ...scene,
        zones,
        walkways,
        trees,
        lamps,
        landmarks,
    };
}

export interface IsometricAssetStamp {
    image: HTMLImageElement | ImageBitmap | HTMLCanvasElement;
    footAnchorX?: number;
    footAnchorY?: number;
    scale?: number;
}

export interface IsoAgentMotionState {
    sx: number;
    sy: number;
    stridePhase: number;
    facing: IsoFacingDir;
    lastWallMs: number;
}

export interface IsoHitTarget {
    agentId: number;
    screenX: number;
    screenY: number;
    radius: number;
    headY: number;
}

export interface IsoZoneHitTarget {
    zoneId: string;
    zoneKey: string;
    name: string;
    groundPolygon: Array<{ x: number; y: number }>;
    bounds: { x: number; y: number; w: number; h: number };
    anchorPos: { x: number; y: number };
}

export interface IsoCheckpointHitTarget {
    checkpointId: string;
    checkpointKey: string;
    name: string;
    screenX: number;
    screenY: number;
    radius: number;
}

export interface IsoViewportTransform {
    width: number;
    height: number;
    effZoom: number;
    effPanX: number;
    effPanY: number;
    viewCx: number;
    viewCy: number;
    rotation: IsoRotationAngle;
    viewportToWorldUV: (screenX: number, screenY: number) => { u: number; v: number };
    worldUVToViewport: (u: number, v: number, z?: number) => { x: number; y: number };
}

export function isPointInIsoPolygon(
    px: number,
    py: number,
    poly: Array<{ x: number; y: number }>
): boolean {
    if (poly.length < 3) return false;
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const xi = poly[i].x;
        const yi = poly[i].y;
        const xj = poly[j].x;
        const yj = poly[j].y;
        const intersect =
            yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-9) + xi;
        if (intersect) inside = !inside;
    }
    return inside;
}

export interface IsoRenderResult {
    hitTargets: IsoHitTarget[];
    zoneHitTargets: IsoZoneHitTarget[];
    checkpointHitTargets: IsoCheckpointHitTarget[];
    selectedScreenPos: { x: number; y: number } | null;
    selectedZoneScreenPos: { x: number; y: number } | null;
    viewportTransform: IsoViewportTransform;
    settled: boolean;
}

export interface IsoRenderSceneInput {
    worldScene: CompiledUrbanWorldScene;
    checkpoints: UrbanSimCheckpoint[];
    positionedAgents: PositionedAgent[];
    commArcs: ReplayCommArc[];
    eventBadges: ReplayEventBadge[];
    speechBubbles: CanvasSpeechBubble[];
    thoughtBubbles: CanvasThoughtBubble[];
    worldEvents?: WorldEventsState;
    clockHour: number;
    showAmbience: boolean;
    showCommArcs: boolean;
    showTrails: boolean;
    showCheckpoints: boolean;
    showZoneLabels: boolean;
    showAgentNames: boolean;
    showBubbles: boolean;
    followAgentId: number | null;
    selectedAgentId: number | null;
    hoveredAgentId: number | null;
    selectedZoneId?: string | null;
    hoveredZoneId?: string | null;
    scientificTruth?: RunScientificTruthSummary | null;
    /** Optional Stage 2 AI Landmark Stamp overrides keyed by zone_key / checkpoint_key. */
    assetStamps?: Record<string, IsometricAssetStamp>;
    /** Discrete 4-way isometric view rotation (0 / 90 / 180 / 270 degrees). */
    rotation?: IsoRotationAngle;
    /** Interactive camera zoom multiplier (default 1.0). */
    cameraZoom?: number;
    /** Interactive camera horizontal pan offset in px (default 0). */
    cameraPanX?: number;
    /** Interactive camera vertical pan offset in px (default 0). */
    cameraPanY?: number;
    /** Mutable motion map for 60 FPS smooth damping & distance-driven stride. */
    motionMap?: Map<number, IsoAgentMotionState>;
    /** Optional Phase 4 live/static physical assets & vehicles for 2.5D runtime animation. */
    placedAssets?: UrbanSimPlacedAsset[];
    vehicles?: UrbanSimVehicle[];
    livePhysicalAssets?: PhysicalAssetsLiveSnapshot | null;
    /** Current wall timestamp (ms) for subtle water ripple & motion dt. */
    wallTimeMs?: number;
    /** Simulation playhead timestamp (ms), if available. */
    simTimeMs?: number;
    /** Suppress outer scientific pill when parent container renders its own pill (e.g. Video HUD handles it). */
    hideTruthBadge?: boolean;
    /** Disable smooth damping when seeking/scrubbing abruptly. */
    snapMotion?: boolean;
}

const FONT_FAMILY =
    "Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', sans-serif";

interface IsoPoint {
    x: number;
    y: number;
}

interface IsoProjector {
    halfW: number;
    halfH: number;
    unit: number;
    zScale: number;
    originX: number;
    originY: number;
    project: (u: number, v: number, z?: number) => IsoPoint;
    unproject: (screenX: number, screenY: number, z?: number) => { u: number; v: number };
}

function createIsoProjector(width: number, height: number): IsoProjector {
    const topPad = height * 0.16;
    const bottomPad = height * 0.085;
    const availH = Math.max(80, height - topPad - bottomPad);
    const halfH = Math.min(width * 0.242, availH * 0.495);
    const halfW = halfH * 2.0;
    const originX = width * 0.5;
    const originY = topPad + Math.max(0, (availH - halfH * 2) * 0.52);
    const unit = halfW / 100;
    const zScale = unit * 1.15;

    const project = (u: number, v: number, z = 0): IsoPoint => ({
        x: originX + ((u - v) / 100) * halfW,
        y: originY + ((u + v) / 100) * halfH - z * zScale,
    });

    const unproject = (screenX: number, screenY: number, z = 0): { u: number; v: number } => {
        const a = ((screenX - originX) / Math.max(1, halfW)) * 100;
        const b = ((screenY + z * zScale - originY) / Math.max(1, halfH)) * 100;
        return { u: (a + b) * 0.5, v: (b - a) * 0.5 };
    };

    return { halfW, halfH, unit, zScale, originX, originY, project, unproject };
}

function drawRoundedRect(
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

function hashZoneKey(str: string): number {
    let h = 2166136261;
    for (let i = 0; i < str.length; i += 1) {
        h ^= str.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return Math.abs(h);
}

interface BuildingMassFootprint {
    u0: number;
    u1: number;
    v0: number;
    v1: number;
    zH: number;
    roofCenterU: number;
    roofCenterV: number;
}

function computeZoneBuildingMass(cz: CompiledZoneScene): BuildingMassFootprint {
    const { minX, minY, w, h } = cz.bbox;
    const u0 = minX + w * 0.06;
    const u1 = minX + Math.max(w * 0.50, Math.min(w * 0.56, w - 2.0));
    const v0 = minY + h * 0.06;
    const v1 = minY + Math.max(h * 0.48, Math.min(h * 0.54, h - 2.0));
    const hash = hashZoneKey(cz.zoneKey);

    let zH: number;
    if (cz.zoneType === "TOWER") {
        zH = 19.0 + (hash % 4) * 1.8;
    } else if (cz.zoneType === "OFFICE") {
        zH = 11.4 + (hash % 2) * 1.4;
    } else if (cz.zoneType === "LOBBY") {
        zH = 9.4;
    } else if (cz.zoneType === "TECHNICAL") {
        zH = 8.0;
    } else if (cz.zoneType === "SECURITY" || cz.zoneType === "PARKING") {
        zH = 6.4;
    } else {
        zH = 7.2;
    }

    return {
        u0,
        u1,
        v0,
        v1,
        zH,
        roofCenterU: (u0 + u1) * 0.5,
        roofCenterV: (v0 + v1) * 0.5,
    };
}

function resolveOpenLandmarkPos(
    lm: CheckpointLandmark,
    massMap: Map<string, BuildingMassFootprint>,
    zoneByKey: Map<string, CompiledZoneScene>
): { x: number; y: number } {
    const cz = lm.zoneKey ? zoneByKey.get(lm.zoneKey) : undefined;
    const m = lm.zoneKey ? massMap.get(lm.zoneKey) : undefined;
    if (!cz || !m) return { x: lm.x, y: lm.y };
    if (lm.x <= m.u1 + 2.5 && lm.y <= m.v1 + 2.5) {
        return {
            x: Math.min(cz.bbox.maxX - 3.0, Math.max(m.u1 + 3.2, cz.bbox.minX + cz.bbox.w * 0.72)),
            y: Math.min(cz.bbox.maxY - 2.5, Math.max(m.v1 + 2.8, cz.bbox.minY + cz.bbox.h * 0.72)),
        };
    }
    return { x: lm.x, y: lm.y };
}

interface IsoLightingTheme {
    isNight: boolean;
    isDuskOrDawn: boolean;
    bgTop: string;
    bgBottom: string;
    grassFill: string;
    grassMeadow: string;
    grassGrid: string;
    grassLipLeft: string;
    grassLipRight: string;
    earthLeftTop: string;
    earthLeftBot: string;
    earthRightTop: string;
    earthRightBot: string;
    curbColor: string;
    roadFill: string;
    roadPrimaryFill: string;
    roadDash: string;
}

function getIsoLightingTheme(clockHour: number, showAmbience: boolean): IsoLightingTheme {
    const isNight = showAmbience && (clockHour >= 19 || clockHour < 5);
    const isDuskOrDawn =
        showAmbience && !isNight && ((clockHour >= 17 && clockHour < 19) || (clockHour >= 5 && clockHour < 7));

    if (isNight) {
        return {
            isNight: true,
            isDuskOrDawn: false,
            bgTop: "#0f172a",
            bgBottom: "#17253b",
            grassFill: "#203344",
            grassMeadow: "#273e52",
            grassGrid: "rgba(148,163,184,0.08)",
            grassLipLeft: "#2d5a3b",
            grassLipRight: "#1f422b",
            earthLeftTop: "#4b382d",
            earthLeftBot: "#36271f",
            earthRightTop: "#382820",
            earthRightBot: "#261b15",
            curbColor: "#334155",
            roadFill: "#475569",
            roadPrimaryFill: "#3b495e",
            roadDash: "rgba(226,232,240,0.34)",
        };
    }

    if (isDuskOrDawn) {
        return {
            isNight: false,
            isDuskOrDawn: true,
            bgTop: "#f5efe6",
            bgBottom: "#eadfcd",
            grassFill: "#c8cfa2",
            grassMeadow: "#d6dcb2",
            grassGrid: "rgba(100,116,139,0.08)",
            grassLipLeft: "#789242",
            grassLipRight: "#5e7531",
            earthLeftTop: "#855e43",
            earthLeftBot: "#66452f",
            earthRightTop: "#694731",
            earthRightBot: "#4e3322",
            curbColor: "#cfc7b6",
            roadFill: "#e4dccd",
            roadPrimaryFill: "#d5cdbd",
            roadDash: "rgba(255,255,255,0.55)",
        };
    }

    return {
        isNight: false,
        isDuskOrDawn: false,
        bgTop: "#faf8f4",
        bgBottom: "#f1eee6",
        grassFill: "#c7deb0",
        grassMeadow: "#d7eac2",
        grassGrid: "rgba(71,85,105,0.06)",
        grassLipLeft: "#7cb342",
        grassLipRight: "#5e8f2c",
        earthLeftTop: "#8f6547",
        earthLeftBot: "#6e4b33",
        earthRightTop: "#714d34",
        earthRightBot: "#533724",
        curbColor: "#d6d1c5",
        roadFill: "#eee9de",
        roadPrimaryFill: "#dfd9cc",
        roadDash: "rgba(255,255,255,0.72)",
    };
}

function drawPolygonPath(ctx: CanvasRenderingContext2D, pts: IsoPoint[]): void {
    if (pts.length === 0) return;
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i += 1) {
        ctx.lineTo(pts[i].x, pts[i].y);
    }
    ctx.closePath();
}

function drawWorldQuad(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    p1: [number, number, number],
    p2: [number, number, number],
    p3: [number, number, number],
    p4: [number, number, number],
    fill: string,
    stroke?: string,
    lineWidth = 0.8
): void {
    const q1 = proj.project(p1[0], p1[1], p1[2]);
    const q2 = proj.project(p2[0], p2[1], p2[2]);
    const q3 = proj.project(p3[0], p3[1], p3[2]);
    const q4 = proj.project(p4[0], p4[1], p4[2]);
    drawPolygonPath(ctx, [q1, q2, q3, q4]);
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = lineWidth;
        ctx.lineJoin = "round";
        ctx.stroke();
    }
}

function drawGroundSegmentRibbon(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    x1: number,
    y1: number,
    x2: number,
    y2: number,
    worldWidth: number,
    fill: string
): void {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 0.05) return;
    const half = worldWidth * 0.5;
    const nx = (-dy / len) * half;
    const ny = (dx / len) * half;
    drawWorldQuad(
        ctx,
        proj,
        [x1 + nx, y1 + ny, 0],
        [x2 + nx, y2 + ny, 0],
        [x2 - nx, y2 - ny, 0],
        [x1 - nx, y1 - ny, 0],
        fill
    );
}

function drawDioramaBaseAndGround(
    ctx: CanvasRenderingContext2D,
    _width: number,
    _height: number,
    proj: IsoProjector,
    theme: IsoLightingTheme,
    scene: CompiledUrbanWorldScene,
    massMap: Map<string, BuildingMassFootprint>,
    zoneByKey: Map<string, CompiledZoneScene>,
    worldEvents: WorldEventsState | undefined,
    wallTimeMs: number
): void {
    const pN = proj.project(0, 0, 0);
    const pE = proj.project(100, 0, 0);
    const pS = proj.project(100, 100, 0);
    const pW = proj.project(0, 100, 0);

    const slabDepth = Math.max(13, proj.unit * 4.4);
    const lipDepth = Math.max(3, proj.unit * 0.95);

    // Floating soft ground shadow beneath diorama slab
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(pW.x + 2, pW.y + slabDepth + 6);
    ctx.lineTo(pS.x, pS.y + slabDepth + 12);
    ctx.lineTo(pE.x - 2, pE.y + slabDepth + 6);
    ctx.lineTo(pS.x, pS.y + slabDepth - 4);
    ctx.closePath();
    ctx.fillStyle = theme.isNight ? "rgba(2, 6, 23, 0.45)" : "rgba(15, 23, 42, 0.14)";
    ctx.fill();
    ctx.restore();

    // Left cutaway earth cliff (W -> S)
    drawPolygonPath(ctx, [
        pW,
        pS,
        { x: pS.x, y: pS.y + slabDepth },
        { x: pW.x, y: pW.y + slabDepth },
    ]);
    const leftGrad = ctx.createLinearGradient(pW.x, pW.y, pW.x, pW.y + slabDepth);
    leftGrad.addColorStop(0, theme.earthLeftTop);
    leftGrad.addColorStop(1, theme.earthLeftBot);
    ctx.fillStyle = leftGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(30, 20, 12, 0.25)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Grass overhang lip on left edge
    drawPolygonPath(ctx, [
        pW,
        pS,
        { x: pS.x, y: pS.y + lipDepth },
        { x: pW.x, y: pW.y + lipDepth },
    ]);
    ctx.fillStyle = theme.grassLipLeft;
    ctx.fill();

    // Right cutaway earth cliff (S -> E)
    drawPolygonPath(ctx, [
        pS,
        pE,
        { x: pE.x, y: pE.y + slabDepth },
        { x: pS.x, y: pS.y + slabDepth },
    ]);
    const rightGrad = ctx.createLinearGradient(pS.x, pS.y, pS.x, pS.y + slabDepth);
    rightGrad.addColorStop(0, theme.earthRightTop);
    rightGrad.addColorStop(1, theme.earthRightBot);
    ctx.fillStyle = rightGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(20, 14, 8, 0.3)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Grass overhang lip on right edge
    drawPolygonPath(ctx, [
        pS,
        pE,
        { x: pE.x, y: pE.y + lipDepth },
        { x: pS.x, y: pS.y + lipDepth },
    ]);
    ctx.fillStyle = theme.grassLipRight;
    ctx.fill();

    // Top grassy park diamond
    ctx.save();
    drawPolygonPath(ctx, [pN, pE, pS, pW]);
    ctx.fillStyle = theme.grassFill;
    ctx.fill();
    ctx.clip();

    // Subtle organic meadow patches inside diamond
    const drawIsoPatch = (cu: number, cv: number, ru: number, rv: number) => {
        const pts: IsoPoint[] = [];
        for (let k = 0; k < 14; k += 1) {
            const ang = (k / 14) * Math.PI * 2;
            pts.push(proj.project(cu + Math.cos(ang) * ru, cv + Math.sin(ang) * rv, 0));
        }
        drawPolygonPath(ctx, pts);
        ctx.fillStyle = theme.grassMeadow;
        ctx.fill();
    };
    drawIsoPatch(28, 34, 18, 15);
    drawIsoPatch(74, 68, 22, 18);
    drawIsoPatch(50, 50, 14, 12);

    // Subtle architectural campus grid
    ctx.strokeStyle = theme.grassGrid;
    ctx.lineWidth = 0.8;
    for (let g = 10; g <= 90; g += 10) {
        const a = proj.project(g, 0, 0);
        const b = proj.project(g, 100, 0);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
        const c = proj.project(0, g, 0);
        const d = proj.project(100, g, 0);
        ctx.beginPath();
        ctx.moveTo(c.x, c.y);
        ctx.lineTo(d.x, d.y);
        ctx.stroke();
    }

    // Paved Walkways & Roads (projected ribbons)
    for (const w of scene.walkways) {
        drawGroundSegmentRibbon(ctx, proj, w.x1, w.y1, w.x2, w.y2, w.width + 0.95, theme.curbColor);
        drawGroundSegmentRibbon(
            ctx,
            proj,
            w.x1,
            w.y1,
            w.x2,
            w.y2,
            w.width,
            w.isPrimary ? theme.roadPrimaryFill : theme.roadFill
        );
        if (w.isPrimary) {
            const pA = proj.project(w.x1, w.y1, 0);
            const pB = proj.project(w.x2, w.y2, 0);
            ctx.save();
            ctx.setLineDash([Math.max(4, proj.unit * 1.6), Math.max(4, proj.unit * 1.6)]);
            ctx.beginPath();
            ctx.moveTo(pA.x, pA.y);
            ctx.lineTo(pB.x, pB.y);
            ctx.strokeStyle = theme.roadDash;
            ctx.lineWidth = Math.max(0.9, proj.unit * 0.35);
            ctx.stroke();
            ctx.restore();
        }
    }

    // Zone Lots & Courtyards
    for (const cz of scene.zones) {
        const hz = worldEvents?.zone_hazards?.[cz.zoneKey];
        const hzLvl = Number(hz?.hazard_level || 0);
        const isBlocked = Boolean(hz?.block_zone || worldEvents?.blocked_zones?.includes(cz.zoneKey));
        const lotPts = cz.points.map((pt) => proj.project(Number(pt[0]), Number(pt[1]), 0));
        drawPolygonPath(ctx, lotPts);

        if (hzLvl > 0) {
            ctx.fillStyle = isBlocked ? "rgba(220, 38, 38, 0.36)" : "rgba(234, 88, 12, 0.28)";
        } else {
            ctx.fillStyle = theme.isNight ? "rgba(30, 41, 59, 0.72)" : cz.material.floorFill;
        }
        ctx.fill();
        ctx.strokeStyle = hzLvl > 0 ? "#ef4444" : theme.isNight ? "rgba(148,163,184,0.35)" : cz.material.wallStroke;
        ctx.lineWidth = hzLvl > 0 ? Math.max(1.8, proj.unit * 0.55) : Math.max(1, proj.unit * 0.3);
        ctx.stroke();

        // Entrance doormat / sidewalk connection at cz.door
        const dPt = proj.project(cz.door.x, cz.door.y, 0);
        ctx.beginPath();
        ctx.ellipse(dPt.x, dPt.y, Math.max(3, proj.unit * 1.3), Math.max(1.8, proj.unit * 0.65), 0, 0, Math.PI * 2);
        ctx.fillStyle = theme.isNight ? "#f59e0b" : "#d97706";
        ctx.fill();
    }

    // Flat Ground Landmarks (pool & playground) placed cleanly in open courtyard
    const waveShift = Math.sin(wallTimeMs / 650) * 0.55;
    for (const lm of scene.landmarks) {
        const openPos = resolveOpenLandmarkPos(lm, massMap, zoneByKey);
        const lmx = openPos.x;
        const lmy = openPos.y;
        if (lm.kind === "pool") {
            const u0 = lmx - 4.6;
            const u1 = lmx + 4.6;
            const v0 = lmy - 3.0;
            const v1 = lmy + 3.0;
            // Coping stone terrace
            drawWorldQuad(
                ctx,
                proj,
                [u0 - 0.8, v0 - 0.8, 0],
                [u1 + 0.8, v0 - 0.8, 0],
                [u1 + 0.8, v1 + 0.8, 0],
                [u0 - 0.8, v1 + 0.8, 0],
                theme.isNight ? "#334155" : "#f1f5f9",
                theme.isNight ? "#475569" : "#94a3b8",
                1
            );
            // Turquoise water basin
            drawWorldQuad(
                ctx,
                proj,
                [u0, v0, 0],
                [u1, v0, 0],
                [u1, v1, 0],
                [u0, v1, 0],
                theme.isNight ? "#0369a1" : "#38bdf8",
                "#0284c7",
                1
            );
            // Animated water ripple streaks
            const r1a = proj.project(u0 + 1.2 + waveShift, lmy - 1.0, 0.1);
            const r1b = proj.project(u1 - 1.4 + waveShift, lmy - 1.0, 0.1);
            const r2a = proj.project(u0 + 1.6 - waveShift, lmy + 0.9, 0.1);
            const r2b = proj.project(u1 - 1.1 - waveShift, lmy + 0.9, 0.1);
            ctx.strokeStyle = "rgba(224, 242, 254, 0.78)";
            ctx.lineWidth = Math.max(1, proj.unit * 0.38);
            ctx.beginPath();
            ctx.moveTo(r1a.x, r1a.y);
            ctx.lineTo(r1b.x, r1b.y);
            ctx.moveTo(r2a.x, r2a.y);
            ctx.lineTo(r2b.x, r2b.y);
            ctx.stroke();

            // Two miniature sun umbrellas on deck
            for (const offU of [-5.2, 5.2]) {
                const base = proj.project(lmx + offU, lmy, 0);
                const top = proj.project(lmx + offU, lmy, 2.2);
                ctx.strokeStyle = "#64748b";
                ctx.lineWidth = Math.max(0.8, proj.unit * 0.25);
                ctx.beginPath();
                ctx.moveTo(base.x, base.y);
                ctx.lineTo(top.x, top.y);
                ctx.stroke();
                ctx.beginPath();
                ctx.ellipse(top.x, top.y, Math.max(2.6, proj.unit * 1.15), Math.max(1.5, proj.unit * 0.65), 0, 0, Math.PI * 2);
                ctx.fillStyle = offU < 0 ? "#fb7185" : "#fbbf24";
                ctx.fill();
            }
        } else if (lm.kind === "playground") {
            const p = proj.project(lmx, lmy, 0);
            const rx = Math.max(7, proj.unit * 3.8);
            const ry = rx * 0.5;
            ctx.beginPath();
            ctx.ellipse(p.x, p.y, rx, ry, 0, 0, Math.PI * 2);
            ctx.fillStyle = theme.isNight ? "#422006" : "#fef3c7";
            ctx.fill();
            ctx.strokeStyle = "#f59e0b";
            ctx.lineWidth = 1;
            ctx.stroke();
            const d1 = proj.project(lmx - 1.3, lmy - 0.5, 0.6);
            const d2 = proj.project(lmx + 1.2, lmy + 0.6, 0.5);
            ctx.fillStyle = "#fb7185";
            ctx.beginPath();
            ctx.arc(d1.x, d1.y, Math.max(2.2, proj.unit * 0.7), 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = "#34d399";
            ctx.beginPath();
            ctx.arc(d2.x, d2.y, Math.max(2.0, proj.unit * 0.65), 0, Math.PI * 2);
            ctx.fill();
        }
    }

    ctx.restore();
}

function drawIsoWindowsGrid(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    wall: "SW" | "SE",
    u0: number,
    u1: number,
    v0: number,
    v1: number,
    zBottom: number,
    zTop: number,
    cols: number,
    rows: number,
    winColorDay: string,
    winGlowNight: string,
    isNightOrDusk: boolean,
    seed: number
): void {
    const padS = 0.14;
    const spanS = 1 - padS * 2;
    const padT = 0.12;
    const spanT = 1 - padT * 2;
    const stepS = spanS / cols;
    const stepT = spanT / rows;

    for (let r = 0; r < rows; r += 1) {
        for (let c = 0; c < cols; c += 1) {
            const s0 = padS + c * stepS + stepS * 0.18;
            const s1 = padS + (c + 1) * stepS - stepS * 0.18;
            const t0 = padT + r * stepT + stepT * 0.22;
            const t1 = padT + (r + 1) * stepT - stepT * 0.22;
            const z0 = zBottom + t0 * (zTop - zBottom);
            const z1 = zBottom + t1 * (zTop - zBottom);

            const lit = ((seed + r * 7 + c * 13) % 5) !== 0;
            const fill = isNightOrDusk ? (lit ? winGlowNight : "#334155") : winColorDay;

            if (wall === "SW") {
                const wu0 = u0 + s0 * (u1 - u0);
                const wu1 = u0 + s1 * (u1 - u0);
                drawWorldQuad(ctx, proj, [wu0, v1, z1], [wu1, v1, z1], [wu1, v1, z0], [wu0, v1, z0], fill);
            } else {
                const wv0 = v0 + s0 * (v1 - v0);
                const wv1 = v0 + s1 * (v1 - v0);
                drawWorldQuad(ctx, proj, [u1, wv0, z1], [u1, wv1, z1], [u1, wv1, z0], [u1, wv0, z0], fill);
            }
        }
    }
}

function drawIsoPrism(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    u0: number,
    u1: number,
    v0: number,
    v1: number,
    z0: number,
    z1: number,
    swColor: string,
    seColor: string,
    roofColor: string,
    strokeColor: string,
    lineWidth = 1
): void {
    // Left-front wall (v = v1)
    drawWorldQuad(ctx, proj, [u0, v1, z1], [u1, v1, z1], [u1, v1, z0], [u0, v1, z0], swColor, strokeColor, lineWidth);
    // Right-front wall (u = u1)
    drawWorldQuad(ctx, proj, [u1, v0, z1], [u1, v1, z1], [u1, v1, z0], [u1, v0, z0], seColor, strokeColor, lineWidth);
    // Roof (z = z1)
    drawWorldQuad(ctx, proj, [u0, v0, z1], [u1, v0, z1], [u1, v1, z1], [u0, v1, z1], roofColor, strokeColor, lineWidth);
}

function computeStampDrawRect(
    proj: IsoProjector,
    mass: BuildingMassFootprint,
    assetStamp: IsometricAssetStamp
): { x: number; y: number; w: number; h: number } {
    const { u0, u1, v0, v1 } = mass;
    const anchorPt = proj.project((u0 + u1) * 0.5, (v0 + v1) * 0.5, 0);
    const targetW = Math.max(44, (u1 - u0) * proj.unit * 2.05) * (assetStamp.scale ?? 1);
    const imgW = assetStamp.image.width || 128;
    const imgH = assetStamp.image.height || 128;
    const targetH = targetW * (imgH / Math.max(1, imgW));
    const ax = anchorPt.x - targetW * (assetStamp.footAnchorX ?? 0.5);
    const ay = anchorPt.y - targetH * (assetStamp.footAnchorY ?? 0.85);
    return { x: ax, y: ay, w: targetW, h: targetH };
}

function drawIsoBuilding(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    cz: CompiledZoneScene,
    mass: BuildingMassFootprint,
    theme: IsoLightingTheme,
    hasIssue: boolean,
    assetStamp?: IsometricAssetStamp
): void {
    const { u0, u1, v0, v1, zH } = mass;

    if (assetStamp) {
        // Bóng đổ tiếp đất đẳng cự & viền cảnh báo khi có sự cố
        drawWorldQuad(
            ctx,
            proj,
            [u0 + 0.5, v0 + 0.5, 0],
            [u1 + 1.8, v0 + 1.2, 0],
            [u1 + 1.8, v1 + 1.6, 0],
            [u0 + 0.8, v1 + 1.6, 0],
            theme.isNight ? "rgba(2, 6, 23, 0.34)" : "rgba(15, 23, 42, 0.14)"
        );
        if (hasIssue) {
            drawWorldQuad(
                ctx,
                proj,
                [u0, v0, 0.05],
                [u1, v0, 0.05],
                [u1, v1, 0.05],
                [u0, v1, 0.05],
                "rgba(239, 68, 68, 0.12)",
                "#ef4444",
                Math.max(1.5, proj.unit * 0.45)
            );
        }
        const rect = computeStampDrawRect(proj, mass, assetStamp);
        ctx.drawImage(assetStamp.image, rect.x, rect.y, rect.w, rect.h);
        return;
    }

    const nightMode = theme.isNight || theme.isDuskOrDawn;
    const strokeCol = hasIssue
        ? "#ef4444"
        : theme.isNight
          ? "#475569"
          : "rgba(30, 41, 59, 0.38)";
    const lw = hasIssue ? Math.max(1.5, proj.unit * 0.45) : Math.max(0.8, proj.unit * 0.25);

    // Ground building contact shadow cast toward South-East
    drawWorldQuad(
        ctx,
        proj,
        [u1, v0 + 0.8, 0],
        [u1 + 2.4, v0 + 1.8, 0],
        [u1 + 2.4, v1 + 2.2, 0],
        [u0 + 1.6, v1 + 2.2, 0],
        theme.isNight ? "rgba(2, 6, 23, 0.36)" : "rgba(15, 23, 42, 0.14)"
    );

    const seed = hashZoneKey(cz.zoneKey);
    const du = u1 - u0;
    const dv = v1 - v0;

    if (cz.zoneType === "TOWER") {
        const swCol = theme.isNight ? "#475569" : "#f2ede3";
        const seCol = theme.isNight ? "#334155" : "#ddd4c4";
        const roofCol = theme.isNight ? "#64748b" : "#faf7f2";
        drawIsoPrism(ctx, proj, u0, u1, v0, v1, 0, zH, swCol, seCol, roofCol, strokeCol, lw);

        // Architectural accent cornice band near roof
        drawWorldQuad(
            ctx,
            proj,
            [u0, v1, zH],
            [u1, v1, zH],
            [u1, v1, zH - 1.3],
            [u0, v1, zH - 1.3],
            cz.material.wallStroke
        );
        drawWorldQuad(
            ctx,
            proj,
            [u1, v0, zH],
            [u1, v1, zH],
            [u1, v1, zH - 1.3],
            [u1, v0, zH - 1.3],
            cz.material.roofTrim
        );

        // Ground floor glass entrance canopy on SW facade
        drawIsoPrism(
            ctx,
            proj,
            u0 + du * 0.26,
            u0 + du * 0.72,
            v1,
            v1 + 1.3,
            2.2,
            3.1,
            cz.material.wallStroke,
            cz.material.roofTrim,
            "#f8fafc",
            strokeCol,
            0.7
        );
        drawWorldQuad(
            ctx,
            proj,
            [u0 + du * 0.34, v1 + 0.05, 2.2],
            [u0 + du * 0.64, v1 + 0.05, 2.2],
            [u0 + du * 0.64, v1 + 0.05, 0],
            [u0 + du * 0.34, v1 + 0.05, 0],
            nightMode ? "#fde68a" : "#38bdf8"
        );

        // Multi-story apartment windows
        drawIsoWindowsGrid(
            ctx,
            proj,
            "SW",
            u0,
            u1,
            v0,
            v1,
            3.6,
            zH - 1.8,
            4,
            5,
            "#93c5fd",
            cz.material.nightWindowGlow,
            nightMode,
            seed
        );
        drawIsoWindowsGrid(
            ctx,
            proj,
            "SE",
            u0,
            u1,
            v0,
            v1,
            2.5,
            zH - 1.8,
            3,
            5,
            "#60a5fa",
            cz.material.nightWindowGlow,
            nightMode,
            seed + 17
        );

        // Rooftop penthouse / mechanical box + parapet garden strip
        const pU0 = u0 + du * 0.22;
        const pU1 = u1 - du * 0.22;
        const pV0 = v0 + dv * 0.22;
        const pV1 = v1 - dv * 0.22;
        drawIsoPrism(
            ctx,
            proj,
            pU0,
            pU1,
            pV0,
            pV1,
            zH,
            zH + 2.4,
            theme.isNight ? "#334155" : "#e2ddd3",
            theme.isNight ? "#1e293b" : "#cbc3b4",
            cz.material.roofTrim,
            strokeCol,
            0.7
        );
        return;
    }

    if (cz.zoneType === "LOBBY") {
        const swCol = theme.isNight ? "#475569" : "#f7efe4";
        const seCol = theme.isNight ? "#334155" : "#e3d6c5";
        const roofCol = theme.isNight ? "#64748b" : "#efe2d1";
        drawIsoPrism(ctx, proj, u0, u1, v0, v1, 0, zH, swCol, seCol, roofCol, strokeCol, lw);
        // Grand glass curtain wall + bronze awning
        drawWorldQuad(
            ctx,
            proj,
            [u0 + du * 0.14, v1 + 0.04, zH * 0.65],
            [u1 - du * 0.14, v1 + 0.04, zH * 0.65],
            [u1 - du * 0.14, v1 + 0.04, 0.3],
            [u0 + du * 0.14, v1 + 0.04, 0.3],
            nightMode ? "#fde68a" : "#7dd3fc"
        );
        drawIsoPrism(
            ctx,
            proj,
            u0 + du * 0.16,
            u1 - du * 0.16,
            v1,
            v1 + 1.6,
            zH * 0.42,
            zH * 0.52,
            "#9a6b48",
            "#784f31",
            "#c49a6c",
            strokeCol,
            0.7
        );
        // Skylight glass on roof
        drawWorldQuad(
            ctx,
            proj,
            [u0 + du * 0.24, v0 + dv * 0.24, zH + 0.15],
            [u1 - du * 0.24, v0 + dv * 0.24, zH + 0.15],
            [u1 - du * 0.24, v1 - dv * 0.24, zH + 0.15],
            [u0 + du * 0.24, v1 - dv * 0.24, zH + 0.15],
            nightMode ? "#fef08a" : "#bae6fd"
        );
        return;
    }

    if (cz.zoneType === "OFFICE") {
        const swCol = theme.isNight ? "#3f4f66" : "#edf2f9";
        const seCol = theme.isNight ? "#2f3d52" : "#d6e0ef";
        const roofCol = theme.isNight ? "#52647d" : "#f8fafc";
        drawIsoPrism(ctx, proj, u0, u1, v0, v1, 0, zH, swCol, seCol, roofCol, strokeCol, lw);
        drawIsoWindowsGrid(ctx, proj, "SW", u0, u1, v0, v1, 1.4, zH - 1.2, 4, 2, "#38bdf8", "#fde68a", nightMode, seed);
        drawIsoWindowsGrid(ctx, proj, "SE", u0, u1, v0, v1, 1.4, zH - 1.2, 3, 2, "#0284c7", "#fde68a", nightMode, seed + 5);
        // Rooftop HVAC block
        drawIsoPrism(
            ctx,
            proj,
            u0 + du * 0.55,
            u1 - du * 0.18,
            v0 + dv * 0.22,
            v1 - dv * 0.48,
            zH,
            zH + 1.6,
            "#94a3b8",
            "#64748b",
            "#cbd5e1",
            strokeCol,
            0.6
        );
        return;
    }

    if (cz.zoneType === "TECHNICAL") {
        const swCol = theme.isNight ? "#334155" : "#e2e8f0";
        const seCol = theme.isNight ? "#1e293b" : "#cbd5e1";
        const roofCol = theme.isNight ? "#475569" : "#94a3b8";
        drawIsoPrism(ctx, proj, u0, u1, v0, v1, 0, zH, swCol, seCol, roofCol, strokeCol, lw);
        // Industrial vents + status beacon on roof
        drawIsoWindowsGrid(ctx, proj, "SW", u0, u1, v0, v1, 1.8, zH - 1.5, 3, 1, "#475569", "#fb923c", nightMode, seed);
        drawIsoPrism(
            ctx,
            proj,
            u0 + du * 0.2,
            u0 + du * 0.48,
            v0 + dv * 0.25,
            v0 + dv * 0.55,
            zH,
            zH + 2.1,
            "#0284c7",
            "#0369a1",
            "#38bdf8",
            strokeCol,
            0.7
        );
        const led = proj.project(u1 - du * 0.2, v1 - dv * 0.2, zH + 0.5);
        ctx.beginPath();
        ctx.arc(led.x, led.y, Math.max(2.4, proj.unit * 0.75), 0, Math.PI * 2);
        ctx.fillStyle = hasIssue ? "#ef4444" : "#22c55e";
        ctx.fill();
        return;
    }

    // SECURITY / PARKING / OTHER
    const swCol = theme.isNight ? "#475569" : "#f5efe3";
    const seCol = theme.isNight ? "#334155" : "#dfd6c4";
    const roofCol = theme.isNight ? "#64748b" : cz.material.roofTrim;
    drawIsoPrism(ctx, proj, u0, u1, v0, v1, 0, zH, swCol, seCol, roofCol, strokeCol, lw);
    drawIsoWindowsGrid(ctx, proj, "SW", u0, u1, v0, v1, zH * 0.35, zH - 1.0, 2, 1, "#7dd3fc", "#fef08a", nightMode, seed);
    drawIsoWindowsGrid(ctx, proj, "SE", u0, u1, v0, v1, zH * 0.35, zH - 1.0, 2, 1, "#38bdf8", "#fef08a", nightMode, seed + 3);
}

function drawIsoTree(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    tr: TreeProp,
    isNight: boolean
): void {
    const base = proj.project(tr.x, tr.y, 0);
    const crownPt = proj.project(tr.x, tr.y, 2.8 + (tr.variant % 2) * 0.6);
    const { outerFill, innerFill } = resolveTreePalette(tr.variant, isNight);
    const rPx = Math.max(4.5, tr.radius * proj.unit * 1.12);

    // Ground shadow
    ctx.beginPath();
    ctx.ellipse(base.x + rPx * 0.28, base.y + rPx * 0.14, rPx * 0.9, rPx * 0.45, 0, 0, Math.PI * 2);
    ctx.fillStyle = isNight ? "rgba(2,6,23,0.38)" : "rgba(15,23,42,0.16)";
    ctx.fill();

    // Trunk
    ctx.strokeStyle = "#6d4c33";
    ctx.lineWidth = Math.max(1.8, proj.unit * 0.52);
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(base.x, base.y);
    ctx.lineTo(crownPt.x, crownPt.y + rPx * 0.25);
    ctx.stroke();

    // Shaded foliage cluster (base sphere + upper-left sunlit puff)
    ctx.beginPath();
    ctx.arc(crownPt.x, crownPt.y, rPx, 0, Math.PI * 2);
    ctx.fillStyle = outerFill;
    ctx.fill();
    ctx.strokeStyle = "rgba(20, 83, 45, 0.35)";
    ctx.lineWidth = 0.8;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(crownPt.x - rPx * 0.26, crownPt.y - rPx * 0.28, rPx * 0.62, 0, Math.PI * 2);
    ctx.fillStyle = innerFill;
    ctx.fill();
}

function drawIsoLamp(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    lp: LampProp,
    theme: IsoLightingTheme
): void {
    const base = proj.project(lp.x, lp.y, 0);
    const top = proj.project(lp.x, lp.y, 4.2);

    if (theme.isNight || theme.isDuskOrDawn) {
        const gPt = proj.project(lp.x, lp.y, 0.2);
        const gr = Math.max(12, proj.unit * 5.2);
        const grad = ctx.createRadialGradient(gPt.x, gPt.y, 1, gPt.x, gPt.y, gr);
        grad.addColorStop(0, theme.isNight ? "rgba(253, 224, 71, 0.38)" : "rgba(253, 224, 71, 0.22)");
        grad.addColorStop(1, "rgba(253, 224, 71, 0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.ellipse(gPt.x, gPt.y, gr, gr * 0.55, 0, 0, Math.PI * 2);
        ctx.fill();
    }

    ctx.strokeStyle = "#475569";
    ctx.lineWidth = Math.max(1.1, proj.unit * 0.32);
    ctx.beginPath();
    ctx.moveTo(base.x, base.y);
    ctx.lineTo(top.x, top.y);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(top.x, top.y, Math.max(1.8, proj.unit * 0.52), 0, Math.PI * 2);
    ctx.fillStyle = theme.isNight || theme.isDuskOrDawn ? "#fef08a" : "#e2e8f0";
    ctx.fill();
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 0.6;
    ctx.stroke();
}

function drawIsoLandmarkProp(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    lm: CheckpointLandmark,
    theme: IsoLightingTheme,
    isClosed: boolean
): void {
    if (lm.kind === "gate_barie") {
        const base = proj.project(lm.x - 2.6, lm.y, 0);
        const tip = proj.project(lm.x + 2.6, lm.y, 1.5);
        // Guard post
        drawIsoPrism(
            ctx,
            proj,
            lm.x - 3.2,
            lm.x - 2.1,
            lm.y - 0.6,
            lm.y + 0.6,
            0,
            2.4,
            "#334155",
            "#1e293b",
            "#ef4444",
            "#0f172a",
            0.7
        );
        // Barrier boom
        ctx.save();
        ctx.strokeStyle = isClosed ? "#ef4444" : "#facc15";
        ctx.lineWidth = Math.max(2, proj.unit * 0.55);
        ctx.beginPath();
        ctx.moveTo(base.x, base.y - proj.unit * 1.4);
        ctx.lineTo(tip.x, tip.y);
        ctx.stroke();
        ctx.restore();
        return;
    }
    if (lm.kind === "bbq") {
        drawIsoPrism(
            ctx,
            proj,
            lm.x - 1.4,
            lm.x + 0.2,
            lm.y - 1.1,
            lm.y + 0.5,
            0,
            1.6,
            "#a98467",
            "#8c6239",
            "#7f1d1d",
            "#3f2e21",
            0.7
        );
        const ember = proj.project(lm.x - 0.6, lm.y - 0.3, 1.7);
        ctx.beginPath();
        ctx.arc(ember.x, ember.y, Math.max(1.8, proj.unit * 0.55), 0, Math.PI * 2);
        ctx.fillStyle = theme.isNight ? "#fb923c" : "#ea580c";
        ctx.fill();
        return;
    }
    if (lm.kind === "pump") {
        drawIsoPrism(
            ctx,
            proj,
            lm.x - 2.0,
            lm.x + 2.0,
            lm.y - 1.2,
            lm.y + 1.2,
            0,
            2.2,
            "#cbd5e1",
            "#94a3b8",
            "#0284c7",
            "#475569",
            0.7
        );
    }
}

function drawIsoCharacter(
    ctx: CanvasRenderingContext2D,
    proj: IsoProjector,
    agent: AgentStatusRow,
    u: number,
    v: number,
    facing: IsoFacingDir,
    stridePhase: number,
    isMoving: boolean,
    isFocused: boolean,
    isHovered: boolean,
    showAgentName: boolean
): IsoHitTarget {
    const app = resolveSpriteAppearance(agent);
    const groundPt = proj.project(u, v, 0);
    const s = Math.max(0.56, Math.min(1.05, (proj.unit * 5.1) / 30));
    const bob = isMoving ? Math.abs(Math.sin(stridePhase)) * 1.8 * s : 0;
    const ax = groundPt.x;
    const ay = groundPt.y - bob;

    const lifeState = (agent.life_state || "ACTIVE").toUpperCase();
    const stressVal = Number(agent.human_state?.stress ?? 0);
    const hasInc = (agent.incidents_open_count || 0) > 0;
    const hasWhisper = Boolean(agent.whisper_flash);
    const hasDeepReflection = Boolean(agent.reflection_flash && (agent.reflection_flash.depth || 1) >= 2);
    const hasSayDoGap = Boolean(agent.say_do_flag);
    const isAttNarrowed = Boolean(agent.attention_narrowed);

    // Ground Isometric Rings (hover / focus / whisper / attention / stress)
    const ringRx = 11.5 * s;
    const ringRy = 6.0 * s;
    if (hasWhisper) {
        ctx.beginPath();
        ctx.ellipse(groundPt.x, groundPt.y, ringRx * 1.28, ringRy * 1.28, 0, 0, Math.PI * 2);
        ctx.strokeStyle = "#06b6d4";
        ctx.lineWidth = Math.max(1.5, 2 * s);
        ctx.stroke();
    }
    if (isAttNarrowed) {
        ctx.save();
        ctx.setLineDash([3 * s, 2 * s]);
        ctx.beginPath();
        ctx.ellipse(groundPt.x, groundPt.y, ringRx * 1.15, ringRy * 1.15, 0, 0, Math.PI * 2);
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = Math.max(1.2, 1.5 * s);
        ctx.stroke();
        ctx.restore();
    }
    if (isFocused || isHovered || hasInc || stressVal >= 0.45) {
        ctx.beginPath();
        ctx.ellipse(groundPt.x, groundPt.y, ringRx, ringRy, 0, 0, Math.PI * 2);
        ctx.strokeStyle = isFocused
            ? "#f59e0b"
            : isHovered
              ? "#2563eb"
              : hasInc
                ? "#ef4444"
                : "rgba(245, 158, 11, 0.72)";
        ctx.lineWidth = (isFocused || isHovered ? 2.2 : 1.6) * s;
        ctx.stroke();
    }

    // Ground shadow
    ctx.beginPath();
    ctx.ellipse(groundPt.x, groundPt.y, 7.2 * s, 3.4 * s, 0, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(15, 23, 42, 0.25)";
    ctx.fill();

    // Embodied miniature character anchored at feet (ax, ay)
    const flipX = facing === "SW" || facing === "NW";
    const isBackFacing = facing === "NE" || facing === "NW";
    const swing = isMoving ? Math.sin(stridePhase) * 0.28 : 0;

    ctx.save();
    ctx.translate(ax, ay);
    if (lifeState === "HOSPITALIZED" || lifeState === "INCAPACITATED") {
        ctx.globalAlpha = 0.68;
    }
    if (flipX) {
        ctx.scale(-1, 1);
    }

    // Legs (pivoted around hips at y = -8*s)
    const drawLeg = (lx: number, rot: number) => {
        ctx.save();
        ctx.translate(lx * s, -8.2 * s);
        ctx.rotate(rot);
        drawRoundedRect(ctx, -2.0 * s, 0, 4.0 * s, 8.2 * s, 1.8 * s);
        ctx.fillStyle = app.pants;
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = Math.max(0.6, 0.8 * s);
        ctx.stroke();
        ctx.restore();
    };
    drawLeg(-2.5, swing);
    drawLeg(2.5, -swing);

    // Torso
    drawRoundedRect(ctx, -6.5 * s, -18.2 * s, 13.0 * s, 10.8 * s, 4.0 * s);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = Math.max(0.7, 0.9 * s);
    ctx.stroke();

    if (!isBackFacing) {
        // Crisp white collar V on front view
        ctx.beginPath();
        ctx.moveTo(-2.2 * s, -18.0 * s);
        ctx.lineTo(0, -14.8 * s);
        ctx.lineTo(2.2 * s, -18.0 * s);
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = Math.max(0.8, 1.1 * s);
        ctx.stroke();
    }

    // Arms
    drawRoundedRect(ctx, -8.8 * s, -17.0 * s, 2.8 * s, 7.2 * s, 1.4 * s);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = Math.max(0.6, 0.7 * s);
    ctx.stroke();

    drawRoundedRect(ctx, 6.0 * s, -17.0 * s, 2.8 * s, 7.2 * s, 1.4 * s);
    ctx.fillStyle = app.shirt;
    ctx.fill();
    ctx.stroke();

    // Long hair back layer
    if (app.longHair) {
        ctx.beginPath();
        ctx.ellipse(-0.4 * s, -21.5 * s, 6.6 * s, 5.8 * s, 0, 0, Math.PI * 2);
        ctx.fillStyle = app.hair;
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = Math.max(0.6, 0.7 * s);
        ctx.stroke();
    }

    // Head
    const headYLocal = -23.5 * s;
    ctx.beginPath();
    ctx.arc(0, headYLocal, 5.4 * s, 0, Math.PI * 2);
    ctx.fillStyle = isBackFacing ? app.hair : app.skin;
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = Math.max(0.7, 0.9 * s);
    ctx.stroke();

    // Hair crown
    if (!isBackFacing) {
        ctx.beginPath();
        ctx.arc(0, headYLocal - 0.6 * s, 5.2 * s, Math.PI * 1.05, Math.PI * 1.95);
        ctx.fillStyle = app.hair;
        ctx.fill();
    }

    // Role headwear
    if (app.hatKind === "security_cap") {
        ctx.beginPath();
        ctx.ellipse(0, headYLocal - 2.8 * s, 5.6 * s, 3.0 * s, 0, Math.PI, Math.PI * 2);
        ctx.fillStyle = "#1e3a8a";
        ctx.fill();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = Math.max(0.6, 0.75 * s);
        ctx.stroke();
        if (!isBackFacing) {
            drawRoundedRect(ctx, -1.0 * s, headYLocal - 3.2 * s, 7.2 * s, 1.8 * s, 0.8 * s);
            ctx.fillStyle = "#0f172a";
            ctx.fill();
        }
    } else if (app.hatKind === "hardhat") {
        ctx.beginPath();
        ctx.ellipse(0, headYLocal - 2.6 * s, 5.8 * s, 3.4 * s, 0, Math.PI, Math.PI * 2);
        ctx.fillStyle = "#facc15";
        ctx.fill();
        ctx.strokeStyle = "#854d0e";
        ctx.lineWidth = Math.max(0.6, 0.8 * s);
        ctx.stroke();
        drawRoundedRect(ctx, -6.2 * s, headYLocal - 3.0 * s, 12.4 * s, 1.5 * s, 0.7 * s);
        ctx.fillStyle = "#eab308";
        ctx.fill();
    }

    // Directional eyes on front view
    if (!isBackFacing) {
        ctx.fillStyle = "#0f172a";
        ctx.beginPath();
        ctx.arc(1.2 * s, headYLocal + 0.5 * s, Math.max(0.8, 0.9 * s), 0, Math.PI * 2);
        ctx.arc(3.6 * s, headYLocal + 0.5 * s, Math.max(0.8, 0.9 * s), 0, Math.PI * 2);
        ctx.fill();
    }

    ctx.restore();

    const headScreenY = ay - 28 * s;

    // Corner Cognitive Badges (G1-G4)
    const lifeEmoji =
        lifeState === "HOSPITALIZED"
            ? "🏥"
            : lifeState === "INCAPACITATED"
              ? "🛑"
              : (agent.human_state?.health ?? 1) < 0.45
                ? "🤒"
                : null;
    if (lifeEmoji || hasSayDoGap) {
        ctx.font = `${Math.max(9, Math.round(10.5 * s))}px ${FONT_FAMILY}`;
        ctx.textAlign = "center";
        ctx.fillText(lifeEmoji || "⚡", ax - 9 * s, ay - 22 * s);
        ctx.textAlign = "left";
    }
    if (hasWhisper || hasDeepReflection || isAttNarrowed) {
        ctx.font = `${Math.max(9, Math.round(10.5 * s))}px ${FONT_FAMILY}`;
        ctx.textAlign = "center";
        ctx.fillText(hasWhisper ? "🩵" : hasDeepReflection ? "💡" : "🎯", ax + 9 * s, ay - 22 * s);
        ctx.textAlign = "left";
    }
    if (agent.active_llm_role) {
        ctx.beginPath();
        ctx.arc(ax - 7 * s, ay - 4 * s, Math.max(2.4, 3.0 * s), 0, Math.PI * 2);
        ctx.fillStyle = agent.active_llm_role === "behavior" ? "#9333ea" : "#1677ff";
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1;
        ctx.stroke();
    }

    // Bottom Name Pill (crisp, never overwhelms miniature scale)
    if (showAgentName || isFocused || isHovered) {
        const shortName = formatShortAgentName(agent.full_name, agent.agent_id);
        const fontSize = Math.max(9, Math.round((isFocused || isHovered ? 10 : 8.8) * Math.max(0.85, s)));
        ctx.font = `600 ${fontSize}px ${FONT_FAMILY}`;
        const nw = Math.min(92, ctx.measureText(shortName).width + 10);
        const nh = fontSize + 5;
        const ny = groundPt.y + 4;
        drawRoundedRect(ctx, ax - nw / 2, ny, nw, nh, 4);
        ctx.fillStyle = isFocused
            ? "#d97706"
            : isHovered
              ? "#1d4ed8"
              : "rgba(255, 255, 255, 0.90)";
        ctx.fill();
        ctx.strokeStyle =
            isFocused || isHovered
                ? "#ffffff"
                : agent.group_type === "BQL"
                  ? "rgba(37, 99, 235, 0.45)"
                  : "rgba(124, 58, 237, 0.40)";
        ctx.lineWidth = 0.9;
        ctx.stroke();
        ctx.fillStyle = isFocused || isHovered ? "#ffffff" : "#0f172a";
        ctx.textAlign = "center";
        drawTruncatedText(ctx, shortName, ax, ny + nh - 3.5, nw - 6);
        ctx.textAlign = "left";
    }

    return {
        agentId: agent.agent_id,
        screenX: ax,
        screenY: ay - 14 * s,
        radius: Math.max(14, 16 * s),
        headY: headScreenY,
    };
}

function resolveAgentIsoCoords(
    positionedAgents: PositionedAgent[],
    worldScene: CompiledUrbanWorldScene,
    massMap: Map<string, BuildingMassFootprint>
): Map<number, { u: number; v: number }> {
    const out = new Map<number, { u: number; v: number }>();
    const zoneByKey = new Map<string, CompiledZoneScene>();
    for (const cz of worldScene.zones) {
        zoneByKey.set(cz.zoneKey, cz);
    }

    // Group stationary occupants whose logical point falls inside a zone's NW building footprint
    const courtyardQueue = new Map<string, PositionedAgent[]>();
    for (const p of positionedAgents) {
        if (p.inTransit) {
            out.set(p.agent.agent_id, {
                u: clampPct(p.renderX, 1, 99),
                v: clampPct(p.renderY, 1, 99),
            });
            continue;
        }
        let matchedZone: CompiledZoneScene | null = null;
        for (const cz of worldScene.zones) {
            const m = massMap.get(cz.zoneKey);
            if (!m) continue;
            if (
                p.renderX >= cz.bbox.minX - 0.5 &&
                p.renderX <= cz.bbox.maxX + 0.5 &&
                p.renderY >= cz.bbox.minY - 0.5 &&
                p.renderY <= cz.bbox.maxY + 0.5
            ) {
                matchedZone = cz;
                break;
            }
        }
        if (!matchedZone) {
            const byKey = zoneByKey.get(p.agent.current_zone);
            if (byKey) matchedZone = byKey;
        }
        if (!matchedZone) {
            out.set(p.agent.agent_id, {
                u: clampPct(p.renderX, 1, 99),
                v: clampPct(p.renderY, 1, 99),
            });
            continue;
        }
        const m = massMap.get(matchedZone.zoneKey);
        if (
            m &&
            p.renderX <= m.u1 + 1.2 &&
            p.renderY <= m.v1 + 1.2
        ) {
            const arr = courtyardQueue.get(matchedZone.zoneKey) || [];
            arr.push(p);
            courtyardQueue.set(matchedZone.zoneKey, arr);
        } else {
            out.set(p.agent.agent_id, {
                u: clampPct(p.renderX, 1, 99),
                v: clampPct(p.renderY, 1, 99),
            });
        }
    }

    // Arrange indoor occupants cleanly along their building's front SE courtyard apron
    for (const [zKey, list] of courtyardQueue.entries()) {
        const cz = zoneByKey.get(zKey);
        const m = massMap.get(zKey);
        if (!cz || !m) continue;
        const sorted = [...list].sort((a, b) => a.agent.agent_id - b.agent.agent_id);
        const count = sorted.length;
        const frontSpanU = Math.max(4, cz.bbox.maxX - cz.bbox.minX - 3.2);
        const frontV = Math.min(cz.bbox.maxY - 1.5, m.v1 + Math.max(2.2, (cz.bbox.maxY - m.v1) * 0.52));

        sorted.forEach((p, idx) => {
            const row = Math.floor(idx / 4);
            const col = idx % 4;
            const colsInRow = Math.min(4, count - row * 4);
            const fracU = (col + 0.5) / Math.max(1, colsInRow);
            const targetU = clampPct(cz.bbox.minX + 1.6 + fracU * frontSpanU, 2, 98);
            const targetV = clampPct(frontV + row * 2.6, m.v1 + 1.4, Math.min(98, cz.bbox.maxY + 2.2));
            out.set(p.agent.agent_id, { u: targetU, v: targetV });
        });
    }

    return out;
}

interface DepthRenderable {
    u0: number;
    u1: number;
    v0: number;
    v1: number;
    tieDepth: number;
    draw: () => void;
}

function sortRenderablesBackToFront(items: DepthRenderable[]): DepthRenderable[] {
    const n = items.length;
    if (n <= 1) return items;

    const adj: number[][] = Array.from({ length: n }, () => []);
    const indeg = new Array<number>(n).fill(0);
    const eps = 0.05;

    for (let i = 0; i < n; i += 1) {
        const a = items[i];
        for (let j = i + 1; j < n; j += 1) {
            const b = items[j];
            // Check exact isometric footprint occlusion relationship
            const aBehindB =
                (a.u1 <= b.u0 + eps && a.v0 < b.v1 - eps) ||
                (a.v1 <= b.v0 + eps && a.u0 < b.u1 - eps);
            const bBehindA =
                (b.u1 <= a.u0 + eps && b.v0 < a.v1 - eps) ||
                (b.v1 <= a.v0 + eps && b.u0 < a.u1 - eps);

            if (aBehindB && !bBehindA) {
                adj[i].push(j);
                indeg[j] += 1;
            } else if (bBehindA && !aBehindB) {
                adj[j].push(i);
                indeg[i] += 1;
            }
        }
    }

    const ready: number[] = [];
    for (let i = 0; i < n; i += 1) {
        if (indeg[i] === 0) ready.push(i);
    }

    const out: DepthRenderable[] = [];
    const visited = new Uint8Array(n);
    while (ready.length > 0) {
        ready.sort((ia, ib) => items[ib].tieDepth - items[ia].tieDepth);
        const cur = ready.pop()!;
        visited[cur] = 1;
        out.push(items[cur]);
        for (const nxt of adj[cur]) {
            indeg[nxt] -= 1;
            if (indeg[nxt] === 0) {
                ready.push(nxt);
            }
        }
    }

    // Cycle safety fallback (if an arbitrary overlapping polygon caused a cycle)
    if (out.length < n) {
        const rem: DepthRenderable[] = [];
        for (let i = 0; i < n; i += 1) {
            if (!visited[i]) rem.push(items[i]);
        }
        rem.sort((a, b) => a.tieDepth - b.tieDepth);
        out.push(...rem);
    }
    return out;
}

/**
 * Unified 2.5D Isometric Diorama Renderer (shared 1:1 between 60 FPS Website Canvas & Video Export).
 */
export function renderIsometricDioramaFrame(
    ctx: CanvasRenderingContext2D,
    width: number,
    height: number,
    input: IsoRenderSceneInput
): IsoRenderResult {
    const {
        worldScene,
        checkpoints,
        positionedAgents,
        commArcs,
        eventBadges,
        speechBubbles,
        thoughtBubbles,
        worldEvents,
        clockHour,
        showAmbience,
        showCommArcs,
        showTrails,
        showCheckpoints,
        showZoneLabels,
        showAgentNames,
        showBubbles,
        followAgentId,
        selectedAgentId,
        hoveredAgentId,
        selectedZoneId = null,
        hoveredZoneId = null,
        scientificTruth,
        assetStamps,
        rotation = 0,
        placedAssets,
        vehicles,
        livePhysicalAssets,
        cameraZoom = 1,
        cameraPanX = 0,
        cameraPanY = 0,
        motionMap,
        wallTimeMs = performance.now(),
        hideTruthBadge = false,
        snapMotion = false,
    } = input;

    const s = Math.max(0.65, width / 960);
    const theme = getIsoLightingTheme(clockHour, showAmbience);
    const proj = createIsoProjector(width, height);

    // Paint sky/paper background across full viewport BEFORE camera zoom/pan transform
    const bgGrad = ctx.createLinearGradient(0, 0, 0, height);
    bgGrad.addColorStop(0, theme.bgTop);
    bgGrad.addColorStop(1, theme.bgBottom);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, width, height);

    // Compute ground truth building footprints & target coordinates at canonical 0° world space,
    // then rotate cleanly into view space (0 / 90 / 180 / 270) so occupants & courtyards stay consistent.
    const baseMassMap = new Map<string, BuildingMassFootprint>();
    for (const cz of worldScene.zones) {
        baseMassMap.set(cz.zoneKey, computeZoneBuildingMass(cz));
    }
    const targetCoords = resolveAgentIsoCoords(positionedAgents, worldScene, baseMassMap);

    const viewScene = rotateCompiledWorldScene(worldScene, rotation);
    const massMap = new Map<string, BuildingMassFootprint>();
    const zoneByKey = new Map<string, CompiledZoneScene>();
    for (const cz of viewScene.zones) {
        zoneByKey.set(cz.zoneKey, cz);
        const bm = baseMassMap.get(cz.zoneKey)!;
        if (rotation === 0) {
            massMap.set(cz.zoneKey, bm);
        } else {
            const c0 = rotateIsoUV(bm.u0, bm.v0, rotation);
            const c1 = rotateIsoUV(bm.u1, bm.v1, rotation);
            const ru0 = Math.min(c0.u, c1.u);
            const ru1 = Math.max(c0.u, c1.u);
            const rv0 = Math.min(c0.v, c1.v);
            const rv1 = Math.max(c0.v, c1.v);
            massMap.set(cz.zoneKey, {
                u0: ru0,
                u1: ru1,
                v0: rv0,
                v1: rv1,
                zH: bm.zH,
                roofCenterU: (ru0 + ru1) * 0.5,
                roofCenterV: (rv0 + rv1) * 0.5,
            });
        }
    }

    // 1. Update smooth motion states in canonical 0° space & project into rotated viewCoords
    const liveCoords = new Map<number, { u: number; v: number; facing: IsoFacingDir; stride: number; moving: boolean }>();
    let settled = true;
    const seenAgentIds = new Set<number>();

    for (const p of positionedAgents) {
        const aid = p.agent.agent_id;
        seenAgentIds.add(aid);
        const tgt = targetCoords.get(aid) || { u: p.renderX, v: p.renderY };

        if (!motionMap) {
            const rawDir = p.facingLeft ? { du: -1, dv: 0 } : { du: 1, dv: 0 };
            const rotDir = rotateIsoDelta(rawDir.du, rawDir.dv, rotation);
            const scrDx = rotDir.du - rotDir.dv;
            const scrDy = rotDir.du + rotDir.dv;
            const defaultFacing: IsoFacingDir =
                scrDy >= 0 ? (scrDx >= 0 ? "SE" : "SW") : scrDx >= 0 ? "NE" : "NW";
            const rPos = rotateIsoUV(tgt.u, tgt.v, rotation);
            liveCoords.set(aid, {
                u: rPos.u,
                v: rPos.v,
                facing: defaultFacing,
                stride: p.inTransit ? ((wallTimeMs / 110 + aid) % (Math.PI * 2)) : 0,
                moving: p.inTransit,
            });
            continue;
        }

        let st = motionMap.get(aid);
        if (!st || snapMotion) {
            st = {
                sx: tgt.u,
                sy: tgt.v,
                stridePhase: 0,
                facing: p.facingLeft ? "SW" : "SE",
                lastWallMs: wallTimeMs,
            };
            motionMap.set(aid, st);
        } else {
            const dtMs = Math.max(4, Math.min(80, wallTimeMs - st.lastWallMs));
            st.lastWallMs = wallTimeMs;
            const alpha = 1 - Math.exp(-dtMs / 105);
            const nextU = st.sx + (tgt.u - st.sx) * alpha;
            const nextV = st.sy + (tgt.v - st.sy) * alpha;
            const duWorld = nextU - st.sx;
            const dvWorld = nextV - st.sy;
            const dist = Math.hypot(duWorld, dvWorld);

            if (Math.hypot(tgt.u - nextU, tgt.v - nextV) > 0.03) {
                settled = false;
            }
            if (dist > 0.004) {
                st.stridePhase = (st.stridePhase + dist * 1.45) % (Math.PI * 20);
                const scrDx = duWorld - dvWorld;
                const scrDy = duWorld + dvWorld;
                if (scrDy >= -0.004) {
                    st.facing = scrDx >= 0 ? "SE" : "SW";
                } else {
                    st.facing = scrDx >= 0 ? "NE" : "NW";
                }
            }
            st.sx = nextU;
            st.sy = nextV;
        }

        const movingNow = p.inTransit || Math.hypot(tgt.u - st.sx, tgt.v - st.sy) > 0.08;
        const rPos = rotateIsoUV(st.sx, st.sy, rotation);
        let viewFacing = st.facing;
        if (rotation !== 0) {
            const fVec =
                st.facing === "SE"
                    ? { du: 1, dv: 1 }
                    : st.facing === "SW"
                      ? { du: -1, dv: 1 }
                      : st.facing === "NE"
                        ? { du: 1, dv: -1 }
                        : { du: -1, dv: -1 };
            const rotVec = rotateIsoDelta(fVec.du, fVec.dv, rotation);
            const scrDx = rotVec.du - rotVec.dv;
            const scrDy = rotVec.du + rotVec.dv;
            viewFacing = scrDy >= 0 ? (scrDx >= 0 ? "SE" : "SW") : scrDx >= 0 ? "NE" : "NW";
        }
        liveCoords.set(aid, {
            u: rPos.u,
            v: rPos.v,
            facing: viewFacing,
            stride: st.stridePhase,
            moving: movingNow,
        });
    }

    if (motionMap) {
        for (const existingId of motionMap.keys()) {
            if (!seenAgentIds.has(existingId)) {
                motionMap.delete(existingId);
            }
        }
    }

    // 2. Unified Camera Transform (Follow Lock OR Interactive Zoom + Pan)
    const clampedZoom = Math.max(0.55, Math.min(2.8, Number.isFinite(cameraZoom) ? cameraZoom : 1));
    const effZoom = followAgentId !== null ? Math.max(1.48, clampedZoom) : clampedZoom;
    let viewCx = width * 0.5;
    let viewCy = height * 0.5;
    let effPanX = followAgentId !== null ? 0 : (Number.isFinite(cameraPanX) ? cameraPanX : 0);
    let effPanY = followAgentId !== null ? 0 : (Number.isFinite(cameraPanY) ? cameraPanY : 0);

    if (followAgentId !== null) {
        const fc = liveCoords.get(followAgentId);
        if (fc) {
            const fPt = proj.project(fc.u, fc.v, 2);
            viewCx = Math.max(width * 0.25, Math.min(width * 0.75, fPt.x));
            viewCy = Math.max(height * 0.25, Math.min(height * 0.75, fPt.y));
            effPanX = 0;
            effPanY = 0;
        }
    }

    ctx.save();
    ctx.translate(width * 0.5 + effPanX, height * 0.5 + effPanY);
    ctx.scale(effZoom, effZoom);
    ctx.translate(-viewCx, -viewCy);

    // 3. Diorama Earth Base, Grass Diamond, Roads, Courtyards, Pool, Playground
    drawDioramaBaseAndGround(ctx, width, height, proj, theme, viewScene, massMap, zoneByKey, worldEvents, wallTimeMs);

    // 3b. Interactive Designer Ground Highlight (Selected / Hovered Zone)
    if (selectedZoneId || hoveredZoneId) {
        for (const cz of viewScene.zones) {
            const isSel = Boolean(selectedZoneId && cz.id === selectedZoneId);
            const isHov = !isSel && Boolean(hoveredZoneId && cz.id === hoveredZoneId);
            if ((!isSel && !isHov) || cz.points.length < 3) continue;
            ctx.save();
            ctx.beginPath();
            cz.points.forEach((pt, idx) => {
                const sp = proj.project(pt[0], pt[1], 0.08);
                if (idx === 0) ctx.moveTo(sp.x, sp.y);
                else ctx.lineTo(sp.x, sp.y);
            });
            ctx.closePath();
            ctx.fillStyle = isSel ? "rgba(37, 99, 235, 0.16)" : "rgba(37, 99, 235, 0.08)";
            ctx.fill();
            if (isHov) {
                ctx.setLineDash([5 * s, 3 * s]);
            }
            ctx.strokeStyle = isSel ? "#2563eb" : "rgba(37, 99, 235, 0.85)";
            ctx.lineWidth = (isSel ? 2.4 : 1.8) * s;
            ctx.stroke();
            ctx.restore();
        }
    }

    // 4. Ground-projected Agent Trails (rotated into view space)
    for (const p of positionedAgents) {
        const isFocused = followAgentId === p.agent.agent_id || selectedAgentId === p.agent.agent_id;
        if (showTrails) {
            const trail = p.agent.recent_trail || [];
            if (trail.length >= 2) {
                ctx.beginPath();
                let started = false;
                for (let idx = 0; idx < trail.length; idx += 1) {
                    const rp = rotateIsoUV(trail[idx].x_pct, trail[idx].y_pct, rotation);
                    const curPt: [number, number] = [rp.u, rp.v];
                    const prevRp =
                        idx > 0
                            ? rotateIsoUV(trail[idx - 1].x_pct, trail[idx - 1].y_pct, rotation)
                            : null;
                    const segPts =
                        idx === 0 || !prevRp
                            ? [curPt]
                            : routePolylineThroughCorridors(
                                  [[prevRp.u, prevRp.v], curPt],
                                  viewScene
                              ).slice(1);
                    for (const pt of segPts) {
                        const sp = proj.project(pt[0], pt[1], 0.15);
                        if (!started) {
                            ctx.moveTo(sp.x, sp.y);
                            started = true;
                        } else {
                            ctx.lineTo(sp.x, sp.y);
                        }
                    }
                }
                ctx.save();
                ctx.setLineDash([4 * s, 4 * s]);
                ctx.strokeStyle = p.agent.group_type === "BQL" ? "rgba(37,99,235,0.45)" : "rgba(124,58,237,0.45)";
                ctx.lineWidth = 1.5 * s;
                ctx.stroke();
                ctx.restore();
            }
        }
        const poly = p.agent.active_segment?.polyline;
        if ((showTrails || isFocused) && p.inTransit && Array.isArray(poly) && poly.length >= 2) {
            ctx.beginPath();
            poly.forEach((pt, idx) => {
                const rp = rotateIsoUV(Number(pt[0]), Number(pt[1]), rotation);
                const sp = proj.project(rp.u, rp.v, 0.25);
                if (idx === 0) ctx.moveTo(sp.x, sp.y);
                else ctx.lineTo(sp.x, sp.y);
            });
            ctx.save();
            ctx.setLineDash([5 * s, 4 * s]);
            ctx.strokeStyle = "rgba(245, 158, 11, 0.85)";
            ctx.lineWidth = 2.0 * s;
            ctx.stroke();
            ctx.restore();
        }
    }

    // 5. Build Unified Depth-Sorted Vertical Queue (Buildings + Trees + Lamps + Props + Characters)
    const renderables: DepthRenderable[] = [];
    const hitTargets: IsoHitTarget[] = [];
    const zoneHitTargets: IsoZoneHitTarget[] = [];
    const checkpointHitTargets: IsoCheckpointHitTarget[] = [];
    let selectedScreenPos: { x: number; y: number } | null = null;
    let selectedZoneScreenPos: { x: number; y: number } | null = null;
    const closedSet = new Set((worldEvents?.closed_checkpoints || []).map((k) => k.toUpperCase()));

    for (const cz of viewScene.zones) {
        const m = massMap.get(cz.zoneKey)!;
        const hz = worldEvents?.zone_hazards?.[cz.zoneKey];
        const hasIssue = Number(hz?.hazard_level || 0) > 0 || Boolean(hz?.block_zone);
        const zoneStamp = assetStamps?.[cz.zoneKey];
        renderables.push({
            u0: m.u0,
            u1: m.u1,
            v0: m.v0,
            v1: m.v1,
            tieDepth: (m.u0 + m.u1) * 0.5 + (m.v0 + m.v1) * 0.5,
            draw: () => {
                drawIsoBuilding(ctx, proj, cz, m, theme, hasIssue, zoneStamp);
                const groundPolygon = cz.points.map((pt) => {
                    const sp = proj.project(pt[0], pt[1], 0);
                    return { x: sp.x, y: sp.y };
                });
                const boxCorners = [
                    proj.project(m.u0, m.v0, 0),
                    proj.project(m.u1, m.v0, 0),
                    proj.project(m.u1, m.v1, 0),
                    proj.project(m.u0, m.v1, 0),
                    proj.project(m.u0, m.v0, m.zH),
                    proj.project(m.u1, m.v0, m.zH),
                    proj.project(m.u1, m.v1, m.zH),
                    proj.project(m.u0, m.v1, m.zH),
                ];
                let minBx = Math.min(...boxCorners.map((c) => c.x));
                let minBy = Math.min(...boxCorners.map((c) => c.y));
                let maxBx = Math.max(...boxCorners.map((c) => c.x));
                let maxBy = Math.max(...boxCorners.map((c) => c.y));
                let stampTopY: number | null = null;
                if (zoneStamp) {
                    const sr = computeStampDrawRect(proj, m, zoneStamp);
                    minBx = Math.min(minBx, sr.x);
                    minBy = Math.min(minBy, sr.y);
                    maxBx = Math.max(maxBx, sr.x + sr.w);
                    maxBy = Math.max(maxBy, sr.y + sr.h);
                    stampTopY = sr.y;
                }
                const peak = proj.project(m.roofCenterU, m.roofCenterV, m.zH + 1.2);
                const anchorPos = {
                    x: peak.x,
                    y: stampTopY !== null ? Math.min(peak.y, stampTopY - 2 * s) : peak.y,
                };
                zoneHitTargets.push({
                    zoneId: cz.id,
                    zoneKey: cz.zoneKey,
                    name: cz.name,
                    groundPolygon,
                    bounds: {
                        x: minBx,
                        y: minBy,
                        w: Math.max(1, maxBx - minBx),
                        h: Math.max(1, maxBy - minBy),
                    },
                    anchorPos,
                });
                if (selectedZoneId && cz.id === selectedZoneId) {
                    selectedZoneScreenPos = { x: anchorPos.x, y: anchorPos.y };
                }
            },
        });
    }

    for (const lm of viewScene.landmarks) {
        if (lm.kind === "gate_barie" || lm.kind === "bbq" || lm.kind === "pump") {
            const openPos = resolveOpenLandmarkPos(lm, massMap, zoneByKey);
            const movedLm: CheckpointLandmark = { ...lm, x: openPos.x, y: openPos.y };
            const closed = closedSet.has((lm.checkpointKey || "").toUpperCase());
            renderables.push({
                u0: openPos.x - 1.5,
                u1: openPos.x + 1.5,
                v0: openPos.y - 1.0,
                v1: openPos.y + 1.0,
                tieDepth: openPos.x + openPos.y,
                draw: () => drawIsoLandmarkProp(ctx, proj, movedLm, theme, closed),
            });
        }
    }

    for (const tr of viewScene.trees) {
        renderables.push({
            u0: tr.x - 0.8,
            u1: tr.x + 0.8,
            v0: tr.y - 0.8,
            v1: tr.y + 0.8,
            tieDepth: tr.x + tr.y,
            draw: () => drawIsoTree(ctx, proj, tr, theme.isNight),
        });
    }

    for (const lp of viewScene.lamps) {
        renderables.push({
            u0: lp.x - 0.4,
            u1: lp.x + 0.4,
            v0: lp.y - 0.4,
            v1: lp.y + 0.4,
            tieDepth: lp.x + lp.y,
            draw: () => drawIsoLamp(ctx, proj, lp, theme),
        });
    }

    for (const p of positionedAgents) {
        const aid = p.agent.agent_id;
        const lc = liveCoords.get(aid) || {
            u: p.renderX,
            v: p.renderY,
            facing: "SE" as IsoFacingDir,
            stride: 0,
            moving: p.inTransit,
        };
        const isFocused = followAgentId === aid || selectedAgentId === aid;
        const isHovered = hoveredAgentId === aid;
        renderables.push({
            u0: lc.u - 0.6,
            u1: lc.u + 0.6,
            v0: lc.v - 0.6,
            v1: lc.v + 0.6,
            tieDepth: lc.u + lc.v + (isFocused ? 0.05 : 0),
            draw: () => {
                const hit = drawIsoCharacter(
                    ctx,
                    proj,
                    p.agent,
                    lc.u,
                    lc.v,
                    lc.facing,
                    lc.stride,
                    lc.moving,
                    isFocused,
                    isHovered,
                    showAgentNames
                );
                hitTargets.push(hit);
                if (selectedAgentId === aid) {
                    selectedScreenPos = { x: hit.screenX, y: hit.headY };
                }
            },
        });
    }

    const sortedQueue = sortRenderablesBackToFront(renderables);
    for (const item of sortedQueue) {
        item.draw();
    }

    // 6. Elevated COMM / Incident Parabolic Arcs (Dashed + Screen-Space Clamped Sizing)
    if (showCommArcs && commArcs.length > 0) {
        const focusedCommAgentId = followAgentId ?? selectedAgentId ?? null;
        const visibleArcs = prioritizeCommArcs(commArcs, focusedCommAgentId);
        const timeSec = wallTimeMs / 1000;
        const scaleHint = Math.max(0.85, Math.min(1.4, s));

        for (const arc of visibleArcs) {
            const fCoord = liveCoords.get(arc.fromAgentId) || rotateIsoUV(arc.fromX, arc.fromY, rotation);
            const tCoord = liveCoords.get(arc.toAgentId) || rotateIsoUV(arc.toX, arc.toY, rotation);
            const pFrom = proj.project(fCoord.u, fCoord.v, 2.5);
            const pTo = proj.project(tCoord.u, tCoord.v, 2.5);
            const mx = (pFrom.x + pTo.x) * 0.5;
            const my = (pFrom.y + pTo.y) * 0.5 - Math.max(26, Math.hypot(pTo.x - pFrom.x, pTo.y - pFrom.y) * 0.28);

            const isRelated =
                focusedCommAgentId !== null &&
                (arc.fromAgentId === focusedCommAgentId || arc.toAgentId === focusedCommAgentId);
            const m = computeCommArcScreenMetrics(effZoom, {
                isHighlighted: isRelated,
                timeSec,
                scaleHint,
            });
            const palette = resolveCommArcPalette(arc.stream);

            ctx.save();
            ctx.beginPath();
            ctx.moveTo(pFrom.x, pFrom.y);
            ctx.quadraticCurveTo(mx, my, pTo.x, pTo.y);
            ctx.strokeStyle = palette.lineColor;
            ctx.globalAlpha = m.opacity;
            ctx.lineWidth = m.lineWidthPx / effZoom;
            ctx.lineCap = "round";
            ctx.setLineDash([m.dashPx / effZoom, m.gapPx / effZoom]);
            ctx.lineDashOffset = m.dashOffsetPx / effZoom;
            ctx.stroke();

            const t = computeCommArcPulsePhase(timeSec, arc.seq);
            const dotX = (1 - t) * (1 - t) * pFrom.x + 2 * (1 - t) * t * mx + t * t * pTo.x;
            const dotY = (1 - t) * (1 - t) * pFrom.y + 2 * (1 - t) * t * my + t * t * pTo.y;
            ctx.setLineDash([]);
            ctx.globalAlpha = 1;
            ctx.beginPath();
            ctx.arc(dotX, dotY, m.beadRadiusPx / effZoom, 0, Math.PI * 2);
            ctx.fillStyle = palette.beadColor;
            ctx.fill();
            ctx.strokeStyle = palette.beadHaloColor;
            ctx.lineWidth = m.beadStrokePx / effZoom;
            ctx.stroke();
            ctx.restore();
        }
    }

    // 7. Checkpoints (compact floating pins / closed badges placed in open courtyard)
    if (showCheckpoints) {
        for (const cp of checkpoints) {
            const cz = cp.zone_key ? zoneByKey.get(cp.zone_key) : undefined;
            const m = cp.zone_key ? massMap.get(cp.zone_key) : undefined;
            const rCp = rotateIsoUV(cp.x_pct, cp.y_pct, rotation);
            let cx = rCp.u;
            let cy = rCp.v;
            if (cz && m && cx >= m.u0 - 1.5 && cx <= m.u1 + 2.5 && cy >= m.v0 - 1.5 && cy <= m.v1 + 2.5) {
                cx = Math.min(cz.bbox.maxX - 3.0, Math.max(m.u1 + 3.2, cz.bbox.minX + cz.bbox.w * 0.72));
                cy = Math.min(cz.bbox.maxY - 2.5, Math.max(m.v1 + 2.8, cz.bbox.minY + cz.bbox.h * 0.72));
            }
            const p = proj.project(cx, cy, 1.8);
            checkpointHitTargets.push({
                checkpointId: cp.id,
                checkpointKey: cp.checkpoint_key,
                name: cp.name,
                screenX: p.x,
                screenY: p.y,
                radius: 11 * s,
            });
            const isClosed = closedSet.has((cp.checkpoint_key || "").toUpperCase());
            if (isClosed) {
                const txt = `🚫 ${cp.name} (Đóng)`;
                ctx.font = `600 ${Math.round(9.5 * s)}px ${FONT_FAMILY}`;
                const tw = Math.min(130 * s, ctx.measureText(txt).width + 10 * s);
                drawRoundedRect(ctx, p.x - tw / 2, p.y - 8 * s, tw, 16 * s, 8 * s);
                ctx.fillStyle = "#fef2f2";
                ctx.fill();
                ctx.strokeStyle = "#dc2626";
                ctx.lineWidth = 1;
                ctx.stroke();
                ctx.fillStyle = "#991b1b";
                ctx.textAlign = "center";
                drawTruncatedText(ctx, txt, p.x, p.y + 3 * s, tw - 8 * s);
                ctx.textAlign = "left";
            } else {
                ctx.beginPath();
                ctx.arc(p.x, p.y, 8 * s, 0, Math.PI * 2);
                ctx.fillStyle = "rgba(255,255,255,0.92)";
                ctx.fill();
                ctx.strokeStyle = "rgba(100,116,139,0.55)";
                ctx.lineWidth = 1;
                ctx.stroke();
                ctx.font = `${Math.round(9.5 * s)}px ${FONT_FAMILY}`;
                ctx.textAlign = "center";
                ctx.fillText(cp.icon_emoji || "📍", p.x, p.y + 3.5 * s);
                ctx.textAlign = "left";
            }
        }
    }

    // 8. Architectural Zone Labels above rooftops
    if (showZoneLabels) {
        for (const cz of viewScene.zones) {
            const m = massMap.get(cz.zoneKey)!;
            const hz = worldEvents?.zone_hazards?.[cz.zoneKey];
            const hzLvl = Number(hz?.hazard_level || 0);
            const isBlocked = Boolean(hz?.block_zone || worldEvents?.blocked_zones?.includes(cz.zoneKey));
            const peak = proj.project(m.roofCenterU, m.roofCenterV, m.zH + 1.4);
            const activeStamp = assetStamps?.[cz.zoneKey];
            const stampTopY = activeStamp ? computeStampDrawRect(proj, m, activeStamp).y : null;
            const label = `${hzLvl > 0 ? (isBlocked ? "🚫 " : "⚠️ ") : ""}${cz.name}${hzLvl > 0 ? ` · ${Math.round(hzLvl * 100)}%` : ""}`;
            const fontSize = Math.max(9.5, Math.round(10 * s));
            ctx.font = `600 ${fontSize}px ${FONT_FAMILY}`;
            const tw = Math.min(165 * s, ctx.measureText(label).width + 12 * s);
            const th = fontSize + 7 * s;
            const lx = Math.max(6, Math.min(width - tw - 6, peak.x - tw / 2));
            const anchorLabelBottomY =
                stampTopY !== null ? Math.min(peak.y, stampTopY - 3 * s) : peak.y;
            const ly = Math.max(6, anchorLabelBottomY - th);

            const isSelZone = Boolean(selectedZoneId && cz.id === selectedZoneId);
            ctx.save();
            ctx.shadowColor = "rgba(15, 23, 42, 0.14)";
            ctx.shadowBlur = 4;
            ctx.shadowOffsetY = 1.5;
            drawRoundedRect(ctx, lx, ly, tw, th, 5 * s);
            ctx.fillStyle =
                hzLvl > 0
                    ? "rgba(254, 242, 242, 0.95)"
                    : isSelZone
                      ? "rgba(239, 246, 255, 0.98)"
                      : "rgba(255, 255, 255, 0.92)";
            ctx.fill();
            ctx.restore();

            drawRoundedRect(ctx, lx, ly, tw, th, 5 * s);
            ctx.strokeStyle =
                hzLvl > 0 ? "#ef4444" : isSelZone ? "#2563eb" : "rgba(148, 163, 184, 0.65)";
            ctx.lineWidth = isSelZone ? 1.6 : 1;
            ctx.stroke();

            ctx.fillStyle = hzLvl > 0 ? "#991b1b" : isSelZone ? "#1d4ed8" : "#0f172a";
            ctx.textAlign = "center";
            drawTruncatedText(ctx, label, lx + tw / 2, ly + th - 4.5 * s, tw - 10 * s);
            ctx.textAlign = "left";
        }
    }

    // 9. Calm Stage Speech & Thought Bubbles + Capped Event Badges
    if (showBubbles) {
        for (const sb of speechBubbles) {
            const sc = liveCoords.get(sb.agentId) || rotateIsoUV(sb.x, sb.y, rotation);
            const head = proj.project(sc.u, sc.v, 5.2);
            const maxBoxW = 195 * s;
            ctx.font = `600 ${Math.round(10 * s)}px ${FONT_FAMILY}`;
            const lines = wrapTextLines(ctx, `💬 ${sb.text}`, maxBoxW - 14 * s, 2);
            if (lines.length === 0) continue;
            const maxLineW = Math.max(...lines.map((l) => ctx.measureText(l).width));
            const boxW = Math.min(maxBoxW, Math.max(70 * s, maxLineW + 14 * s));
            const boxH = lines.length * 13 * s + 10 * s;
            const bx = Math.max(8, Math.min(width - boxW - 8, head.x - boxW / 2));
            const by = Math.max(8, head.y - 12 * s - boxH);

            ctx.save();
            ctx.shadowColor = "rgba(15, 23, 42, 0.18)";
            ctx.shadowBlur = 8;
            ctx.shadowOffsetY = 2;
            drawRoundedRect(ctx, bx, by, boxW, boxH, 9 * s);
            ctx.fillStyle = "#ffffff";
            ctx.fill();
            ctx.restore();

            drawRoundedRect(ctx, bx, by, boxW, boxH, 9 * s);
            ctx.strokeStyle = sb.color || "#3b82f6";
            ctx.lineWidth = 1.4 * s;
            ctx.stroke();

            ctx.fillStyle = "#0f172a";
            ctx.font = `600 ${Math.round(10 * s)}px ${FONT_FAMILY}`;
            lines.forEach((line, i) => {
                ctx.fillText(line, bx + 7 * s, by + 14 * s + i * 13 * s);
            });
        }

        for (const tb of thoughtBubbles) {
            const tc = liveCoords.get(tb.agentId) || rotateIsoUV(tb.x, tb.y, rotation);
            const pt = proj.project(tc.u, tc.v, 0);
            const maxBoxW = 205 * s;
            ctx.font = `italic 500 ${Math.round(9.8 * s)}px ${FONT_FAMILY}`;
            const lines = wrapTextLines(ctx, `${tb.icon} ${tb.text}`, maxBoxW - 16 * s, 2);
            if (lines.length === 0) continue;
            const maxLineW = Math.max(...lines.map((l) => ctx.measureText(l).width));
            const boxW = Math.min(maxBoxW, Math.max(76 * s, maxLineW + 16 * s));
            const boxH = lines.length * 12.5 * s + 10 * s;
            const bx = Math.max(8, Math.min(width - boxW - 8, pt.x - boxW / 2));
            const by = Math.min(height - boxH - 12, pt.y + 18 * s);

            ctx.save();
            ctx.shadowColor = "rgba(15, 23, 42, 0.14)";
            ctx.shadowBlur = 6;
            ctx.shadowOffsetY = 2;
            drawRoundedRect(ctx, bx, by, boxW, boxH, 10 * s);
            ctx.fillStyle = tb.source === "whisper" ? "rgba(236, 254, 255, 0.96)" : "rgba(250, 245, 255, 0.96)";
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
            ctx.font = `italic 500 ${Math.round(9.8 * s)}px ${FONT_FAMILY}`;
            lines.forEach((line, i) => {
                ctx.fillText(line, bx + 8 * s, by + 13.5 * s + i * 12.5 * s);
            });
        }
    }

    const bubbleAgentIds = new Set<number>([
        ...(showBubbles ? speechBubbles.map((b) => b.agentId) : []),
        ...(showBubbles ? thoughtBubbles.map((b) => b.agentId) : []),
    ]);
    // 9b. Phase 4 (Phương án B): Animated 2.5D Runtime Physical Assets, Vehicles & World Event VFX
    const timeSec = (input.wallTimeMs ?? performance.now()) / 1000;
    const zoneCenterByKey = new Map<string, { cx: number; cy: number; w: number; h: number }>();
    for (const cz of viewScene.zones) {
        zoneCenterByKey.set(cz.zoneKey, { cx: cz.bbox.cx, cy: cz.bbox.cy, w: cz.bbox.w, h: cz.bbox.h });
    }

    // 9b.1 Animated World Events on 2.5D zones (Flood ripples / Fire embers / Outage pulsing rings)
    const rawActiveEvs = worldEvents?.active_events as unknown;
    const activeWorldEvents = Array.isArray(rawActiveEvs)
        ? rawActiveEvs
        : rawActiveEvs && typeof rawActiveEvs === "object"
        ? Object.values(rawActiveEvs as Record<string, (typeof worldEvents extends { active_events: Array<infer U> } ? U : never)>)
        : [];
    for (const ev of activeWorldEvents) {
        const keyTxt = `${ev.template_key || ""} ${ev.name || ""}`.toLowerCase();
        const isFlood = /flood|ngập|mưa|storm/.test(keyTxt);
        const isFire = /fire|cháy|gas|explosion|nổ/.test(keyTxt);
        const isOutage = /power|outage|mất điện|nước/.test(keyTxt);
        const col = isFlood ? "#0284c7" : isFire ? "#dc2626" : isOutage ? "#d97706" : "#dc2626";
        const icon = isFlood ? "🌊" : isFire ? "🔥" : isOutage ? "⚡" : "⚠️";
        const pulse = 0.5 + 0.5 * Math.sin(timeSec * 4.5);

        for (const zk of ev.target_zones || []) {
            const zc = zoneCenterByKey.get(zk);
            if (!zc) continue;
            const p = proj.project(zc.cx, zc.cy, 0.4);
            const rBase = Math.max(24 * s, Math.min(58 * s, (zc.w + zc.h) * 1.2 * s));
            const rPulse = rBase * (0.85 + pulse * 0.28);

            ctx.save();
            ctx.beginPath();
            ctx.ellipse(p.x, p.y, rPulse, rPulse * 0.54, 0, 0, Math.PI * 2);
            ctx.fillStyle = isFlood
                ? `rgba(14, 165, 233, ${0.16 + pulse * 0.14})`
                : isFire
                ? `rgba(239, 68, 68, ${0.24 + pulse * 0.2})`
                : `rgba(245, 158, 11, ${0.14 + pulse * 0.14})`;
            ctx.fill();
            ctx.lineWidth = 2.4 * s;
            ctx.strokeStyle = col;
            ctx.setLineDash([6 * s, 4 * s]);
            ctx.stroke();
            ctx.setLineDash([]);

            if (isFire) {
                // Concentric blast shockwave + rising smoke puffs & flame core
                const rWave = rBase * (1.1 + ((timeSec * 0.9) % 1) * 0.65);
                ctx.beginPath();
                ctx.ellipse(p.x, p.y, rWave, rWave * 0.54, 0, 0, Math.PI * 2);
                ctx.strokeStyle = `rgba(249, 115, 22, ${0.65 * (1 - ((timeSec * 0.9) % 1))})`;
                ctx.lineWidth = 2.6 * s;
                ctx.stroke();

                for (let k = 0; k < 3; k += 1) {
                    const phase = (timeSec * 0.7 + k * 0.33) % 1;
                    const sy = p.y - 10 * s - phase * 34 * s;
                    const sx = p.x + Math.sin(timeSec * 2 + k * 2.1) * 8 * s;
                    ctx.beginPath();
                    ctx.arc(sx, sy, (6 + phase * 10) * s, 0, Math.PI * 2);
                    ctx.fillStyle = `rgba(51, 65, 85, ${(1 - phase) * 0.45})`;
                    ctx.fill();
                }
                const grad = ctx.createRadialGradient(p.x, p.y - 4 * s, 2 * s, p.x, p.y - 4 * s, 18 * s);
                grad.addColorStop(0, "rgba(254, 240, 138, 0.95)");
                grad.addColorStop(0.5, "rgba(249, 115, 22, 0.85)");
                grad.addColorStop(1, "rgba(220, 38, 38, 0)");
                ctx.fillStyle = grad;
                ctx.beginPath();
                ctx.arc(p.x, p.y - 4 * s, 18 * s, 0, Math.PI * 2);
                ctx.fill();
            }

            // Floating animated event banner pill
            const label = isFire
                ? `🔥 CHÁY NỔ · ${ev.name || ev.template_key}`
                : `${icon} ${ev.name || ev.template_key}`;
            ctx.font = `700 ${Math.round(10 * s)}px ${FONT_FAMILY}`;
            const tw = Math.min(168 * s, ctx.measureText(label).width + 14 * s);
            const bx = p.x - tw / 2;
            const by = p.y - rBase * 0.65 - 16 * s - Math.sin(timeSec * 3.2) * 2.5 * s;
            drawRoundedRect(ctx, bx, by, tw, 18 * s, 6 * s);
            ctx.fillStyle = col;
            ctx.fill();
            ctx.fillStyle = "#ffffff";
            ctx.textAlign = "center";
            drawTruncatedText(ctx, label, p.x, by + 12.5 * s, tw - 8 * s);
            ctx.restore();
        }
    }

    // 9b.2 Animated 2.5D Physical Assets (AVAILABLE / IN_USE / BROKEN shockwave / UNDER_REPAIR)
    const isoAssets = livePhysicalAssets?.assets
        ? Object.values(livePhysicalAssets.assets)
        : (placedAssets || []).map((a) => ({
              asset_code: a.asset_code,
              name: a.name,
              icon_emoji: a.icon_emoji,
              x_pct: a.x_pct,
              y_pct: a.y_pct,
              status: a.status,
              queue: [] as number[],
          }));

    for (const a of isoAssets) {
        const st = String(a.status || "AVAILABLE").toUpperCase();
        const rPt = rotateIsoUV(Number(a.x_pct || 50), Number(a.y_pct || 50), rotation);
        const sp = proj.project(rPt.u, rPt.v, 0.35);

        ctx.save();
        if (st === "BROKEN" || st === "UNDER_REPAIR") {
            const isBroken = st === "BROKEN";
            const col = isBroken ? "#ef4444" : "#f59e0b";
            const cyc = (timeSec * 1.4) % 1;
            const ringR = (10 + cyc * 22) * s;

            // Expanding ground shockwave ring
            ctx.beginPath();
            ctx.ellipse(sp.x, sp.y, ringR, ringR * 0.55, 0, 0, Math.PI * 2);
            ctx.strokeStyle = col;
            ctx.globalAlpha = Math.max(0.1, 0.9 * (1 - cyc));
            ctx.lineWidth = 2.4 * s;
            ctx.stroke();
            ctx.globalAlpha = 1;

            // High-visibility beacon pin
            ctx.beginPath();
            ctx.arc(sp.x, sp.y - 6 * s, 7.5 * s, 0, Math.PI * 2);
            ctx.fillStyle = col;
            ctx.fill();
            ctx.lineWidth = 2 * s;
            ctx.strokeStyle = "#ffffff";
            ctx.stroke();

            // Pulsing Vietnamese status pill
            const tagTxt = isBroken ? `⚠ HỎNG · ${a.asset_code}` : `🔧 SỬA · ${a.asset_code}`;
            ctx.font = `700 ${Math.round(9.5 * s)}px ${FONT_FAMILY}`;
            const tw = ctx.measureText(tagTxt).width + 12 * s;
            drawRoundedRect(ctx, sp.x - tw / 2, sp.y - 30 * s, tw, 16 * s, 5 * s);
            ctx.fillStyle = isBroken ? "rgba(220, 38, 38, 0.95)" : "rgba(217, 119, 6, 0.95)";
            ctx.fill();
            ctx.fillStyle = "#ffffff";
            ctx.textAlign = "center";
            ctx.fillText(tagTxt, sp.x, sp.y - 19 * s);
        } else {
            // Subtle operational asset dot (green AVAILABLE / cyan IN_USE)
            ctx.beginPath();
            ctx.arc(sp.x, sp.y - 2 * s, 4 * s, 0, Math.PI * 2);
            ctx.fillStyle = st === "IN_USE" ? "#0ea5e9" : "#22c55e";
            ctx.fill();
            ctx.lineWidth = 1.2 * s;
            ctx.strokeStyle = "#ffffff";
            ctx.stroke();
        }
        ctx.restore();
    }

    // 9b.3 Vehicles in 2.5D (Rev-3: distinct Emergency Fire/EMS/Rescue/Police sprites + flashing beacons; hide STANDBY_OFFMAP)
    const isoVehicles = livePhysicalAssets?.vehicles
        ? Object.values(livePhysicalAssets.vehicles).map((v) => ({
              vehicle_code: v.vehicle_code,
              name: v.name,
              vehicle_type: v.vehicle_type,
              vehicle_subtype: v.vehicle_subtype,
              standby_only: Boolean(v.standby_only),
              lifecycle_status: v.lifecycle_status,
              siren_active: Boolean(v.siren_active),
              icon_emoji: v.icon_emoji,
              x_pct: v.x_pct,
              y_pct: v.y_pct,
              status: v.status,
          }))
        : (vehicles || []).map((v) => ({
              vehicle_code: v.vehicle_code,
              name: v.name,
              vehicle_type: v.vehicle_type,
              vehicle_subtype: v.vehicle_subtype,
              standby_only: Boolean(v.standby_only),
              lifecycle_status: v.standby_only ? "STANDBY_OFFMAP" : undefined,
              siren_active: false,
              icon_emoji: v.icon_emoji,
              x_pct: v.x_pct,
              y_pct: v.y_pct,
              status: v.status,
          }));
    const flashRed = Math.floor(Date.now() / 220) % 2 === 0;
    for (const v of isoVehicles) {
        const lc = String(v.lifecycle_status || v.status || "").toUpperCase();
        if (lc === "STANDBY_OFFMAP" || (v.standby_only && !v.lifecycle_status)) {
            continue;
        }
        const sub = String(v.vehicle_subtype || v.vehicle_type || "").toLowerCase();
        const isFire = sub === "fire_truck" || sub.includes("fire");
        const isAmb = sub === "ambulance" || sub.includes("ambul") || sub.includes("ems");
        const isRescue = sub === "rescue_van" || sub.includes("rescue");
        const isPolice = sub === "police_car" || sub.includes("police");
        const isEmerg = isFire || isAmb || isRescue || isPolice || sub === "emergency";
        const rPt = rotateIsoUV(Number(v.x_pct || 50), Number(v.y_pct || 50), rotation);
        const sp = proj.project(rPt.u, rPt.v, 0.35);
        ctx.save();
        const bw = (isEmerg ? 22 : 16) * s;
        const bh = (isEmerg ? 14 : 10) * s;
        drawRoundedRect(ctx, sp.x - bw / 2, sp.y - bh / 2, bw, bh, 3.5 * s);
        ctx.fillStyle = isFire
            ? "#dc2626"
            : isAmb
              ? "#ffffff"
              : isRescue
                ? "#ea580c"
                : isPolice
                  ? "#1e3a8a"
                  : lc === "IN_TRANSIT"
                    ? "#0284c7"
                    : "#475569";
        ctx.fill();
        ctx.lineWidth = (isEmerg ? 2.0 : 1.4) * s;
        ctx.strokeStyle = isAmb ? "#ef4444" : "#ffffff";
        ctx.stroke();
        if (isEmerg) {
            const sirenOn = v.siren_active || lc === "EN_ROUTE" || lc === "ON_SCENE" || lc === "DISPATCHED";
            if (sirenOn) {
                ctx.beginPath();
                ctx.arc(sp.x - 4 * s, sp.y - bh / 2 - 2 * s, 3 * s, 0, Math.PI * 2);
                ctx.fillStyle = flashRed ? "#ef4444" : "#3b82f6";
                ctx.fill();
                ctx.beginPath();
                ctx.arc(sp.x + 4 * s, sp.y - bh / 2 - 2 * s, 3 * s, 0, Math.PI * 2);
                ctx.fillStyle = flashRed ? "#3b82f6" : "#ef4444";
                ctx.fill();
            }
            const icon = v.icon_emoji || (isFire ? "🚒" : isAmb ? "🚑" : isRescue ? "🚐" : "🚓");
            ctx.font = `${Math.round(11 * s)}px ${FONT_FAMILY}`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(icon, sp.x, sp.y);
        }
        ctx.restore();
    }

    // Keep only critical world/incident alert badges on Isometric stage to preserve architectural skyline clarity
    let isoBadgeShown = 0;
    for (const badge of eventBadges) {
        if (isoBadgeShown >= 2) break;
        if (badge.stream !== "WORLD" && badge.stream !== "INCIDENT" && badge.ok) continue;
        if (badge.agentId !== null && bubbleAgentIds.has(badge.agentId)) continue;
        const bc = badge.agentId !== null ? liveCoords.get(badge.agentId) : undefined;
        const rBadge = bc || rotateIsoUV(badge.x, badge.y, rotation);
        const p = proj.project(rBadge.u, rBadge.v, 4.4);
        ctx.font = `600 ${Math.round(9.5 * s)}px ${FONT_FAMILY}`;
        const bw = Math.min(130 * s, ctx.measureText(badge.text).width + 12 * s);
        const bx = Math.max(8, Math.min(width - bw - 8, p.x - bw / 2));
        const by = Math.max(8, p.y - 16 * s);
        drawRoundedRect(ctx, bx, by, bw, 15 * s, 4 * s);
        ctx.fillStyle = badge.color;
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.textAlign = "center";
        drawTruncatedText(ctx, badge.text, bx + bw / 2, by + 11 * s, bw - 8 * s);
        ctx.textAlign = "left";
        isoBadgeShown += 1;
    }

    ctx.restore();

    const toViewport = (pt: { x: number; y: number }) => ({
        x: (pt.x - viewCx) * effZoom + width * 0.5 + effPanX,
        y: (pt.y - viewCy) * effZoom + height * 0.5 + effPanY,
    });

    // Map world-canvas coords through active Camera Transform (zoom + pan + follow) into exact viewport coords
    if (
        effZoom !== 1 ||
        effPanX !== 0 ||
        effPanY !== 0 ||
        viewCx !== width * 0.5 ||
        viewCy !== height * 0.5
    ) {
        if (selectedScreenPos) {
            selectedScreenPos = toViewport(selectedScreenPos);
        }
        if (selectedZoneScreenPos) {
            selectedZoneScreenPos = toViewport(selectedZoneScreenPos);
        }
        for (let i = 0; i < hitTargets.length; i += 1) {
            const hPt = toViewport({ x: hitTargets[i].screenX, y: hitTargets[i].screenY });
            const hHead = toViewport({ x: hitTargets[i].screenX, y: hitTargets[i].headY });
            hitTargets[i].screenX = hPt.x;
            hitTargets[i].screenY = hPt.y;
            hitTargets[i].headY = hHead.y;
            hitTargets[i].radius *= effZoom;
        }
        for (let i = 0; i < zoneHitTargets.length; i += 1) {
            const zt = zoneHitTargets[i];
            zt.groundPolygon = zt.groundPolygon.map(toViewport);
            const tl = toViewport({ x: zt.bounds.x, y: zt.bounds.y });
            zt.bounds = {
                x: tl.x,
                y: tl.y,
                w: zt.bounds.w * effZoom,
                h: zt.bounds.h * effZoom,
            };
            zt.anchorPos = toViewport(zt.anchorPos);
        }
        for (let i = 0; i < checkpointHitTargets.length; i += 1) {
            const ct = checkpointHitTargets[i];
            const cPt = toViewport({ x: ct.screenX, y: ct.screenY });
            ct.screenX = cPt.x;
            ct.screenY = cPt.y;
            ct.radius *= effZoom;
        }
    }

    const viewportTransform: IsoViewportTransform = {
        width,
        height,
        effZoom,
        effPanX,
        effPanY,
        viewCx,
        viewCy,
        rotation,
        viewportToWorldUV: (screenX: number, screenY: number) => {
            const wx = (screenX - (width * 0.5 + effPanX)) / effZoom + viewCx;
            const wy = (screenY - (height * 0.5 + effPanY)) / effZoom + viewCy;
            const rotUV = proj.unproject(wx, wy, 0);
            return unrotateIsoUV(rotUV.u, rotUV.v, rotation);
        },
        worldUVToViewport: (u: number, v: number, z = 0) => {
            const rotUV = rotateIsoUV(u, v, rotation);
            const sp = proj.project(rotUV.u, rotUV.v, z);
            return toViewport(sp);
        },
    };

    // 10. Optional Bottom-Left Scientific Truthfulness Badge
    if (!hideTruthBadge) {
        const truthLabel = scientificTruth?.calibration_disclaimer || "Khám phá · Chưa hiệu chỉnh thực địa";
        ctx.font = `600 ${Math.round(9.5 * s)}px ${FONT_FAMILY}`;
        const truthW = Math.min(width - 20, Math.min(285 * s, ctx.measureText(`⚠ ${truthLabel}`).width + 14 * s));
        drawRoundedRect(ctx, 10, height - 26, truthW, 18, 5);
        ctx.fillStyle = "rgba(255, 251, 235, 0.92)";
        ctx.fill();
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = "#92400e";
        drawTruncatedText(ctx, `⚠ ${truthLabel}`, 16, height - 13.5, truthW - 12);
    }

    return {
        hitTargets,
        zoneHitTargets,
        checkpointHitTargets,
        selectedScreenPos,
        selectedZoneScreenPos,
        viewportTransform,
        settled,
    };
}
