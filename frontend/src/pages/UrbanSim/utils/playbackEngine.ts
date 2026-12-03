import type {
    AgentMovementTrailPoint,
    AgentStatusRow,
    LifeState,
    PhysicalAssetsLiveSnapshot,
    PlaybackAgentMeta,
    PlaybackEventCue,
    PlaybackMovementSegment,
    PlaybackTick,
    PlaybackTickActiveEvent,
    PolygonPoint,
    RunPlaybackPayload,
    UrbanSimCheckpoint,
    WorldEventsState,
} from "../../../services/urbanSimApi";
import { resolveCommArcColor } from "./commArcVisuals";
import {
    compileUrbanWorldScene,
    type CompiledUrbanWorldScene,
    resolveZoneAwareAgentPositions,
    routePolylineThroughCorridors,
    sanitizeStageBubbleText,
} from "./urbanWorldScene";

export type ReplayPacingMode = "paced" | "raw";

/** 1x playback speed = 1 simulated minute per 1 real-world second. */
export const BASE_SIM_MS_PER_REAL_SEC = 60_000;

export const REPLAY_SPEED_OPTIONS = [0.1, 0.5, 1, 2, 5, 10, 30, 60] as const;

export const MAX_REPLAY_EVENT_BADGES = 3;

export interface PositionedAgent {
    agent: AgentStatusRow;
    renderX: number;
    renderY: number;
    baseX: number;
    baseY: number;
    inTransit: boolean;
    facingLeft?: boolean;
    headingDeg?: number;
}

export interface CanvasSpeechBubble {
    id: string;
    agentId: number;
    recipientId?: number | null;
    x: number;
    y: number;
    text: string;
    stream: string;
    color: string;
    isMidpoint?: boolean;
}

export interface CanvasThoughtBubble {
    agentId: number;
    x: number;
    y: number;
    text: string;
    source: "gpu_stance" | "whisper" | "reflection" | "react" | "episode";
    accentColor: string;
    icon: string;
}

export interface ReplayCommArc {
    seq: number;
    stream: string;
    fromAgentId: number;
    toAgentId: number;
    fromX: number;
    fromY: number;
    toX: number;
    toY: number;
    progress: number;
    label: string;
    color: string;
}

export interface ReplayEventBadge {
    seq: number;
    agentId: number | null;
    zoneKey: string | null;
    x: number;
    y: number;
    stream: string;
    ok: boolean;
    text: string;
    color: string;
}

export interface FormattedReplayClock {
    epochMs: number;
    offsetMinutes: number;
    time: string;
    timeWithSeconds: string;
    date: string;
    shortDate: string;
    full: string;
    hour: number;
    isDaytime: boolean;
}

export interface PlaybackIndex {
    segmentsByAgent: Map<number, PlaybackMovementSegment[]>;
    routedSegmentPolylines: Map<number, PolygonPoint[]>;
    zoneCenters: Map<string, [number, number]>;
    checkpointByKey: Map<string, UrbanSimCheckpoint>;
    screenshotCues: PlaybackEventCue[];
    commCues: PlaybackEventCue[];
    agentMetaById: Map<number, PlaybackAgentMeta>;
    worldScene: CompiledUrbanWorldScene;
    minPlayheadMs: number;
    maxPlayheadMs: number;
}

export interface EvaluatePlaybackOptions {
    pacingMode: ReplayPacingMode;
    isMobile?: boolean;
    followAgentId?: number | null;
    groupFilter?: "ALL" | "BQL" | "RESIDENT";
    selectedAgentId?: number | "ALL";
}

export interface PlaybackFrameMetrics {
    stepIndex: number;
    totalTicks: number;
    commCount: number;
    webCount: number;
    webFailedCount: number;
    atlasCount: number;
    incidentCount: number;
    openIncidents: number;
    activeWorldEventsCount: number;
    movingCount: number;
}

export interface EvaluatedPlaybackFrame {
    playheadMs: number;
    clock: FormattedReplayClock;
    currentTick: PlaybackTick | null;
    positionedAgents: PositionedAgent[];
    followedAgent: PositionedAgent | null;
    activeCommArcs: ReplayCommArc[];
    activeEventBadges: ReplayEventBadge[];
    activeSpeechBubbles: CanvasSpeechBubble[];
    activeThoughtBubbles: CanvasThoughtBubble[];
    activePipCue: PlaybackEventCue | null;
    agentScreenshotCuesCount: number;
    recentCues: PlaybackEventCue[];
    activeWorldEvents: PlaybackTickActiveEvent[];
    worldEvents: WorldEventsState;
    physicalAssets?: PhysicalAssetsLiveSnapshot | null;
    metrics: PlaybackFrameMetrics;
}

export function clampPct(v: number, min = 0.5, max = 99.5): number {
    if (!Number.isFinite(v)) return 50;
    return Math.round(Math.max(min, Math.min(max, v)) * 100) / 100;
}

export function formatShortAgentName(fullName: string, agentId: number): string {
    const cleaned = (fullName || "").replace(/\s*\([^)]*\)\s*/g, " ").replace(/\s+/g, " ").trim();
    if (!cleaned) return `#${agentId}`;
    const words = cleaned.split(" ").filter(Boolean);
    const honorifics = new Set(["ông", "bà", "anh", "chị", "cô", "chú", "ông/bà"]);
    if (words.length >= 3 && honorifics.has(words[0].toLowerCase())) {
        return `${words[0]} ${words[words.length - 1]}`;
    }
    if (cleaned.length <= 15) return cleaned;
    let out = "";
    for (const w of words) {
        const next = out ? `${out} ${w}` : w;
        if (next.length > 14 && out) break;
        out = next;
    }
    return out.length > 15 ? `${out.slice(0, 14)}…` : out;
}

