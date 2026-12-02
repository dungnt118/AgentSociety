import type {
    AgentStatusRow,
    PolygonPoint,
    UrbanSimCheckpoint,
    ZoneType,
} from "../../../services/urbanSimApi";

export interface ZoneSceneInput {
    id?: string;
    zone_key: string;
    name: string;
    zone_type?: string | null;
    fill_color?: string | null;
    polygon_points?: PolygonPoint[] | null;
    stamp_image_url?: string | null;
    stamp_angle_urls?: Record<string, string> | null;
    stamp_scale?: number;
    stamp_anchor_x?: number;
    stamp_anchor_y?: number;
    stamp_version?: number;
    model_3d_spec?: unknown;
    model_3d_glb_url?: string | null;
    model_3d_source?: string | null;
    model_3d_model?: string | null;
    model_3d_version?: number;
}

export type LandmarkKind =
    | "pool"
    | "gym"
    | "playground"
    | "bbq"
    | "pump"
    | "gate_barie"
    | "reception"
    | "plaza";

export interface ZoneMaterialTheme {
    floorFill: string;
    floorAccent: string;
    wallStroke: string;
    roofTrim: string;
    shadowFill: string;
    nightWindowGlow: string;
}

export interface CompiledZoneDoor {
    x: number;
    y: number;
    side: "top" | "bottom" | "left" | "right";
    walkX: number;
    walkY: number;
}

export interface CompiledZoneScene {
    id: string;
    zoneKey: string;
    name: string;
    zoneType: ZoneType;
    points: PolygonPoint[];
    bbox: {
        minX: number;
        minY: number;
        maxX: number;
        maxY: number;
        w: number;
        h: number;
        cx: number;
        cy: number;
    };
    material: ZoneMaterialTheme;
    door: CompiledZoneDoor;
    stampUrl?: string | null;
    stampAngleUrls?: Record<string, string> | null;
    stampScale?: number;
    stampAnchorX?: number;
    stampAnchorY?: number;
    stampVersion?: number;
    model3dSpec?: unknown;
    model3dGlbUrl?: string | null;
    model3dSource?: string | null;
    model3dModel?: string | null;
    model3dVersion?: number;
}

export interface WalkwaySegment {
    id: string;
    x1: number;
    y1: number;
    x2: number;
    y2: number;
    width: number;
    isPrimary: boolean;
}

export interface CheckpointLandmark {
    id: string;
    checkpointKey: string;
    name: string;
    kind: LandmarkKind;
    x: number;
    y: number;
    zoneKey: string | null;
}

export interface TreeProp {
    id: string;
    x: number;
    y: number;
    radius: number;
    variant: 0 | 1 | 2;
}

export interface LampProp {
    id: string;
    x: number;
    y: number;
}

export interface CorridorNode {
    id: string;
    x: number;
    y: number;
}

export interface CorridorEdge {
    to: number;
    weight: number;
}

export interface CompiledUrbanWorldScene {
    aspectRatio: number;
    zones: CompiledZoneScene[];
    walkways: WalkwaySegment[];
    landmarks: CheckpointLandmark[];
    trees: TreeProp[];
    lamps: LampProp[];
    graphNodes: CorridorNode[];
    graphAdj: CorridorEdge[][];
}

function clampVal(v: number, min: number, max: number): number {
    if (!Number.isFinite(v)) return min;
    return Math.max(min, Math.min(max, v));
}

export function pointInZonePoly(x: number, y: number, poly: PolygonPoint[]): boolean {
    if (!poly || poly.length < 3) return false;
    let inside = false;
    let j = poly.length - 1;
    for (let i = 0; i < poly.length; i += 1) {
        const xi = Number(poly[i][0]);
        const yi = Number(poly[i][1]);
        const xj = Number(poly[j][0]);
        const yj = Number(poly[j][1]);
        const intersect = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-12) + xi;
        if (intersect) inside = !inside;
        j = i;
    }
    return inside;
}

function pointToSegmentDistSq(
    px: number,
    py: number,
    x1: number,
    y1: number,
    x2: number,
    y2: number,
    aspectRatio = 1.6
): number {
    const dx = (x2 - x1) * aspectRatio;
    const dy = y2 - y1;
    const lenSq = dx * dx + dy * dy;
    if (lenSq <= 1e-8) {
        const ddx = (px - x1) * aspectRatio;
        const ddy = py - y1;
        return ddx * ddx + ddy * ddy;
    }
    let t = ((px - x1) * aspectRatio * dx + (py - y1) * dy) / lenSq;
    t = Math.max(0, Math.min(1, t));
    const projX = x1 + t * (x2 - x1);
    const projY = y1 + t * (y2 - y1);
    const rx = (px - projX) * aspectRatio;
    const ry = py - projY;
    return rx * rx + ry * ry;
}

