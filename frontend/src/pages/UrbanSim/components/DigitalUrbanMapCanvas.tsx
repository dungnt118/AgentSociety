import {
    AimOutlined,
    ApartmentOutlined,
    BgColorsOutlined,
    CheckOutlined,
    CloseOutlined,
    DeleteOutlined,
    DownloadOutlined,
    DragOutlined,
    EditOutlined,
    EnvironmentOutlined,
    FullscreenExitOutlined,
    PlusOutlined,
    PushpinOutlined,
    RobotOutlined,
    SaveOutlined,
    ToolOutlined,
    UndoOutlined,
    UserAddOutlined,
    ZoomInOutlined,
    ZoomOutOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Badge,
    Button,
    Card,
    Checkbox,
    Col,
    Drawer,
    Form,
    Grid,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
    Popover,
    Radio,
    Row,
    Segmented,
    Select,
    Space,
    Switch,
    Tag,
    Tooltip,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { MarkdownRichTextEditor } from "../../../components/MarkdownRichTextEditor";
import { MarkdownWithMermaid } from "../../../components/MarkdownWithMermaid";
import {
    AgentStatusRow,
    AssetDefinitionItem,
    CheckpointCategory,
    DigitalMapGenerateResponse,
    DigitalMapMeta,
    GeneratedCheckpointDraft,
    GeneratedMapZoneDraft,
    getRunMapImageUrl,
    getZoneMapImageUrl,
    PhysicalAssetsLiveSnapshot,
    PolygonPoint,
    RecentMovementEvent,
    RunScientificTruthSummary,
    urbanSimApi,
    UrbanSimCheckpoint,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimVehicle,
    UrbanSimZone,
    VehicleType,
    WorldEventsState,
    ZoneTopologyCard,
    ZoneType,
} from "../../../services/urbanSimApi";
import {
    computeCommArcPulsePhase,
    computeCommArcScreenMetrics,
    prioritizeCommArcs,
    resolveCommArcPalette,
} from "../utils/commArcVisuals";
import {
    CanvasSpeechBubble,
    CanvasThoughtBubble,
    clampPct,
    computeLivePositionedAgents,
    formatShortAgentName,
    PositionedAgent,
    ReplayCommArc,
    ReplayEventBadge,
    resolveAgentIconFE,
} from "../utils/playbackEngine";
import {
    compileUrbanWorldScene,
    routePolylineThroughCorridors,
    sanitizeStageBubbleText,
} from "../utils/urbanWorldScene";
import { CharacterSprite2D } from "./CharacterSprite2D";
import { UrbanWorldTerrainSvg } from "./UrbanWorldTerrainSvg";

const { Text } = Typography;
const { TextArea } = Input;

const QUICK_EMOJIS = [
    "🛡️", "🚗", "🛎️", "🔧", "🏊", "🏋️", "🎠", "🍖", "🧹", "📹",
    "📦", "🏢", "🌳", "💡", "🔥", "🚪", "☕", "🛒", "🚿", "📍",
];

const CHECKPOINT_CATEGORY_OPTIONS: Array<{ value: CheckpointCategory; label: string }> = [
    { value: "security", label: "An ninh / Tuần tra" },
    { value: "facility", label: "Kỹ thuật / Hạ tầng M&E" },
    { value: "amenity", label: "Tiện ích Cư dân" },
    { value: "service", label: "Lễ tân / Dịch vụ / Vệ sinh" },
    { value: "general", label: "Điểm chung khác" },
];

const ZONE_TYPE_OPTIONS: Array<{ value: ZoneType; label: string }> = [
    { value: "LOBBY", label: "Sảnh & Lễ tân (LOBBY)" },
    { value: "OFFICE", label: "Văn phòng BQL (OFFICE)" },
    { value: "TECHNICAL", label: "Kỹ thuật M&E (TECHNICAL)" },
    { value: "SECURITY", label: "An ninh & Hầm (SECURITY)" },
    { value: "TOWER", label: "Tháp Căn hộ (TOWER)" },
    { value: "UTILITY", label: "Tiện ích chung (UTILITY)" },
    { value: "PARKING", label: "Bãi xe & Hầm (PARKING)" },
    { value: "COMMERCIAL", label: "Thương mại / Dịch vụ (COMMERCIAL)" },
    { value: "OTHER", label: "Khu vực khác (OTHER)" },
];

const ZONE_COLORS = [
    "#0ea5e9", "#6366f1", "#64748b", "#f59e0b", "#3b82f6",
    "#2563eb", "#8b5cf6", "#10b981", "#14b8a6", "#ec4899",
];

type EditTool = "select" | "draw_polygon" | "point_prompt" | "place_checkpoint" | "place_asset";

interface DigitalUrbanMapCanvasProps {
    mode: "edit" | "live";
    projectId: string;
    runId?: string;
    zones: Array<UrbanSimZone | ZoneTopologyCard>;
    checkpoints: UrbanSimCheckpoint[];
    placedAssets?: UrbanSimPlacedAsset[];
    vehicles?: UrbanSimVehicle[];
    livePhysicalAssets?: PhysicalAssetsLiveSnapshot | null;
    pendingPlaceAssetDef?: AssetDefinitionItem | null;
    onOpenAssetPalette?: () => void;
    onAssetsChanged?: () => void;
    personas?: UrbanSimPersona[];
    digitalMap?: DigitalMapMeta;
    hasZoneMapImage: boolean;
    hasDigitalMap: boolean;
    imgCacheKey?: string;
    agentStatuses?: AgentStatusRow[];
    recentMovements?: RecentMovementEvent[];
    visualSimEpochMs?: number | null;
    worldEvents?: WorldEventsState;
    replayMode?: boolean;
    replayPositionedAgents?: PositionedAgent[];
    replayCommArcs?: ReplayCommArc[];
    replayEventBadges?: ReplayEventBadge[];
    followAgentId?: number | null;
    selectedAgentId?: number | null;
    simClockHour?: number | null;
    scientificTruth?: RunScientificTruthSummary | null;
    showCommArcs?: boolean;
    showTrailsOverride?: boolean;
    showCheckpointsOverride?: boolean;
    showZoneLabelsOverride?: boolean;
    showAgentNamesOverride?: boolean;
    showBubblesOverride?: boolean;
    showAmbienceOverride?: boolean;
    speechBubbles?: CanvasSpeechBubble[];
    thoughtBubbles?: CanvasThoughtBubble[];
    hideToolbar?: boolean;
    hideRecentMovements?: boolean;
    onSelectAgent?: (agentId: number) => void;
    onQuickWhisperAgent?: (agent: AgentStatusRow) => void;
    onOpenAgentTimeline?: (agentId: number) => void;
    onRefreshMap?: () => void;
    onEditZoneDetails?: (zone: ZoneTopologyCard) => void;
    onAssignZonePersonas?: (zone: ZoneTopologyCard) => void;
    onDeleteZone?: (zone: ZoneTopologyCard) => void;
    externalSelectedZoneId?: string | null;
    onSelectZoneChange?: (zoneId: string | null) => void;
    onOpenZoneStampStudio?: (zoneId: string) => void;
    onLiveDraftChange?: (draft: {
        polygons: Record<string, PolygonPoint[]>;
        checkpoints: Record<string, [number, number]>;
    }) => void;
}

type ResizeCorner = "nw" | "ne" | "se" | "sw";

type DragTarget =
    | { kind: "vertex"; zoneId: string; vertexIdx: number }
    | { kind: "polygon"; zoneId: string; startX: number; startY: number; origPoints: PolygonPoint[] }
    | {
          kind: "resize";
          zoneId: string;
          corner: ResizeCorner;
          anchorX: number;
          anchorY: number;
          origBox: { minX: number; minY: number; maxX: number; maxY: number };
          origPoints: PolygonPoint[];
      }
    | { kind: "checkpoint"; cpId: string }
    | { kind: "pan"; startClientX: number; startClientY: number; origPanX: number; origPanY: number };

interface LayoutSnapshot {
    polygons: Record<string, PolygonPoint[]>;
    checkpoints: Record<string, [number, number]>;
}

function computePolygonCenter(pts: PolygonPoint[]): [number, number] {
    if (!pts.length) return [50, 50];
    const sx = pts.reduce((acc, p) => acc + p[0], 0) / pts.length;
    const sy = pts.reduce((acc, p) => acc + p[1], 0) / pts.length;
    return [clampPct(sx), clampPct(sy)];
}

function computePolygonBBox(pts: PolygonPoint[]): { minX: number; minY: number; maxX: number; maxY: number } {
    let minX = 100;
    let minY = 100;
    let maxX = 0;
    let maxY = 0;
    for (const [x, y] of pts) {
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
    }
    return { minX, minY, maxX, maxY };
}

function pointInPolygonFE(x: number, y: number, poly: PolygonPoint[]): boolean {
    if (!poly || poly.length < 3) return false;
    let inside = false;
    let j = poly.length - 1;
    for (let i = 0; i < poly.length; i += 1) {
        const [xi, yi] = poly[i];
        const [xj, yj] = poly[j];
        const intersect = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-12) + xi;
        if (intersect) inside = !inside;
        j = i;
    }
    return inside;
}

function clonePolygonsMap(src: Record<string, PolygonPoint[]>): Record<string, PolygonPoint[]> {
    const out: Record<string, PolygonPoint[]> = {};
    for (const [k, pts] of Object.entries(src)) {
        out[k] = pts.map(([x, y]) => [x, y]);
    }
    return out;
}

function cloneCpCoordsMap(src: Record<string, [number, number]>): Record<string, [number, number]> {
    const out: Record<string, [number, number]> = {};
    for (const [k, [x, y]] of Object.entries(src)) {
        out[k] = [x, y];
    }
    return out;
}

function polygonsEqual(a?: PolygonPoint[], b?: PolygonPoint[] | null): boolean {
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i += 1) {
        if (Math.abs(a[i][0] - Number(b[i][0])) > 0.05 || Math.abs(a[i][1] - Number(b[i][1])) > 0.05) {
            return false;
        }
    }
    return true;
}

function toZoneTopologyCard(z: UrbanSimZone | ZoneTopologyCard): ZoneTopologyCard {
    if ("agents_here" in z) return z;
    return {
        id: z.id,
        zone_key: z.zone_key,
        name: z.name,
        zone_type: z.zone_type,
        description: z.description,
        ambient_signals: z.ambient_signals,
        polygon_points: z.polygon_points ?? null,
        center_x_pct: z.center_x_pct ?? null,
        center_y_pct: z.center_y_pct ?? null,
        fill_color: z.fill_color ?? null,
        stamp_image_url: z.stamp_image_url ?? null,
        stamp_angle_urls: z.stamp_angle_urls ?? null,
        stamp_scale: z.stamp_scale,
        stamp_anchor_x: z.stamp_anchor_x,
        stamp_anchor_y: z.stamp_anchor_y,
        stamp_source: z.stamp_source ?? null,
        stamp_model: z.stamp_model ?? null,
        stamp_version: z.stamp_version,
        model_3d_spec: z.model_3d_spec ?? null,
        model_3d_glb_url: z.model_3d_glb_url ?? null,
        model_3d_source: z.model_3d_source ?? null,
        model_3d_model: z.model_3d_model ?? null,
        model_3d_version: z.model_3d_version,
        persona_count: z.persona_count,
        agents_here: [],
        open_incidents: [],
    };
}

interface ResizeHandleSpec {
    corner: ResizeCorner;
    x: number;
    y: number;
    anchorX: number;
    anchorY: number;
    cursor: string;
}

const CornerResizeHandlesOverlay: React.FC<{
    zoneId: string;
    bbox: { minX: number; minY: number; maxX: number; maxY: number };
    pts: PolygonPoint[];
    onStartResize: (target: DragTarget) => void;
}> = ({ zoneId, bbox, pts, onStartResize }) => {
    const corners: ResizeHandleSpec[] = [
        { corner: "nw", x: bbox.minX, y: bbox.minY, anchorX: bbox.maxX, anchorY: bbox.maxY, cursor: "nwse-resize" },
        { corner: "ne", x: bbox.maxX, y: bbox.minY, anchorX: bbox.minX, anchorY: bbox.maxY, cursor: "nesw-resize" },
        { corner: "se", x: bbox.maxX, y: bbox.maxY, anchorX: bbox.minX, anchorY: bbox.minY, cursor: "nwse-resize" },
        { corner: "sw", x: bbox.minX, y: bbox.maxY, anchorX: bbox.maxX, anchorY: bbox.minY, cursor: "nesw-resize" },
    ];
    return (
        <>
            {corners.map((c) => (
                <div
                    key={`resize-${zoneId}-${c.corner}`}
                    data-testid={`resize-handle-${c.corner}`}
                    onPointerDown={(e) => {
                        if (e.button !== 0) return;
                        e.preventDefault();
                        e.stopPropagation();
                        onStartResize({
                            kind: "resize",
                            zoneId,
                            corner: c.corner,
                            anchorX: c.anchorX,
                            anchorY: c.anchorY,
                            origBox: bbox,
                            origPoints: pts.map((p) => [p[0], p[1]] as PolygonPoint),
                        });
                    }}
                    title="Kéo góc để phóng to / thu nhỏ Khu vực"
                    style={{
                        position: "absolute",
                        left: `${c.x}%`,
                        top: `${c.y}%`,
                        width: 26,
                        height: 26,
                        transform: "translate(-50%, -50%)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        cursor: c.cursor,
                        touchAction: "none",
                        pointerEvents: "auto",
                        zIndex: 21,
                    }}
                >
                    <div
                        style={{
                            width: 10,
                            height: 10,
                            borderRadius: 2,
                            background: "#1d4ed8",
                            border: "2px solid #ffffff",
                            boxShadow: "0 1px 4px rgba(0,0,0,0.35)",
                        }}
                    />
                </div>
            ))}
        </>
    );
};

const MOVEMENT_BADGE_META: Record<string, { label: string; color: string }> = {
    patrolling: { label: "Tuần tra", color: "#fa8c16" },
    working: { label: "Làm việc", color: "#1677ff" },
    leisure: { label: "Tiện ích", color: "#13c2c2" },
    errand: { label: "Việc vặt", color: "#2f54eb" },
    visiting: { label: "Thăm hỏi", color: "#eb2f96" },
    evacuating: { label: "Sơ tán", color: "#ff4d4f" },
    trapped: { label: "Mắc kẹt", color: "#cf1322" },
    dwelling: { label: "Lưu trú", color: "#52c41a" },
    moving: { label: "Di chuyển", color: "#722ed1" },
    idle: { label: "Tại chỗ", color: "#8c8c8c" },
};