export function resolveAgentIconFE(agent: {
    avatar_icon?: string | null;
    role_code?: string;
    full_name?: string;
    group_type?: string;
}): string {
    if (agent.avatar_icon && agent.avatar_icon.trim()) return agent.avatar_icon.trim();
    const rc = (agent.role_code || "").toUpperCase();
    const low = (agent.full_name || "").toLowerCase();
    if (agent.group_type === "EMERGENCY_STANDBY") {
        if (rc.includes("DOCTOR") || rc.includes("PARAMEDIC") || rc.includes("MED")) return "👨‍⚕️";
        if (rc.includes("FIRE")) return "🧑‍🚒";
        if (rc.includes("POLICE")) return "👮";
        return "🦺";
    }
    if (agent.group_type === "RESIDENT") {
        if (low.includes("bà ") || low.includes("chị ") || low.includes("cô ")) return "👩";
        if (low.includes("ông ") || low.includes("anh ") || low.includes("chú ")) return "👨";
        return "🧑";
    }
    if (rc === "BQL_DIRECTOR") return "👔";
    if (rc === "BQL_ASSISTANT") return "📋";
    if (rc === "BQL_RECEPTIONIST") return "🛎️";
    if (rc === "SEC_LEAD") return "🛡️";
    if (rc.includes("SEC")) return "👮";
    if (rc === "ENG_LEAD") return "👷";
    if (rc.includes("ENG") || rc.includes("TECH")) return "🔧";
    if (rc.includes("ACCOUNT")) return "🧮";
    return "🧑‍💼";
}

export function formatReplayClock(epochMs: number, tzOffsetMinutes = 420): FormattedReplayClock {
    const safeEpoch = Number.isFinite(epochMs) ? epochMs : 0;
    const safeOffset = Number.isFinite(tzOffsetMinutes) ? tzOffsetMinutes : 420;
    const d = new Date(safeEpoch + safeOffset * 60_000);
    const hhNum = d.getUTCHours();
    const hh = String(hhNum).padStart(2, "0");
    const mm = String(d.getUTCMinutes()).padStart(2, "0");
    const ss = String(d.getUTCSeconds()).padStart(2, "0");
    const dd = String(d.getUTCDate()).padStart(2, "0");
    const mo = String(d.getUTCMonth() + 1).padStart(2, "0");
    const yyyy = d.getUTCFullYear();
    return {
        epochMs: safeEpoch,
        offsetMinutes: safeOffset,
        time: `${hh}:${mm}`,
        timeWithSeconds: `${hh}:${mm}:${ss}`,
        date: `${dd}/${mo}/${yyyy}`,
        shortDate: `${dd}/${mo}`,
        full: `${hh}:${mm} · ${dd}/${mo}/${yyyy}`,
        hour: hhNum,
        isDaytime: hhNum >= 6 && hhNum < 18,
    };
}

/**
 * Aspect-ratio weighted polyline interpolation (SSOT shared between DOM Map & Canvas2D Exporter).
 */
export function interpolatePolylineAtFraction(
    polyline: PolygonPoint[],
    frac: number,
    aspectRatio = 1.6
): { x: number; y: number } {
    if (!Array.isArray(polyline) || polyline.length === 0) {
        return { x: 50, y: 50 };
    }
    if (polyline.length === 1 || !Number.isFinite(frac) || frac <= 0) {
        return { x: Number(polyline[0][0]), y: Number(polyline[0][1]) };
    }
    if (frac >= 1) {
        const last = polyline[polyline.length - 1];
        return { x: Number(last[0]), y: Number(last[1]) };
    }
    const ar = Number.isFinite(aspectRatio) && aspectRatio > 0.2 ? aspectRatio : 1.6;
    const lens: number[] = [];
    let total = 0;
    for (let i = 1; i < polyline.length; i += 1) {
        const dx = (Number(polyline[i][0]) - Number(polyline[i - 1][0])) * ar;
        const dy = Number(polyline[i][1]) - Number(polyline[i - 1][1]);
        const d = Math.hypot(dx, dy);
        lens.push(d);
        total += d;
    }
    if (total <= 1e-6) {
        const last = polyline[polyline.length - 1];
        return { x: Number(last[0]), y: Number(last[1]) };
    }
    const target = frac * total;
    let acc = 0;
    for (let i = 0; i < lens.length; i += 1) {
        const d = lens[i];
        if (acc + d >= target && d > 1e-6) {
            const t = (target - acc) / d;
            const p0 = polyline[i];
            const p1 = polyline[i + 1];
            return {
                x: Number((Number(p0[0]) + (Number(p1[0]) - Number(p0[0])) * t).toFixed(2)),
                y: Number((Number(p0[1]) + (Number(p1[1]) - Number(p0[1])) * t).toFixed(2)),
            };
        }
        acc += d;
    }
    const last = polyline[polyline.length - 1];
    return { x: Number(last[0]), y: Number(last[1]) };
}

/**
 * Deterministic radial anti-overlap cluster positioning (SSOT shared across Live DOM, Replay DOM & Video Canvas2D).
 */
export function computeRadialClusterPositions<
    T extends { agent_id: number; current_checkpoint_key?: string | null },