function getZoneMaterial(zoneType: ZoneType, customFill?: string | null): ZoneMaterialTheme {
    switch (zoneType) {
        case "LOBBY":
            return {
                floorFill: "#f5efe6",
                floorAccent: "#e4d5c3",
                wallStroke: "#b08968",
                roofTrim: "#d4b499",
                shadowFill: "rgba(30, 41, 59, 0.14)",
                nightWindowGlow: "#fde68a",
            };
        case "OFFICE":
            return {
                floorFill: "#eef2f9",
                floorAccent: "#dbe4f3",
                wallStroke: "#4f628e",
                roofTrim: "#8fa3c7",
                shadowFill: "rgba(30, 41, 59, 0.14)",
                nightWindowGlow: "#fde68a",
            };
        case "TECHNICAL":
            return {
                floorFill: "#e9edf2",
                floorAccent: "#cfd8e3",
                wallStroke: "#475569",
                roofTrim: "#64748b",
                shadowFill: "rgba(15, 23, 42, 0.16)",
                nightWindowGlow: "#fed7aa",
            };
        case "SECURITY":
        case "PARKING":
            return {
                floorFill: "#ecebe4",
                floorAccent: "#d4d0c5",
                wallStroke: "#b45309",
                roofTrim: "#d97706",
                shadowFill: "rgba(15, 23, 42, 0.16)",
                nightWindowGlow: "#fef08a",
            };
        case "TOWER":
            return {
                floorFill: "#f4f6fa",
                floorAccent: customFill ? `${customFill}22` : "#e2e8f0",
                wallStroke: customFill || "#4f7cac",
                roofTrim: "#cbd5e1",
                shadowFill: "rgba(15, 23, 42, 0.16)",
                nightWindowGlow: "#fcd34d",
            };
        case "COMMERCIAL":
            return {
                floorFill: "#fdf2f8",
                floorAccent: "#f5d0fe",
                wallStroke: "#be185d",
                roofTrim: "#f472b6",
                shadowFill: "rgba(15, 23, 42, 0.14)",
                nightWindowGlow: "#fef08a",
            };
        case "UTILITY":
        case "OTHER":
        default:
            return {
                floorFill: "#ecfdf5",
                floorAccent: "#d1fae5",
                wallStroke: customFill || "#0f766e",
                roofTrim: "#5eead4",
                shadowFill: "rgba(15, 23, 42, 0.12)",
                nightWindowGlow: "#fef08a",
            };
    }
}

export function classifyCheckpointLandmark(cp: Pick<UrbanSimCheckpoint, "category" | "checkpoint_key" | "name">): LandmarkKind {
    const text = `${cp.checkpoint_key || ""} ${cp.name || ""}`.toLowerCase();
    if (/(pool|bể bơi|hồ bơi|swimm)/.test(text)) return "pool";
    if (/(gym|fitness|thể hình|yoga)/.test(text)) return "gym";
    if (/(playground|vui chơi|trẻ em|sân chơi|đường dạo)/.test(text)) return "playground";
    if (/(bbq|nướng|vườn|vọng cảnh|picnic)/.test(text)) return "bbq";
    if (/(pump|bơm|tủ điện|m&e|trạm kỹ thuật)/.test(text)) return "pump";
    if (/(barie|barrie|cổng|gate|hầm|parking|bãi xe)/.test(text)) return "gate_barie";
    if (/(reception|lễ tân|quầy)/.test(text)) return "reception";
    if (cp.category === "security") return "gate_barie";
    if (cp.category === "facility") return "pump";
    if (cp.category === "service") return "reception";
    if (cp.category === "amenity") return "playground";
    return "plaza";
}

function seededRand(seed: number): () => number {
    let s = (seed >>> 0) || 1337;
    return () => {
        s = (s * 1664525 + 1013904223) >>> 0;
        return s / 4294967296;
    };
}

/**
 * Compile zones + checkpoints of ANY UrbanSim project into a deterministic 2.5D terrain,
 * corridor network, interior landmarks, and organic landscaping with zero extra user inputs.
 */