export const DigitalUrbanMapCanvas: React.FC<DigitalUrbanMapCanvasProps> = ({
    mode,
    projectId,
    runId,
    zones,
    checkpoints,
    placedAssets = [],
    vehicles = [],
    livePhysicalAssets = null,
    pendingPlaceAssetDef = null,
    onOpenAssetPalette,
    onAssetsChanged,
    digitalMap,
    hasZoneMapImage,
    hasDigitalMap,
    imgCacheKey,
    personas = [],
    agentStatuses = [],
    recentMovements = [],
    visualSimEpochMs = null,
    worldEvents,
    replayMode = false,
    replayPositionedAgents,
    replayCommArcs = [],
    replayEventBadges = [],
    followAgentId = null,
    selectedAgentId = null,
    simClockHour = null,
    scientificTruth = null,
    showCommArcs = true,
    showTrailsOverride,
    showCheckpointsOverride,
    showZoneLabelsOverride,
    showAgentNamesOverride,
    showBubblesOverride,
    showAmbienceOverride,
    speechBubbles,
    thoughtBubbles,
    hideToolbar = false,
    hideRecentMovements = false,
    onSelectAgent,
    onQuickWhisperAgent,
    onOpenAgentTimeline,
    onRefreshMap,
    onEditZoneDetails,
    onAssignZonePersonas,
    onDeleteZone,
    externalSelectedZoneId,
    onSelectZoneChange,
    onOpenZoneStampStudio,
    onLiveDraftChange,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;
    const innerBoxRef = useRef<HTMLDivElement | null>(null);
    const [boxSize, setBoxSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
    const dragRef = useRef<DragTarget | null>(null);
    const didMoveRef = useRef<boolean>(false);
    const pendingSnapshotRef = useRef<LayoutSnapshot | null>(null);

    // Draft overrides during pointer drag & undo/auto-save tracking
    const [draftPolygons, setDraftPolygons] = useState<Record<string, PolygonPoint[]>>({});
    const [draftCpCoords, setDraftCpCoords] = useState<Record<string, [number, number]>>({});
    const [isDragging, setIsDragging] = useState(false);
    const [savingLayout, setSavingLayout] = useState(false);
    const [autoSaveStatus, setAutoSaveStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");
    const [undoStack, setUndoStack] = useState<LayoutSnapshot[]>([]);
    const [savedPolys, setSavedPolys] = useState<Record<string, PolygonPoint[]>>({});
    const [savedCps, setSavedCps] = useState<Record<string, [number, number]>>({});

    // Canvas viewport & controls
    const [zoom, setZoom] = useState<number>(1);
    const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
    const [editTool, setEditTool] = useState<EditTool>("select");
    const [internalSelectedZoneId, setInternalSelectedZoneId] = useState<string | null>(null);
    const selectedZoneId =
        externalSelectedZoneId !== undefined ? externalSelectedZoneId : internalSelectedZoneId;
    const setSelectedZoneId = useCallback(
        (next: string | null) => {
            if (externalSelectedZoneId === undefined) {
                setInternalSelectedZoneId(next);
            }
            onSelectZoneChange?.(next);
        },
        [externalSelectedZoneId, onSelectZoneChange]
    );
    const [selectedCpId, setSelectedCpId] = useState<string | null>(null);
    const [failedImageUrl, setFailedImageUrl] = useState<string | null>(null);

    useEffect(() => {
        onLiveDraftChange?.({ polygons: draftPolygons, checkpoints: draftCpCoords });
    }, [draftPolygons, draftCpCoords, onLiveDraftChange]);

    // Polygon drawing state
    const [drawingPts, setDrawingPts] = useState<PolygonPoint[]>([]);
    const [drawZoneModalOpen, setDrawZoneModalOpen] = useState(false);
    const [creatingDrawnZone, setCreatingDrawnZone] = useState(false);
    const [drawZoneForm] = Form.useForm();

    // Point-Center + Prompt state
    const [pointModalOpen, setPointModalOpen] = useState(false);
    const [clickedPoint, setClickedPoint] = useState<PolygonPoint>([50, 50]);
    const [pointPromptText, setPointPromptText] = useState("");
    const [pointGenLoading, setPointGenLoading] = useState(false);
    const [pointDraft, setPointDraft] = useState<GeneratedMapZoneDraft | null>(null);
    const [pointFallbackInfo, setPointFallbackInfo] = useState<string | null>(null);

    // AI Full Digital Map modal & preview
    const [aiMapModalOpen, setAiMapModalOpen] = useState(false);
    const [aiMapPrompt, setAiMapPrompt] = useState("");
    const [aiMapUseImage, setAiMapUseImage] = useState(true);
    const [aiMapApplyMode, setAiMapApplyMode] = useState<"MERGE" | "REPLACE">("MERGE");
    const [aiMapGenerating, setAiMapGenerating] = useState(false);
    const [aiMapApplying, setAiMapApplying] = useState(false);
    const [aiMapDraft, setAiMapDraft] = useState<DigitalMapGenerateResponse | null>(null);

    // Checkpoint Manual Create/Edit Modal
    const [cpModalOpen, setCpModalOpen] = useState(false);
    const [editingCp, setEditingCp] = useState<UrbanSimCheckpoint | null>(null);
    const [savingCp, setSavingCp] = useState(false);
    const [cpForm] = Form.useForm();

    // AI Checkpoints Generate Modal & Preview
    const [aiCpModalOpen, setAiCpModalOpen] = useState(false);
    const [aiCpPrompt, setAiCpPrompt] = useState("");
    const [aiCpGenerating, setAiCpGenerating] = useState(false);
    const [aiCpApplying, setAiCpApplying] = useState(false);
    const [aiCpDrafts, setAiCpDrafts] = useState<Array<GeneratedCheckpointDraft & { selected: boolean }>>([]);
    const [aiCpFallbackInfo, setAiCpFallbackInfo] = useState<string | null>(null);

    // Live Mode filters & inspection
    const [liveGroupFilter, setLiveGroupFilter] = useState<"ALL" | "BQL" | "RESIDENT">("ALL");
    const [liveSelectedAgentId, setLiveSelectedAgentId] = useState<number | "ALL">("ALL");
    const [showTrails, setShowTrails] = useState(false);
    const [showCheckpoints, setShowCheckpoints] = useState(true);
    const [showZoneLabels, setShowZoneLabels] = useState(true);
    const [showAgentNames, setShowAgentNames] = useState(true);
    const [showBubbles, setShowBubbles] = useState(true);
    const [showAmbience, setShowAmbience] = useState(true);
    const [liveMobileCp, setLiveMobileCp] = useState<UrbanSimCheckpoint | null>(null);
    const [liveMobileZone, setLiveMobileZone] = useState<ZoneTopologyCard | null>(null);
    const [liveDesktopCpId, setLiveDesktopCpId] = useState<string | null>(null);
    const [commAnimSec, setCommAnimSec] = useState<number>(0);

    useEffect(() => {
        if (mode !== "live" || !showCommArcs || replayCommArcs.length === 0) return;
        let rafId = 0;
        let lastCommitMs = 0;
        const tick = (now: number) => {
            if (now - lastCommitMs >= 33) {
                lastCommitMs = now;
                setCommAnimSec(now / 1000);
            }
            rafId = window.requestAnimationFrame(tick);
        };
        rafId = window.requestAnimationFrame(tick);
        return () => window.cancelAnimationFrame(rafId);
    }, [mode, showCommArcs, replayCommArcs.length]);

    const localPolygons = useMemo(() => {
        const out: Record<string, PolygonPoint[]> = {};
        for (const z of zones) {
            if (!z.id) continue;
            if (draftPolygons[z.id]) {
                out[z.id] = draftPolygons[z.id];
            } else if (Array.isArray(z.polygon_points) && z.polygon_points.length >= 3) {
                out[z.id] = z.polygon_points.map((pt) => [Number(pt[0]), Number(pt[1])]);
            }
        }
        return out;
    }, [zones, draftPolygons]);

    const localCpCoords = useMemo(() => {
        const out: Record<string, [number, number]> = {};
        for (const cp of checkpoints) {
            out[cp.id] = draftCpCoords[cp.id] || [Number(cp.x_pct), Number(cp.y_pct)];
        }
        return out;
    }, [checkpoints, draftCpCoords]);

    const dirtyZoneIds = useMemo(
        () =>
            new Set(
                Object.keys(draftPolygons).filter((zid) => {
                    const z = zones.find((item) => item.id === zid);
                    if (!z) return false;
                    const draft = draftPolygons[zid];
                    if (polygonsEqual(draft, z.polygon_points)) return false;
                    if (savedPolys[zid] && polygonsEqual(draft, savedPolys[zid])) {
                        return false;
                    }
                    return true;
                })
            ),
        [draftPolygons, zones, savedPolys]
    );
    const dirtyCpIds = useMemo(
        () =>
            new Set(
                Object.keys(draftCpCoords).filter((cid) => {
                    const cp = checkpoints.find((item) => item.id === cid);
                    if (!cp) return false;
                    const [dx, dy] = draftCpCoords[cid];
                    if (Math.abs(dx - cp.x_pct) <= 0.05 && Math.abs(dy - cp.y_pct) <= 0.05) return false;
                    const saved = savedCps[cid];
                    if (saved && Math.abs(dx - saved[0]) <= 0.05 && Math.abs(dy - saved[1]) <= 0.05) {
                        return false;
                    }
                    return true;
                })
            ),
        [draftCpCoords, checkpoints, savedCps]
    );

    const localPolygonsRef = useRef<Record<string, PolygonPoint[]>>(localPolygons);
    const localCpCoordsRef = useRef<Record<string, [number, number]>>(localCpCoords);
    useEffect(() => {
        localPolygonsRef.current = localPolygons;
        localCpCoordsRef.current = localCpCoords;
    }, [localPolygons, localCpCoords]);

    useEffect(() => {
        const el = innerBoxRef.current;
        if (!el || typeof ResizeObserver === "undefined") return;
        const measure = () => {
            const rect = el.getBoundingClientRect();
            setBoxSize((prev) =>
                Math.abs(prev.w - rect.width) > 1 || Math.abs(prev.h - rect.height) > 1
                    ? { w: rect.width, h: rect.height }
                    : prev
            );
        };
        measure();
        const ro = new ResizeObserver(measure);
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    const aspectRatio = useMemo(() => {
        const raw = Number(digitalMap?.map_aspect_ratio || 1.6);
        return Number.isFinite(raw) && raw > 0.3 && raw < 4.0 ? raw : 1.6;
    }, [digitalMap?.map_aspect_ratio]);

    const resolvedImageUrl = useMemo(() => {
        if (mode === "live" && runId) {
            if (!digitalMap?.has_map_image && !hasZoneMapImage) return null;
            if (digitalMap?.image_url) return digitalMap.image_url;
            return getRunMapImageUrl(
                projectId,
                runId,
                String(digitalMap?.map_image_version ?? imgCacheKey ?? "1")
            );
        }
        if (!hasZoneMapImage) return null;
        return getZoneMapImageUrl(
            projectId,
            String(digitalMap?.map_image_version ?? imgCacheKey ?? "1")
        );
    }, [mode, runId, projectId, digitalMap, hasZoneMapImage, imgCacheKey]);

    const imgError = Boolean(resolvedImageUrl && failedImageUrl === resolvedImageUrl);

    const clientPointToPct = useCallback((clientX: number, clientY: number): PolygonPoint => {
        const el = innerBoxRef.current;
        if (!el) return [50, 50];
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return [50, 50];
        const xp = ((clientX - rect.left) / rect.width) * 100;
        const yp = ((clientY - rect.top) / rect.height) * 100;
        return [clampPct(xp), clampPct(yp)];
    }, []);

    const persistLayoutChanges = useCallback(
        async (zoneIds: string[], cpIds: string[], toastSuccess?: string) => {
            if (zoneIds.length === 0 && cpIds.length === 0) return;
            setSavingLayout(true);
            setAutoSaveStatus("saving");
            try {
                if (zoneIds.length > 0) {
                    const nextSavedPolys: Record<string, PolygonPoint[]> = {};
                    const payload = zoneIds.map((zid) => {
                        const pts = localPolygonsRef.current[zid] || [];
                        const [cx, cy] = computePolygonCenter(pts);
                        nextSavedPolys[zid] = pts.map(([x, y]) => [x, y]);
                        return {
                            id: zid,
                            polygon_points: pts.length >= 3 ? pts : null,
                            center_x_pct: cx,
                            center_y_pct: cy,
                        };
                    });
                    await urbanSimApi.saveZonesLayout(projectId, payload);
                    setSavedPolys((prev) => ({ ...prev, ...nextSavedPolys }));
                }
                if (cpIds.length > 0) {
                    const nextSavedCps: Record<string, [number, number]> = {};
                    const cpPayload = cpIds.map((cpId) => {
                        const coords = localCpCoordsRef.current[cpId] || [50, 50];
                        nextSavedCps[cpId] = [coords[0], coords[1]];
                        return { id: cpId, x_pct: coords[0], y_pct: coords[1] };
                    });
                    await urbanSimApi.saveCheckpointsLayout(projectId, cpPayload);
                    setSavedCps((prev) => ({ ...prev, ...nextSavedCps }));
                }
                setAutoSaveStatus("saved");
                if (toastSuccess) {
                    message.success(toastSuccess);
                }
                onRefreshMap?.();
            } catch (err) {
                setAutoSaveStatus("error");
                message.error(err instanceof Error ? err.message : "Tự động lưu bố cục thất bại");
            } finally {
                setSavingLayout(false);
            }
        },
        [projectId, onRefreshMap]
    );

    const startDrag = useCallback(
        (target: DragTarget) => {
            if (target.kind !== "pan") {
                pendingSnapshotRef.current = {
                    polygons: clonePolygonsMap(localPolygons),
                    checkpoints: cloneCpCoordsMap(localCpCoords),
                };
            } else {
                pendingSnapshotRef.current = null;
            }
            didMoveRef.current = false;
            dragRef.current = target;
            setIsDragging(true);
        },
        [localPolygons, localCpCoords]
    );

    // Global window pointer listeners during active drag (works reliably across SVG/HTML & Playwright)
    useEffect(() => {
        if (!isDragging) return;

        const handleWinMove = (e: PointerEvent) => {
            const drag = dragRef.current;
            if (!drag) return;
            if (drag.kind === "pan") {
                const dx = e.clientX - drag.startClientX;
                const dy = e.clientY - drag.startClientY;
                if (Math.hypot(dx, dy) > 3) didMoveRef.current = true;
                setPan({ x: drag.origPanX + dx, y: drag.origPanY + dy });
                return;
            }
            const [xp, yp] = clientPointToPct(e.clientX, e.clientY);
            didMoveRef.current = true;

            if (drag.kind === "vertex") {
                const cur = localPolygonsRef.current[drag.zoneId];
                if (!cur) return;
                const updated = cur.map((pt, idx) =>
                    idx === drag.vertexIdx ? ([xp, yp] as PolygonPoint) : pt
                );
                localPolygonsRef.current = { ...localPolygonsRef.current, [drag.zoneId]: updated };
                setDraftPolygons((prev) => ({ ...prev, [drag.zoneId]: updated }));
            } else if (drag.kind === "polygon") {
                const { minX, minY, maxX, maxY } = computePolygonBBox(drag.origPoints);
                const rawDx = xp - drag.startX;
                const rawDy = yp - drag.startY;
                const dx = Math.max(0.5 - minX, Math.min(99.5 - maxX, rawDx));
                const dy = Math.max(0.5 - minY, Math.min(99.5 - maxY, rawDy));
                const shifted = drag.origPoints.map(
                    ([px, py]) => [clampPct(px + dx), clampPct(py + dy)] as PolygonPoint
                );
                localPolygonsRef.current = { ...localPolygonsRef.current, [drag.zoneId]: shifted };
                setDraftPolygons((prev) => ({ ...prev, [drag.zoneId]: shifted }));
            } else if (drag.kind === "resize") {
                const { corner, anchorX, anchorY, origBox, origPoints, zoneId } = drag;
                const minSpan = 4.0;
                const newX =
                    corner === "nw" || corner === "sw"
                        ? Math.min(anchorX - minSpan, Math.max(0.5, xp))
                        : Math.max(anchorX + minSpan, Math.min(99.5, xp));
                const newY =
                    corner === "nw" || corner === "ne"
                        ? Math.min(anchorY - minSpan, Math.max(0.5, yp))
                        : Math.max(anchorY + minSpan, Math.min(99.5, yp));
                const origW = origBox.maxX - origBox.minX;
                const origH = origBox.maxY - origBox.minY;
                const newW = Math.abs(anchorX - newX);
                const newH = Math.abs(anchorY - newY);
                const scaleX = origW > 0.5 ? newW / origW : 1;
                const scaleY = origH > 0.5 ? newH / origH : 1;
                const scaled = origPoints.map(([ox, oy]) => {
                    const nx = origW > 0.5 ? anchorX + (ox - anchorX) * scaleX : ox;
                    const ny = origH > 0.5 ? anchorY + (oy - anchorY) * scaleY : oy;
                    return [clampPct(nx), clampPct(ny)] as PolygonPoint;
                });
                localPolygonsRef.current = { ...localPolygonsRef.current, [zoneId]: scaled };
                setDraftPolygons((prev) => ({ ...prev, [zoneId]: scaled }));
            } else if (drag.kind === "checkpoint") {
                const coords: [number, number] = [xp, yp];
                localCpCoordsRef.current = { ...localCpCoordsRef.current, [drag.cpId]: coords };
                setDraftCpCoords((prev) => ({ ...prev, [drag.cpId]: coords }));
            }
        };

        const finishDrag = () => {
            const drag = dragRef.current;
            dragRef.current = null;
            setIsDragging(false);
            if (!drag || drag.kind === "pan") return;
            const moved = didMoveRef.current;
            if (moved) {
                window.setTimeout(() => {
                    didMoveRef.current = false;
                }, 80);
                if (pendingSnapshotRef.current) {
                    const snap = pendingSnapshotRef.current;
                    setUndoStack((prev) => [...prev.slice(-14), snap]);
                }
                if (drag.kind === "checkpoint") {
                    void persistLayoutChanges([], [drag.cpId]);
                } else {
                    void persistLayoutChanges([drag.zoneId], []);
                }
            }
            pendingSnapshotRef.current = null;
        };

        window.addEventListener("pointermove", handleWinMove);
        window.addEventListener("pointerup", finishDrag);
        window.addEventListener("pointercancel", finishDrag);
        return () => {
            window.removeEventListener("pointermove", handleWinMove);
            window.removeEventListener("pointerup", finishDrag);
            window.removeEventListener("pointercancel", finishDrag);
        };
    }, [isDragging, clientPointToPct, persistLayoutChanges]);

    const handleUndo = useCallback(() => {
        if (undoStack.length === 0) return;
        const prevSnap = undoStack[undoStack.length - 1];
        setUndoStack((s) => s.slice(0, -1));

        const changedZoneIds: string[] = [];
        const changedCpIds: string[] = [];
        const nextPolys: Record<string, PolygonPoint[]> = {};
        for (const z of zones) {
            if (!z.id) continue;
            const targetPoly = prevSnap.polygons[z.id];
            const curPoly = localPolygonsRef.current[z.id];
            if (targetPoly && !polygonsEqual(targetPoly, curPoly)) {
                nextPolys[z.id] = targetPoly;
                localPolygonsRef.current[z.id] = targetPoly;
                changedZoneIds.push(z.id);
            }
        }
        const nextCps: Record<string, [number, number]> = {};
        for (const cp of checkpoints) {
            const targetCoord = prevSnap.checkpoints[cp.id];
            const curCoord = localCpCoordsRef.current[cp.id];
            if (
                targetCoord &&
                (!curCoord ||
                    Math.abs(targetCoord[0] - curCoord[0]) > 0.05 ||
                    Math.abs(targetCoord[1] - curCoord[1]) > 0.05)
            ) {
                nextCps[cp.id] = targetCoord;
                localCpCoordsRef.current[cp.id] = targetCoord;
                changedCpIds.push(cp.id);
            }
        }
        if (Object.keys(nextPolys).length > 0) {
            setDraftPolygons((prev) => ({ ...prev, ...nextPolys }));
        }
        if (Object.keys(nextCps).length > 0) {
            setDraftCpCoords((prev) => ({ ...prev, ...nextCps }));
        }
        void persistLayoutChanges(changedZoneIds, changedCpIds, "Đã hoàn tác và lưu bố cục.");
    }, [undoStack, zones, checkpoints, persistLayoutChanges]);

    useEffect(() => {
        if (mode !== "edit") return;
        const onKeyDown = (e: KeyboardEvent) => {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
                const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
                if (tag === "input" || tag === "textarea" || (e.target as HTMLElement | null)?.isContentEditable) {
                    return;
                }
                if (undoStack.length > 0) {
                    e.preventDefault();
                    handleUndo();
                }
            }
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, [mode, undoStack.length, handleUndo]);

    const handleCanvasClick = (e: React.MouseEvent<HTMLDivElement>) => {
        if (didMoveRef.current) {
            didMoveRef.current = false;
            return;
        }
        if (mode !== "edit") return;
        const [xp, yp] = clientPointToPct(e.clientX, e.clientY);

        if (editTool === "draw_polygon") {
            setDrawingPts((prev) => [...prev, [xp, yp]]);
            return;
        }
        if (editTool === "point_prompt") {
            setClickedPoint([xp, yp]);
            setPointDraft(null);
            setPointFallbackInfo(null);
            setPointPromptText("");
            setPointModalOpen(true);
            return;
        }
        if (editTool === "place_checkpoint") {
            if (!hasDigitalMap) {
                message.warning("Cần có Bản đồ Số (Ảnh 2D hoặc ít nhất 1 Polygon Khu vực) trước khi đặt Chốt.");
                return;
            }
            openCpModal(null, xp, yp);
            return;
        }
        if (editTool === "place_asset" || (editTool === "select" && Boolean(pendingPlaceAssetDef))) {
            if (!pendingPlaceAssetDef) {
                onOpenAssetPalette?.();
                message.info("Hãy chọn một vật thể hoặc phương tiện trong Thư viện Vật thể trước khi bấm đặt lên bản đồ.");
                return;
            }
            let targetZoneKey = zones[0]?.zone_key || "LOBBY_MAIN";
            let bestDist = Number.POSITIVE_INFINITY;
            for (const z of zones) {
                const cx = z.center_x_pct ?? 50;
                const cy = z.center_y_pct ?? 50;
                const dist = Math.hypot(xp - cx, yp - cy);
                if (dist < bestDist) {
                    bestDist = dist;
                    targetZoneKey = z.zone_key;
                }
            }
            const defaultFloor = targetZoneKey === "SEC_CONTROL" ? -1 : 0;
            if (pendingPlaceAssetDef.category === "vehicle") {
                const vtype = (pendingPlaceAssetDef.travel_mode || "service_ev") as VehicleType;
                void urbanSimApi
                    .createProjectVehicle(projectId, {
                        asset_key: pendingPlaceAssetDef.asset_key,
                        name: pendingPlaceAssetDef.name,
                        vehicle_type: vtype,
                        icon_emoji: pendingPlaceAssetDef.icon_emoji,
                        zone_key: targetZoneKey,
                        x_pct: xp,
                        y_pct: yp,
                        floor: defaultFloor,
                        speed_mps: pendingPlaceAssetDef.speed_mps || 6.0,
                        capacity: Number((pendingPlaceAssetDef.properties as Record<string, unknown>)?.capacity || 2),
                    })
                    .then(() => {
                        message.success(`Đã đặt phương tiện "${pendingPlaceAssetDef.name}" tại ${targetZoneKey}.`);
                        onAssetsChanged?.();
                    })
                    .catch((err) => message.error(err instanceof Error ? err.message : "Đặt phương tiện thất bại."));
            } else {
                void urbanSimApi
                    .createProjectAsset(projectId, {
                        asset_key: pendingPlaceAssetDef.asset_key,
                        name: pendingPlaceAssetDef.name,
                        category: pendingPlaceAssetDef.category,
                        icon_emoji: pendingPlaceAssetDef.icon_emoji,
                        zone_key: targetZoneKey,
                        x_pct: xp,
                        y_pct: yp,
                        floor: defaultFloor,
                        queue_capacity: pendingPlaceAssetDef.queue_capacity || 0,
                        properties: pendingPlaceAssetDef.properties || {},
                    })
                    .then(() => {
                        message.success(`Đã đặt vật thể "${pendingPlaceAssetDef.name}" tại ${targetZoneKey}.`);
                        onAssetsChanged?.();
                    })
                    .catch((err) => message.error(err instanceof Error ? err.message : "Đặt vật thể thất bại."));
            }
            return;
        }
    };

    const openCpModal = (cp: UrbanSimCheckpoint | null, defaultX = 50, defaultY = 50) => {
        setEditingCp(cp);
        if (cp) {
            const coords = localCpCoords[cp.id] || [cp.x_pct, cp.y_pct];
            cpForm.setFieldsValue({
                checkpoint_key: cp.checkpoint_key,
                name: cp.name,
                x_pct: coords[0],
                y_pct: coords[1],
                icon_emoji: cp.icon_emoji || "📍",
                category: cp.category || "general",
                sort_order: cp.sort_order ?? 1,
                description_md: cp.description_md || "",
            });
        } else {
            cpForm.setFieldsValue({
                checkpoint_key: "",
                name: "",
                x_pct: defaultX,
                y_pct: defaultY,
                icon_emoji: "🛡️",
                category: "security",
                sort_order: checkpoints.length + 1,
                description_md: "### Quy trình / Ghi chú tại chốt\n- Kiểm tra thực địa và ghi nhận trạng thái.",
            });
        }
        setCpModalOpen(true);
    };

    const handleSaveLayout = async () => {
        const zIds = Array.from(dirtyZoneIds);
        const cIds = Array.from(dirtyCpIds);
        if (zIds.length === 0 && cIds.length === 0) return;
        await persistLayoutChanges(zIds, cIds, "Đã lưu bố cục Bản đồ Số & Chốt vào Database.");
    };

    const handleFinishDrawnPolygon = () => {
        if (drawingPts.length < 3) {
            message.warning("Vui lòng chấm tối thiểu 3 đỉnh để tạo Polygon Khu vực.");
            return;
        }
        drawZoneForm.setFieldsValue({
            zone_key: "",
            name: "",
            zone_type: "TOWER",
            fill_color: ZONE_COLORS[zones.length % ZONE_COLORS.length],
            description: "",
            ambient_signals: "",
        });
        setDrawZoneModalOpen(true);
    };

    const handleSaveDrawnZone = async (values: {
        zone_key: string;
        name: string;
        zone_type: ZoneType;
        fill_color?: string;
        description?: string;
        ambient_signals?: string;
    }) => {
        setCreatingDrawnZone(true);
        try {
            const [cx, cy] = computePolygonCenter(drawingPts);
            await urbanSimApi.createZone(projectId, {
                zone_key: values.zone_key,
                name: values.name,
                zone_type: values.zone_type,
                description: values.description || "",
                ambient_signals: values.ambient_signals || "",
                sort_order: zones.length + 1,
                polygon_points: drawingPts,
                center_x_pct: cx,
                center_y_pct: cy,
                fill_color: values.fill_color || "#0ea5e9",
            });
            message.success(`Đã tạo Khu vực Polygon "${values.name}".`);
            setDrawZoneModalOpen(false);
            setDrawingPts([]);
            setEditTool("select");
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tạo được Khu vực Polygon");
        } finally {
            setCreatingDrawnZone(false);
        }
    };

    const handleGenerateFromPoint = async () => {
        if (pointPromptText.trim().length < 5) {
            message.warning("Vui lòng nhập mô tả khu vực (tối thiểu 5 ký tự).");
            return;
        }
        setPointGenLoading(true);
        setPointFallbackInfo(null);
        try {
            const res = await urbanSimApi.generateZoneFromPoint(projectId, {
                center_x_pct: clickedPoint[0],
                center_y_pct: clickedPoint[1],
                prompt: pointPromptText.trim(),
            });
            setPointDraft(res.zone);
            if (!res.used_vision && res.fallback_reason) {
                setPointFallbackInfo(res.fallback_reason);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "AI sinh Polygon thất bại");
        } finally {
            setPointGenLoading(false);
        }
    };

    const handleConfirmPointDraft = async () => {
        if (!pointDraft) return;
        setPointGenLoading(true);
        try {
            await urbanSimApi.createZone(projectId, {
                zone_key: pointDraft.zone_key,
                name: pointDraft.name,
                zone_type: pointDraft.zone_type,
                description: pointDraft.description,
                ambient_signals: pointDraft.ambient_signals,
                fill_color: pointDraft.fill_color,
                polygon_points: pointDraft.polygon_points,
                center_x_pct: pointDraft.center_x_pct,
                center_y_pct: pointDraft.center_y_pct,
                sort_order: zones.length + 1,
            });
            message.success(`Đã lưu Khu vực "${pointDraft.name}" từ điểm tâm.`);
            setPointDraft(null);
            setPointModalOpen(false);
            setEditTool("select");
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu khu vực thất bại");
        } finally {
            setPointGenLoading(false);
        }
    };

    const handleGenerateAiMap = async () => {
        if (aiMapPrompt.trim().length < 5) {
            message.warning("Vui lòng nhập prompt mô tả khuôn viên (tối thiểu 5 ký tự).");
            return;
        }
        setAiMapGenerating(true);
        try {
            const res = await urbanSimApi.generateDigitalMap(projectId, {
                map_prompt: aiMapPrompt.trim(),
                use_image: aiMapUseImage && hasZoneMapImage,
                max_zones: 14,
            });
            setAiMapDraft(res);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "AI tạo Bản đồ Số thất bại");
        } finally {
            setAiMapGenerating(false);
        }
    };

    const handleApplyAiMap = async () => {
        if (!aiMapDraft) return;
        setAiMapApplying(true);
        try {
            await urbanSimApi.applyDigitalMap(projectId, {
                mode: aiMapApplyMode,
                map_prompt: aiMapDraft.map_prompt,
                aspect_ratio: aiMapDraft.aspect_ratio,
                zones: aiMapDraft.zones,
            });
            message.success(
                `Đã áp dụng ${aiMapDraft.zones.length} Khu vực Polygon (${aiMapApplyMode === "MERGE" ? "Gộp an toàn" : "Thay thế"}).`
            );
            setAiMapDraft(null);
            setAiMapModalOpen(false);
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Áp dụng Bản đồ Số thất bại");
        } finally {
            setAiMapApplying(false);
        }
    };

    const handleSaveCheckpoint = async (values: {
        checkpoint_key?: string;
        name: string;
        x_pct: number;
        y_pct: number;
        icon_emoji: string;
        category: CheckpointCategory;
        sort_order?: number;
        description_md?: string;
    }) => {
        setSavingCp(true);
        try {
            if (editingCp) {
                await urbanSimApi.updateCheckpoint(projectId, editingCp.id, {
                    checkpoint_key: values.checkpoint_key || undefined,
                    name: values.name,
                    x_pct: Number(values.x_pct),
                    y_pct: Number(values.y_pct),
                    icon_emoji: values.icon_emoji || "📍",
                    category: values.category,
                    sort_order: Number(values.sort_order ?? 1),
                    description_md: values.description_md || "",
                });
                message.success(`Đã cập nhật chốt "${values.name}".`);
            } else {
                await urbanSimApi.createCheckpoint(projectId, {
                    checkpoint_key: values.checkpoint_key || undefined,
                    name: values.name,
                    x_pct: Number(values.x_pct),
                    y_pct: Number(values.y_pct),
                    icon_emoji: values.icon_emoji || "📍",
                    category: values.category,
                    sort_order: Number(values.sort_order ?? checkpoints.length + 1),
                    description_md: values.description_md || "",
                });
                message.success(`Đã thêm chốt "${values.name}".`);
            }
            setCpModalOpen(false);
            setEditTool("select");
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu chốt thất bại");
        } finally {
            setSavingCp(false);
        }
    };

    const handleDeleteCheckpoint = async (cpId: string) => {
        try {
            await urbanSimApi.deleteCheckpoint(projectId, cpId);
            message.success("Đã xóa chốt.");
            setSelectedCpId(null);
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa chốt thất bại");
        }
    };

    const handleGenerateAiCheckpoints = async () => {
        if (aiCpPrompt.trim().length < 5) {
            message.warning("Vui lòng nhập mô tả các chốt cần tạo (tối thiểu 5 ký tự).");
            return;
        }
        setAiCpGenerating(true);
        setAiCpFallbackInfo(null);
        try {
            const res = await urbanSimApi.generateCheckpoints(projectId, {
                prompt: aiCpPrompt.trim(),
                max_checkpoints: 20,
            });
            setAiCpDrafts(res.checkpoints.map((c) => ({ ...c, selected: true })));
            if (!res.used_vision && res.fallback_reason) {
                setAiCpFallbackInfo(res.fallback_reason);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "AI sinh Chốt thất bại");
        } finally {
            setAiCpGenerating(false);
        }
    };

    const handleApplyAiCheckpoints = async () => {
        const picked = aiCpDrafts.filter((c) => c.selected);
        if (picked.length === 0) {
            message.warning("Hãy chọn ít nhất 1 chốt để lưu.");
            return;
        }
        setAiCpApplying(true);
        try {
            await urbanSimApi.applyCheckpointsBatch(
                projectId,
                picked.map((c, idx) => ({
                    checkpoint_key: c.checkpoint_key,
                    name: c.name,
                    x_pct: c.x_pct,
                    y_pct: c.y_pct,
                    icon_emoji: c.icon_emoji,
                    description_md: c.description_md,
                    category: c.category,
                    sort_order: checkpoints.length + idx + 1,
                }))
            );
            message.success(`Đã lưu ${picked.length} Chốt/Pin vào Bản đồ Số.`);
            setAiCpDrafts([]);
            setAiCpModalOpen(false);
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu hàng loạt Chốt thất bại");
        } finally {
            setAiCpApplying(false);
        }
    };

    const handleExportGeoJson = async () => {
        try {
            const geo = await urbanSimApi.exportDigitalMapGeoJson(projectId);
            const blob = new Blob([JSON.stringify(geo, null, 2)], { type: "application/geo+json;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `digital-map-${projectId}.geojson`;
            a.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không xuất được GeoJSON");
        }
    };

    const handleDeleteVertex = (zoneId: string, vertexIdx: number) => {
        const cur = localPolygons[zoneId];
        if (!cur || cur.length <= 3) {
            message.warning("Polygon phải giữ tối thiểu 3 đỉnh.");
            return;
        }
        setUndoStack((prev) => [
            ...prev.slice(-14),
            {
                polygons: clonePolygonsMap(localPolygonsRef.current),
                checkpoints: cloneCpCoordsMap(localCpCoordsRef.current),
            },
        ]);
        const next = cur.filter((_, idx) => idx !== vertexIdx);
        localPolygonsRef.current = { ...localPolygonsRef.current, [zoneId]: next };
        setDraftPolygons((prev) => ({ ...prev, [zoneId]: next }));
        void persistLayoutChanges([zoneId], []);
    };

    const handleInsertMidpoint = (zoneId: string, edgeIdx: number) => {
        const cur = localPolygons[zoneId];
        if (!cur || cur.length >= 32) {
            message.warning("Polygon đã đạt tối đa 32 đỉnh.");
            return;
        }
        setUndoStack((prev) => [
            ...prev.slice(-14),
            {
                polygons: clonePolygonsMap(localPolygonsRef.current),
                checkpoints: cloneCpCoordsMap(localCpCoordsRef.current),
            },
        ]);
        const p1 = cur[edgeIdx];
        const p2 = cur[(edgeIdx + 1) % cur.length];
        const mid: PolygonPoint = [clampPct((p1[0] + p2[0]) / 2), clampPct((p1[1] + p2[1]) / 2)];
        const next = [...cur.slice(0, edgeIdx + 1), mid, ...cur.slice(edgeIdx + 1)];
        localPolygonsRef.current = { ...localPolygonsRef.current, [zoneId]: next };
        setDraftPolygons((prev) => ({ ...prev, [zoneId]: next }));
        void persistLayoutChanges([zoneId], []);
    };

    const handleQuickPlaceUnplacedZone = async (z: UrbanSimZone | ZoneTopologyCard, idxHint: number) => {
        if (!z.id) return;
        const col = idxHint % 4;
        const row = Math.floor(idxHint / 4) % 3;
        const x1 = clampPct(10 + col * 21);
        const y1 = clampPct(12 + row * 24);
        const x2 = clampPct(x1 + 17);
        const y2 = clampPct(y1 + 16);
        const poly: PolygonPoint[] = [
            [x1, y1],
            [x2, y1],
            [x2, y2],
            [x1, y2],
        ];
        const [cx, cy] = computePolygonCenter(poly);
        try {
            await urbanSimApi.saveZonesLayout(projectId, [
                {
                    id: z.id,
                    polygon_points: poly,
                    center_x_pct: cx,
                    center_y_pct: cy,
                },
            ]);
            setSavedPolys((prev) => ({ ...prev, [z.id!]: poly }));
            localPolygonsRef.current = { ...localPolygonsRef.current, [z.id]: poly };
            setDraftPolygons((prev) => ({ ...prev, [z.id!]: poly }));
            setSelectedZoneId(z.id);
            setSelectedCpId(null);
            message.success(`Đã đặt Polygon cho Khu vực "${z.name}". Hãy kéo chỉnh vị trí và kích thước.`);
            onRefreshMap?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không đặt được Polygon");
        }
    };

    const selectedZonePts = useMemo(
        () => (selectedZoneId && localPolygons[selectedZoneId]?.length >= 3 ? localPolygons[selectedZoneId] : null),
        [selectedZoneId, localPolygons]
    );

    const selectedZoneBBox = useMemo(
        () => (selectedZonePts ? computePolygonBBox(selectedZonePts) : null),
        [selectedZonePts]
    );

    // Computed geometry maps for rendering (prioritize live localPolygons centroid so labels follow drag!)
    const zoneCenterMap = useMemo(() => {
        const m = new Map<string, [number, number]>();
        zones.forEach((z, idx) => {
            const poly = z.id && localPolygons[z.id] ? localPolygons[z.id] : z.polygon_points;
            if (Array.isArray(poly) && poly.length >= 3) {
                m.set(z.zone_key, computePolygonCenter(poly));
            } else if (typeof z.center_x_pct === "number" && typeof z.center_y_pct === "number") {
                m.set(z.zone_key, [z.center_x_pct, z.center_y_pct]);
            } else {
                const cols = Math.max(1, Math.ceil(Math.sqrt(Math.max(1, zones.length))));
                const ri = Math.floor(idx / cols);
                const ci = idx % cols;
                m.set(z.zone_key, [
                    clampPct(14 + (ci + 0.5) * (72 / cols)),
                    clampPct(16 + (ri + 0.5) * (68 / Math.max(1, Math.ceil(zones.length / cols)))),
                ]);
            }
        });
        return m;
    }, [zones, localPolygons]);

    const personaCountByZone = useMemo(() => {
        const counts = new Map<string, number>();
        if (personas && personas.length > 0) {
            for (const p of personas) {
                counts.set(p.home_zone, (counts.get(p.home_zone) || 0) + 1);
            }
        } else {
            for (const z of zones) {
                if (typeof z.persona_count === "number") {
                    counts.set(z.zone_key, z.persona_count);
                }
            }
        }
        return counts;
    }, [personas, zones]);

    const liveCheckpointZoneKey = useCallback(
        (cp: UrbanSimCheckpoint): string | null => {
            const coords = localCpCoords[cp.id];
            if (!coords) return cp.zone_key || null;
            for (const z of zones) {
                const poly = z.id && localPolygons[z.id] ? localPolygons[z.id] : z.polygon_points;
                if (Array.isArray(poly) && poly.length >= 3 && pointInPolygonFE(coords[0], coords[1], poly)) {
                    return z.zone_key;
                }
            }
            return isDragging ? null : cp.zone_key || null;
        },
        [localCpCoords, zones, localPolygons, isDragging]
    );

    const unplacedZones = useMemo(
        () => zones.filter((z) => z.id && (!localPolygons[z.id] || localPolygons[z.id].length < 3)),
        [zones, localPolygons]
    );

    const filteredLiveAgents = useMemo(() => {
        if (mode !== "live") return [];
        return agentStatuses.filter((ag) => {
            if (liveGroupFilter !== "ALL" && ag.group_type !== liveGroupFilter) return false;
            if (liveSelectedAgentId !== "ALL" && ag.agent_id !== liveSelectedAgentId) return false;
            return true;
        });
    }, [mode, agentStatuses, liveGroupFilter, liveSelectedAgentId]);

    const hasActiveSegments = useMemo(
        () => filteredLiveAgents.some((ag) => Boolean(ag.active_segment)),
        [filteredLiveAgents]
    );
    const effectiveVisualEpochMs = hasActiveSegments ? visualSimEpochMs : null;

    const effectiveShowTrails = showTrailsOverride ?? showTrails;
    const effectiveShowCheckpoints = showCheckpointsOverride ?? showCheckpoints;
    const effectiveShowZoneLabels = showZoneLabelsOverride ?? showZoneLabels;
    const effectiveShowAgentNames = showAgentNamesOverride ?? showAgentNames;
    const effectiveShowBubbles = showBubblesOverride ?? showBubbles;
    const effectiveShowAmbience = showAmbienceOverride ?? showAmbience;
    const effectiveSelectedAgentId = selectedAgentId ?? followAgentId ?? null;

    const effectiveZonesForScene = useMemo(
        () =>
            zones.map((z) =>
                z.id && localPolygons[z.id]
                    ? { ...z, polygon_points: localPolygons[z.id] }
                    : z
            ),
        [zones, localPolygons]
    );

    const effectiveCheckpointsForScene = useMemo(
        () =>
            checkpoints.map((cp) => {
                const coords = localCpCoords[cp.id];
                return coords ? { ...cp, x_pct: coords[0], y_pct: coords[1] } : cp;
            }),
        [checkpoints, localCpCoords]
    );

    const compiledWorldScene = useMemo(
        () => compileUrbanWorldScene(effectiveZonesForScene, effectiveCheckpointsForScene, aspectRatio),
        [effectiveZonesForScene, effectiveCheckpointsForScene, aspectRatio]
    );

    const liveCommPartnerMap = useMemo(() => {
        const m = new Map<number, number>();
        for (const arc of replayCommArcs) {
            if (!m.has(arc.fromAgentId)) m.set(arc.fromAgentId, arc.toAgentId);
            if (!m.has(arc.toAgentId)) m.set(arc.toAgentId, arc.fromAgentId);
        }
        return m;
    }, [replayCommArcs]);

    const positionedAgents = useMemo(() => {
        if (replayMode && Array.isArray(replayPositionedAgents)) {
            if (hideToolbar) return replayPositionedAgents;
            return replayPositionedAgents.filter((item) => {
                if (liveGroupFilter !== "ALL" && item.agent.group_type !== liveGroupFilter) return false;
                if (liveSelectedAgentId !== "ALL" && item.agent.agent_id !== liveSelectedAgentId) return false;
                return true;
            });
        }
        return computeLivePositionedAgents(
            filteredLiveAgents,
            zoneCenterMap,
            isMobile,
            effectiveVisualEpochMs,
            aspectRatio,
            compiledWorldScene,
            liveCommPartnerMap
        );
    }, [
        replayMode,
        replayPositionedAgents,
        hideToolbar,
        liveGroupFilter,
        liveSelectedAgentId,
        filteredLiveAgents,
        zoneCenterMap,
        isMobile,
        effectiveVisualEpochMs,
        aspectRatio,
        compiledWorldScene,
        liveCommPartnerMap,
    ]);
    const lightweightRenderMode = positionedAgents.length > 150;

    const effectiveClockHour = useMemo(() => {
        if (typeof simClockHour === "number" && Number.isFinite(simClockHour)) {
            return simClockHour;
        }
        if (typeof visualSimEpochMs === "number" && Number.isFinite(visualSimEpochMs)) {
            const d = new Date(visualSimEpochMs + 420 * 60_000);
            return d.getUTCHours();
        }
        return 10;
    }, [simClockHour, visualSimEpochMs]);

    const ambienceOverlayColor = useMemo(() => {
        if (mode !== "live" || !effectiveShowAmbience) return "transparent";
        const h = effectiveClockHour;
        if (h >= 19 || h < 5) return "rgba(15, 23, 42, 0.20)";
        if (h >= 17 && h < 19) return "rgba(245, 158, 11, 0.08)";
        if (h >= 5 && h < 7) return "rgba(253, 224, 71, 0.06)";
        return "transparent";
    }, [mode, effectiveShowAmbience, effectiveClockHour]);

    const effectiveSpeechBubbles = useMemo<CanvasSpeechBubble[]>(() => {
        if (mode !== "live" || !effectiveShowBubbles || lightweightRenderMode) return [];
        if (!Array.isArray(speechBubbles)) return [];
        const posLookup = new Map<number, PositionedAgent>();
        for (const p of positionedAgents) posLookup.set(p.agent.agent_id, p);
        const out: CanvasSpeechBubble[] = [];
        const sorted = [...speechBubbles].sort((a, b) => {
            const af = a.agentId === effectiveSelectedAgentId ? 0 : 1;
            const bf = b.agentId === effectiveSelectedAgentId ? 0 : 1;
            return af - bf;
        });
        for (const sb of sorted) {
            if (out.length >= 1) break;
            const clean = sanitizeStageBubbleText(sb.text, "speech");
            if (!clean) continue;
            const cur = posLookup.get(sb.agentId);
            out.push({
                ...sb,
                x: cur ? cur.renderX : sb.x,
                y: cur ? cur.renderY : sb.y,
                text: clean,
            });
        }
        return out;
    }, [mode, effectiveShowBubbles, lightweightRenderMode, speechBubbles, positionedAgents, effectiveSelectedAgentId]);

    const effectiveThoughtBubbles = useMemo<CanvasThoughtBubble[]>(() => {
        if (mode !== "live" || !effectiveShowBubbles || lightweightRenderMode) return [];
        const totalBudget = isMobile ? 1 : 2;
        const remaining = Math.max(0, totalBudget - effectiveSpeechBubbles.length);
        if (remaining === 0) return [];
        if (Array.isArray(thoughtBubbles)) {
            return thoughtBubbles
                .slice(0, remaining)
                .map((tb) => ({
                    ...tb,
                    text: sanitizeStageBubbleText(tb.text, "thought") || tb.text,
                }))
                .filter((tb) => Boolean(tb.text));
        }
        const out: CanvasThoughtBubble[] = [];
        const occupied = effectiveSpeechBubbles.map((b) => ({ x: b.x, y: b.y }));
        const sorted = [...positionedAgents].sort((a, b) => {
            const aF = a.agent.agent_id === effectiveSelectedAgentId ? 0 : a.agent.whisper_flash ? 1 : a.agent.thought_source === "gpu_stance" ? 2 : a.agent.reflection_flash ? 3 : 4;
            const bF = b.agent.agent_id === effectiveSelectedAgentId ? 0 : b.agent.whisper_flash ? 1 : b.agent.thought_source === "gpu_stance" ? 2 : b.agent.reflection_flash ? 3 : 4;
            return aF - bF;
        });
        for (const p of sorted) {
            if (out.length >= remaining) break;
            if (!p.agent.inner_thought) continue;
            const clean = sanitizeStageBubbleText(p.agent.inner_thought, "thought");
            if (!clean) continue;
            if (occupied.some((pt) => Math.hypot(pt.x - p.renderX, pt.y - p.renderY) < 22)) continue;
            occupied.push({ x: p.renderX, y: p.renderY });
            const src = p.agent.thought_source || "episode";
            out.push({
                agentId: p.agent.agent_id,
                x: p.renderX,
                y: p.renderY,
                text: clean,
                source: src,
                accentColor:
                    src === "whisper" ? "#0891b2" : src === "gpu_stance" ? "#7c3aed" : src === "reflection" ? "#9333ea" : "#475569",
                icon: src === "whisper" ? "🩵" : src === "reflection" ? "💡" : src === "gpu_stance" ? "🧠" : "💭",
            });
        }
        return out;
    }, [
        mode,
        effectiveShowBubbles,
        lightweightRenderMode,
        thoughtBubbles,
        effectiveSpeechBubbles,
        positionedAgents,
        effectiveSelectedAgentId,
        isMobile,
    ]);

    const focusedPositionedAgent = useMemo(
        () =>
            effectiveSelectedAgentId !== null
                ? positionedAgents.find((p) => p.agent.agent_id === effectiveSelectedAgentId) || null
                : null,
        [effectiveSelectedAgentId, positionedAgents]
    );

    const followTransform = useMemo(() => {
        if (!replayMode || followAgentId == null || boxSize.w <= 0 || boxSize.h <= 0) {
            return null;
        }
        const target = positionedAgents.find((p) => p.agent.agent_id === followAgentId);
        if (!target) return null;
        const fZoom = 1.75;
        const maxPanX = (boxSize.w * (fZoom - 1)) / 2;
        const maxPanY = (boxSize.h * (fZoom - 1)) / 2;
        const rawPanX = ((50 - target.renderX) / 100) * boxSize.w * fZoom;
        const rawPanY = ((50 - target.renderY) / 100) * boxSize.h * fZoom;
        const clampedX = Math.max(-maxPanX, Math.min(maxPanX, rawPanX));
        const clampedY = Math.max(-maxPanY, Math.min(maxPanY, rawPanY));
        return { zoom: fZoom, x: Math.round(clampedX * 10) / 10, y: Math.round(clampedY * 10) / 10 };
    }, [replayMode, followAgentId, boxSize.w, boxSize.h, positionedAgents]);

    const effectiveZoom = Math.max(0.25, followTransform ? followTransform.zoom : zoom);
    const svgBoxW = boxSize.w > 0 ? boxSize.w : 960;
    const svgBoxH = boxSize.h > 0 ? boxSize.h : Math.round(960 / Math.max(0.5, aspectRatio));
    const avgSvgBoxSpan = Math.hypot(svgBoxW, svgBoxH) / Math.SQRT2;
    const commVbPerScreenPx = 100 / Math.max(120, avgSvgBoxSpan * effectiveZoom);

    const hasUnsavedLayout = dirtyZoneIds.size > 0 || dirtyCpIds.size > 0;
    const selectedZoneObj = zones.find((z) => z.id === selectedZoneId) || null;
    const selectedCpObj = checkpoints.find((c) => c.id === selectedCpId) || null;

    return (
        <Space direction="vertical" size="small" style={{ width: "100%" }}>
            {hideToolbar ? null : mode === "edit" ? (
                <Card size="small" bodyStyle={{ padding: "8px 12px" }}>
                    <Space wrap size={[6, 6]} style={{ width: "100%", justifyContent: "space-between" }}>
                        <Space wrap size={[6, 6]}>
                            <Segmented
                                size="small"
                                value={editTool}
                                onChange={(val) => {
                                    setEditTool(val as EditTool);
                                    if (val !== "draw_polygon") setDrawingPts([]);
                                }}
                                options={[
                                    { label: <Space size={4}><DragOutlined />Chọn / Kéo</Space>, value: "select" },
                                    { label: <Space size={4}><EditOutlined />Vẽ Polygon</Space>, value: "draw_polygon" },
                                    { label: <Space size={4}><AimOutlined />Điểm tâm + AI</Space>, value: "point_prompt" },
                                    {
                                        label: (
                                            <Tooltip
                                                title={
                                                    hasDigitalMap
                                                        ? "Click lên bản đồ để đặt Chốt/Pin mới"
                                                        : "Cần có Bản đồ Số (Ảnh 2D hoặc ít nhất 1 Polygon Khu vực) trước khi đặt Chốt"
                                                }
                                            >
                                                <Space size={4} style={{ opacity: hasDigitalMap ? 1 : 0.5 }}>
                                                    <PushpinOutlined />Đặt Chốt
                                                </Space>
                                            </Tooltip>
                                        ),
                                        value: "place_checkpoint",
                                        disabled: !hasDigitalMap,
                                    },
                                    {
                                        label: (
                                            <Tooltip title="Chọn vật thể/phương tiện từ Thư viện và bấm lên bản đồ để đặt">
                                                <Space size={4}>
                                                    <ToolOutlined />
                                                    Đặt Vật thể
                                                </Space>
                                            </Tooltip>
                                        ),
                                        value: "place_asset",
                                    },
                                ]}
                            />
                            {onOpenAssetPalette && (
                                <Button
                                    size="small"
                                    type={pendingPlaceAssetDef ? "primary" : "default"}
                                    icon={<ToolOutlined />}
                                    onClick={onOpenAssetPalette}
                                >
                                    Thư viện Vật thể ({placedAssets.length + vehicles.length})
                                </Button>
                            )}
                            <Button
                                size="small"
                                icon={<RobotOutlined />}
                                onClick={() => {
                                    setAiMapPrompt(digitalMap?.map_prompt || "");
                                    setAiMapDraft(null);
                                    setAiMapModalOpen(true);
                                }}
                            >
                                AI Tạo Bản đồ Số
                            </Button>
                            <Tooltip
                                title={
                                    hasDigitalMap
                                        ? "Sinh nhiều Chốt tuần tra / tiện ích từ Prompt"
                                        : "Cần tạo Bản đồ Số (Ảnh 2D hoặc Polygon Khu vực) trước"
                                }
                            >
                                <Button
                                    size="small"
                                    icon={<PushpinOutlined />}
                                    disabled={!hasDigitalMap}
                                    onClick={() => {
                                        setAiCpDrafts([]);
                                        setAiCpFallbackInfo(null);
                                        setAiCpModalOpen(true);
                                    }}
                                >
                                    AI Sinh Chốt
                                </Button>
                            </Tooltip>
                        </Space>
                        <Space wrap size={[6, 6]}>
                            {drawingPts.length > 0 && (
                                <>
                                    <Tag color="processing">Đang vẽ: {drawingPts.length} đỉnh</Tag>
                                    <Button
                                        size="small"
                                        type="primary"
                                        icon={<CheckOutlined />}
                                        disabled={drawingPts.length < 3}
                                        onClick={handleFinishDrawnPolygon}
                                    >
                                        Hoàn tất hình
                                    </Button>
                                    <Button
                                        size="small"
                                        icon={<CloseOutlined />}
                                        onClick={() => setDrawingPts([])}
                                    >
                                        Hủy vẽ
                                    </Button>
                                </>
                            )}
                            {undoStack.length > 0 && (
                                <Tooltip title="Hoàn tác thao tác vừa kéo/chỉnh (Ctrl+Z)">
                                    <Button
                                        size="small"
                                        data-testid="canvas-undo-btn"
                                        icon={<UndoOutlined />}
                                        disabled={savingLayout}
                                        onClick={handleUndo}
                                    >
                                        Hoàn tác ({undoStack.length})
                                    </Button>
                                </Tooltip>
                            )}
                            {autoSaveStatus === "saving" && (
                                <Tag color="processing" style={{ marginInlineEnd: 0 }}>Đang tự động lưu...</Tag>
                            )}
                            {autoSaveStatus === "saved" && !hasUnsavedLayout && (
                                <Tag color="success" style={{ marginInlineEnd: 0 }}>Đã tự động lưu</Tag>
                            )}
                            {hasUnsavedLayout && (
                                <Button
                                    size="small"
                                    type="primary"
                                    icon={<SaveOutlined />}
                                    loading={savingLayout}
                                    onClick={() => void handleSaveLayout()}
                                >
                                    Lưu bố cục ({dirtyZoneIds.size + dirtyCpIds.size})
                                </Button>
                            )}
                            <Button size="small" icon={<DownloadOutlined />} onClick={() => void handleExportGeoJson()}>
                                GeoJSON
                            </Button>
                        </Space>
                    </Space>
                    {unplacedZones.length > 0 && (
                        <div
                            style={{
                                marginTop: 8,
                                paddingTop: 8,
                                borderTop: "1px dashed #e2e8f0",
                                display: "flex",
                                alignItems: "center",
                                flexWrap: "wrap",
                                gap: 6,
                            }}
                        >
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Khu vực chưa có Polygon trên bản đồ ({unplacedZones.length}):
                            </Text>
                            {unplacedZones.map((uz, uIdx) => (
                                <Button
                                    key={uz.id || uz.zone_key}
                                    size="small"
                                    type="dashed"
                                    icon={<PlusOutlined />}
                                    onClick={() => void handleQuickPlaceUnplacedZone(uz, uIdx)}
                                >
                                    Đặt hình: {uz.name}
                                </Button>
                            ))}
                        </div>
                    )}
                </Card>
            ) : (
                <Card size="small" bodyStyle={{ padding: "8px 12px" }}>
                    <Space wrap size={[8, 8]} style={{ width: "100%", justifyContent: "space-between" }}>
                        <Space wrap size={[8, 6]}>
                            <Segmented
                                size="small"
                                value={liveGroupFilter}
                                onChange={(v) => setLiveGroupFilter(v as "ALL" | "BQL" | "RESIDENT")}
                                options={[
                                    { label: `Tất cả (${agentStatuses.length})`, value: "ALL" },
                                    { label: "Ban Quản lý", value: "BQL" },
                                    { label: "Cư dân", value: "RESIDENT" },
                                ]}
                            />
                            <Select
                                size="small"
                                style={{ width: isMobile ? "100%" : 210 }}
                                value={liveSelectedAgentId}
                                onChange={(val) => setLiveSelectedAgentId(val)}
                                options={[
                                    { value: "ALL", label: "Hiện tất cả Persona" },
                                    ...agentStatuses.map((a) => ({
                                        value: a.agent_id,
                                        label: `#${a.agent_id} ${a.full_name}`,
                                    })),
                                ]}
                            />
                        </Space>
                        <Space wrap size={[10, 6]}>
                            <Space size={4}>
                                <Switch size="small" checked={showTrails} onChange={setShowTrails} />
                                <Text style={{ fontSize: 12 }}>Quỹ đạo</Text>
                            </Space>
                            <Space size={4}>
                                <Switch size="small" checked={showCheckpoints} onChange={setShowCheckpoints} />
                                <Text style={{ fontSize: 12 }}>Chốt ({checkpoints.length})</Text>
                            </Space>
                            <Space size={4}>
                                <Switch size="small" checked={showZoneLabels} onChange={setShowZoneLabels} />
                                <Text style={{ fontSize: 12 }}>Nhãn Khu vực</Text>
                            </Space>
                            <Space size={4}>
                                <Switch
                                    size="small"
                                    data-testid="live-toggle-agent-names"
                                    checked={showAgentNames}
                                    onChange={setShowAgentNames}
                                />
                                <Text style={{ fontSize: 12 }}>Tên Agent</Text>
                            </Space>
                            <Space size={4}>
                                <Switch
                                    size="small"
                                    data-testid="live-toggle-bubbles"
                                    checked={showBubbles}
                                    onChange={setShowBubbles}
                                />
                                <Text style={{ fontSize: 12 }}>Bong bóng</Text>
                            </Space>
                            <Space size={4}>
                                <Switch
                                    size="small"
                                    data-testid="live-toggle-ambience"
                                    checked={showAmbience}
                                    onChange={setShowAmbience}
                                />
                                <Text style={{ fontSize: 12 }}>Ngày/Đêm</Text>
                            </Space>
                        </Space>
                    </Space>
                </Card>
            )}

            {!hasDigitalMap && mode === "edit" && (
                <Alert
                    type="info"
                    showIcon
                    message="Chưa có dữ liệu Bản đồ Số"
                    description="Hãy tải Ảnh mặt bằng 2D (tùy chọn), vẽ Polygon Khu vực hoặc bấm 'AI Tạo Bản đồ Số' để mở khóa tính năng đặt/sinh Chốt & Pin địa điểm."
                />
            )}

            {aiMapDraft && (
                <Alert
                    type={aiMapDraft.used_vision ? "success" : "warning"}
                    showIcon
                    message={
                        <Space wrap>
                            <span>
                                Bản nháp AI: {aiMapDraft.zones.length} Khu vực Polygon (
                                {aiMapDraft.used_vision ? "Vision + Prompt" : "Text-only Fallback"})
                            </span>
                            <Button
                                size="small"
                                type="primary"
                                loading={aiMapApplying}
                                onClick={() => void handleApplyAiMap()}
                            >
                                Áp dụng ({aiMapApplyMode === "MERGE" ? "Gộp an toàn" : "Thay thế"})
                            </Button>
                            <Button size="small" onClick={() => setAiMapDraft(null)}>Bỏ nháp</Button>
                        </Space>
                    }
                    description={aiMapDraft.fallback_reason || "Đường viền nét đứt màu tím trên bản đồ là vị trí dự kiến. Bấm Áp dụng để lưu vào Database."}
                />
            )}

            {/* Outer Viewport with Zoom/Pan controls */}
            <div
                style={{
                    position: "relative",
                    width: "100%",
                    maxWidth: "100%",
                    overflow: "hidden",
                    borderRadius: 10,
                    border: "1px solid #d9d9d9",
                    background: "#eef2f6",
                }}
            >
                <div
                    style={{
                        position: "absolute",
                        top: 8,
                        right: 8,
                        zIndex: 25,
                        display: "flex",
                        gap: 4,
                        background: "rgba(255,255,255,0.92)",
                        padding: 4,
                        borderRadius: 8,
                        boxShadow: "0 2px 8px rgba(0,0,0,0.12)",
                    }}
                >
                    <Button
                        size="small"
                        icon={<ZoomOutOutlined />}
                        aria-label="Thu nhỏ bản đồ"
                        onClick={() => setZoom((z) => Math.max(0.6, Math.round((z - 0.2) * 10) / 10))}
                    />
                    <Text style={{ fontSize: 12, alignSelf: "center", minWidth: 38, textAlign: "center" }}>
                        {Math.round((followTransform ? followTransform.zoom : zoom) * 100)}%
                    </Text>
                    <Button
                        size="small"
                        icon={<ZoomInOutlined />}
                        aria-label="Phóng to bản đồ"
                        disabled={Boolean(followTransform)}
                        onClick={() => setZoom((z) => Math.min(3.0, Math.round((z + 0.2) * 10) / 10))}
                    />
                    <Button
                        size="small"
                        icon={<FullscreenExitOutlined />}
                        aria-label="Đưa về góc nhìn mặc định"
                        disabled={Boolean(followTransform)}
                        onClick={() => {
                            setZoom(1);
                            setPan({ x: 0, y: 0 });
                        }}
                    />
                </div>

                <div
                    style={{
                        width: "100%",
                        display: "flex",
                        justifyContent: "center",
                        alignItems: "center",
                        padding: isMobile ? 4 : 10,
                    }}
                >
                    {/* Coaxial Aspect-Locked Box: <img> + <svg viewBox="0 0 100 100"> + HTML Overlay share exact 0..100 coordinates */}
                    <div
                        ref={innerBoxRef}
                        data-testid="digital-urban-map-canvas"
                        onClick={handleCanvasClick}
                        onPointerDown={(e) => {
                            if (followTransform) return;
                            if (e.button === 1 || (zoom > 1 && e.target === innerBoxRef.current)) {
                                e.preventDefault();
                                startDrag({
                                    kind: "pan",
                                    startClientX: e.clientX,
                                    startClientY: e.clientY,
                                    origPanX: pan.x,
                                    origPanY: pan.y,
                                });
                            } else if (mode === "edit" && editTool === "select" && e.target === innerBoxRef.current) {
                                setSelectedZoneId(null);
                                setSelectedCpId(null);
                            }
                        }}
                        style={{
                            position: "relative",
                            width: "100%",
                            maxWidth: 980,
                            aspectRatio: String(aspectRatio),
                            transform: followTransform
                                ? `translate(${followTransform.x}px, ${followTransform.y}px) scale(${followTransform.zoom})`
                                : `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                            transition: replayMode && followTransform ? "transform 120ms linear" : undefined,
                            transformOrigin: "center center",
                            borderRadius: 8,
                            overflow: "hidden",
                            background: "#ffffff",
                            border: "1px solid #cbd5e1",
                            userSelect: "none",
                            touchAction: isDragging
                                ? "none"
                                : editTool === "select" && zoom === 1
                                  ? "pan-y"
                                  : "none",
                            cursor:
                                editTool === "draw_polygon" || editTool === "point_prompt" || editTool === "place_checkpoint" || editTool === "place_asset"
                                    ? "crosshair"
                                    : "default",
                        }}
                    >
                        {/* Layer 1: Optional 2D Image OR Blueprint Grid */}
                        {resolvedImageUrl && !imgError ? (
                            <img
                                src={resolvedImageUrl}
                                alt="Bản đồ Số Khu đô thị"
                                onError={() => setFailedImageUrl(resolvedImageUrl)}
                                style={{
                                    position: "absolute",
                                    inset: 0,
                                    width: "100%",
                                    height: "100%",
                                    display: "block",
                                    pointerEvents: "none",
                                }}
                            />
                        ) : null}

                        {/* Layer 1b: 2.5D Procedural World Terrain (hidden automatically when user uploaded a real map image) */}
                        <UrbanWorldTerrainSvg
                            scene={compiledWorldScene}
                            zones={zones}
                            hasBgImage={Boolean(resolvedImageUrl && !imgError)}
                            clockHour={effectiveClockHour}
                            showAmbience={effectiveShowAmbience}
                            worldEvents={worldEvents}
                            mode={mode}
                        />

                        {/* Layer 1c: Soft Day/Night Ambient Lighting in Live / Replay mode */}
                        {mode === "live" && ambienceOverlayColor !== "transparent" && (
                            <div
                                data-testid="map-day-night-overlay"
                                style={{
                                    position: "absolute",
                                    inset: 0,
                                    background: ambienceOverlayColor,
                                    transition: "background 400ms ease",
                                    pointerEvents: "none",
                                    zIndex: 1,
                                }}
                            />
                        )}

                        {/* Layer 2: SVG ViewBox [0..100] x [0..100] */}
                        <svg
                            viewBox="0 0 100 100"
                            preserveAspectRatio="none"
                            style={{
                                position: "absolute",
                                inset: 0,
                                width: "100%",
                                height: "100%",
                                overflow: "visible",
                            }}
                        >
                            <defs>
                                <pattern id="urbanGrid10" width="10" height="10" patternUnits="userSpaceOnUse">
                                    <path
                                        d="M 10 0 L 0 0 0 10"
                                        fill="none"
                                        stroke={resolvedImageUrl && !imgError ? "rgba(15,23,42,0.08)" : "rgba(148,163,184,0.22)"}
                                        strokeWidth="0.2"
                                    />
                                </pattern>
                                <style>{`
                                    @keyframes urbanPulseRed {
                                        0%, 100% { stroke-opacity: 0.95; stroke-width: 0.7; }
                                        50% { stroke-opacity: 0.35; stroke-width: 1.3; }
                                    }
                                    @keyframes mulberryWalkBob {
                                        0%, 100% { transform: translateY(0px); }
                                        50% { transform: translateY(-2px); }
                                    }
                                    @keyframes mulberryLegStrideL {
                                        0%, 100% { transform: rotate(-14deg); }
                                        50% { transform: rotate(14deg); }
                                    }
                                    @keyframes mulberryLegStrideR {
                                        0%, 100% { transform: rotate(14deg); }
                                        50% { transform: rotate(-14deg); }
                                    }
                                    @keyframes mulberryWhisperRipple {
                                        0% { transform: scale(0.95); opacity: 0.9; }
                                        100% { transform: scale(1.75); opacity: 0; }
                                    }
                                    @keyframes mulberryReflectionPulse {
                                        0%, 100% { filter: drop-shadow(0 0 2px rgba(147, 51, 234, 0.55)); }
                                        50% { filter: drop-shadow(0 0 6px rgba(147, 51, 234, 0.9)); }
                                    }
                                    .urban-poly-incident {
                                        animation: urbanPulseRed 1.4s ease-in-out infinite;
                                    }
                                    .mulberry-walk-bob {
                                        animation: mulberryWalkBob 420ms ease-in-out infinite;
                                    }
                                    .mulberry-leg-left {
                                        animation: mulberryLegStrideL 360ms ease-in-out infinite;
                                    }
                                    .mulberry-leg-right {
                                        animation: mulberryLegStrideR 360ms ease-in-out infinite;
                                    }
                                    .mulberry-whisper-ripple {
                                        animation: mulberryWhisperRipple 1.6s ease-out infinite;
                                    }
                                    .mulberry-reflection-pulse {
                                        animation: mulberryReflectionPulse 1.8s ease-in-out infinite;
                                    }
                                `}</style>
                            </defs>

                            {(mode === "edit" || Boolean(resolvedImageUrl && !imgError)) && (
                                <rect x="0" y="0" width="100" height="100" fill="url(#urbanGrid10)" style={{ pointerEvents: "none" }} />
                            )}

                            {/* Existing Zone Polygons (interactive hitboxes; translucent in 2.5D Live mode unless hazard/selected) */}
                            {zones.map((z, idx) => {
                                const pts =
                                    z.id && localPolygons[z.id]
                                        ? localPolygons[z.id]
                                        : z.polygon_points || null;
                                if (!pts || pts.length < 3) return null;
                                const pointsAttr = pts.map((p) => `${p[0]},${p[1]}`).join(" ");
                                const color = z.fill_color || ZONE_COLORS[idx % ZONE_COLORS.length];
                                const isSelected = mode === "edit" && selectedZoneId === z.id;
                                const openInc = "open_incidents" in z ? z.open_incidents.length : 0;
                                const zoneHz = mode === "live" ? worldEvents?.zone_hazards?.[z.zone_key] : undefined;
                                const hazardLvl = Number(zoneHz?.hazard_level || 0);
                                const isBlockedZone = Boolean(zoneHz?.block_zone || worldEvents?.blocked_zones?.includes(z.zone_key));
                                const hasInc = mode === "live" && (openInc > 0 || hazardLvl > 0);
                                const hasBg = Boolean(resolvedImageUrl && !imgError);
                                const polyFill = hazardLvl > 0 ? (isBlockedZone ? "#dc2626" : "#ea580c") : color;
                                const polyOpacity = hazardLvl > 0
                                    ? Math.min(0.42, 0.18 + hazardLvl * 0.22)
                                    : hasInc
                                      ? 0.20
                                      : isSelected
                                        ? 0.26
                                        : mode === "edit"
                                          ? hasBg
                                            ? 0.16
                                            : 0.12
                                          : hasBg
                                            ? 0.14
                                            : 0.02;
                                return (
                                    <polygon
                                        key={z.id || z.zone_key}
                                        data-testid={`zone-polygon-${z.zone_key}`}
                                        points={pointsAttr}
                                        fill={polyFill}
                                        fillOpacity={polyOpacity}
                                        stroke={isBlockedZone ? "#dc2626" : hazardLvl > 0 ? "#ea580c" : hasInc ? "#ff4d4f" : isSelected ? "#1d4ed8" : color}
                                        strokeOpacity={mode === "edit" || hasInc || isSelected || hasBg ? 0.92 : 0.28}
                                        strokeWidth={isBlockedZone || hazardLvl > 0 || isSelected ? 0.8 : mode === "edit" ? 0.45 : 0.22}
                                        className={hasInc ? "urban-poly-incident" : undefined}
                                        style={{
                                            cursor: mode === "edit" && editTool === "select" ? "move" : "pointer",
                                            touchAction: mode === "edit" && editTool === "select" ? "none" : "auto",
                                        }}
                                        onClick={(e) => {
                                            if (didMoveRef.current) {
                                                didMoveRef.current = false;
                                                return;
                                            }
                                            if (mode === "edit" && editTool === "select" && z.id) {
                                                e.stopPropagation();
                                                setSelectedZoneId(z.id);
                                                setSelectedCpId(null);
                                            } else if (mode === "live" && isMobile && "agents_here" in z) {
                                                e.stopPropagation();
                                                setLiveMobileZone(z);
                                            }
                                        }}
                                        onDoubleClick={(e) => {
                                            if (mode === "edit" && onEditZoneDetails) {
                                                e.stopPropagation();
                                                onEditZoneDetails(toZoneTopologyCard(z));
                                            }
                                        }}
                                        onPointerDown={(e) => {
                                            if (mode !== "edit" || editTool !== "select" || !z.id || e.button !== 0) return;
                                            e.preventDefault();
                                            e.stopPropagation();
                                            const [sx, sy] = clientPointToPct(e.clientX, e.clientY);
                                            setSelectedZoneId(z.id);
                                            setSelectedCpId(null);
                                            startDrag({
                                                kind: "polygon",
                                                zoneId: z.id,
                                                startX: sx,
                                                startY: sy,
                                                origPoints: pts.map((p) => [p[0], p[1]] as PolygonPoint),
                                            });
                                        }}
                                    />
                                );
                            })}

                            {/* Selected Polygon Bounding Box Guide in Edit Mode */}
                            {mode === "edit" && editTool === "select" && selectedZoneBBox && (
                                <rect
                                    x={selectedZoneBBox.minX}
                                    y={selectedZoneBBox.minY}
                                    width={Math.max(0.5, selectedZoneBBox.maxX - selectedZoneBBox.minX)}
                                    height={Math.max(0.5, selectedZoneBBox.maxY - selectedZoneBBox.minY)}
                                    fill="none"
                                    stroke="#1d4ed8"
                                    strokeWidth={0.35}
                                    strokeDasharray="1.0,0.8"
                                    style={{ pointerEvents: "none" }}
                                />
                            )}

                            {/* AI Full Map Draft Preview Polygons */}
                            {aiMapDraft?.zones.map((dz) => (
                                <polygon
                                    key={`draft-${dz.zone_key}`}
                                    points={dz.polygon_points.map((p) => `${p[0]},${p[1]}`).join(" ")}
                                    fill={dz.fill_color || "#722ed1"}
                                    fillOpacity={0.22}
                                    stroke="#722ed1"
                                    strokeWidth={0.6}
                                    strokeDasharray="1.5,1.0"
                                    style={{ pointerEvents: "none" }}
                                />
                            ))}

                            {/* In-progress Drawing Polygon */}
                            {drawingPts.length >= 2 && (
                                <polyline
                                    points={drawingPts.map((p) => `${p[0]},${p[1]}`).join(" ")}
                                    fill={drawingPts.length >= 3 ? "rgba(22, 119, 255, 0.18)" : "none"}
                                    stroke="#1677ff"
                                    strokeWidth={0.65}
                                    strokeDasharray="1.2,0.8"
                                    style={{ pointerEvents: "none" }}
                                />
                            )}
                            {drawingPts.map((pt, i) => (
                                <circle
                                    key={`draw-pt-${i}`}
                                    cx={pt[0]}
                                    cy={pt[1]}
                                    r={1.1}
                                    fill="#1677ff"
                                    stroke="#ffffff"
                                    strokeWidth={0.35}
                                    style={{ pointerEvents: "none" }}
                                />
                            ))}

                            {/* Live Movement Trails (Corridor-Routed) & Focused Active Walk Path */}
                            {mode === "live" &&
                                positionedAgents.map(({ agent, inTransit }) => {
                                    const isFocusedAgent = effectiveSelectedAgentId === agent.agent_id || followAgentId === agent.agent_id;
                                    const rawTrail = agent.recent_trail || [];
                                    const showFullTrail = effectiveShowTrails && rawTrail.length >= 2;
                                    const activePoly = agent.active_segment?.polyline;
                                    const showActiveWalk =
                                        (effectiveShowTrails || isFocusedAgent) &&
                                        inTransit &&
                                        Array.isArray(activePoly) &&
                                        activePoly.length >= 2;
                                    if (!showFullTrail && !showActiveWalk) return null;

                                    const routedTrailPts = showFullTrail
                                        ? rawTrail.flatMap((t, idx) => {
                                              const pt: PolygonPoint = [t.x_pct, t.y_pct];
                                              if (idx === 0) return [pt];
                                              const prevPt: PolygonPoint = [rawTrail[idx - 1].x_pct, rawTrail[idx - 1].y_pct];
                                              return routePolylineThroughCorridors([prevPt, pt], compiledWorldScene).slice(1);
                                          })
                                        : [];

                                    const routedActivePoly = showActiveWalk
                                        ? routePolylineThroughCorridors(activePoly!, compiledWorldScene)
                                        : [];

                                    const strokeCol = agent.group_type === "BQL" ? "#2563eb" : "#7c3aed";
                                    return (
                                        <g key={`trail-${agent.agent_id}`} style={{ pointerEvents: "none" }}>
                                            {showFullTrail && routedTrailPts.length >= 2 && (
                                                <polyline
                                                    points={routedTrailPts.map((pt) => `${pt[0]},${pt[1]}`).join(" ")}
                                                    fill="none"
                                                    stroke={strokeCol}
                                                    strokeWidth={isFocusedAgent ? 0.55 : 0.35}
                                                    strokeOpacity={isFocusedAgent ? 0.58 : 0.28}
                                                    strokeDasharray="1.1,0.9"
                                                />
                                            )}
                                            {showActiveWalk && routedActivePoly.length >= 2 && (
                                                <polyline
                                                    points={routedActivePoly.map((pt) => `${pt[0]},${pt[1]}`).join(" ")}
                                                    fill="none"
                                                    stroke="#f59e0b"
                                                    strokeWidth={0.62}
                                                    strokeOpacity={0.78}
                                                    strokeDasharray="1.4,0.8"
                                                />
                                            )}
                                        </g>
                                    );
                                })}

                            {/* Dashed Replay COMM / Incident Bezier Arcs (Screen-Space Clamped & Aspect-Corrected) */}
                            {mode === "live" &&
                                showCommArcs &&
                                prioritizeCommArcs(replayCommArcs, effectiveSelectedAgentId).map((arc) => {
                                    const mx = (arc.fromX + arc.toX) / 2;
                                    const my = (arc.fromY + arc.toY) / 2;
                                    const dx = arc.toX - arc.fromX;
                                    const dy = arc.toY - arc.fromY;
                                    const len = Math.max(0.5, Math.hypot(dx, dy));
                                    const offset = Math.min(10, len * 0.2);
                                    const cx = mx - (dy / len) * offset;
                                    const cy = my + (dx / len) * offset;
                                    const isRelated =
                                        effectiveSelectedAgentId === arc.fromAgentId ||
                                        effectiveSelectedAgentId === arc.toAgentId;
                                    const m = computeCommArcScreenMetrics(effectiveZoom, {
                                        isHighlighted: isRelated,
                                        timeSec: commAnimSec,
                                    });
                                    const palette = resolveCommArcPalette(arc.stream);
                                    const t = computeCommArcPulsePhase(commAnimSec, arc.seq);
                                    const dotX = (1 - t) * (1 - t) * arc.fromX + 2 * (1 - t) * t * cx + t * t * arc.toX;
                                    const dotY = (1 - t) * (1 - t) * arc.fromY + 2 * (1 - t) * t * cy + t * t * arc.toY;
                                    const rxVb = (m.beadRadiusPx * 100) / Math.max(120, svgBoxW * effectiveZoom);
                                    const ryVb = (m.beadRadiusPx * 100) / Math.max(120, svgBoxH * effectiveZoom);
                                    return (
                                        <g key={`comm-arc-${arc.seq}`} style={{ pointerEvents: "none" }}>
                                            <path
                                                d={`M ${arc.fromX} ${arc.fromY} Q ${cx} ${cy} ${arc.toX} ${arc.toY}`}
                                                fill="none"
                                                vectorEffect="non-scaling-stroke"
                                                stroke={palette.lineColor}
                                                strokeWidth={m.lineWidthPx / effectiveZoom}
                                                strokeOpacity={m.opacity}
                                                strokeLinecap="round"
                                                strokeDasharray={`${(m.dashPx * commVbPerScreenPx).toFixed(3)} ${(m.gapPx * commVbPerScreenPx).toFixed(3)}`}
                                                strokeDashoffset={(m.dashOffsetPx * commVbPerScreenPx).toFixed(3)}
                                            />
                                            <ellipse
                                                cx={dotX}
                                                cy={dotY}
                                                rx={rxVb}
                                                ry={ryVb}
                                                fill={palette.beadColor}
                                                stroke={palette.beadHaloColor}
                                                strokeWidth={m.beadStrokePx / effectiveZoom}
                                                vectorEffect="non-scaling-stroke"
                                            />
                                        </g>
                                    );
                                })}
                        </svg>

                        {/* Layer 3: HTML Overlay — Edit Handles, Corner Resize, Zone Labels, Floating Actions, Checkpoints & Live Avatars */}
                        <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>
                            {/* Zone Labels */}
                            {effectiveShowZoneLabels &&
                                zones.map((z) => {
                                    const center = zoneCenterMap.get(z.zone_key) || [50, 50];
                                    const polyPts = z.id && localPolygons[z.id] ? localPolygons[z.id] : z.polygon_points;
                                    const hasLiveBox = mode === "live" && Array.isArray(polyPts) && polyPts.length >= 3;
                                    const liveBox = hasLiveBox ? computePolygonBBox(polyPts as PolygonPoint[]) : null;
                                    const labelLeft = liveBox ? clampPct(liveBox.minX + 1.0, 1, 88) : center[0];
                                    const labelTop = liveBox ? clampPct(liveBox.minY + 0.7, 0.5, 90) : center[1];
                                    const openCnt = "open_incidents" in z ? z.open_incidents.length : 0;
                                    const pCount = personaCountByZone.get(z.zone_key) || 0;
                                    const angleCnt = z.stamp_image_url
                                        ? Math.max(1, Object.keys(z.stamp_angle_urls || {}).length || 1)
                                        : 0;
                                    const zoneHz = mode === "live" ? worldEvents?.zone_hazards?.[z.zone_key] : undefined;
                                    const hzLvl = Number(zoneHz?.hazard_level || 0);
                                    const zBlocked = Boolean(zoneHz?.block_zone || worldEvents?.blocked_zones?.includes(z.zone_key));
                                    return (
                                        <div
                                            key={`zlabel-${z.zone_key}`}
                                            data-testid={`zone-label-${z.zone_key}`}
                                            style={{
                                                position: "absolute",
                                                left: `${labelLeft}%`,
                                                top: `${labelTop}%`,
                                                transform: liveBox ? "none" : "translate(-50%, -50%)",
                                                background: hzLvl > 0 ? "rgba(254,242,242,0.95)" : "rgba(255,255,255,0.9)",
                                                border: hzLvl > 0 || openCnt > 0 ? "1px solid #ff4d4f" : "1px solid rgba(148,163,184,0.6)",
                                                borderRadius: 6,
                                                padding: "1px 6px",
                                                fontSize: isMobile ? 10 : 11,
                                                fontWeight: 600,
                                                color: hzLvl > 0 ? "#991b1b" : "#0f172a",
                                                whiteSpace: "nowrap",
                                                maxWidth: 230,
                                                overflow: "hidden",
                                                textOverflow: "ellipsis",
                                                boxShadow: "0 1px 3px rgba(0,0,0,0.08)",
                                                pointerEvents: "none",
                                                zIndex: 17,
                                                display: "inline-flex",
                                                alignItems: "center",
                                                gap: 4,
                                            }}
                                        >
                                            <span>
                                                {hzLvl > 0 ? (zBlocked ? "🚫 " : "⚠️ ") : ""}
                                                {z.name}
                                                {hzLvl > 0 ? ` · ${Math.round(hzLvl * 100)}%` : ""}
                                                {mode === "edit" && pCount > 0 ? ` · 👤${pCount}` : ""}
                                                {openCnt > 0 ? ` (${openCnt})` : ""}
                                            </span>
                                            {mode === "edit" && z.stamp_image_url && (
                                                <span
                                                    data-testid={`zone-stamp-badge-${z.zone_key}`}
                                                    style={{
                                                        fontSize: 9.5,
                                                        fontWeight: 700,
                                                        padding: "0 4px",
                                                        borderRadius: 4,
                                                        background: angleCnt >= 4 ? "#dcfce7" : "#dbeafe",
                                                        color: angleCnt >= 4 ? "#15803d" : "#1d4ed8",
                                                    }}
                                                >
                                                    {angleCnt >= 4
                                                        ? "✨4 góc"
                                                        : z.stamp_source === "preset"
                                                          ? "✨Mẫu"
                                                          : "✨AI"}
                                                </span>
                                            )}
                                            {mode === "edit" && z.model_3d_source && (
                                                <span
                                                    data-testid={`zone-3d-badge-${z.zone_key}`}
                                                    style={{
                                                        fontSize: 9.5,
                                                        fontWeight: 700,
                                                        padding: "0 4px",
                                                        borderRadius: 4,
                                                        background: "#ede9fe",
                                                        color: "#6d28d9",
                                                    }}
                                                >
                                                    {z.model_3d_source === "glb_upload"
                                                        ? "🧊GLB"
                                                        : z.model_3d_source === "stamp_billboard"
                                                          ? "🧊4-View"
                                                          : "🧊3D"}
                                                </span>
                                            )}
                                        </div>
                                    );
                                })}

                            {/* Selected Polygon 4 Corner Bounding-Box Resize Handles */}
                            {mode === "edit" &&
                                editTool === "select" &&
                                selectedZoneId &&
                                selectedZoneBBox &&
                                selectedZonePts && (
                                    <CornerResizeHandlesOverlay
                                        zoneId={selectedZoneId}
                                        bbox={selectedZoneBBox}
                                        pts={selectedZonePts}
                                        onStartResize={startDrag}
                                    />
                                )}

                            {/* Selected Polygon Vertex & Midpoint Drag Handles in Edit Mode */}
                            {mode === "edit" &&
                                editTool === "select" &&
                                selectedZoneId &&
                                localPolygons[selectedZoneId]?.map((pt, vIdx, arr) => {
                                    const nextPt = arr[(vIdx + 1) % arr.length];
                                    const midX = (pt[0] + nextPt[0]) / 2;
                                    const midY = (pt[1] + nextPt[1]) / 2;
                                    return (
                                        <React.Fragment key={`handle-${selectedZoneId}-${vIdx}`}>
                                            {/* Vertex handle (>=32px hitbox, touch-action: none) */}
                                            <div
                                                data-testid={`vertex-handle-${vIdx}`}
                                                onPointerDown={(e) => {
                                                    if (e.button !== 0) return;
                                                    e.preventDefault();
                                                    e.stopPropagation();
                                                    startDrag({
                                                        kind: "vertex",
                                                        zoneId: selectedZoneId,
                                                        vertexIdx: vIdx,
                                                    });
                                                }}
                                                onContextMenu={(e) => {
                                                    e.preventDefault();
                                                    e.stopPropagation();
                                                    handleDeleteVertex(selectedZoneId, vIdx);
                                                }}
                                                title={`Đỉnh #${vIdx + 1} (kéo để sửa; chuột phải xóa đỉnh)`}
                                                style={{
                                                    position: "absolute",
                                                    left: `${pt[0]}%`,
                                                    top: `${pt[1]}%`,
                                                    width: 32,
                                                    height: 32,
                                                    transform: "translate(-50%, -50%)",
                                                    display: "flex",
                                                    alignItems: "center",
                                                    justifyContent: "center",
                                                    cursor: "grab",
                                                    touchAction: "none",
                                                    pointerEvents: "auto",
                                                    zIndex: 18,
                                                }}
                                            >
                                                <div
                                                    style={{
                                                        width: 12,
                                                        height: 12,
                                                        borderRadius: "50%",
                                                        background: "#1677ff",
                                                        border: "2px solid #ffffff",
                                                        boxShadow: "0 1px 4px rgba(0,0,0,0.35)",
                                                    }}
                                                />
                                            </div>
                                            {/* Midpoint insert handle */}
                                            <div
                                                onClick={(e) => {
                                                    e.stopPropagation();
                                                    handleInsertMidpoint(selectedZoneId, vIdx);
                                                }}
                                                title="Bấm để thêm đỉnh mới giữa cạnh này"
                                                style={{
                                                    position: "absolute",
                                                    left: `${midX}%`,
                                                    top: `${midY}%`,
                                                    width: 24,
                                                    height: 24,
                                                    transform: "translate(-50%, -50%)",
                                                    display: "flex",
                                                    alignItems: "center",
                                                    justifyContent: "center",
                                                    cursor: "copy",
                                                    pointerEvents: "auto",
                                                    zIndex: 16,
                                                }}
                                            >
                                                <div
                                                    style={{
                                                        width: 8,
                                                        height: 8,
                                                        borderRadius: "50%",
                                                        background: "#ffffff",
                                                        border: "1.5px solid #1677ff",
                                                    }}
                                                />
                                            </div>
                                        </React.Fragment>
                                    );
                                })}

                            {/* Physical Assets & Vehicle Fleet Markers (Phase 1 WI-03) */}
                            {(() => {
                                const displayAssets: UrbanSimPlacedAsset[] =
                                    placedAssets.length > 0
                                        ? placedAssets
                                        : Object.values(livePhysicalAssets?.assets || {}).map((a) => ({
                                              id: a.asset_code,
                                              project_id: projectId,
                                              asset_code: a.asset_code,
                                              asset_key: a.asset_key,
                                              name: a.name,
                                              category: (a.category || "portable_tool") as UrbanSimPlacedAsset["category"],
                                              icon_emoji: a.icon_emoji || "📦",
                                              zone_key: a.zone_key,
                                              x_pct: a.x_pct,
                                              y_pct: a.y_pct,
                                              floor: a.floor,
                                              status: a.status,
                                              durability: a.durability,
                                              queue_capacity: a.queue_capacity || 0,
                                              holder_agent_id: a.holder_agent_id ?? null,
                                              properties: {},
                                          }));
                                const displayVehicles: UrbanSimVehicle[] =
                                    vehicles.length > 0
                                        ? vehicles
                                        : Object.values(livePhysicalAssets?.vehicles || {}).map((v) => ({
                                              id: v.vehicle_code,
                                              project_id: projectId,
                                              vehicle_code: v.vehicle_code,
                                              asset_key: v.vehicle_type,
                                              name: v.name,
                                              vehicle_type: (v.vehicle_type || "service_ev") as VehicleType,
                                              icon_emoji: v.icon_emoji || "🚗",
                                              zone_key: v.zone_key,
                                              x_pct: v.x_pct,
                                              y_pct: v.y_pct,
                                              floor: v.floor,
                                              speed_mps: v.speed_mps,
                                              capacity: 2,
                                              fuel_or_battery_pct: v.fuel_or_battery_pct,
                                              status: v.status,
                                              driver_agent_id: v.driver_agent_id ?? null,
                                              properties: {},
                                          }));
                                if (displayAssets.length === 0 && displayVehicles.length === 0) return null;
                                return (
                                <>
                                    {displayAssets.map((ast) => {
                                        const liveAst = livePhysicalAssets?.assets?.[ast.asset_code];
                                        const effStatus = String(liveAst?.status || ast.status || "AVAILABLE").toUpperCase();
                                        const queueLen = Array.isArray(liveAst?.queue) ? liveAst.queue.length : 0;
                                        const dotColor =
                                            effStatus === "BROKEN"
                                                ? "#ef4444"
                                                : effStatus === "CHECKED_OUT" || effStatus === "DEPLOYED" || effStatus === "IN_USE"
                                                  ? "#f59e0b"
                                                  : "#10b981";
                                        return (
                                            <Popover
                                                key={`asset-${ast.id}`}
                                                trigger="click"
                                                title={
                                                    <Space size={6}>
                                                        <span>{ast.icon_emoji}</span>
                                                        <span>{ast.name}</span>
                                                    </Space>
                                                }
                                                content={
                                                    <Space direction="vertical" size={4} style={{ fontSize: 12, maxWidth: 240 }}>
                                                        <div>
                                                            <Tag>{ast.asset_code}</Tag>
                                                            <Tag color={dotColor}>{effStatus}</Tag>
                                                        </div>
                                                        <div>Khu vực: {ast.zone_key} · Tầng {ast.floor}</div>
                                                        {ast.queue_capacity > 0 && (
                                                            <div>Hàng đợi: {queueLen}/{ast.queue_capacity}</div>
                                                        )}
                                                        {liveAst?.holder_agent_id != null && (
                                                            <div>Đang cầm bởi: Agent #{liveAst.holder_agent_id}</div>
                                                        )}
                                                        {mode === "edit" && (
                                                            <Popconfirm
                                                                title={`Xóa "${ast.name}"?`}
                                                                okText="Xóa"
                                                                cancelText="Hủy"
                                                                onConfirm={() => {
                                                                    void urbanSimApi
                                                                        .deleteProjectAsset(projectId, ast.id)
                                                                        .then(() => {
                                                                            message.success(`Đã xóa "${ast.name}".`);
                                                                            onAssetsChanged?.();
                                                                        })
                                                                        .catch((err) =>
                                                                            message.error(
                                                                                err instanceof Error ? err.message : "Xóa thất bại"
                                                                            )
                                                                        );
                                                                }}
                                                            >
                                                                <Button size="small" danger icon={<DeleteOutlined />}>
                                                                    Xóa vật thể
                                                                </Button>
                                                            </Popconfirm>
                                                        )}
                                                    </Space>
                                                }
                                            >
                                                <div
                                                    data-testid={`physical-asset-${ast.asset_code}`}
                                                    onClick={(e) => e.stopPropagation()}
                                                    style={{
                                                        position: "absolute",
                                                        left: `${ast.x_pct}%`,
                                                        top: `${ast.y_pct}%`,
                                                        transform: "translate(-50%, -50%)",
                                                        zIndex: 13,
                                                        cursor: "pointer",
                                                        pointerEvents: "auto",
                                                    }}
                                                    title={`${ast.name} (${effStatus})`}
                                                >
                                                    <div
                                                        style={{
                                                            display: "inline-flex",
                                                            alignItems: "center",
                                                            gap: 2,
                                                            padding: "1px 5px",
                                                            borderRadius: 10,
                                                            background: "rgba(255,255,255,0.92)",
                                                            border: `1.5px solid ${dotColor}`,
                                                            boxShadow: "0 1px 4px rgba(15,23,42,0.18)",
                                                            fontSize: 12,
                                                            lineHeight: 1.2,
                                                        }}
                                                    >
                                                        <span>{ast.icon_emoji}</span>
                                                        <span
                                                            style={{
                                                                width: 6,
                                                                height: 6,
                                                                borderRadius: "50%",
                                                                background: dotColor,
                                                                display: "inline-block",
                                                            }}
                                                        />
                                                        {queueLen > 0 && (
                                                            <span style={{ fontSize: 10, fontWeight: 700, color: "#b45309" }}>
                                                                Q:{queueLen}
                                                            </span>
                                                        )}
                                                    </div>
                                                </div>
                                            </Popover>
                                        );
                                    })}
                                    {displayVehicles.map((veh) => {
                                        const liveVeh = livePhysicalAssets?.vehicles?.[veh.vehicle_code];
                                        const effStatus = String(liveVeh?.status || veh.status || "PARKED").toUpperCase();
                                        const dotColor =
                                            effStatus === "BROKEN"
                                                ? "#ef4444"
                                                : effStatus === "IN_USE"
                                                  ? "#f59e0b"
                                                  : "#0ea5e9";
                                        return (
                                            <Popover
                                                key={`veh-${veh.id}`}
                                                trigger="click"
                                                title={
                                                    <Space size={6}>
                                                        <span>{veh.icon_emoji}</span>
                                                        <span>{veh.name}</span>
                                                    </Space>
                                                }
                                                content={
                                                    <Space direction="vertical" size={4} style={{ fontSize: 12, maxWidth: 240 }}>
                                                        <div>
                                                            <Tag>{veh.vehicle_code}</Tag>
                                                            <Tag color={dotColor}>{effStatus}</Tag>
                                                        </div>
                                                        <div>
                                                            Loại: {veh.vehicle_type} · {veh.speed_mps} m/s
                                                        </div>
                                                        <div>Khu vực: {veh.zone_key} · Tầng {veh.floor}</div>
                                                        <div>Pin/Nhiên liệu: {Math.round(liveVeh?.fuel_or_battery_pct ?? veh.fuel_or_battery_pct)}%</div>
                                                        {mode === "edit" && (
                                                            <Popconfirm
                                                                title={`Xóa phương tiện "${veh.name}"?`}
                                                                okText="Xóa"
                                                                cancelText="Hủy"
                                                                onConfirm={() => {
                                                                    void urbanSimApi
                                                                        .deleteProjectVehicle(projectId, veh.id)
                                                                        .then(() => {
                                                                            message.success(`Đã xóa "${veh.name}".`);
                                                                            onAssetsChanged?.();
                                                                        })
                                                                        .catch((err) =>
                                                                            message.error(
                                                                                err instanceof Error ? err.message : "Xóa thất bại"
                                                                            )
                                                                        );
                                                                }}
                                                            >
                                                                <Button size="small" danger icon={<DeleteOutlined />}>
                                                                    Xóa phương tiện
                                                                </Button>
                                                            </Popconfirm>
                                                        )}
                                                    </Space>
                                                }
                                            >
                                                <div
                                                    data-testid={`physical-vehicle-${veh.vehicle_code}`}
                                                    onClick={(e) => e.stopPropagation()}
                                                    style={{
                                                        position: "absolute",
                                                        left: `${veh.x_pct}%`,
                                                        top: `${veh.y_pct}%`,
                                                        transform: "translate(-50%, -50%)",
                                                        zIndex: 13,
                                                        cursor: "pointer",
                                                        pointerEvents: "auto",
                                                    }}
                                                    title={`${veh.name} (${veh.speed_mps} m/s · ${effStatus})`}
                                                >
                                                    <div
                                                        style={{
                                                            display: "inline-flex",
                                                            alignItems: "center",
                                                            gap: 2,
                                                            padding: "1px 6px",
                                                            borderRadius: 10,
                                                            background: "rgba(240,253,244,0.95)",
                                                            border: `1.5px solid ${dotColor}`,
                                                            boxShadow: "0 1px 4px rgba(15,23,42,0.2)",
                                                            fontSize: 13,
                                                            lineHeight: 1.2,
                                                        }}
                                                    >
                                                        <span>{veh.icon_emoji}</span>
                                                    </div>
                                                </div>
                                            </Popover>
                                        );
                                    })}
                                </>
                                );
                            })()}

                            {/* Checkpoints / Pins */}
                            {(mode === "edit" || effectiveShowCheckpoints) &&
                                checkpoints.map((cp) => {
                                    const coords = localCpCoords[cp.id] || [cp.x_pct, cp.y_pct];
                                    const agentsCount = cp.agents_here?.length || 0;
                                    const isCpSel = mode === "edit" && selectedCpId === cp.id;
                                    const cpZoneKey = liveCheckpointZoneKey(cp);
                                    const isCpClosed =
                                        mode === "live" &&
                                        Boolean(worldEvents?.closed_checkpoints?.includes(cp.checkpoint_key));

                                    const pinButton = (
                                        <div
                                            data-testid={`checkpoint-pin-${cp.checkpoint_key}`}
                                            draggable={false}
                                            onPointerDown={(e) => {
                                                if (mode !== "edit" || editTool !== "select" || e.button !== 0) return;
                                                e.preventDefault();
                                                e.stopPropagation();
                                                setSelectedCpId(cp.id);
                                                setSelectedZoneId(null);
                                                startDrag({ kind: "checkpoint", cpId: cp.id });
                                            }}
                                            onClick={(e) => {
                                                if (didMoveRef.current) {
                                                    didMoveRef.current = false;
                                                    return;
                                                }
                                                if (mode === "edit") {
                                                    e.stopPropagation();
                                                    setSelectedCpId(cp.id);
                                                    setSelectedZoneId(null);
                                                } else if (isMobile) {
                                                    e.stopPropagation();
                                                    setLiveMobileCp(cp);
                                                } else {
                                                    e.stopPropagation();
                                                    setLiveDesktopCpId((prev) => (prev === cp.id ? null : cp.id));
                                                }
                                            }}
                                            onDoubleClick={(e) => {
                                                if (mode === "edit") {
                                                    e.stopPropagation();
                                                    openCpModal(cp);
                                                }
                                            }}
                                            style={{
                                                position: "absolute",
                                                left: `${coords[0]}%`,
                                                top: `${coords[1]}%`,
                                                minWidth: 32,
                                                minHeight: 32,
                                                transform: "translate(-50%, -50%)",
                                                display: "flex",
                                                alignItems: "center",
                                                justifyContent: "center",
                                                cursor: mode === "edit" ? "grab" : "pointer",
                                                touchAction: mode === "edit" ? "none" : "auto",
                                                pointerEvents: "auto",
                                                zIndex: isCpSel ? 22 : 14,
                                            }}
                                        >
                                            <Badge count={agentsCount > 0 ? agentsCount : 0} size="small" offset={[-2, 2]}>
                                                <div
                                                    title={cp.name}
                                                    style={{
                                                        display: "inline-flex",
                                                        alignItems: "center",
                                                        gap: 3,
                                                        padding:
                                                            mode === "live" && !isCpClosed && zoom < 1.35
                                                                ? "2px 5px"
                                                                : "2px 6px",
                                                        borderRadius: 14,
                                                        background: isCpClosed
                                                            ? "#fef2f2"
                                                            : isCpSel
                                                              ? "#fff7e6"
                                                              : mode === "live"
                                                                ? "rgba(255,255,255,0.88)"
                                                                : "rgba(255,255,255,0.96)",
                                                        border: isCpClosed
                                                            ? "2px solid #dc2626"
                                                            : isCpSel
                                                              ? "2px solid #fa8c16"
                                                              : mode === "live"
                                                                ? "1px solid rgba(100,116,139,0.55)"
                                                                : "1.5px solid #475569",
                                                        boxShadow: "0 1px 4px rgba(15,23,42,0.16)",
                                                        fontSize: isMobile ? 11 : 12,
                                                        fontWeight: 600,
                                                        color: isCpClosed ? "#991b1b" : "#0f172a",
                                                    }}
                                                >
                                                    <span>{isCpClosed ? "🚫" : cp.icon_emoji || "📍"}</span>
                                                    {!isMobile && (mode === "edit" || isCpClosed || zoom >= 1.35) && (
                                                        <span style={{ maxWidth: 96, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                                            {isCpClosed ? `${cp.name} (Đóng)` : cp.name}
                                                        </span>
                                                    )}
                                                </div>
                                            </Badge>
                                        </div>
                                    );

                                    if (mode === "live" && !isMobile) {
                                        return (
                                            <Popover
                                                key={cp.id}
                                                open={liveDesktopCpId === cp.id}
                                                onOpenChange={(vis) => {
                                                    if (!vis) {
                                                        setLiveDesktopCpId((prev) => (prev === cp.id ? null : prev));
                                                    }
                                                }}
                                                trigger="click"
                                                title={
                                                    <Space>
                                                        <span>{cp.icon_emoji || "📍"}</span>
                                                        <span>{cp.name}</span>
                                                        <Tag>{cp.checkpoint_key}</Tag>
                                                    </Space>
                                                }
                                                content={
                                                    <div style={{ width: 340, maxHeight: 300, overflowY: "auto" }}>
                                                        <Space wrap size={4} style={{ marginBottom: 8 }}>
                                                            <Tag color="blue">{cpZoneKey || "Ngoài Khu vực"}</Tag>
                                                            <Tag>({coords[0].toFixed(1)}%, {coords[1].toFixed(1)}%)</Tag>
                                                        </Space>
                                                        {cp.description_md ? (
                                                            <MarkdownWithMermaid content={cp.description_md} />
                                                        ) : (
                                                            <Text type="secondary">Chưa có mô tả chi tiết cho chốt này.</Text>
                                                        )}
                                                        {cp.agents_here && cp.agents_here.length > 0 && (
                                                            <div style={{ marginTop: 8, paddingTop: 8, borderTop: "1px dashed #e2e8f0" }}>
                                                                <Text strong style={{ fontSize: 12 }}>Đang có mặt ({cp.agents_here.length}):</Text>
                                                                <div style={{ marginTop: 4 }}>
                                                                    {cp.agents_here.map((a) => (
                                                                        <Tag
                                                                            key={a.agent_id}
                                                                            color={a.group_type === "BQL" ? "blue" : "purple"}
                                                                            style={{ cursor: "pointer", marginBottom: 4 }}
                                                                            onClick={() => onOpenAgentTimeline?.(a.agent_id)}
                                                                        >
                                                                            #{a.agent_id} {a.full_name}
                                                                        </Tag>
                                                                    ))}
                                                                </div>
                                                            </div>
                                                        )}
                                                    </div>
                                                }
                                            >
                                                {pinButton}
                                            </Popover>
                                        );
                                    }
                                    return <React.Fragment key={cp.id}>{pinButton}</React.Fragment>;
                                })}

                            {/* AI Checkpoints Preview Pins */}
                            {mode === "edit" &&
                                aiCpDrafts
                                    .filter((c) => c.selected)
                                    .map((cp) => (
                                        <div
                                            key={`draft-cp-${cp.checkpoint_key}`}
                                            style={{
                                                position: "absolute",
                                                left: `${cp.x_pct}%`,
                                                top: `${cp.y_pct}%`,
                                                transform: "translate(-50%, -50%)",
                                                padding: "2px 6px",
                                                borderRadius: 12,
                                                background: "#f9f0ff",
                                                border: "1.5px dashed #722ed1",
                                                fontSize: 11,
                                                fontWeight: 600,
                                                pointerEvents: "none",
                                                zIndex: 21,
                                            }}
                                        >
                                            {cp.icon_emoji} {cp.name}
                                        </div>
                                    ))}

                            {/* Live Persona Icon Avatars with Smallville Status Cues & Smooth Walk Transition */}
                            {mode === "live" &&
                                positionedAgents.map(({ agent, renderX, renderY, inTransit, facingLeft }) => {
                                    const mv = MOVEMENT_BADGE_META[agent.movement_status || "idle"] || MOVEMENT_BADGE_META.moving;
                                    const isBql = agent.group_type === "BQL";
                                    const hasInc = (agent.incidents_open_count || 0) > 0;
                                    const iconEmoji = resolveAgentIconFE(agent);
                                    const shortName = formatShortAgentName(agent.full_name, agent.agent_id);
                                    const lifeState = agent.life_state || agent.human_state?.life_state || "ACTIVE";
                                    const lifeBadgeEmoji =
                                        lifeState === "HOSPITALIZED"
                                            ? "🏥"
                                            : lifeState === "INCAPACITATED"
                                              ? "⚠️"
                                              : lifeState === "SICK" || lifeState === "INJURED"
                                                ? "🤒"
                                                : null;
                                    const hs = agent.human_state;
                                    const stressVal = Number(hs?.stress ?? 0);
                                    const isFocused = effectiveSelectedAgentId === agent.agent_id || followAgentId === agent.agent_id;
                                    const hasWhisper = Boolean(agent.whisper_flash);
                                    const hasDeepReflection = Boolean(agent.reflection_flash && (agent.reflection_flash.depth || 1) >= 2);
                                    const hasSayDoGap = Boolean(agent.say_do_flag);
                                    const isAttNarrowed = Boolean(agent.attention_narrowed);
                                    const isGpuActive = agent.active_llm_role === "behavior";

                                    const stressShadow =
                                        stressVal >= 0.72
                                            ? "0 0 0 3px rgba(239, 68, 68, 0.38)"
                                            : stressVal >= 0.45
                                              ? "0 0 0 2.5px rgba(245, 158, 11, 0.34)"
                                              : null;

                                    const markerElement = (
                                        <div
                                            key={lightweightRenderMode ? `agent-live-${agent.agent_id}` : undefined}
                                            data-testid={`live-agent-marker-${agent.agent_id}`}
                                            data-in-transit={inTransit ? "1" : "0"}
                                            title={
                                                lightweightRenderMode
                                                    ? `${iconEmoji} #${agent.agent_id} ${agent.full_name} (${agent.role_title}) · ${agent.current_checkpoint_name || agent.current_zone}`
                                                    : undefined
                                            }
                                            onClick={(e) => {
                                                e.stopPropagation();
                                                if (onSelectAgent) {
                                                    onSelectAgent(agent.agent_id);
                                                } else {
                                                    onOpenAgentTimeline?.(agent.agent_id);
                                                }
                                            }}
                                            style={{
                                                position: "absolute",
                                                left: `${renderX}%`,
                                                top: `${renderY}%`,
                                                transform: "translate(-50%, -50%)",
                                                transition: (lightweightRenderMode || replayMode)
                                                    ? "none"
                                                    : inTransit
                                                      ? "left 240ms linear, top 240ms linear"
                                                      : "left 650ms cubic-bezier(0.22, 1, 0.36, 1), top 650ms cubic-bezier(0.22, 1, 0.36, 1)",
                                                pointerEvents: "auto",
                                                cursor: "pointer",
                                                display: "flex",
                                                flexDirection: "column",
                                                alignItems: "center",
                                                zIndex: isFocused ? 29 : inTransit ? 25 : 20,
                                                minWidth: lightweightRenderMode ? 20 : 32,
                                                minHeight: lightweightRenderMode ? 20 : 32,
                                            }}
                                        >
                                            <div
                                                className={!lightweightRenderMode && inTransit ? "mulberry-walk-bob" : undefined}
                                                style={{
                                                    position: "relative",
                                                    display: "flex",
                                                    flexDirection: "column",
                                                    alignItems: "center",
                                                }}
                                            >
                                                {/* Whisper counterfactual ripple */}
                                                {!lightweightRenderMode && hasWhisper && (
                                                    <span
                                                        className="mulberry-whisper-ripple"
                                                        style={{
                                                            position: "absolute",
                                                            inset: -5,
                                                            borderRadius: "50%",
                                                            border: "2px solid #06b6d4",
                                                            pointerEvents: "none",
                                                        }}
                                                    />
                                                )}
                                                {/* Attention Narrowing bounded focus dashed ring */}
                                                {!lightweightRenderMode && isAttNarrowed && (
                                                    <span
                                                        style={{
                                                            position: "absolute",
                                                            inset: -3,
                                                            borderRadius: "50%",
                                                            border: "1.5px dashed #f59e0b",
                                                            pointerEvents: "none",
                                                        }}
                                                    />
                                                )}
                                                <div
                                                    data-testid={`live-agent-icon-${agent.agent_id}`}
                                                    className={!lightweightRenderMode && hasDeepReflection ? "mulberry-reflection-pulse" : undefined}
                                                    style={{
                                                        position: "relative",
                                                        display: "flex",
                                                        alignItems: "center",
                                                        justifyContent: "center",
                                                        borderRadius: "50%",
                                                        boxShadow: isFocused
                                                            ? "0 0 0 2.5px #f59e0b, 0 0 10px rgba(245, 158, 11, 0.55)"
                                                            : hasInc
                                                              ? "0 0 0 2px #ff4d4f"
                                                              : stressShadow || undefined,
                                                        opacity: lifeState === "HOSPITALIZED" || lifeState === "INCAPACITATED" ? 0.68 : 1,
                                                    }}
                                                >
                                                    <CharacterSprite2D
                                                        agent={agent}
                                                        size={lightweightRenderMode ? 22 : isMobile ? 28 : 33}
                                                        inTransit={inTransit}
                                                        facingLeft={Boolean(facingLeft)}
                                                    />
                                                    {lifeBadgeEmoji && (
                                                        <span
                                                            data-testid={`live-agent-lifestate-${agent.agent_id}`}
                                                            style={{
                                                                position: "absolute",
                                                                left: -5,
                                                                top: -4,
                                                                fontSize: 11,
                                                                lineHeight: 1,
                                                                filter: lightweightRenderMode ? undefined : "drop-shadow(0 1px 2px rgba(0,0,0,0.45))",
                                                            }}
                                                        >
                                                            {lifeBadgeEmoji}
                                                        </span>
                                                    )}
                                                    {!lightweightRenderMode && !lifeBadgeEmoji && hasSayDoGap && (
                                                        <span
                                                            title={`Lệch Nói–Làm (${agent.say_do_flag?.status})`}
                                                            style={{
                                                                position: "absolute",
                                                                left: -4,
                                                                top: -4,
                                                                fontSize: 10.5,
                                                                lineHeight: 1,
                                                                filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.45))",
                                                            }}
                                                        >
                                                            ⚡
                                                        </span>
                                                    )}
                                                    {!lightweightRenderMode && (hasWhisper || hasDeepReflection || isAttNarrowed) && (
                                                        <span
                                                            style={{
                                                                position: "absolute",
                                                                right: -5,
                                                                top: -4,
                                                                fontSize: 10.5,
                                                                lineHeight: 1,
                                                                filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.45))",
                                                            }}
                                                        >
                                                            {hasWhisper ? "🩵" : hasDeepReflection ? "💡" : "🎯"}
                                                        </span>
                                                    )}
                                                    {!lightweightRenderMode && agent.active_llm_role && (
                                                        <span
                                                            title={
                                                                isGpuActive
                                                                    ? `Tuyến GPU Hành vi${agent.active_llm_model ? ` (${agent.active_llm_model})` : ""}`
                                                                    : `Tuyến CPU Công cụ${agent.active_llm_model ? ` (${agent.active_llm_model})` : ""}`
                                                            }
                                                            style={{
                                                                position: "absolute",
                                                                left: -2,
                                                                bottom: 0,
                                                                width: 7,
                                                                height: 7,
                                                                borderRadius: "50%",
                                                                background: isGpuActive ? "#9333ea" : "#1677ff",
                                                                border: "1.2px solid #ffffff",
                                                            }}
                                                        />
                                                    )}
                                                </div>
                                            </div>
                                            {effectiveShowAgentNames && !lightweightRenderMode && (
                                                <span
                                                    data-testid={`live-agent-name-${agent.agent_id}`}
                                                    style={{
                                                        marginTop: 1,
                                                        padding: "0px 4px",
                                                        borderRadius: 5,
                                                        background: isFocused
                                                            ? "#d97706"
                                                            : "rgba(255, 255, 255, 0.92)",
                                                        border: isFocused
                                                            ? "1px solid #b45309"
                                                            : isBql
                                                              ? "1px solid rgba(37, 99, 235, 0.55)"
                                                              : "1px solid rgba(124, 58, 237, 0.45)",
                                                        color: isFocused ? "#ffffff" : "#0f172a",
                                                        fontSize: isMobile ? 8 : 9,
                                                        fontWeight: 600,
                                                        lineHeight: 1.25,
                                                        maxWidth: isMobile ? 68 : 82,
                                                        whiteSpace: "nowrap",
                                                        overflow: "hidden",
                                                        textOverflow: "ellipsis",
                                                        boxShadow: "0 1px 2px rgba(15,23,42,0.16)",
                                                        pointerEvents: "none",
                                                    }}
                                                >
                                                    {shortName}
                                                </span>
                                            )}
                                        </div>
                                    );
                                    if (lightweightRenderMode) {
                                        return markerElement;
                                    }
                                    return (
                                        <Tooltip
                                            key={`agent-live-${agent.agent_id}`}
                                            title={
                                                <div>
                                                    <div><strong>{iconEmoji} #{agent.agent_id} {agent.full_name}</strong> ({agent.role_title})</div>
                                                    <div>Vị trí: {agent.current_checkpoint_name || agent.current_zone} ({renderX.toFixed(1)}%, {renderY.toFixed(1)}%) · {mv.label}</div>
                                                    {agent.active_llm_role && (
                                                        <div style={{ color: isGpuActive ? "#d8b4fe" : "#93c5fd" }}>
                                                            Tuyến: {isGpuActive ? "GPU Hành vi" : "CPU Công cụ"}
                                                            {agent.active_llm_model ? ` · ${agent.active_llm_model}` : ""}
                                                        </div>
                                                    )}
                                                    {lifeState !== "ACTIVE" && (
                                                        <div style={{ color: "#ffccc7" }}>Trạng thái sống: {lifeState}</div>
                                                    )}
                                                    {hs && (
                                                        <div>Sức khỏe: {Math.round(hs.health * 100)}% · Năng lượng: {Math.round(hs.energy * 100)}% · Stress: {Math.round(hs.stress * 100)}%</div>
                                                    )}
                                                    {agent.inner_thought && (
                                                        <div style={{ color: "#fef08a", marginTop: 2 }}>“{agent.inner_thought.slice(0, 120)}”</div>
                                                    )}
                                                    {inTransit && agent.active_segment?.destination_checkpoint_name && (
                                                        <div>Đang đi tới: {agent.active_segment.destination_checkpoint_name}</div>
                                                    )}
                                                    {agent.current_activity && <div>Hoạt động: {agent.current_activity}</div>}
                                                    <div style={{ color: "#91caff" }}>
                                                        {onSelectAgent ? "Bấm để soi Kính X-Quang & Thì thầm" : "Bấm để mở Timeline chi tiết"}
                                                    </div>
                                                </div>
                                            }
                                        >
                                            {markerElement}
                                        </Tooltip>
                                    );
                                })}

                            {/* Smallville Speech Bubbles (COMM / Incident Dialogues) */}
                            {mode === "live" &&
                                effectiveShowBubbles &&
                                !lightweightRenderMode &&
                                effectiveSpeechBubbles.map((sb) => {
                                    const placeBelow = sb.y < 16;
                                    return (
                                    <div
                                        key={sb.id}
                                        data-testid={`speech-bubble-${sb.agentId}`}
                                        style={{
                                            position: "absolute",
                                            left: `${clampPct(sb.x, 14, 86)}%`,
                                            top: placeBelow ? `${Math.min(92, sb.y + 7.2)}%` : `${Math.max(4, sb.y - 7.5)}%`,
                                            transform: placeBelow ? "translate(-50%, 0)" : "translate(-50%, -100%)",
                                            background: "#ffffff",
                                            border: `1.5px solid ${sb.color}`,
                                            borderRadius: 10,
                                            padding: "3px 7px",
                                            maxWidth: isMobile ? 150 : 190,
                                            fontSize: isMobile ? 9.5 : 10.5,
                                            fontWeight: 600,
                                            lineHeight: 1.25,
                                            color: "#0f172a",
                                            boxShadow: "0 3px 10px rgba(15, 23, 42, 0.18)",
                                            display: "-webkit-box",
                                            WebkitLineClamp: 2,
                                            WebkitBoxOrient: "vertical",
                                            overflow: "hidden",
                                            pointerEvents: "none",
                                            zIndex: 27,
                                        }}
                                    >
                                        💬 {sb.text}
                                    </div>
                                    );
                                })}

                            {/* Smallville Thought / Whisper / GPU Stance Cloud Bubbles */}
                            {mode === "live" &&
                                effectiveShowBubbles &&
                                !lightweightRenderMode &&
                                effectiveThoughtBubbles.map((tb) => (
                                    <div
                                        key={`tb-${tb.agentId}`}
                                        data-testid={`thought-bubble-${tb.agentId}`}
                                        style={{
                                            position: "absolute",
                                            left: `${clampPct(tb.x, 14, 86)}%`,
                                            top: `${Math.min(93, tb.y + 7.2)}%`,
                                            transform: "translate(-50%, 0)",
                                            background:
                                                tb.source === "whisper"
                                                    ? "rgba(236, 254, 255, 0.96)"
                                                    : "rgba(250, 245, 255, 0.96)",
                                            border: `1.5px dashed ${tb.accentColor}`,
                                            borderRadius: 12,
                                            padding: "3px 8px",
                                            maxWidth: isMobile ? 160 : 200,
                                            fontSize: isMobile ? 9.5 : 10,
                                            fontStyle: "italic",
                                            lineHeight: 1.28,
                                            color: "#1e293b",
                                            boxShadow: "0 2px 8px rgba(15, 23, 42, 0.14)",
                                            display: "-webkit-box",
                                            WebkitLineClamp: 2,
                                            WebkitBoxOrient: "vertical",
                                            overflow: "hidden",
                                            pointerEvents: "none",
                                            zIndex: 26,
                                        }}
                                    >
                                        {tb.icon} {tb.text}
                                    </div>
                                ))}

                            {/* On-Canvas Quick Action Bar above Selected Agent (X-Ray / Whisper / Timeline) */}
                            {mode === "live" &&
                                !lightweightRenderMode &&
                                focusedPositionedAgent &&
                                (onQuickWhisperAgent || onSelectAgent) && (() => {
                                    const ag = focusedPositionedAgent.agent;
                                    const placeAbove = focusedPositionedAgent.renderY > 18;
                                    const barX = clampPct(focusedPositionedAgent.renderX, 18, 82);
                                    const barY = placeAbove
                                        ? Math.max(3, focusedPositionedAgent.renderY - 8.5)
                                        : Math.min(91, focusedPositionedAgent.renderY + 8.5);
                                    return (
                                        <div
                                            data-testid="agent-quick-action-bar"
                                            onPointerDown={(e) => e.stopPropagation()}
                                            onClick={(e) => e.stopPropagation()}
                                            style={{
                                                position: "absolute",
                                                left: `${barX}%`,
                                                top: `${barY}%`,
                                                transform: placeAbove ? "translate(-50%, -100%)" : "translate(-50%, 0)",
                                                background: "rgba(255, 255, 255, 0.98)",
                                                border: "1px solid #cbd5e1",
                                                borderRadius: 8,
                                                padding: "3px 6px",
                                                boxShadow: "0 4px 14px rgba(15, 23, 42, 0.2)",
                                                display: "flex",
                                                alignItems: "center",
                                                gap: 4,
                                                pointerEvents: "auto",
                                                whiteSpace: "nowrap",
                                                zIndex: 42,
                                            }}
                                        >
                                            <Text strong style={{ fontSize: 11, paddingInline: 4 }}>
                                                #{ag.agent_id}
                                            </Text>
                                            {onQuickWhisperAgent && (
                                                <Button
                                                    size="small"
                                                    type="primary"
                                                    ghost
                                                    data-testid="on-canvas-whisper-btn"
                                                    style={{ fontSize: 11, height: 22, paddingInline: 6 }}
                                                    onClick={() => onQuickWhisperAgent(ag)}
                                                >
                                                    🤫 Thì thầm
                                                </Button>
                                            )}
                                            {onOpenAgentTimeline && (
                                                <Button
                                                    size="small"
                                                    type="text"
                                                    style={{ fontSize: 11, height: 22, paddingInline: 6 }}
                                                    onClick={() => onOpenAgentTimeline(ag.agent_id)}
                                                >
                                                    📜 Timeline
                                                </Button>
                                            )}
                                        </div>
                                    );
                                })()}

                            {/* Capped Replay Event Callout Badges (<= 8) */}
                            {mode === "live" &&
                                replayMode &&
                                replayEventBadges.map((b) => (
                                    <div
                                        key={`rp-badge-${b.seq}`}
                                        style={{
                                            position: "absolute",
                                            left: `${b.x}%`,
                                            top: `${Math.max(4, b.y - 6.5)}%`,
                                            transform: "translate(-50%, -100%)",
                                            background: b.color,
                                            color: "#ffffff",
                                            padding: "1px 6px",
                                            borderRadius: 6,
                                            fontSize: isMobile ? 9 : 10,
                                            fontWeight: 600,
                                            maxWidth: 155,
                                            whiteSpace: "nowrap",
                                            overflow: "hidden",
                                            textOverflow: "ellipsis",
                                            boxShadow: "0 2px 6px rgba(15,23,42,0.3)",
                                            pointerEvents: "none",
                                            zIndex: 27,
                                        }}
                                    >
                                        {b.text}
                                    </div>
                                ))}

                            {/* Floating Quick-Action Bar right above Selected Zone in Edit Mode */}
                            {mode === "edit" &&
                                editTool === "select" &&
                                !isDragging &&
                                selectedZoneObj &&
                                selectedZoneObj.id &&
                                localPolygons[selectedZoneObj.id]?.length >= 3 && (() => {
                                    const box = computePolygonBBox(localPolygons[selectedZoneObj.id]);
                                    const barX = clampPct((box.minX + box.maxX) / 2, 18, 82);
                                    const placeAbove = box.minY > 14;
                                    const barY = placeAbove ? Math.max(2, box.minY - 2) : Math.min(92, box.maxY + 2);
                                    const card = toZoneTopologyCard(selectedZoneObj);
                                    return (
                                        <div
                                            data-testid="canvas-zone-floating-bar"
                                            onPointerDown={(e) => e.stopPropagation()}
                                            onClick={(e) => e.stopPropagation()}
                                            style={{
                                                position: "absolute",
                                                left: `${barX}%`,
                                                top: `${barY}%`,
                                                transform: placeAbove ? "translate(-50%, -100%)" : "translate(-50%, 0)",
                                                background: "#ffffff",
                                                border: "1px solid #cbd5e1",
                                                borderRadius: 8,
                                                padding: "4px 6px",
                                                boxShadow: "0 4px 12px rgba(15,23,42,0.16)",
                                                display: "flex",
                                                alignItems: "center",
                                                gap: 4,
                                                pointerEvents: "auto",
                                                whiteSpace: "nowrap",
                                                zIndex: 40,
                                            }}
                                        >
                                            {onEditZoneDetails && (
                                                <Button
                                                    size="small"
                                                    type="text"
                                                    icon={<EditOutlined />}
                                                    onClick={() => onEditZoneDetails(card)}
                                                >
                                                    Sửa
                                                </Button>
                                            )}
                                            {onAssignZonePersonas && (
                                                <Button
                                                    size="small"
                                                    type="text"
                                                    icon={<UserAddOutlined />}
                                                    onClick={() => onAssignZonePersonas(card)}
                                                >
                                                    Gắn người
                                                </Button>
                                            )}
                                            <Popover
                                                trigger="click"
                                                title="Chọn màu Khu vực"
                                                content={
                                                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", maxWidth: 168 }}>
                                                        {ZONE_COLORS.map((hex) => (
                                                            <button
                                                                key={hex}
                                                                type="button"
                                                                aria-label={`Đổi màu ${hex}`}
                                                                onClick={() => {
                                                                    void urbanSimApi
                                                                        .updateZone(projectId, selectedZoneObj.id!, { fill_color: hex })
                                                                        .then(() => {
                                                                            message.success("Đã đổi màu Khu vực.");
                                                                            onRefreshMap?.();
                                                                        })
                                                                        .catch((err) =>
                                                                            message.error(
                                                                                err instanceof Error ? err.message : "Đổi màu thất bại"
                                                                            )
                                                                        );
                                                                }}
                                                                style={{
                                                                    width: 22,
                                                                    height: 22,
                                                                    borderRadius: "50%",
                                                                    background: hex,
                                                                    border:
                                                                        selectedZoneObj.fill_color === hex
                                                                            ? "2px solid #0f172a"
                                                                            : "1px solid #cbd5e1",
                                                                    cursor: "pointer",
                                                                }}
                                                            />
                                                        ))}
                                                    </div>
                                                }
                                            >
                                                <Button size="small" type="text" icon={<BgColorsOutlined />}>
                                                    Màu
                                                </Button>
                                            </Popover>
                                            {onDeleteZone && (
                                                <Button
                                                    size="small"
                                                    type="text"
                                                    danger
                                                    icon={<DeleteOutlined />}
                                                    onClick={() => onDeleteZone(card)}
                                                >
                                                    Xóa
                                                </Button>
                                            )}
                                        </div>
                                    );
                                })()}

                            {/* Floating Quick-Action Bar right above Selected Checkpoint */}
                            {mode === "edit" &&
                                editTool === "select" &&
                                !isDragging &&
                                selectedCpObj && (() => {
                                    const coords = localCpCoords[selectedCpObj.id] || [selectedCpObj.x_pct, selectedCpObj.y_pct];
                                    const placeAbove = coords[1] > 15;
                                    const barY = placeAbove ? Math.max(2, coords[1] - 4.5) : Math.min(92, coords[1] + 4.5);
                                    return (
                                        <div
                                            data-testid="canvas-cp-floating-bar"
                                            onPointerDown={(e) => e.stopPropagation()}
                                            onClick={(e) => e.stopPropagation()}
                                            style={{
                                                position: "absolute",
                                                left: `${clampPct(coords[0], 16, 84)}%`,
                                                top: `${barY}%`,
                                                transform: placeAbove ? "translate(-50%, -100%)" : "translate(-50%, 0)",
                                                background: "#ffffff",
                                                border: "1px solid #cbd5e1",
                                                borderRadius: 8,
                                                padding: "4px 6px",
                                                boxShadow: "0 4px 12px rgba(15,23,42,0.16)",
                                                display: "flex",
                                                alignItems: "center",
                                                gap: 4,
                                                pointerEvents: "auto",
                                                whiteSpace: "nowrap",
                                                zIndex: 40,
                                            }}
                                        >
                                            <Button
                                                size="small"
                                                type="text"
                                                icon={<EditOutlined />}
                                                onClick={() => openCpModal(selectedCpObj)}
                                            >
                                                Sửa chốt
                                            </Button>
                                            <Popconfirm
                                                title={`Xóa chốt "${selectedCpObj.name}"?`}
                                                okText="Xóa"
                                                cancelText="Hủy"
                                                onConfirm={() => void handleDeleteCheckpoint(selectedCpObj.id)}
                                            >
                                                <Button size="small" type="text" danger icon={<DeleteOutlined />}>
                                                    Xóa
                                                </Button>
                                            </Popconfirm>
                                        </div>
                                    );
                                })()}
                        </div>
                    </div>
                </div>

                {/* Scientific Truthfulness Strip docked neatly beneath map (never obscures canvas on Mobile or Desktop) */}
                {mode === "live" && (
                    <div
                        data-testid="mulberry-truth-strip"
                        style={{
                            width: "100%",
                            background: "rgba(255, 251, 235, 0.96)",
                            borderTop: "1px solid #fde68a",
                            padding: isMobile ? "4px 8px" : "4px 12px",
                            display: "flex",
                            flexWrap: "wrap",
                            alignItems: "center",
                            gap: isMobile ? 4 : 8,
                            fontSize: isMobile ? 10 : 11,
                            lineHeight: 1.35,
                            color: "#78350f",
                        }}
                    >
                        <span style={{ fontWeight: 700 }}>
                            ⚠️ {scientificTruth?.calibration_disclaimer || "Khám phá · Chưa hiệu chỉnh thực địa"}
                        </span>
                        {scientificTruth && (scientificTruth.cpu_models.length > 0 || scientificTruth.gpu_models.length > 0) && (
                            <span style={{ color: "#334155" }}>
                                · CPU: {scientificTruth.cpu_models[0] || "mặc định"} · GPU:{" "}
                                {scientificTruth.gpu_models[0] || (scientificTruth.dual_model_active ? "active" : "chưa tách")}
                            </span>
                        )}
                        {scientificTruth && scientificTruth.whispers_count > 0 && (
                            <span style={{ color: "#0e7490", fontWeight: 600 }}>
                                · 🩵 {scientificTruth.whispers_count} Whisper
                            </span>
                        )}
                        {scientificTruth && scientificTruth.distortion_score !== null && (
                            <span style={{ color: "#991b1b" }}>
                                · Méo mó: {scientificTruth.distortion_score.toFixed(1)}
                            </span>
                        )}
                    </div>
                )}
            </div>

            {/* Selected Khu vực / Checkpoint Property Bar in Edit Mode */}
            {mode === "edit" && selectedZoneObj && selectedZoneObj.id && (
                <Card size="small" bodyStyle={{ padding: "8px 12px" }}>
                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                        <Space wrap>
                            <EnvironmentOutlined />
                            <Text strong>{selectedZoneObj.name}</Text>
                            <Tag>{selectedZoneObj.zone_key}</Tag>
                            <Tag color="blue">{(localPolygons[selectedZoneObj.id] || []).length} đỉnh</Tag>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Kéo hình để di chuyển · Kéo 4 góc xanh đậm để phóng/thu · Kéo đỉnh để nắn · Double-click để sửa (Tự động lưu)
                            </Text>
                        </Space>
                        <Space wrap>
                            {onOpenZoneStampStudio && (
                                <Button
                                    size="small"
                                    type="primary"
                                    ghost
                                    data-testid="2d-zone-open-studio-btn"
                                    icon={<BgColorsOutlined />}
                                    onClick={() => onOpenZoneStampStudio(selectedZoneObj.id)}
                                >
                                    Nâng cấp Landmark
                                </Button>
                            )}
                            {onAssignZonePersonas && (
                                <Button
                                    size="small"
                                    icon={<UserAddOutlined />}
                                    onClick={() => onAssignZonePersonas(toZoneTopologyCard(selectedZoneObj))}
                                >
                                    Gắn Nhân sự &amp; Cư dân
                                </Button>
                            )}
                            {onEditZoneDetails && (
                                <Button
                                    size="small"
                                    icon={<EditOutlined />}
                                    onClick={() => onEditZoneDetails(toZoneTopologyCard(selectedZoneObj))}
                                >
                                    Sửa chi tiết Khu vực
                                </Button>
                            )}
                            <Button
                                size="small"
                                danger
                                icon={<DeleteOutlined />}
                                disabled={(localPolygons[selectedZoneObj.id] || []).length <= 3}
                                onClick={() => {
                                    const pts = localPolygons[selectedZoneObj.id!] || [];
                                    if (pts.length > 3) {
                                        handleDeleteVertex(selectedZoneObj.id!, pts.length - 1);
                                    }
                                }}
                            >
                                Xóa đỉnh cuối
                            </Button>
                        </Space>
                    </Space>
                </Card>
            )}

            {mode === "edit" && selectedCpObj && (
                <Card size="small" bodyStyle={{ padding: "8px 12px" }}>
                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                        <Space wrap>
                            <span>{selectedCpObj.icon_emoji}</span>
                            <Text strong>{selectedCpObj.name}</Text>
                            <Tag>{selectedCpObj.checkpoint_key}</Tag>
                            <Tag color="blue">{liveCheckpointZoneKey(selectedCpObj) || "Ngoài Khu vực"}</Tag>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Tọa độ: {(localCpCoords[selectedCpObj.id]?.[0] ?? selectedCpObj.x_pct).toFixed(1)}%,{" "}
                                {(localCpCoords[selectedCpObj.id]?.[1] ?? selectedCpObj.y_pct).toFixed(1)}%
                            </Text>
                        </Space>
                        <Space wrap>
                            <Button size="small" icon={<EditOutlined />} onClick={() => openCpModal(selectedCpObj)}>
                                Sửa Chốt &amp; Markdown
                            </Button>
                            <Popconfirm
                                title={`Xóa chốt "${selectedCpObj.name}"?`}
                                okText="Xóa"
                                cancelText="Hủy"
                                onConfirm={() => void handleDeleteCheckpoint(selectedCpObj.id)}
                            >
                                <Button size="small" danger icon={<DeleteOutlined />}>Xóa chốt</Button>
                            </Popconfirm>
                        </Space>
                    </Space>
                </Card>
            )}

            {/* Live Recent Movement Ticker */}
            {mode === "live" && !replayMode && !hideRecentMovements && recentMovements.length > 0 && (
                <Card size="small" title={`Nhật ký Di chuyển Trực quan gần nhất (${recentMovements.length})`}>
                    <div style={{ maxHeight: 150, overflowY: "auto" }}>
                        {recentMovements.slice(0, 10).map((mv) => (
                            <div
                                key={`mv-${mv.seq}`}
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    padding: "3px 0",
                                    borderBottom: "1px dashed #f0f0f0",
                                    fontSize: 12,
                                }}
                            >
                                <Space size={6} wrap>
                                    <Tag color="geekblue" style={{ marginInlineEnd: 0 }}>#{mv.agent_id}</Tag>
                                    <Text>{mv.summary}</Text>
                                </Space>
                                <Button
                                    type="link"
                                    size="small"
                                    style={{ padding: 0 }}
                                    onClick={() => onOpenAgentTimeline?.(mv.agent_id)}
                                >
                                    Timeline
                                </Button>
                            </div>
                        ))}
                    </div>
                </Card>
            )}

            {/* Modal 1: Name Newly Drawn Polygon Zone */}
            <Modal
                title="Lưu Khu vực Polygon vừa vẽ"
                open={drawZoneModalOpen}
                destroyOnHidden
                onCancel={() => setDrawZoneModalOpen(false)}
                onOk={() => drawZoneForm.submit()}
                confirmLoading={creatingDrawnZone}
                okText="Lưu thành Khu vực"
                cancelText="Hủy"
            >
                <Form form={drawZoneForm} layout="vertical" onFinish={(vals) => void handleSaveDrawnZone(vals)}>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="zone_key" label="Mã khu vực" rules={[{ required: true }]}>
                                <Input placeholder="vd: KHU_THE_THAO" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="name" label="Tên khu vực" rules={[{ required: true }]}>
                                <Input placeholder="vd: Khu Thể thao & Bể bơi" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={16}>
                            <Form.Item name="zone_type" label="Loại khu vực" rules={[{ required: true }]}>
                                <Select options={ZONE_TYPE_OPTIONS} />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={8}>
                            <Form.Item name="fill_color" label="Màu Polygon">
                                <Input type="color" />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Form.Item name="description" label="Mô tả khu vực">
                        <TextArea rows={2} maxLength={240} />
                    </Form.Item>
                    <Form.Item name="ambient_signals" label="Tín hiệu động (ambient_signals)">
                        <TextArea rows={3} maxLength={2000} />
                    </Form.Item>
                </Form>
            </Modal>

            {/* Modal 2: Point-Center + Prompt AI Polygon */}
            <Modal
                title={`Sinh Polygon Khu vực từ Điểm tâm (${clickedPoint[0].toFixed(1)}%, ${clickedPoint[1].toFixed(1)}%)`}
                open={pointModalOpen}
                destroyOnHidden
                width={640}
                onCancel={() => setPointModalOpen(false)}
                footer={[
                    <Button key="cancel" onClick={() => setPointModalOpen(false)}>Đóng</Button>,
                    <Button
                        key="gen"
                        icon={<RobotOutlined />}
                        loading={pointGenLoading}
                        onClick={() => void handleGenerateFromPoint()}
                    >
                        {pointDraft ? "Sinh lại" : "AI Sinh Polygon"}
                    </Button>,
                    <Button
                        key="save"
                        type="primary"
                        disabled={!pointDraft}
                        loading={pointGenLoading}
                        onClick={() => void handleConfirmPointDraft()}
                    >
                        Lưu thành Khu vực thật
                    </Button>,
                ]}
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <Text type="secondary">
                        Nhập mô tả khu vực quanh điểm bạn vừa chấm trên bản đồ. AI sẽ tự tạo đa giác và thông số ngữ cảnh.
                    </Text>
                    <TextArea
                        rows={3}
                        value={pointPromptText}
                        onChange={(e) => setPointPromptText(e.target.value)}
                        placeholder="vd: Khu bể bơi ngoài trời và sân chơi trẻ em ở phía Tây khuôn viên..."
                    />
                    {pointFallbackInfo && <Alert type="warning" showIcon message={pointFallbackInfo} />}
                    {pointDraft && (
                        <Card size="small" title={`Kết quả dự kiến: ${pointDraft.name} (${pointDraft.zone_key})`}>
                            <Space wrap>
                                <Tag color="blue">{pointDraft.zone_type}</Tag>
                                <Tag>{pointDraft.polygon_points.length} đỉnh Polygon</Tag>
                                <Tag>Tâm: ({pointDraft.center_x_pct}%, {pointDraft.center_y_pct}%)</Tag>
                            </Space>
                            <div style={{ marginTop: 6 }}>{pointDraft.description}</div>
                        </Card>
                    )}
                </Space>
            </Modal>

            {/* Modal 3: AI Generate Full Digital Map */}
            <Modal
                title="AI Tạo Bản đồ Số Khu đô thị (Polygon + Ảnh 2D tùy chọn)"
                open={aiMapModalOpen}
                destroyOnHidden
                width={760}
                onCancel={() => setAiMapModalOpen(false)}
                footer={[
                    <Button key="close" onClick={() => setAiMapModalOpen(false)}>Đóng</Button>,
                    <Button
                        key="gen"
                        icon={<RobotOutlined />}
                        loading={aiMapGenerating}
                        onClick={() => void handleGenerateAiMap()}
                    >
                        Phân tích &amp; Sinh Bản đồ Số
                    </Button>,
                    <Button
                        key="apply"
                        type="primary"
                        disabled={!aiMapDraft}
                        loading={aiMapApplying}
                        onClick={() => void handleApplyAiMap()}
                    >
                        Áp dụng ({aiMapDraft?.zones.length || 0} Khu vực)
                    </Button>,
                ]}
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <TextArea
                        rows={4}
                        value={aiMapPrompt}
                        onChange={(e) => setAiMapPrompt(e.target.value)}
                        placeholder="Mô tả tổng quan bố cục các tháp, sảnh lễ tân, hầm xe, khu kỹ thuật, bể bơi, công viên..."
                    />
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Checkbox
                                checked={aiMapUseImage && hasZoneMapImage}
                                disabled={!hasZoneMapImage}
                                onChange={(e) => setAiMapUseImage(e.target.checked)}
                            >
                                Đọc kèm ảnh mặt bằng 2D đã tải lên ({hasZoneMapImage ? "Có ảnh" : "Chưa có ảnh"})
                            </Checkbox>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Radio.Group
                                value={aiMapApplyMode}
                                onChange={(e) => setAiMapApplyMode(e.target.value)}
                            >
                                <Radio value="MERGE">Gộp &amp; giữ Persona (Khuyên dùng)</Radio>
                                <Radio value="REPLACE">Thay thế toàn bộ</Radio>
                            </Radio.Group>
                        </Col>
                    </Row>
                    {aiMapDraft && (
                        <Alert
                            type={aiMapDraft.used_vision ? "success" : "warning"}
                            showIcon
                            message={`Đã sinh ${aiMapDraft.zones.length} Khu vực Polygon (Chế độ: ${aiMapDraft.used_vision ? "Multimodal Vision" : "Text-only Fallback"})`}
                            description={aiMapDraft.fallback_reason || aiMapDraft.zones.map((z) => z.name).join(" · ")}
                        />
                    )}
                </Space>
            </Modal>

            {/* Modal 4: Create / Edit Checkpoint (Name, Coords, Emoji, MarkdownRichTextEditor) */}
            <Modal
                title={editingCp ? `Chỉnh sửa Chốt: ${editingCp.name}` : "Thêm Chốt / Pin Địa điểm mới"}
                open={cpModalOpen}
                destroyOnHidden
                width={isMobile ? "96vw" : 760}
                onCancel={() => setCpModalOpen(false)}
                onOk={() => cpForm.submit()}
                confirmLoading={savingCp}
                okText={editingCp ? "Lưu chốt" : "Tạo chốt"}
                cancelText="Hủy"
            >
                <Form form={cpForm} layout="vertical" onFinish={(vals) => void handleSaveCheckpoint(vals)}>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="name" label="Tên chốt / địa điểm" rules={[{ required: true, message: "Nhập tên chốt" }]}>
                                <Input placeholder="vd: Cổng An ninh Chính" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="checkpoint_key" label="Mã chốt (tự chuẩn hóa nếu bỏ trống)">
                                <Input placeholder="vd: CP_GATE_MAIN" />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="x_pct" label="Tọa độ X (%)" rules={[{ required: true }]}>
                                <InputNumber min={0.5} max={99.5} step={0.5} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="y_pct" label="Tọa độ Y (%)" rules={[{ required: true }]}>
                                <InputNumber min={0.5} max={99.5} step={0.5} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="category" label="Nhóm chức năng">
                                <Select options={CHECKPOINT_CATEGORY_OPTIONS} />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={24}>
                            <Form.Item name="icon_emoji" label="Icon Emoji">
                                <Input style={{ width: 120 }} />
                            </Form.Item>
                            <Space wrap size={4} style={{ marginTop: -8, marginBottom: 12 }}>
                                {QUICK_EMOJIS.map((em) => (
                                    <Button
                                        key={em}
                                        size="small"
                                        onClick={() => cpForm.setFieldValue("icon_emoji", em)}
                                    >
                                        {em}
                                    </Button>
                                ))}
                            </Space>
                        </Col>
                        <Col xs={24} sm={24}>
                            <Form.Item name="description_md" label="Mô tả nghiệp vụ / quy chuẩn tại chốt (Markdown)">
                                <MarkdownRichTextEditor
                                    minRows={5}
                                    maxRows={12}
                                    defaultMode="split"
                                    modalTitle="Soạn thảo Mô tả Chốt / Địa điểm (Markdown RichText)"
                                />
                            </Form.Item>
                        </Col>
                    </Row>
                </Form>
            </Modal>

            {/* Modal 5: AI Batch Generate Checkpoints */}
            <Modal
                title="AI Sinh Danh sách Chốt / Pin từ Prompt Mô tả"
                open={aiCpModalOpen}
                destroyOnHidden
                width={isMobile ? "96vw" : 780}
                onCancel={() => setAiCpModalOpen(false)}
                footer={[
                    <Button key="close" onClick={() => setAiCpModalOpen(false)}>Đóng</Button>,
                    <Button
                        key="gen"
                        icon={<RobotOutlined />}
                        loading={aiCpGenerating}
                        onClick={() => void handleGenerateAiCheckpoints()}
                    >
                        {aiCpDrafts.length > 0 ? "Sinh lại" : "AI Sinh Chốt"}
                    </Button>,
                    <Button
                        key="apply"
                        type="primary"
                        disabled={aiCpDrafts.filter((c) => c.selected).length === 0}
                        loading={aiCpApplying}
                        onClick={() => void handleApplyAiCheckpoints()}
                    >
                        Lưu {aiCpDrafts.filter((c) => c.selected).length} Chốt đã chọn
                    </Button>,
                ]}
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <TextArea
                        rows={3}
                        value={aiCpPrompt}
                        onChange={(e) => setAiCpPrompt(e.target.value)}
                        placeholder="vd: Tạo các chốt tuần tra an ninh (cổng chính, hầm B1), kiểm tra kỹ thuật/vệ sinh và các tiện ích cư dân (bể bơi, gym, sân chơi trẻ em, vườn BBQ)..."
                    />
                    {aiCpFallbackInfo && <Alert type="warning" showIcon message={aiCpFallbackInfo} />}
                    {aiCpDrafts.length > 0 && (
                        <div style={{ maxHeight: 320, overflowY: "auto", border: "1px solid #f0f0f0", borderRadius: 6, padding: 8 }}>
                            {aiCpDrafts.map((cp, idx) => (
                                <div
                                    key={cp.checkpoint_key}
                                    style={{
                                        display: "flex",
                                        alignItems: "flex-start",
                                        gap: 8,
                                        padding: "6px 4px",
                                        borderBottom: "1px dashed #f0f0f0",
                                    }}
                                >
                                    <Checkbox
                                        checked={cp.selected}
                                        onChange={(e) =>
                                            setAiCpDrafts((prev) =>
                                                prev.map((item, i) =>
                                                    i === idx ? { ...item, selected: e.target.checked } : item
                                                )
                                            )
                                        }
                                    />
                                    <div style={{ flex: 1, minWidth: 0 }}>
                                        <Space wrap size={4}>
                                            <span>{cp.icon_emoji}</span>
                                            <Text strong>{cp.name}</Text>
                                            <Tag>{cp.checkpoint_key}</Tag>
                                            <Tag color="blue">{cp.zone_key || "Tự do"}</Tag>
                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                ({cp.x_pct}%, {cp.y_pct}%)
                                            </Text>
                                        </Space>
                                        {cp.description_md && (
                                            <Text type="secondary" style={{ fontSize: 12, display: "block" }}>
                                                {cp.description_md.slice(0, 140)}
                                            </Text>
                                        )}
                                    </div>
                                </div>
                            ))}
                        </div>
                    )}
                </Space>
            </Modal>

            {/* Mobile (<768px) Bottom Drawers for Live Checkpoint & Zone Inspection */}
            <Drawer
                placement="bottom"
                height="62vh"
                open={Boolean(liveMobileCp)}
                onClose={() => setLiveMobileCp(null)}
                title={
                    liveMobileCp && (
                        <Space>
                            <span>{liveMobileCp.icon_emoji}</span>
                            <span>{liveMobileCp.name}</span>
                        </Space>
                    )
                }
            >
                {liveMobileCp && (
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        <Space wrap>
                            <Tag>{liveMobileCp.checkpoint_key}</Tag>
                            <Tag color="blue">{liveMobileCp.zone_key || "Ngoài Khu vực"}</Tag>
                            <Tag>({liveMobileCp.x_pct}%, {liveMobileCp.y_pct}%)</Tag>
                        </Space>
                        <MarkdownWithMermaid content={liveMobileCp.description_md || "Chưa có mô tả chi tiết."} />
                        {liveMobileCp.agents_here && liveMobileCp.agents_here.length > 0 && (
                            <div>
                                <Text strong>Tác nhân đang tại chốt:</Text>
                                <div style={{ marginTop: 6 }}>
                                    {liveMobileCp.agents_here.map((a) => (
                                        <Tag
                                            key={a.agent_id}
                                            color={a.group_type === "BQL" ? "blue" : "purple"}
                                            style={{ marginBottom: 4, cursor: "pointer" }}
                                            onClick={() => {
                                                setLiveMobileCp(null);
                                                onOpenAgentTimeline?.(a.agent_id);
                                            }}
                                        >
                                            #{a.agent_id} {a.full_name}
                                        </Tag>
                                    ))}
                                </div>
                            </div>
                        )}
                    </Space>
                )}
            </Drawer>

            <Drawer
                placement="bottom"
                height="50vh"
                open={Boolean(liveMobileZone)}
                onClose={() => setLiveMobileZone(null)}
                title={
                    liveMobileZone && (
                        <Space>
                            <ApartmentOutlined />
                            <span>{liveMobileZone.name}</span>
                        </Space>
                    )
                }
            >
                {liveMobileZone && (
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        <Tag>{liveMobileZone.zone_key}</Tag>
                        <Text>{liveMobileZone.description}</Text>
                        <Text strong>Tác nhân đang hiện diện ({liveMobileZone.agents_here.length}):</Text>
                        <Space wrap>
                            {liveMobileZone.agents_here.map((ag) => (
                                <Tag
                                    key={ag.agent_id}
                                    color={ag.group_type === "BQL" ? "blue" : "purple"}
                                    style={{ cursor: "pointer" }}
                                    onClick={() => {
                                        setLiveMobileZone(null);
                                        onOpenAgentTimeline?.(ag.agent_id);
                                    }}
                                >
                                    #{ag.agent_id} {ag.full_name}
                                </Tag>
                            ))}
                        </Space>
                    </Space>
                )}
            </Drawer>
        </Space>
    );
};
export default DigitalUrbanMapCanvas;