>(
    bases: Array<{ agent: T; baseX: number; baseY: number; inTransit: boolean }>,
    isMobile = false
): Array<{
    agent: T;
    baseX: number;
    baseY: number;
    renderX: number;
    renderY: number;
    inTransit: boolean;
}> {
    const used = new Array<boolean>(bases.length).fill(false);
    const result: Array<{
        agent: T;
        baseX: number;
        baseY: number;
        renderX: number;
        renderY: number;
        inTransit: boolean;
    }> = new Array(bases.length);

    for (let i = 0; i < bases.length; i += 1) {
        if (bases[i].inTransit) {
            used[i] = true;
            result[i] = {
                agent: bases[i].agent,
                baseX: bases[i].baseX,
                baseY: bases[i].baseY,
                renderX: clampPct(bases[i].baseX, 2, 98),
                renderY: clampPct(bases[i].baseY, 2, 98),
                inTransit: true,
            };
        }
    }

    const clusters: number[][] = [];
    if (bases.length > 150) {
        const grid = new Map<string, number[]>();
        for (let i = 0; i < bases.length; i += 1) {
            if (used[i]) continue;
            used[i] = true;
            const key = `${Math.round(bases[i].baseX / 2.4)}_${Math.round(bases[i].baseY / 2.4)}`;
            let bucket = grid.get(key);
            if (!bucket) {
                bucket = [];
                grid.set(key, bucket);
            }
            bucket.push(i);
        }
        for (const bucket of grid.values()) {
            clusters.push(bucket);
        }
    } else {
        for (let i = 0; i < bases.length; i += 1) {
            if (used[i]) continue;
            const clusterIndices = [i];
            used[i] = true;
            for (let j = i + 1; j < bases.length; j += 1) {
                if (used[j]) continue;
                const dx = bases[j].baseX - bases[i].baseX;
                const dy = bases[j].baseY - bases[i].baseY;
                if (Math.hypot(dx, dy) < 2.4) {
                    clusterIndices.push(j);
                    used[j] = true;
                }
            }
            clusters.push(clusterIndices);
        }
    }

    for (const clusterIndices of clusters) {
        clusterIndices.sort((a, b) => bases[a].agent.agent_id - bases[b].agent.agent_id);
        const atCheckpoint = clusterIndices.some((idx) => Boolean(bases[idx].agent.current_checkpoint_key));
        if (clusterIndices.length === 1) {
            const idx = clusterIndices[0];
            const offX = atCheckpoint ? (isMobile ? 7.5 : 4.2) : 0;
            const offY = atCheckpoint ? (isMobile ? 16.5 : 8.5) : 0;
            result[idx] = {
                agent: bases[idx].agent,
                baseX: bases[idx].baseX,
                baseY: bases[idx].baseY,
                renderX: clampPct(bases[idx].baseX + offX, 4, 96),
                renderY: clampPct(bases[idx].baseY + offY, 5, 95),
                inTransit: false,
            };
        } else {
            const arcAngles = [
                Math.PI * 0.32,
                Math.PI * 0.68,
                Math.PI * 0.16,
                Math.PI * 0.84,
                Math.PI * 0.5,
            ];
            clusterIndices.forEach((idx, posInCluster) => {
                if (!atCheckpoint && posInCluster === 0) {
                    result[idx] = {
                        agent: bases[idx].agent,
                        baseX: bases[idx].baseX,
                        baseY: bases[idx].baseY,
                        renderX: clampPct(bases[idx].baseX, 2, 98),
                        renderY: clampPct(bases[idx].baseY, 2, 98),
                        inTransit: false,
                    };
                    return;
                }
                if (atCheckpoint) {
                    const tier = Math.floor(posInCluster / arcAngles.length);
                    const angle = arcAngles[posInCluster % arcAngles.length];
                    const baseRadius = isMobile ? 16.5 : 8.5;
                    const radius = baseRadius + tier * (isMobile ? 7.5 : 4.0);
                    const rx = bases[idx].baseX + Math.cos(angle) * radius;
                    const ry = bases[idx].baseY + Math.sin(angle) * radius;
                    result[idx] = {
                        agent: bases[idx].agent,
                        baseX: bases[idx].baseX,
                        baseY: bases[idx].baseY,
                        renderX: clampPct(rx, 4, 96),
                        renderY: clampPct(ry, 5, 95),
                        inTransit: false,
                    };
                    return;
                }
                const ring = Math.floor((posInCluster - 1) / 6) + 1;
                const radius = (isMobile ? 4.5 : 3.2) * ring;
                const angle = posInCluster * 2.3999632;
                const rx = bases[idx].baseX + Math.cos(angle) * radius;
                const ry = bases[idx].baseY + Math.sin(angle) * radius;
                result[idx] = {
                    agent: bases[idx].agent,
                    baseX: bases[idx].baseX,
                    baseY: bases[idx].baseY,
                    renderX: clampPct(rx, 3, 97),
                    renderY: clampPct(ry, 4, 96),
                    inTransit: false,
                };
            });
        }
    }
    return result;
}

export function getCueEpochMs(cue: PlaybackEventCue, pacingMode: ReplayPacingMode): number {
    return pacingMode === "paced" ? cue.paced_epoch_ms : cue.sim_epoch_ms;
}

export function getSegmentWindowMs(
    seg: PlaybackMovementSegment,
    pacingMode: ReplayPacingMode
): { departMs: number; arriveMs: number } {
    if (pacingMode === "paced") {
        return { departMs: seg.paced_depart_ms, arriveMs: seg.paced_arrive_ms };
    }
    return { departMs: seg.depart_ms, arriveMs: seg.arrive_ms };
}

export function buildPlaybackIndex(data: RunPlaybackPayload): PlaybackIndex {
    const segmentsByAgent = new Map<number, PlaybackMovementSegment[]>();
    for (const seg of data.movement_segments || []) {
        const list = segmentsByAgent.get(seg.agent_id) || [];
        list.push(seg);
        segmentsByAgent.set(seg.agent_id, list);
    }
    for (const list of segmentsByAgent.values()) {
        list.sort((a, b) => a.seq - b.seq);
    }

    const zoneCenters = new Map<string, [number, number]>();
    (data.zones || []).forEach((z, idx) => {
        if (typeof z.center_x_pct === "number" && typeof z.center_y_pct === "number") {
            zoneCenters.set(z.zone_key, [z.center_x_pct, z.center_y_pct]);
        } else if (Array.isArray(z.polygon_points) && z.polygon_points.length > 0) {
            const sx = z.polygon_points.reduce((s, p) => s + Number(p[0]), 0) / z.polygon_points.length;
            const sy = z.polygon_points.reduce((s, p) => s + Number(p[1]), 0) / z.polygon_points.length;
            zoneCenters.set(z.zone_key, [clampPct(sx), clampPct(sy)]);
        } else {
            const col = idx % 3;
            const row = Math.floor(idx / 3);
            zoneCenters.set(z.zone_key, [clampPct(18 + col * 32), clampPct(20 + row * 30)]);
        }
    });

    const checkpointByKey = new Map<string, UrbanSimCheckpoint>();
    for (const cp of data.checkpoints || []) {
        if (cp.checkpoint_key) {
            checkpointByKey.set(cp.checkpoint_key.toUpperCase(), cp);
        }
    }

    const screenshotCues = (data.event_cues || []).filter((c) => Boolean(c.screenshot_url));
    const commCues = (data.event_cues || []).filter(
        (c) => c.agent_id !== null && c.recipient_id !== null && c.agent_id !== c.recipient_id
    );

    const agentMetaById = new Map<number, PlaybackAgentMeta>();
    for (const ag of data.agents || []) {
        agentMetaById.set(ag.agent_id, ag);
    }

    const ar = Number(data.map?.map_aspect_ratio || 1.6);
    const worldScene = compileUrbanWorldScene(data.zones || [], data.checkpoints || [], ar);
    const routedSegmentPolylines = new Map<number, PolygonPoint[]>();
    for (const seg of data.movement_segments || []) {
        routedSegmentPolylines.set(seg.seq, routePolylineThroughCorridors(seg.polyline || [], worldScene));
    }

    const minPlayheadMs = Number(data.meta?.start_ms || 0);
    const maxPlayheadMs = Math.max(minPlayheadMs, Number(data.meta?.end_ms || minPlayheadMs));

    return {
        segmentsByAgent,
        routedSegmentPolylines,
        zoneCenters,
        checkpointByKey,
        screenshotCues,
        commCues,
        agentMetaById,
        worldScene,
        minPlayheadMs,
        maxPlayheadMs,
    };
}