export function compileUrbanWorldScene(
    zones: ZoneSceneInput[],
    checkpoints: UrbanSimCheckpoint[],
    aspectRatio = 1.6
): CompiledUrbanWorldScene {
    const ar = Number.isFinite(aspectRatio) && aspectRatio > 0.3 && aspectRatio < 4 ? aspectRatio : 1.6;

    // 1. Compile bounding boxes & geometry for placed zones
    const rawBoxes: Array<{
        z: ZoneSceneInput;
        pts: PolygonPoint[];
        minX: number;
        minY: number;
        maxX: number;
        maxY: number;
        w: number;
        h: number;
        cx: number;
        cy: number;
    }> = [];

    for (const z of zones || []) {
        const pts = z.polygon_points;
        if (!Array.isArray(pts) || pts.length < 3) continue;
        let minX = 100;
        let minY = 100;
        let maxX = 0;
        let maxY = 0;
        for (const p of pts) {
            const x = Number(p[0]);
            const y = Number(p[1]);
            if (x < minX) minX = x;
            if (y < minY) minY = y;
            if (x > maxX) maxX = x;
            if (y > maxY) maxY = y;
        }
        const w = Math.max(2, maxX - minX);
        const h = Math.max(2, maxY - minY);
        rawBoxes.push({
            z,
            pts: pts.map((p) => [Number(p[0]), Number(p[1])] as PolygonPoint),
            minX,
            minY,
            maxX,
            maxY,
            w,
            h,
            cx: (minX + maxX) / 2,
            cy: (minY + maxY) / 2,
        });
    }

    const isInsideAnyBox = (x: number, y: number, pad = 0.5): boolean =>
        rawBoxes.some(
            (b) => x > b.minX - pad && x < b.maxX + pad && y > b.minY - pad && y < b.maxY + pad
        );

    const isInsideAnyPoly = (x: number, y: number, pad = 0): boolean => {
        for (const b of rawBoxes) {
            if (pointInZonePoly(x, y, b.pts)) return true;
            if (pad > 0) {
                for (let i = 0; i < b.pts.length; i += 1) {
                    const p1 = b.pts[i];
                    const p2 = b.pts[(i + 1) % b.pts.length];
                    if (pointToSegmentDistSq(x, y, Number(p1[0]), Number(p1[1]), Number(p2[0]), Number(p2[1]), ar) < pad * pad) {
                        return true;
                    }
                }
            }
        }
        return false;
    };

    // 2. Discover gap bands for clean horizontal & vertical campus walkways
    const candidateYs: number[] = [4, 96];
    const candidateXs: number[] = [4, 96];
    const sortedY = [...rawBoxes].sort((a, b) => a.minY - b.minY);
    for (let i = 0; i < sortedY.length - 1; i += 1) {
        const gapTop = sortedY[i].maxY;
        const gapBot = sortedY[i + 1].minY;
        if (gapBot - gapTop >= 2.2) {
            candidateYs.push(Number(((gapTop + gapBot) / 2).toFixed(2)));
        }
    }
    const sortedX = [...rawBoxes].sort((a, b) => a.minX - b.minX);
    for (let i = 0; i < sortedX.length - 1; i += 1) {
        const gapLeft = sortedX[i].maxX;
        const gapRight = sortedX[i + 1].minX;
        if (gapRight - gapLeft >= 2.2) {
            candidateXs.push(Number(((gapLeft + gapRight) / 2).toFixed(2)));
        }
    }
    // Always add mid-campus fallback spines
    candidateYs.push(34, 65);
    candidateXs.push(35, 65);

    const uniqueSorted = (arr: number[], minGap = 4.5): number[] => {
        const s = [...arr].sort((a, b) => a - b);
        const out: number[] = [];
        for (const v of s) {
            if (out.length === 0 || Math.abs(v - out[out.length - 1]) >= minGap) {
                out.push(clampVal(Number(v.toFixed(2)), 3, 97));
            }
        }
        return out;
    };

    const hLines = uniqueSorted(candidateYs, 6.5);
    const vLines = uniqueSorted(candidateXs, 6.5);

    const walkways: WalkwaySegment[] = [];
    const corridorSegments: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];

    // Carve horizontal walkways avoiding buildings
    const sampleStep = 1.5;
    for (const y of hLines) {
        let segStart: number | null = null;
        for (let x = 3; x <= 97; x += sampleStep) {
            const blocked = isInsideAnyBox(x, y, 0.8);
            if (!blocked && segStart === null) {
                segStart = x;
            } else if ((blocked || x + sampleStep > 97) && segStart !== null) {
                const segEnd = blocked ? x - sampleStep : Math.min(97, x);
                if (segEnd - segStart >= 3.5) {
                    const seg = { x1: segStart, y1: y, x2: segEnd, y2: y };
                    corridorSegments.push(seg);
                    walkways.push({
                        id: `wh-${y.toFixed(1)}-${segStart.toFixed(1)}`,
                        ...seg,
                        width: y > 5 && y < 95 ? 2.8 : 2.1,
                        isPrimary: y > 10 && y < 90,
                    });
                }
                segStart = null;
            }
        }
    }

    // Carve vertical walkways avoiding buildings
    for (const x of vLines) {
        let segStart: number | null = null;
        for (let y = 3; y <= 97; y += sampleStep) {
            const blocked = isInsideAnyBox(x, y, 0.8);
            if (!blocked && segStart === null) {
                segStart = y;
            } else if ((blocked || y + sampleStep > 97) && segStart !== null) {
                const segEnd = blocked ? y - sampleStep : Math.min(97, y);
                if (segEnd - segStart >= 3.5) {
                    const seg = { x1: x, y1: segStart, x2: x, y2: segEnd };
                    corridorSegments.push(seg);
                    walkways.push({
                        id: `wv-${x.toFixed(1)}-${segStart.toFixed(1)}`,
                        ...seg,
                        width: x > 5 && x < 95 ? 2.6 : 2.0,
                        isPrimary: x > 10 && x < 90,
                    });
                }
                segStart = null;
            }
        }
    }

    // Helper: project a point onto nearest corridor segment
    const nearestWalkwayPoint = (px: number, py: number): { x: number; y: number; dist: number } => {
        let best = { x: clampVal(px, 4, 96), y: clampVal(py, 4, 96), dist: Infinity };
        for (const seg of corridorSegments) {
            const dx = seg.x2 - seg.x1;
            const dy = seg.y2 - seg.y1;
            const l2 = dx * dx + dy * dy;
            let t = l2 > 1e-6 ? ((px - seg.x1) * dx + (py - seg.y1) * dy) / l2 : 0;
            t = Math.max(0, Math.min(1, t));
            const qx = seg.x1 + t * dx;
            const qy = seg.y1 + t * dy;
            const d = Math.hypot((qx - px) * ar, qy - py);
            if (d < best.dist) {
                best = { x: Number(qx.toFixed(2)), y: Number(qy.toFixed(2)), dist: d };
            }
        }
        return best;
    };

    // 3. Build CompiledZoneScene with door facing nearest walkway
    const compiledZones: CompiledZoneScene[] = rawBoxes.map((b) => {
        const candidateDoors: Array<{ side: CompiledZoneDoor["side"]; x: number; y: number }> = [
            { side: "bottom", x: b.cx, y: b.maxY },
            { side: "top", x: b.cx, y: b.minY },
            { side: "right", x: b.maxX, y: b.cy },
            { side: "left", x: b.minX, y: b.cy },
        ];
        // Prefer side facing center of map or nearest corridor
        let bestDoor = {
            side: "bottom" as CompiledZoneDoor["side"],
            x: b.cx,
            y: b.maxY,
            walkX: b.cx,
            walkY: clampVal(b.maxY + 2, 3, 97),
            score: Infinity,
        };
        for (const cd of candidateDoors) {
            // Bias slightly away from outer edges
            const edgePenalty =
                (cd.y < 6 && cd.side === "top") ||
                (cd.y > 94 && cd.side === "bottom") ||
                (cd.x < 6 && cd.side === "left") ||
                (cd.x > 94 && cd.side === "right")
                    ? 12
                    : 0;
            const nw = nearestWalkwayPoint(cd.x, cd.y);
            const score = nw.dist + edgePenalty;
            if (score < bestDoor.score) {
                bestDoor = {
                    side: cd.side,
                    x: Number(cd.x.toFixed(2)),
                    y: Number(cd.y.toFixed(2)),
                    walkX: nw.x,
                    walkY: nw.y,
                    score,
                };
            }
        }

        // Add neat footpath stub from door to walkway
        if (Math.hypot((bestDoor.walkX - bestDoor.x) * ar, bestDoor.walkY - bestDoor.y) > 0.6) {
            const stub = {
                x1: bestDoor.x,
                y1: bestDoor.y,
                x2: bestDoor.walkX,
                y2: bestDoor.walkY,
            };
            corridorSegments.push(stub);
            walkways.push({
                id: `door-${b.z.zone_key}`,
                ...stub,
                width: 2.0,
                isPrimary: false,
            });
        }

        const zt = ((b.z.zone_type || "OTHER").toUpperCase() as ZoneType) || "OTHER";
        return {
            id: b.z.id || b.z.zone_key,
            zoneKey: b.z.zone_key,
            name: b.z.name,
            zoneType: zt,
            points: b.pts,
            bbox: {
                minX: b.minX,
                minY: b.minY,
                maxX: b.maxX,
                maxY: b.maxY,
                w: b.w,
                h: b.h,
                cx: b.cx,
                cy: b.cy,
            },
            material: getZoneMaterial(zt, b.z.fill_color),
            door: {
                x: bestDoor.x,
                y: bestDoor.y,
                side: bestDoor.side,
                walkX: bestDoor.walkX,
                walkY: bestDoor.walkY,
            },
            stampUrl: b.z.stamp_image_url || null,
            stampAngleUrls: b.z.stamp_angle_urls || null,
            stampScale: typeof b.z.stamp_scale === "number" ? b.z.stamp_scale : 1.0,
            stampAnchorX: typeof b.z.stamp_anchor_x === "number" ? b.z.stamp_anchor_x : 0.5,
            stampAnchorY: typeof b.z.stamp_anchor_y === "number" ? b.z.stamp_anchor_y : 0.85,
            stampVersion: typeof b.z.stamp_version === "number" ? b.z.stamp_version : 0,
            model3dSpec: b.z.model_3d_spec ?? null,
            model3dGlbUrl: b.z.model_3d_glb_url || null,
            model3dSource: b.z.model_3d_source || null,
            model3dModel: b.z.model_3d_model || null,
            model3dVersion: typeof b.z.model_3d_version === "number" ? b.z.model_3d_version : 0,
        };
    });

    // 4. Build Corridor Navigation Graph from segment endpoints & intersections
    const graphNodes: CorridorNode[] = [];
    const nodeIdxMap = new Map<string, number>();
    const addNode = (x: number, y: number): number => {
        const rx = Number(clampVal(x, 1, 99).toFixed(1));
        const ry = Number(clampVal(y, 1, 99).toFixed(1));
        const key = `${rx}:${ry}`;
        const hit = nodeIdxMap.get(key);
        if (hit !== undefined) return hit;
        // Merge very close nodes (<1.8%)
        for (let i = 0; i < graphNodes.length; i += 1) {
            if (Math.hypot((graphNodes[i].x - rx) * ar, graphNodes[i].y - ry) < 1.8) {
                return i;
            }
        }
        const idx = graphNodes.length;
        graphNodes.push({ id: `n${idx}`, x: rx, y: ry });
        nodeIdxMap.set(key, idx);
        return idx;
    };

    const edgeSet = new Set<string>();
    const graphAdjRaw: Map<number, CorridorEdge[]> = new Map();
    const connectNodes = (u: number, v: number) => {
        if (u === v) return;
        const a = Math.min(u, v);
        const b = Math.max(u, v);
        const ek = `${a}-${b}`;
        if (edgeSet.has(ek)) return;
        edgeSet.add(ek);
        const w = Math.hypot((graphNodes[u].x - graphNodes[v].x) * ar, graphNodes[u].y - graphNodes[v].y);
        if (!graphAdjRaw.has(u)) graphAdjRaw.set(u, []);
        if (!graphAdjRaw.has(v)) graphAdjRaw.set(v, []);
        graphAdjRaw.get(u)!.push({ to: v, weight: w });
        graphAdjRaw.get(v)!.push({ to: u, weight: w });
    };

    // Split each corridor segment at intersections and connect collinear points
    for (const seg of corridorSegments) {
        const ptsOnSeg: Array<{ idx: number; t: number }> = [];
        const u0 = addNode(seg.x1, seg.y1);
        const u1 = addNode(seg.x2, seg.y2);
        ptsOnSeg.push({ idx: u0, t: 0 }, { idx: u1, t: 1 });

        const sdx = seg.x2 - seg.x1;
        const sdy = seg.y2 - seg.y1;
        const sl2 = sdx * sdx + sdy * sdy;

        if (sl2 > 1e-4) {
            for (const other of corridorSegments) {
                if (other === seg) continue;
                // Line intersection check (axis-aligned or general)
                const odx = other.x2 - other.x1;
                const ody = other.y2 - other.y1;
                const denom = sdx * ody - sdy * odx;
                if (Math.abs(denom) > 1e-5) {
                    const t = ((other.x1 - seg.x1) * ody - (other.y1 - seg.y1) * odx) / denom;
                    const u = ((other.x1 - seg.x1) * sdy - (other.y1 - seg.y1) * sdx) / denom;
                    if (t >= -0.02 && t <= 1.02 && u >= -0.02 && u <= 1.02) {
                        const ix = seg.x1 + clampVal(t, 0, 1) * sdx;
                        const iy = seg.y1 + clampVal(t, 0, 1) * sdy;
                        const ni = addNode(ix, iy);
                        ptsOnSeg.push({ idx: ni, t: clampVal(t, 0, 1) });
                    }
                }
            }
        }
        ptsOnSeg.sort((a, b) => a.t - b.t);
        for (let k = 0; k < ptsOnSeg.length - 1; k += 1) {
            connectNodes(ptsOnSeg[k].idx, ptsOnSeg[k + 1].idx);
        }
    }

    // Bridge disconnected nearby corridor endpoints (without crossing buildings if avoidable)
    const graphAdj: CorridorEdge[][] = graphNodes.map((_, i) => graphAdjRaw.get(i) || []);
    for (let i = 0; i < graphNodes.length; i += 1) {
        if (graphAdj[i].length <= 1) {
            let bestJ = -1;
            let bestD = Infinity;
            for (let j = 0; j < graphNodes.length; j += 1) {
                if (i === j || graphAdj[i].some((e) => e.to === j)) continue;
                const mx = (graphNodes[i].x + graphNodes[j].x) / 2;
                const my = (graphNodes[i].y + graphNodes[j].y) / 2;
                if (isInsideAnyBox(mx, my, 0.2)) continue;
                const d = Math.hypot((graphNodes[i].x - graphNodes[j].x) * ar, graphNodes[i].y - graphNodes[j].y);
                if (d < bestD && d < 28) {
                    bestD = d;
                    bestJ = j;
                }
            }
            if (bestJ >= 0) {
                connectNodes(i, bestJ);
                graphAdj[i] = graphAdjRaw.get(i) || [];
                graphAdj[bestJ] = graphAdjRaw.get(bestJ) || [];
            }
        }
    }

    // 5. Landmarks from checkpoints
    const landmarks: CheckpointLandmark[] = (checkpoints || []).map((cp) => ({
        id: cp.id,
        checkpointKey: cp.checkpoint_key,
        name: cp.name,
        kind: classifyCheckpointLandmark(cp),
        x: clampVal(Number(cp.x_pct), 2, 98),
        y: clampVal(Number(cp.y_pct), 2, 98),
        zoneKey: cp.zone_key ?? null,
    }));

    // 6. Seeded Trees & Street Lamps in open lawn space (strictly non-overlapping with zones/paths/checkpoints)
    const trees: TreeProp[] = [];
    const lamps: LampProp[] = [];
    const rand = seededRand(rawBoxes.length * 97 + checkpoints.length * 31 + 2026);

    const isClearForTree = (tx: number, ty: number): boolean => {
        if (tx < 3.5 || tx > 96.5 || ty < 3.5 || ty > 96.5) return false;
        if (isInsideAnyPoly(tx, ty, 2.3)) return false;
        for (const w of corridorSegments) {
            if (pointToSegmentDistSq(tx, ty, w.x1, w.y1, w.x2, w.y2, ar) < 6.8) return false;
        }
        for (const lm of landmarks) {
            if (Math.hypot((tx - lm.x) * ar, ty - lm.y) < 6.5) return false;
        }
        for (const tr of trees) {
            if (Math.hypot((tx - tr.x) * ar, ty - tr.y) < 5.6) return false;
        }
        return true;
    };

    // Grid candidates + jitter so trees look naturally landscaped around plazas & borders
    for (let gx = 6; gx <= 94; gx += 7.5) {
        for (let gy = 7; gy <= 93; gy += 8.5) {
            const jx = gx + (rand() - 0.5) * 4.2;
            const jy = gy + (rand() - 0.5) * 4.2;
            if (isClearForTree(jx, jy) && rand() > 0.28) {
                trees.push({
                    id: `tree-${trees.length}`,
                    x: Number(jx.toFixed(2)),
                    y: Number(jy.toFixed(2)),
                    radius: Number((1.65 + rand() * 0.75).toFixed(2)),
                    variant: (trees.length % 3) as 0 | 1 | 2,
                });
                if (trees.length >= 28) break;
            }
        }
        if (trees.length >= 28) break;
    }

    // Place subtle street lamps at key primary corridor nodes
    for (const node of graphNodes) {
        if (node.x < 6 || node.x > 94 || node.y < 6 || node.y > 94) continue;
        if (isInsideAnyPoly(node.x, node.y, 1.2)) continue;
        if (lamps.some((l) => Math.hypot((l.x - node.x) * ar, l.y - node.y) < 20)) continue;
        lamps.push({ id: `lamp-${lamps.length}`, x: node.x, y: node.y });
        if (lamps.length >= 10) break;
    }

    return {
        aspectRatio: ar,
        zones: compiledZones,
        walkways,
        landmarks,
        trees,
        lamps,
        graphNodes,
        graphAdj,
    };
}