export function advancePlayhead(
    data: RunPlaybackPayload,
    currentMs: number,
    deltaWallMs: number,
    speed: number,
    pacingMode: ReplayPacingMode,
    skipIdle: boolean
): { nextMs: number; reachedEnd: boolean } {
    const startMs = Number(data.meta?.start_ms || 0);
    const endMs = Number(data.meta?.end_ms || startMs);
    if (!Number.isFinite(endMs) || endMs <= startMs || data.ticks.length === 0) {
        return { nextMs: startMs, reachedEnd: true };
    }
    const safeSpeed = Number.isFinite(speed) && speed > 0 ? speed : 1;
    const simDelta = (Math.max(0, deltaWallMs) / 1000) * BASE_SIM_MS_PER_REAL_SEC * safeSpeed;
    let candidate = (Number.isFinite(currentMs) ? currentMs : startMs) + simDelta;

    if (skipIdle) {
        const intervals = data.active_intervals?.[pacingMode] || [];
        if (intervals.length > 0) {
            if (candidate < intervals[0].start_ms) {
                candidate = Math.max(startMs, intervals[0].start_ms);
            } else {
                for (let i = 0; i < intervals.length - 1; i += 1) {
                    const curEnd = intervals[i].end_ms;
                    const nextStart = intervals[i + 1].start_ms;
                    if (candidate > curEnd && candidate < nextStart) {
                        candidate = nextStart;
                        break;
                    }
                }
            }
        }
    }

    if (candidate >= endMs) {
        return { nextMs: endMs, reachedEnd: true };
    }
    return { nextMs: Math.max(startMs, candidate), reachedEnd: false };
}

function findTickAtPlayhead(ticks: PlaybackTick[], playheadMs: number): PlaybackTick | null {
    if (!ticks || ticks.length === 0) return null;
    if (playheadMs <= ticks[0].t_ms) return ticks[0];
    let lo = 0;
    let hi = ticks.length - 1;
    while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (ticks[mid].t_ms <= playheadMs) {
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return ticks[Math.max(0, hi)];
}

function resolveMovementStatus(action?: string | null, inTransit?: boolean): string {
    if (inTransit) return "moving";
    if (!action) return "idle";
    if (action.includes("checkpoint") || action.includes("patrol")) return "patrolling";
    if (action.includes("explore")) return "leisure";
    return "working";
}

function badgePriority(cue: PlaybackEventCue): number {
    const st = (cue.stream || "").toUpperCase();
    if (st === "WORLD" || st === "WHISPER") return 0;
    if (st === "INCIDENT") return 1;
    if (st === "WEB" && !cue.ok) return 2;
    if (st === "ATLAS") return 3;
    if (st === "WEB") return 4;
    if (st === "COMM") return 5;
    return 6;
}

export function evaluatePlaybackFrame(
    data: RunPlaybackPayload,
    index: PlaybackIndex,
    rawPlayheadMs: number,
    opts: EvaluatePlaybackOptions
): EvaluatedPlaybackFrame {
    const startMs = index.minPlayheadMs;
    const endMs = index.maxPlayheadMs;
    const playheadMs = Number.isFinite(rawPlayheadMs)
        ? Math.max(startMs, Math.min(endMs, rawPlayheadMs))
        : startMs;
    const {
        pacingMode,
        isMobile = false,
        followAgentId = null,
        groupFilter = "ALL",
        selectedAgentId = "ALL",
    } = opts;

    const currentTick = findTickAtPlayhead(data.ticks || [], playheadMs);
    const tzOffset = Number(data.meta?.tz_offset_minutes ?? 420);
    const clock = formatReplayClock(playheadMs, tzOffset);
    const ar = Number(data.map?.map_aspect_ratio || 1.6);

    const allPositionBases: Array<{
        agent: AgentStatusRow;
        baseX: number;
        baseY: number;
        inTransit: boolean;
        facingLeft?: boolean;
        headingDeg?: number;
    }> = [];
    const motionHeadingByAgent = new Map<number, { facingLeft: boolean; headingDeg: number }>();
    let movingCount = 0;

    for (const meta of data.agents || []) {
        const tickAg = currentTick?.agents?.[String(meta.agent_id)];
        const segs = index.segmentsByAgent.get(meta.agent_id) || [];

        let activeSeg: PlaybackMovementSegment | null = null;
        let lastCompletedSeg: PlaybackMovementSegment | null = null;
        const recentTrail: AgentMovementTrailPoint[] = [];

        for (const seg of segs) {
            const { departMs, arriveMs } = getSegmentWindowMs(seg, pacingMode);
            if (departMs <= playheadMs && playheadMs <= arriveMs) {
                activeSeg = seg;
                break;
            }
            if (arriveMs < playheadMs) {
                lastCompletedSeg = seg;
                if (seg.polyline.length > 0) {
                    const lastPt = seg.polyline[seg.polyline.length - 1];
                    recentTrail.push({
                        seq: seg.seq,
                        action: seg.action,
                        x_pct: Number(lastPt[0]),
                        y_pct: Number(lastPt[1]),
                        zone_key: seg.to_zone,
                        checkpoint_key: seg.checkpoint_key ?? null,
                        checkpoint_name: seg.checkpoint_name ?? null,
                        icon_emoji: seg.icon_emoji ?? null,
                        activity: seg.activity,
                        movement_status: resolveMovementStatus(seg.action, false),
                    });
                }
            }
        }

        const homeCenter = index.zoneCenters.get(meta.home_zone) || [meta.home_x_pct, meta.home_y_pct];
        let baseX = tickAg ? Number(tickAg.x_pct) : homeCenter[0];
        let baseY = tickAg ? Number(tickAg.y_pct) : homeCenter[1];
        let currentZone = tickAg?.zone || meta.home_zone;
        let currentCheckpointKey = tickAg?.checkpoint_key || "";
        let currentActivity = tickAg?.activity || "";
        let inTransit = false;

        const activeRoutedPoly = activeSeg
            ? index.routedSegmentPolylines.get(activeSeg.seq) || activeSeg.polyline
            : null;
        if (activeSeg && activeRoutedPoly) {
            const { departMs, arriveMs } = getSegmentWindowMs(activeSeg, pacingMode);
            const span = Math.max(1, arriveMs - departMs);
            const frac = Math.max(0, Math.min(1, (playheadMs - departMs) / span));
            const interp = interpolatePolylineAtFraction(activeRoutedPoly, frac, ar);
            const interpNext = interpolatePolylineAtFraction(activeRoutedPoly, Math.min(1, frac + 0.04), ar);
            const dx = interpNext.x - interp.x;
            const dy = interpNext.y - interp.y;
            if (Math.hypot(dx, dy) > 0.01) {
                motionHeadingByAgent.set(meta.agent_id, {
                    facingLeft: dx < -0.05,
                    headingDeg: Math.round((Math.atan2(dy, dx) * 180) / Math.PI),
                });
            }
            baseX = interp.x;
            baseY = interp.y;
            inTransit = frac > 0 && frac < 0.995;
            currentZone = frac < 0.5 && activeSeg.from_zone ? activeSeg.from_zone : activeSeg.to_zone || currentZone;
            currentCheckpointKey = activeSeg.checkpoint_key || "";
            currentActivity = activeSeg.activity || currentActivity;
            if (inTransit) movingCount += 1;
        } else if (lastCompletedSeg && (!currentTick || getSegmentWindowMs(lastCompletedSeg, pacingMode).arriveMs >= currentTick.t_ms)) {
            const endPt = lastCompletedSeg.polyline[lastCompletedSeg.polyline.length - 1];
            if (endPt) {
                baseX = Number(endPt[0]);
                baseY = Number(endPt[1]);
            }
            currentZone = lastCompletedSeg.to_zone || currentZone;
            currentCheckpointKey = lastCompletedSeg.checkpoint_key || currentCheckpointKey;
            currentActivity = lastCompletedSeg.activity || currentActivity;
        }

        const cpMeta = currentCheckpointKey
            ? index.checkpointByKey.get(currentCheckpointKey.toUpperCase())
            : undefined;
        const lifeState = ((tickAg?.life_state as LifeState | undefined) || "ACTIVE") as LifeState;
        const hasHuman =
            tickAg &&
            tickAg.health !== null &&
            tickAg.energy !== null &&
            tickAg.stress !== null;
        const maxStepIdx = currentTick?.step_index ?? Number.MAX_SAFE_INTEGER;
        const stressHistory: Array<{ step: number; stress: number; mood: number }> = [];
        if (hasHuman) {
            for (const tk of data.ticks || []) {
                if (tk.step_index > maxStepIdx) break;
                const aSnap = tk.agents?.[String(meta.agent_id)];
                if (aSnap && aSnap.stress !== null && aSnap.stress !== undefined) {
                    stressHistory.push({
                        step: tk.step_index,
                        stress: Number(aSnap.stress),
                        mood: Number(aSnap.mood ?? 0.7),
                    });
                }
            }
        }

        const resolvedGroupType: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY" =
            meta.group_type === "EMERGENCY_STANDBY"
                ? "EMERGENCY_STANDBY"
                : meta.group_type === "BQL"
                  ? "BQL"
                  : "RESIDENT";
        const lifecycleStatus =
            tickAg?.lifecycle_status ||
            (meta.activation_mode === "standby_reserve" || resolvedGroupType === "EMERGENCY_STANDBY"
                ? "DORMANT_STANDBY"
                : "ACTIVE");

        const row: AgentStatusRow = {
            agent_id: meta.agent_id,
            full_name: meta.full_name,
            role_code: meta.role_code,
            role_title: meta.role_title,
            department: "",
            group_type: resolvedGroupType,
            activation_mode: meta.activation_mode,
            lifecycle_status: lifecycleStatus,
            software_access_enabled: resolvedGroupType === "BQL",
            avatar_icon: meta.avatar_icon,
            identity_l0_traits: meta.identity_l0_traits,
            identity_l1_summary: meta.identity_l1_summary,
            current_zone: currentZone,
            current_x_pct: baseX,
            current_y_pct: baseY,
            current_checkpoint_key: currentCheckpointKey || null,
            current_checkpoint_name: cpMeta?.name || (activeSeg?.checkpoint_name ?? null),
            current_activity: currentActivity,
            movement_status: resolveMovementStatus(activeSeg?.action || lastCompletedSeg?.action, inTransit),
            life_state: lifeState,
            human_state: hasHuman
                ? {
                      energy: Number(tickAg!.energy ?? 1),
                      hunger: 0.2,
                      health: Number(tickAg!.health ?? 1),
                      stress: Number(tickAg!.stress ?? 0),
                      mood: Number(tickAg!.mood ?? 0.8),
                      fatigue: Number(tickAg!.fatigue ?? 0),
                      social_need: 0.3,
                      life_state: lifeState,
                      stress_history: stressHistory.slice(-16),
                  }
                : null,
            active_segment: activeSeg
                ? {
                      polyline: activeRoutedPoly || activeSeg.polyline,
                      destination_zone: activeSeg.to_zone,
                      destination_checkpoint_key: activeSeg.checkpoint_key ?? null,
                      destination_checkpoint_name: activeSeg.checkpoint_name ?? null,
                      in_transit: inTransit,
                  }
                : null,
            recent_trail: recentTrail.slice(-12),
            current_url: "",
            web_actions_count: 0,
            blocked_actions_count: 0,
            atlas_asks_count: 0,
            bot_session_id: null,
            latest_screenshot: null,
            unread_messages_count: tickAg?.unread_messages ?? 0,
            incidents_open_count: tickAg?.open_incidents_owned ?? 0,
            inner_thought: tickAg?.inner_thought ?? null,
            thought_source: tickAg?.thought_source ?? null,
            active_llm_role: tickAg?.active_llm_role ?? null,
            active_llm_model: tickAg?.active_llm_model ?? null,
            chosen_impulse: tickAg?.chosen_impulse ?? null,
            emotion_tag: tickAg?.emotion_tag ?? null,
            patience_remaining: tickAg?.patience_remaining ?? null,
            contradiction_triggered: tickAg?.contradiction_triggered ?? null,
            behavioral_lane: tickAg?.behavioral_lane ?? null,
            attention_narrowed: Boolean(tickAg?.attention_narrowed),
            routine_disrupted: Boolean(tickAg?.routine_disrupted),
            routine_disruption_reason: tickAg?.routine_disruption_reason ?? null,
            reflection_flash: tickAg?.reflection_flash ?? null,
            whisper_flash: tickAg?.whisper_flash ?? null,
            say_do_flag: tickAg?.say_do_flag ?? null,
            l2_currently: tickAg?.l2_currently ?? null,
            l2_concerns: tickAg?.l2_concerns ?? [],
            recalled_memories: tickAg?.recalled_memories ?? [],
        };

        // Exclude DORMANT_STANDBY agents BEFORE radial clustering so dormant responders never appear on map
        if (lifecycleStatus !== "DORMANT_STANDBY") {
            allPositionBases.push({ agent: row, baseX, baseY, inTransit });
        }
    }

    const tickDurMs = Math.max(60_000, Number(currentTick?.duration_ms || data.meta.tick_seconds * 1000 || 300_000));
    const arcWindowMs = Math.min(240_000, Math.max(60_000, Math.round(tickDurMs * 0.35)));
    const activeCommCuesWindow: PlaybackEventCue[] = [];
    const commPartnerMap = new Map<number, number>();
    for (const c of index.commCues) {
        if (c.agent_id === null || c.recipient_id === null) continue;
        const cMs = getCueEpochMs(c, pacingMode);
        if (cMs <= playheadMs && playheadMs <= cMs + arcWindowMs) {
            activeCommCuesWindow.push(c);
            if (!commPartnerMap.has(c.agent_id)) commPartnerMap.set(c.agent_id, c.recipient_id);
            if (!commPartnerMap.has(c.recipient_id)) commPartnerMap.set(c.recipient_id, c.agent_id);
        }
    }

    const radialPositioned: PositionedAgent[] = computeRadialClusterPositions(allPositionBases, isMobile).map((p) => {
        const hd = motionHeadingByAgent.get(p.agent.agent_id);
        return hd ? { ...p, facingLeft: hd.facingLeft, headingDeg: hd.headingDeg } : p;
    });
    const allPositioned: PositionedAgent[] = resolveZoneAwareAgentPositions(
        radialPositioned,
        index.worldScene,
        isMobile,
        commPartnerMap
    );
    const posByAgentId = new Map<number, PositionedAgent>();
    for (const p of allPositioned) {
        posByAgentId.set(p.agent.agent_id, p);
    }

    const positionedAgents = allPositioned.filter((p) => {
        if (groupFilter !== "ALL" && p.agent.group_type !== groupFilter) return false;
        if (selectedAgentId !== "ALL" && p.agent.agent_id !== selectedAgentId) return false;
        return true;
    });

    const followedAgent =
        followAgentId !== null && followAgentId !== undefined
            ? posByAgentId.get(followAgentId) || null
            : null;

    // Active COMM / Incident / Social arcs around playheadMs (prioritize focused agent & cap for Calm Stage)
    const activeCommArcs: ReplayCommArc[] = [];
    for (const c of activeCommCuesWindow) {
        if (c.agent_id === null || c.recipient_id === null) continue;
        const cMs = getCueEpochMs(c, pacingMode);
        const fromPos = posByAgentId.get(c.agent_id);
        const toPos = posByAgentId.get(c.recipient_id);
        if (!fromPos || !toPos) continue;
        const progress = Math.max(0.05, Math.min(1, (playheadMs - cMs) / arcWindowMs));
        const st = (c.stream || "").toUpperCase();
        const color = resolveCommArcColor(st);
        activeCommArcs.push({
            seq: c.seq,
            stream: st,
            fromAgentId: c.agent_id,
            toAgentId: c.recipient_id,
            fromX: fromPos.renderX,
            fromY: fromPos.renderY,
            toX: toPos.renderX,
            toY: toPos.renderY,
            progress,
            label: sanitizeStageBubbleText(c.summary, "speech") || c.summary.slice(0, 56),
            color,
        });
        if (activeCommArcs.length >= 6) break;
    }

    // Counters, Recent Cues, Callout Badges & PiP Web Screenshot selection
    const badgeWindowMs = Math.min(180_000, Math.max(45_000, Math.round(tickDurMs * 0.3)));
    const candidateBadges: Array<{ prio: number; badge: ReplayEventBadge }> = [];
    const recentCues: PlaybackEventCue[] = [];

    let commCount = 0;
    let webCount = 0;
    let webFailedCount = 0;
    let atlasCount = 0;
    let incidentCount = 0;
    let latestPipGlobal: PlaybackEventCue | null = null;
    let latestPipFollowed: PlaybackEventCue | null = null;
    let agentScreenshotCuesCount = 0;

    for (const c of data.event_cues || []) {
        const cMs = getCueEpochMs(c, pacingMode);
        if (cMs > playheadMs) continue;

        const st = (c.stream || "").toUpperCase();
        if (st === "COMM") commCount += 1;
        else if (st === "WEB") {
            webCount += 1;
            if (!c.ok) webFailedCount += 1;
        } else if (st === "ATLAS") atlasCount += 1;
        else if (st === "INCIDENT") incidentCount += 1;

        recentCues.push(c);

        if (c.screenshot_url) {
            latestPipGlobal = c;
            if (followAgentId !== null && followAgentId !== undefined && c.agent_id === followAgentId) {
                latestPipFollowed = c;
                agentScreenshotCuesCount += 1;
            }
        }

        if (playheadMs - cMs <= badgeWindowMs) {
            let bx: number;
            let by: number;
            if (c.agent_id !== null && posByAgentId.has(c.agent_id)) {
                const pos = posByAgentId.get(c.agent_id)!;
                bx = pos.renderX;
                by = pos.renderY;
            } else if (c.zone_key && index.zoneCenters.has(c.zone_key)) {
                const zc = index.zoneCenters.get(c.zone_key)!;
                bx = zc[0];
                by = zc[1];
            } else {
                continue;
            }
            const color =
                st === "WORLD"
                    ? "#cf1322"
                    : st === "INCIDENT"
                      ? "#d4380d"
                      : st === "WEB"
                        ? c.ok
                            ? "#1677ff"
                            : "#ff4d4f"
                        : st === "ATLAS"
                          ? "#0891b2"
                          : "#722ed1";
            let cleanBadgeText = sanitizeStageBubbleText(c.summary, "speech");
            if (!cleanBadgeText || /^(?:https?:)?\/\//i.test(cleanBadgeText)) {
                cleanBadgeText = st === "WEB" ? (c.ok ? "🌐 Web App" : "⚠ Lỗi Web App") : c.action || st;
            }
            candidateBadges.push({
                prio: badgePriority(c),
                badge: {
                    seq: c.seq,
                    agentId: c.agent_id,
                    zoneKey: c.zone_key,
                    x: bx,
                    y: by,
                    stream: st,
                    ok: c.ok,
                    text: cleanBadgeText.slice(0, 36),
                    color,
                },
            });
        }
    }

    candidateBadges.sort((a, b) => a.prio - b.prio || b.badge.seq - a.badge.seq);
    recentCues.reverse();
    const trimmedRecent = recentCues.slice(0, 15);
    const activePipCue =
        followAgentId !== null && followAgentId !== undefined
            ? latestPipFollowed || latestPipGlobal
            : latestPipGlobal;

    const worldEvents: WorldEventsState = {
        active_events: currentTick?.active_events || [],
        zone_hazards: currentTick?.zone_hazards || {},
        blocked_zones: currentTick?.blocked_zones || [],
        closed_checkpoints: currentTick?.closed_checkpoints || [],
    };

    // Synthesize non-overlapping Smallville Speech & Thought bubbles (Calm Stage Spotlight Budget)
    const selectedNum = typeof selectedAgentId === "number" ? selectedAgentId : null;
    const totalBubbleBudget = isMobile ? 1 : 2;
    const sortedArcsForBubbles = [...activeCommArcs].sort((a, b) => {
        const aFocus = a.fromAgentId === followAgentId || a.fromAgentId === selectedNum ? 0 : 1;
        const bFocus = b.fromAgentId === followAgentId || b.fromAgentId === selectedNum ? 0 : 1;
        return aFocus - bFocus || b.seq - a.seq;
    });
    const activeSpeechBubbles: CanvasSpeechBubble[] = [];
    const occupiedBubbleCoords: Array<{ x: number; y: number }> = [];
    for (const arc of sortedArcsForBubbles) {
        if (activeSpeechBubbles.length >= 1) break;
        const cleanText = sanitizeStageBubbleText(arc.label, "speech");
        if (!cleanText) continue;
        const bx = arc.fromX;
        const by = arc.fromY;
        const tooClose = occupiedBubbleCoords.some((pt) => Math.hypot(pt.x - bx, pt.y - by) < 22);
        if (tooClose) continue;
        occupiedBubbleCoords.push({ x: bx, y: by });
        activeSpeechBubbles.push({
            id: `sp-${arc.seq}`,
            agentId: arc.fromAgentId,
            recipientId: arc.toAgentId,
            x: bx,
            y: by,
            text: cleanText,
            stream: arc.stream,
            color: arc.color,
        });
    }

    const thoughtCandidates: Array<{ prio: number; bubble: CanvasThoughtBubble }> = [];
    for (const p of positionedAgents) {
        const ag = p.agent;
        if (!ag.inner_thought) continue;
        const cleanThought = sanitizeStageBubbleText(ag.inner_thought, "thought");
        if (!cleanThought) continue;
        const src = ag.thought_source || "episode";
        const isFocus = ag.agent_id === followAgentId || ag.agent_id === selectedNum;
        let prio = 5;
        if (isFocus) prio = 0;
        else if (ag.whisper_flash) prio = 1;
        else if (src === "gpu_stance") prio = 2;
        else if (ag.reflection_flash && (ag.reflection_flash.depth || 1) >= 2) prio = 3;
        else if (ag.say_do_flag) prio = 3;
        else if (src === "reflection") prio = 4;

        const accentColor =
            src === "whisper"
                ? "#0891b2"
                : src === "gpu_stance"
                  ? "#7c3aed"
                  : src === "reflection"
                    ? "#9333ea"
                    : "#475569";
        const icon =
            src === "whisper"
                ? "🩵"
                : src === "reflection"
                  ? "💡"
                  : src === "gpu_stance"
                    ? "🧠"
                    : "💭";
        thoughtCandidates.push({
            prio,
            bubble: {
                agentId: ag.agent_id,
                x: p.renderX,
                y: p.renderY,
                text: cleanThought,
                source: src,
                accentColor,
                icon,
            },
        });
    }
    thoughtCandidates.sort((a, b) => a.prio - b.prio);
    const activeThoughtBubbles: CanvasThoughtBubble[] = [];
    for (const item of thoughtCandidates) {
        if (activeSpeechBubbles.length + activeThoughtBubbles.length >= totalBubbleBudget) break;
        const tooClose = occupiedBubbleCoords.some(
            (pt) => Math.hypot(pt.x - item.bubble.x, pt.y - item.bubble.y) < 22
        );
        if (tooClose) continue;
        occupiedBubbleCoords.push({ x: item.bubble.x, y: item.bubble.y });
        activeThoughtBubbles.push(item.bubble);
    }

    const dedupAgents = new Set<string>();
    const bubbleAgentIds = new Set<number>([
        ...activeSpeechBubbles.map((b) => b.agentId),
        ...activeThoughtBubbles.map((b) => b.agentId),
    ]);
    const activeEventBadges: ReplayEventBadge[] = [];
    for (const item of candidateBadges) {
        if (item.badge.agentId !== null && bubbleAgentIds.has(item.badge.agentId)) continue;
        if (occupiedBubbleCoords.some((pt) => Math.hypot(pt.x - item.badge.x, pt.y - item.badge.y) < 16)) {
            continue;
        }
        const key = item.badge.agentId !== null ? `a:${item.badge.agentId}` : `z:${item.badge.zoneKey || item.badge.seq}`;
        if (dedupAgents.has(key)) continue;
        dedupAgents.add(key);
        activeEventBadges.push(item.badge);
        if (activeEventBadges.length >= MAX_REPLAY_EVENT_BADGES) break;
    }

    const tickMetrics = currentTick?.env_metrics;

    // Interpolate physicalAssets from physical_assets_timeline at playheadMs (INV-H03 Replay Parity)
    let interpolatedPhysicalAssets: PhysicalAssetsLiveSnapshot | null = null;
    const paTl = data.physical_assets_timeline;
    if (Array.isArray(paTl) && paTl.length > 0) {
        let prevIdx = 0;
        for (let i = 0; i < paTl.length; i++) {
            const snapMs = Number(paTl[i].sim_epoch_ms ?? 0);
            if (snapMs <= playheadMs) {
                prevIdx = i;
            } else {
                break;
            }
        }
        const prevSnap = paTl[prevIdx];
        const nextSnap = prevIdx + 1 < paTl.length ? paTl[prevIdx + 1] : null;
        const prevMs = Number(prevSnap.sim_epoch_ms ?? 0);
        const nextMs = nextSnap ? Number(nextSnap.sim_epoch_ms ?? prevMs) : prevMs;
        const alpha =
            nextSnap && nextMs > prevMs
                ? Math.max(0, Math.min(1, (playheadMs - prevMs) / (nextMs - prevMs)))
                : 0;

        const outVehicles: PhysicalAssetsLiveSnapshot["vehicles"] = {};
        for (const [vCode, vPrev] of Object.entries(prevSnap.vehicles || {})) {
            const lc = String(vPrev.lifecycle_status || vPrev.status || "").toUpperCase();
            if (lc === "STANDBY_OFFMAP") continue;
            const vNext = nextSnap?.vehicles?.[vCode];
            const nextLc = vNext ? String(vNext.lifecycle_status || vNext.status || "").toUpperCase() : lc;
            const canLerp = Boolean(vNext && nextLc !== "STANDBY_OFFMAP" && alpha > 0);
            outVehicles[vCode] = {
                ...vPrev,
                x_pct: canLerp
                    ? Number(vPrev.x_pct) + (Number(vNext!.x_pct) - Number(vPrev.x_pct)) * alpha
                    : Number(vPrev.x_pct),
                y_pct: canLerp
                    ? Number(vPrev.y_pct) + (Number(vNext!.y_pct) - Number(vPrev.y_pct)) * alpha
                    : Number(vPrev.y_pct),
            };
        }
        interpolatedPhysicalAssets = {
            ...prevSnap,
            vehicles: outVehicles,
        };
    }

    return {
        playheadMs,
        clock,
        currentTick,
        positionedAgents,
        followedAgent,
        activeCommArcs,
        activeEventBadges,
        activeSpeechBubbles,
        activeThoughtBubbles,
        activePipCue,
        agentScreenshotCuesCount,
        recentCues: trimmedRecent,
        activeWorldEvents: currentTick?.active_events || [],
        worldEvents,
        physicalAssets: interpolatedPhysicalAssets,
        metrics: {
            stepIndex: currentTick?.step_index || (data.ticks.length > 0 ? 1 : 0),
            totalTicks: data.ticks.length,
            commCount: Math.max(commCount, tickMetrics?.total_messages || 0),
            webCount,
            webFailedCount,
            atlasCount,
            incidentCount: Math.max(incidentCount, tickMetrics?.total_incidents || 0),
            openIncidents: tickMetrics?.open_incidents || 0,
            activeWorldEventsCount: (currentTick?.active_events || []).length,
            movingCount,
        },
    };
}

function interpolateAgentAlongPolyline(
    segment: NonNullable<AgentStatusRow["active_segment"]>,
    visualSimEpochMs?: number | null,
    aspectRatio = 1.6
): { x: number; y: number; inTransit: boolean } | null {
    const poly = segment.polyline;
    if (!Array.isArray(poly) || poly.length < 2) return null;
    const departMs = segment.depart_sim ? Date.parse(segment.depart_sim) : NaN;
    const arriveMs = segment.arrive_sim ? Date.parse(segment.arrive_sim) : NaN;
    let frac = 1;
    let inTransit = Boolean(segment.in_transit);
    if (
        typeof visualSimEpochMs === "number" &&
        Number.isFinite(visualSimEpochMs) &&
        Number.isFinite(departMs) &&
        Number.isFinite(arriveMs) &&
        arriveMs > departMs
    ) {
        frac = Math.max(0, Math.min(1, (visualSimEpochMs - departMs) / (arriveMs - departMs)));
        inTransit = frac > 0 && frac < 0.995;
    } else if (inTransit) {
        frac = 0.5;
    }
    const pt = interpolatePolylineAtFraction(poly, frac, aspectRatio);
    return { x: pt.x, y: pt.y, inTransit: frac >= 1 ? false : inTransit };
}

/**
 * Computes zone-aware radial PositionedAgent[] from live AgentStatusRow[] (shared by Live 2D & Isometric views).
 */
export function computeLivePositionedAgents(
    agents: AgentStatusRow[],
    zoneCenterMap: Map<string, [number, number]>,
    isMobile = false,
    visualSimEpochMs?: number | null,
    aspectRatio = 1.6,
    worldScene?: CompiledUrbanWorldScene | null,
    commPartnerMap?: Map<number, number>
): PositionedAgent[] {
    const headingMap = new Map<number, { facingLeft: boolean; headingDeg: number }>();
    const visibleAgents = agents.filter((ag) => ag.lifecycle_status !== "DORMANT_STANDBY");
    const bases = visibleAgents.map((ag) => {
        const zc = zoneCenterMap.get(ag.current_zone) || [50, 50];
        let bx = typeof ag.current_x_pct === "number" ? ag.current_x_pct : zc[0];
        let by = typeof ag.current_y_pct === "number" ? ag.current_y_pct : zc[1];
        let inTransit = false;
        let nextAg = ag;
        if (ag.active_segment) {
            const routedPoly = worldScene
                ? routePolylineThroughCorridors(ag.active_segment.polyline, worldScene)
                : ag.active_segment.polyline;
            const routedSeg = { ...ag.active_segment, polyline: routedPoly };
            nextAg = { ...ag, active_segment: routedSeg };
            const interp = interpolateAgentAlongPolyline(routedSeg, visualSimEpochMs, aspectRatio);
            if (interp) {
                bx = interp.x;
                by = interp.y;
                inTransit = interp.inTransit;
                if (Array.isArray(routedPoly) && routedPoly.length >= 2) {
                    const lastPt = routedPoly[routedPoly.length - 1];
                    const dx = Number(lastPt[0]) - bx;
                    const dy = Number(lastPt[1]) - by;
                    if (Math.hypot(dx, dy) > 0.05) {
                        headingMap.set(ag.agent_id, {
                            facingLeft: dx < -0.05,
                            headingDeg: Math.round((Math.atan2(dy, dx) * 180) / Math.PI),
                        });
                    }
                }
            }
        }
        return { agent: nextAg, baseX: bx, baseY: by, inTransit };
    });

    const radial = computeRadialClusterPositions(bases, isMobile).map((p) => {
        const hd = headingMap.get(p.agent.agent_id);
        return hd ? { ...p, facingLeft: hd.facingLeft, headingDeg: hd.headingDeg } : p;
    });
    return resolveZoneAwareAgentPositions(radial, worldScene, isMobile, commPartnerMap);
}