/**
 * Route an A->B movement polyline along campus corridors instead of cutting straight through buildings.
 */
export function routePolylineThroughCorridors(
    rawPoints: PolygonPoint[],
    scene: CompiledUrbanWorldScene | null | undefined
): PolygonPoint[] {
    if (!Array.isArray(rawPoints) || rawPoints.length < 2 || !scene || scene.graphNodes.length === 0) {
        return rawPoints;
    }
    const startPt = rawPoints[0];
    const endPt = rawPoints[rawPoints.length - 1];
    const sx = Number(startPt[0]);
    const sy = Number(startPt[1]);
    const ex = Number(endPt[0]);
    const ey = Number(endPt[1]);
    const ar = scene.aspectRatio;

    if (Math.hypot((ex - sx) * ar, ey - sy) < 9) {
        return rawPoints;
    }

    const startZone = scene.zones.find((z) => pointInZonePoly(sx, sy, z.points));
    const endZone = scene.zones.find((z) => pointInZonePoly(ex, ey, z.points));
    if (startZone && endZone && startZone.zoneKey === endZone.zoneKey) {
        return rawPoints;
    }

    // Also check if direct line is completely unblocked by intermediate buildings
    if (!startZone && !endZone) {
        let crossesBuilding = false;
        for (let s = 1; s <= 6; s += 1) {
            const mx = sx + ((ex - sx) * s) / 7;
            const my = sy + ((ey - sy) * s) / 7;
            if (scene.zones.some((z) => pointInZonePoly(mx, my, z.points))) {
                crossesBuilding = true;
                break;
            }
        }
        if (!crossesBuilding) return rawPoints;
    }

    const entryX = startZone ? startZone.door.walkX : sx;
    const entryY = startZone ? startZone.door.walkY : sy;
    const exitX = endZone ? endZone.door.walkX : ex;
    const exitY = endZone ? endZone.door.walkY : ey;

    const nearestGraphIdx = (px: number, py: number): number => {
        let best = 0;
        let bestD = Infinity;
        for (let i = 0; i < scene.graphNodes.length; i += 1) {
            const n = scene.graphNodes[i];
            const d = Math.hypot((n.x - px) * ar, n.y - py);
            if (d < bestD) {
                bestD = d;
                best = i;
            }
        }
        return best;
    };

    const sIdx = nearestGraphIdx(entryX, entryY);
    const tIdx = nearestGraphIdx(exitX, exitY);

    // Dijkstra on small graph (~30 nodes)
    const nCount = scene.graphNodes.length;
    const dist = new Array<number>(nCount).fill(Infinity);
    const prev = new Array<number>(nCount).fill(-1);
    const visited = new Array<boolean>(nCount).fill(false);
    dist[sIdx] = 0;

    for (let iter = 0; iter < nCount; iter += 1) {
        let u = -1;
        let best = Infinity;
        for (let i = 0; i < nCount; i += 1) {
            if (!visited[i] && dist[i] < best) {
                best = dist[i];
                u = i;
            }
        }
        if (u < 0 || u === tIdx) break;
        visited[u] = true;
        for (const edge of scene.graphAdj[u] || []) {
            if (visited[edge.to]) continue;
            const alt = dist[u] + edge.weight;
            if (alt < dist[edge.to]) {
                dist[edge.to] = alt;
                prev[edge.to] = u;
            }
        }
    }

    const out: PolygonPoint[] = [[sx, sy]];
    if (startZone) {
        out.push([startZone.door.x, startZone.door.y]);
        out.push([startZone.door.walkX, startZone.door.walkY]);
    }

    if (Number.isFinite(dist[tIdx]) && prev[tIdx] !== -1) {
        const pathNodes: PolygonPoint[] = [];
        let cur = tIdx;
        while (cur !== -1) {
            pathNodes.push([scene.graphNodes[cur].x, scene.graphNodes[cur].y]);
            if (cur === sIdx) break;
            cur = prev[cur];
        }
        pathNodes.reverse();
        for (const pn of pathNodes) {
            const last = out[out.length - 1];
            if (Math.hypot((pn[0] - last[0]) * ar, pn[1] - last[1]) > 1.2) {
                out.push(pn);
            }
        }
    } else if (startZone && endZone) {
        // Manhattan L-elbow outside buildings if graph happens to be disconnected
        const midX = Number(((startZone.door.walkX + endZone.door.walkX) / 2).toFixed(2));
        out.push([midX, startZone.door.walkY]);
        out.push([midX, endZone.door.walkY]);
    }

    if (endZone) {
        const last = out[out.length - 1];
        if (Math.hypot((endZone.door.walkX - last[0]) * ar, endZone.door.walkY - last[1]) > 1.0) {
            out.push([endZone.door.walkX, endZone.door.walkY]);
        }
        out.push([endZone.door.x, endZone.door.y]);
    }
    out.push([ex, ey]);
    return out;
}

/**
 * Strip technical IDs, account handles, and boilerplate log prefixes from 2D stage bubbles.
 * Raw verbatim text remains intact inside DockedMindXRayPanel.
 */
export function sanitizeStageBubbleText(raw: string, kind: "speech" | "thought"): string {
    let text = String(raw || "").trim();
    if (!text) return "";

    // Remove parenthetical technical handles like (sim_anninh_lead) or [step 2]
    text = text.replace(/\(\s*sim_[a-zA-Z0-9_]+\s*\)/gi, "");
    text = text.replace(/\[\s*step\s*\d+\s*\]/gi, "");
    // Remove raw URLs and markdown symbols (*, `, #)
    text = text.replace(/(?:https?:)?\/\/[^\s]+/gi, "").replace(/[*_`#]+/g, "");
    text = text.replace(/^\s*-\s+/gm, "");

    // Strip "Sender -> Recipient: message" or "Sender -> Recipient"
    const arrowWithBody = text.match(/^[^:]{2,60}?(?:->|→)\s*([^:]{2,50}):\s*(.+)$/);
    if (arrowWithBody) {
        text = arrowWithBody[2].trim();
    } else {
        const arrowOnly = text.match(/^([^:]{2,60}?)\s*(?:->|→)\s*([^:]{2,60})$/);
        if (arrowOnly) {
            const target = arrowOnly[2].trim().replace(/\s+/g, " ");
            text = kind === "speech" ? `Trao đổi với ${target}` : `Nghĩ về ${target}`;
        }
    }

    // Remove verbose system synthesis prefixes & incident code clutter on stage
    text = text
        .replace(/^\[INC-\d+\]\s*/i, "")
        .replace(/^Tổng hợp kinh nghiệm vận hành từ các bài học trước:\s*/i, "")
        .replace(/^Bài học từ CSKH\/Kênh [^:.\n]*[:.-]?\s*/i, "")
        .replace(/^Bài học từ phản hồi[^:.\n]*[:.-]?\s*/i, "")
        .replace(/^Phản tư bậc cao:\s*/i, "")
        .replace(/^Tự nhủ:\s*/i, "");

    // Clean stray underscores from identifier-like fragments (e.g. morning_operations)
    text = text.replace(/\b([a-z]+)_([a-z0-9_]+)\b/gi, (_, a, b) => `${a} ${b.replace(/_/g, " ")}`);
    text = text.replace(/\s+/g, " ").trim();

    if (!text) return "";
    const maxLen = kind === "speech" ? 58 : 62;
    if (text.length <= maxLen) return text;
    const cut = text.slice(0, maxLen);
    const lastSpace = cut.lastIndexOf(" ");
    const cleanCut = lastSpace > 24 ? cut.slice(0, lastSpace) : cut;
    return `${cleanCut.trim()}…`;
}

/**
 * Zone-aware iterative spatial separation so stationary avatars never pile onto each other
 * or cover the top-left Zone title pill.
 */
export function resolveZoneAwareAgentPositions<
    T extends {
        agent: { agent_id: number; current_zone?: string | null };
        renderX: number;
        renderY: number;
        inTransit: boolean;
        facingLeft?: boolean;
        headingDeg?: number;
    },
>(
    positioned: T[],
    scene: CompiledUrbanWorldScene | null | undefined,
    isMobile = false,
    commPartnerMap?: Map<number, number>
): T[] {
    if (!positioned || positioned.length === 0) return positioned;
    const ar = scene?.aspectRatio || 1.6;
    const zoneByKey = new Map<string, CompiledZoneScene>();
    if (scene) {
        for (const z of scene.zones) {
            zoneByKey.set(z.zoneKey, z);
        }
    }

    const xs = positioned.map((p) => p.renderX);
    const ys = positioned.map((p) => p.renderY);

    const clampInsideZone = (idx: number) => {
        const p = positioned[idx];
        if (p.inTransit) return;
        const z = p.agent.current_zone ? zoneByKey.get(p.agent.current_zone) : undefined;
        if (!z) {
            xs[idx] = clampVal(xs[idx], 3.5, 96.5);
            ys[idx] = clampVal(ys[idx], 6, 94);
            return;
        }
        const padX = Math.min(2.4, z.bbox.w * 0.14);
        const topReserved = Math.min(z.bbox.h * 0.58, Math.max(5.8, isMobile ? 7.2 : 6.4));
        const botPad = Math.min(2.0, z.bbox.h * 0.12);
        const safeMinX = z.bbox.minX + padX;
        const safeMaxX = Math.max(safeMinX + 0.5, z.bbox.maxX - padX);
        const safeMinY = z.bbox.minY + topReserved;
        const safeMaxY = Math.max(safeMinY + 0.5, z.bbox.maxY - botPad);
        xs[idx] = clampVal(xs[idx], safeMinX, safeMaxX);
        ys[idx] = clampVal(ys[idx], safeMinY, safeMaxY);
    };

    // Initial clamp + gentle nudge away from landmark pins in same zone
    for (let i = 0; i < positioned.length; i += 1) {
        if (!positioned[i].inTransit && scene) {
            for (const lm of scene.landmarks) {
                const dx = xs[i] - lm.x;
                const dy = ys[i] - lm.y;
                const d = Math.hypot(dx, dy);
                if (d < 4.2) {
                    const angle = d > 0.1 ? Math.atan2(dy, dx) : ((i % 4) + 1) * 1.1;
                    xs[i] = lm.x + Math.cos(angle) * 4.5;
                    ys[i] = lm.y + Math.sin(angle) * 4.2;
                }
            }
        }
        clampInsideZone(i);
    }

    // Iterative spring repulsion for stationary avatars (skip ultra-large crowd >150)
    if (positioned.length <= 150) {
        const minDistX = isMobile ? 7.4 : 5.6;
        const minDistY = isMobile ? 8.2 : 6.6;
        for (let pass = 0; pass < 8; pass += 1) {
            let moved = false;
            for (let i = 0; i < positioned.length; i += 1) {
                if (positioned[i].inTransit) continue;
                for (let j = i + 1; j < positioned.length; j += 1) {
                    if (positioned[j].inTransit) continue;
                    const dx = xs[j] - xs[i];
                    const dy = ys[j] - ys[i];
                    const nx = dx / minDistX;
                    const ny = dy / minDistY;
                    const normDist = Math.hypot(nx, ny);
                    if (normDist < 1) {
                        moved = true;
                        let ux = nx;
                        let uy = ny;
                        if (normDist < 1e-3) {
                            const angle = ((i * 1.9 + j * 0.7) % 6.28);
                            ux = Math.cos(angle);
                            uy = Math.sin(angle);
                        } else {
                            ux /= normDist;
                            uy /= normDist;
                        }
                        const push = (1 - normDist) * 0.55;
                        xs[i] -= ux * push * minDistX;
                        ys[i] -= uy * push * minDistY;
                        xs[j] += ux * push * minDistX;
                        ys[j] += uy * push * minDistY;
                        clampInsideZone(i);
                        clampInsideZone(j);
                    }
                }
            }
            if (!moved) break;
        }
    }

    const finalXById = new Map<number, number>();
    positioned.forEach((p, i) => finalXById.set(p.agent.agent_id, xs[i]));

    return positioned.map((p, i) => {
        let facingLeft = p.facingLeft;
        if (!p.inTransit && commPartnerMap && commPartnerMap.has(p.agent.agent_id)) {
            const partnerId = commPartnerMap.get(p.agent.agent_id)!;
            const px = finalXById.get(partnerId);
            if (typeof px === "number" && Math.abs(px - xs[i]) > 0.3) {
                facingLeft = px < xs[i];
            }
        } else if (!p.inTransit && facingLeft === undefined && ar > 0) {
            facingLeft = p.agent.agent_id % 2 === 0;
        }
        return {
            ...p,
            renderX: Number(xs[i].toFixed(2)),
            renderY: Number(ys[i].toFixed(2)),
            facingLeft,
        };
    });
}

// =====================================================================
// Shared Visual Truth: Character Sprite Appearance & 2.5D Terrain Theme
// (Used by Website SVG components and Export Video Canvas2D renderer)
// =====================================================================

export const RESIDENT_SHIRT_PALETTE = [
    "#0ea5e9",
    "#10b981",
    "#f59e0b",
    "#ec4899",
    "#8b5cf6",
    "#14b8a6",
    "#f97316",
    "#6366f1",
] as const;

export const SKIN_PALETTE = ["#f6d5b8", "#f1c7a6", "#e8b892", "#f5ceb0"] as const;

export const HAIR_PALETTE = ["#1e293b", "#3f2e21", "#292524", "#4b5563"] as const;

export interface SpriteAppearance {
    shirt: string;
    pants: string;
    skin: string;
    hair: string;
    hatKind: "none" | "security_cap" | "hardhat";
    longHair: boolean;
}

export function resolveSpriteAppearance(
    agent: Pick<AgentStatusRow, "agent_id" | "full_name" | "role_code" | "group_type" | "life_state">
): SpriteAppearance {
    const id = Math.abs(Number(agent.agent_id || 1));
    const rc = (agent.role_code || "").toUpperCase();
    const lowName = (agent.full_name || "").toLowerCase();
    const isFemale =
        lowName.includes("bà ") ||
        lowName.includes("chị ") ||
        lowName.includes("cô ") ||
        rc === "BQL_RECEPTIONIST";
    const isSenior = lowName.includes("ông ") || lowName.includes("bà ");

    const skin = SKIN_PALETTE[id % SKIN_PALETTE.length];
    const hair = isSenior ? "#64748b" : HAIR_PALETTE[id % HAIR_PALETTE.length];

    if (agent.group_type === "BQL") {
        if (rc.includes("SEC")) {
            return {
                shirt: "#1d4ed8",
                pants: "#0f172a",
                skin,
                hair,
                hatKind: "security_cap",
                longHair: false,
            };
        }
        if (rc.includes("ENG") || rc.includes("TECH")) {
            return {
                shirt: "#0284c7",
                pants: "#334155",
                skin,
                hair,
                hatKind: "hardhat",
                longHair: false,
            };
        }
        if (rc === "BQL_RECEPTIONIST") {
            return {
                shirt: "#be185d",
                pants: "#1e293b",
                skin,
                hair,
                hatKind: "none",
                longHair: true,
            };
        }
        if (rc.includes("ACCOUNT")) {
            return {
                shirt: "#0f766e",
                pants: "#1e293b",
                skin,
                hair,
                hatKind: "none",
                longHair: isFemale,
            };
        }
        return {
            shirt: "#1e40af",
            pants: "#0f172a",
            skin,
            hair,
            hatKind: "none",
            longHair: isFemale,
        };
    }

    return {
        shirt: RESIDENT_SHIRT_PALETTE[id % RESIDENT_SHIRT_PALETTE.length],
        pants: id % 2 === 0 ? "#334155" : "#475569",
        skin,
        hair,
        hatKind: "none",
        longHair: isFemale,
    };
}

export interface TerrainThemeColors {
    isNight: boolean;
    isDuskOrDawn: boolean;
    lawnBase: string;
    lawnPatch: string;
    pathCurb: string;
    pathFill: string;
    pavingGridStroke: string;
    walkwayCenterStroke: string;
}

export function resolveTerrainTheme(clockHour: number, showAmbience: boolean): TerrainThemeColors {
    const isNight = showAmbience && (clockHour >= 19 || clockHour < 5);
    const isDuskOrDawn =
        showAmbience && !isNight && ((clockHour >= 17 && clockHour < 19) || (clockHour >= 5 && clockHour < 7));
    return {
        isNight,
        isDuskOrDawn,
        lawnBase: isNight ? "#243140" : isDuskOrDawn ? "#e4e3d4" : "#e7efe3",
        lawnPatch: isNight ? "#2b3a4b" : isDuskOrDawn ? "#dce0cd" : "#dce8d6",
        pathCurb: isNight ? "#475569" : "#c7d0c0",
        pathFill: isNight ? "#64748b" : "#efeadf",
        pavingGridStroke: isNight ? "rgba(148,163,184,0.08)" : "rgba(100,116,139,0.06)",
        walkwayCenterStroke: isNight ? "rgba(226,232,240,0.22)" : "rgba(148,163,184,0.34)",
    };
}

export function resolveTreePalette(variant: number, isNight: boolean): { outerFill: string; innerFill: string } {
    const outerFill =
        variant === 0
            ? isNight ? "#1e4620" : "#7cb369"
            : variant === 1
              ? isNight ? "#1b4332" : "#68a357"
              : isNight ? "#264e36" : "#89be74";
    return {
        outerFill,
        innerFill: isNight ? "#2d6a4f" : "#a3d18d",
    };
}
