import {
    AimOutlined,
    BgColorsOutlined,
    EditOutlined,
    HistoryOutlined,
    MessageOutlined,
    RotateLeftOutlined,
    RotateRightOutlined,
    TeamOutlined,
    ZoomInOutlined,
    ZoomOutOutlined,
} from "@ant-design/icons";
import { Button, Grid, Space, Tag, Tooltip } from "antd";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
    IsoAgentMotionState,
    IsoCheckpointHitTarget,
    IsoHitTarget,
    isPointInIsoPolygon,
    IsoRotationAngle,
    IsoViewportTransform,
    IsoZoneHitTarget,
    renderIsometricDioramaFrame,
} from "../utils/isometricDioramaRenderer";
import {
    buildSyncStampsFromCache,
    IsometricStampCache,
    preloadZoneAssetStamps,
    resolveZoneStampUrlForAngle,
    type StampLoadableZone,
} from "../utils/isometricStampLoader";
import type {
    CanvasSpeechBubble,
    CanvasThoughtBubble,
    EvaluatedPlaybackFrame,
    PositionedAgent,
    ReplayCommArc,
    ReplayEventBadge,
} from "../utils/playbackEngine";
import { compileUrbanWorldScene, ZoneSceneInput } from "../utils/urbanWorldScene";

export interface IsometricUrbanMapCanvasProps {
    zones: Array<ZoneSceneInput & { open_incidents?: unknown[] }>;
    checkpoints: UrbanSimCheckpoint[];
    positionedAgents: PositionedAgent[];
    commArcs?: ReplayCommArc[];
    eventBadges?: ReplayEventBadge[];
    speechBubbles?: CanvasSpeechBubble[];
    thoughtBubbles?: CanvasThoughtBubble[];
    worldEvents?: WorldEventsState;
    clockHour?: number;
    showAmbience?: boolean;
    showCommArcs?: boolean;
    showTrails?: boolean;
    showCheckpoints?: boolean;
    showZoneLabels?: boolean;
    showAgentNames?: boolean;
    showBubbles?: boolean;
    followAgentId?: number | null;
    selectedAgentId?: number | null;
    scientificTruth?: RunScientificTruthSummary | null;
    aspectRatio?: number;
    playing?: boolean;
    rotation?: IsoRotationAngle;
    onRotationChange?: (angle: IsoRotationAngle) => void;
    liveEvalRef?: React.MutableRefObject<(() => EvaluatedPlaybackFrame | null) | null>;
    onSelectAgent?: (agentId: number) => void;
    onFollowAgentChange?: (agentId: number | null) => void;
    onQuickWhisperAgent?: (agent: AgentStatusRow) => void;
    onOpenAgentTimeline?: (agentId: number) => void;
    interactionMode?: "monitor" | "designer";
    selectedZoneId?: string | null;
    onSelectZone?: (zoneId: string | null) => void;
    onOpenZoneStampStudio?: (zoneId: string) => void;
    onEditZoneDetails?: (zoneId: string) => void;
    onAssignZonePersonas?: (zoneId: string) => void;
    hideTruthBadge?: boolean;
    minHeight?: number;
    placedAssets?: UrbanSimPlacedAsset[];
    vehicles?: UrbanSimVehicle[];
    livePhysicalAssets?: PhysicalAssetsLiveSnapshot | null;
    wsStreamConnected?: boolean;
}

export const IsometricUrbanMapCanvas: React.FC<IsometricUrbanMapCanvasProps> = ({
    zones,
    checkpoints,
    positionedAgents,
    commArcs = [],
    eventBadges = [],
    speechBubbles = [],
    thoughtBubbles = [],
    worldEvents,
    clockHour = 10,
    showAmbience = true,
    showCommArcs = true,
    showTrails = false,
    showCheckpoints = true,
    showZoneLabels = true,
    showAgentNames = true,
    showBubbles = true,
    followAgentId = null,
    selectedAgentId = null,
    scientificTruth = null,
    aspectRatio = 1.6,
    playing = false,
    rotation,
    onRotationChange,
    liveEvalRef,
    onSelectAgent,
    onFollowAgentChange,
    onQuickWhisperAgent,
    onOpenAgentTimeline,
    interactionMode = "monitor",
    selectedZoneId = null,
    onSelectZone,
    onOpenZoneStampStudio,
    onEditZoneDetails,
    onAssignZonePersonas,
    hideTruthBadge = false,
    minHeight,
    placedAssets,
    vehicles,
    livePhysicalAssets = null,
    wsStreamConnected = false,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;
    const containerRef = useRef<HTMLDivElement | null>(null);
    const canvasRef = useRef<HTMLCanvasElement | null>(null);
    const [boxSize, setBoxSize] = useState<{ w: number; h: number }>({ w: 800, h: 500 });
    const [hoveredAgentId, setHoveredAgentId] = useState<number | null>(null);
    const [hoveredZoneId, setHoveredZoneId] = useState<string | null>(null);
    const [actionBarPos, setActionBarPos] = useState<{ x: number; y: number } | null>(null);
    const [zoneActionBarPos, setZoneActionBarPos] = useState<{ x: number; y: number } | null>(null);
    const [internalRotation, setInternalRotation] = useState<IsoRotationAngle>(0);
    const [cameraZoom, setCameraZoom] = useState<number>(1.0);
    const [cameraPan, setCameraPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
    const [isPanning, setIsPanning] = useState(false);

    const activeRotation: IsoRotationAngle = rotation ?? internalRotation;
    const setRotation = useCallback(
        (next: IsoRotationAngle) => {
            if (onRotationChange) onRotationChange(next);
            else setInternalRotation(next);
        },
        [onRotationChange]
    );

    const motionMapRef = useRef<Map<number, IsoAgentMotionState>>(new Map());
    const hitTargetsRef = useRef<IsoHitTarget[]>([]);
    const zoneHitTargetsRef = useRef<IsoZoneHitTarget[]>([]);
    const checkpointHitTargetsRef = useRef<IsoCheckpointHitTarget[]>([]);
    const viewportTransformRef = useRef<IsoViewportTransform | null>(null);
    const lastActionPosRef = useRef<{ x: number; y: number } | null>(null);
    const lastZoneActionPosRef = useRef<{ x: number; y: number } | null>(null);
    const stampCacheRef = useRef<IsometricStampCache>(new IsometricStampCache());
    const [stampRevision, setStampRevision] = useState(0);
    const dragRef = useRef<{
        active: boolean;
        startX: number;
        startY: number;
        origPanX: number;
        origPanY: number;
        moved: boolean;
    }>({ active: false, startX: 0, startY: 0, origPanX: 0, origPanY: 0, moved: false });
    const suppressNextClickRef = useRef(false);
    const camStateRef = useRef({ zoom: 1.0, panX: 0, panY: 0, boxW: 800, boxH: 500 });
    useEffect(() => {
        camStateRef.current = {
            zoom: cameraZoom,
            panX: cameraPan.x,
            panY: cameraPan.y,
            boxW: boxSize.w,
            boxH: boxSize.h,
        };
    }, [cameraZoom, cameraPan, boxSize]);

    useEffect(() => {
        const cache = stampCacheRef.current;
        return () => {
            cache.dispose();
        };
    }, []);

    const worldScene = useMemo(
        () => compileUrbanWorldScene(zones || [], checkpoints || [], aspectRatio || 1.6),
        [zones, checkpoints, aspectRatio]
    );

    const stampLoadables = useMemo<StampLoadableZone[]>(
        () =>
            worldScene.zones.map((cz) => ({
                zone_key: cz.zoneKey,
                stamp_image_url: cz.stampUrl ?? null,
                stamp_angle_urls: cz.stampAngleUrls ?? null,
                stamp_scale: cz.stampScale ?? 1.0,
                stamp_anchor_x: cz.stampAnchorX ?? 0.5,
                stamp_anchor_y: cz.stampAnchorY ?? 0.85,
                stamp_version: cz.stampVersion ?? 0,
            })),
        [worldScene]
    );

    const stampSignature = useMemo(
        () =>
            `${activeRotation}::` +
            stampLoadables
                .map(
                    (s) =>
                        `${s.zone_key}|${resolveZoneStampUrlForAngle(s, activeRotation)}|${s.stamp_scale}|${s.stamp_anchor_x}|${s.stamp_anchor_y}|${s.stamp_version}`
                )
                .join(";"),
        [stampLoadables, activeRotation]
    );

    const latestPropsRef = useRef({
        worldScene,
        stampLoadables,
        activeRotation,
        cameraZoom,
        cameraPan,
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
        interactionMode,
        selectedZoneId,
        hoveredZoneId,
        hideTruthBadge,
        scientificTruth,
        playing,
        liveEvalRef,
        placedAssets,
        vehicles,
        livePhysicalAssets,
    });

    useEffect(() => {
        latestPropsRef.current = {
            worldScene,
            stampLoadables,
            activeRotation,
            cameraZoom,
            cameraPan,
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
            interactionMode,
            selectedZoneId,
            hoveredZoneId,
            hideTruthBadge,
            scientificTruth,
            playing,
            liveEvalRef,
            placedAssets,
            vehicles,
            livePhysicalAssets,
        };
    });

    useEffect(() => {
        const { stampLoadables: curLoadables, activeRotation: curRotation } = latestPropsRef.current;
        const hasAny = curLoadables.some(
            (s) => resolveZoneStampUrlForAngle(s, curRotation).length > 0
        );
        if (!hasAny) {
            return;
        }
        let cancelled = false;
        void preloadZoneAssetStamps(curLoadables, stampCacheRef.current, undefined, curRotation).then(
            () => {
                if (!cancelled) {
                    setStampRevision((prev) => prev + 1);
                }
            }
        );
        return () => {
            cancelled = true;
        };
    }, [stampSignature]);

    // Observe container dimensions smoothly
    useEffect(() => {
        const el = containerRef.current;
        if (!el) return;
        const measure = () => {
            const rect = el.getBoundingClientRect();
            const w = Math.max(280, Math.round(rect.width));
            const h = Math.max(240, Math.round(rect.height));
            setBoxSize((prev) => (prev.w === w && prev.h === h ? prev : { w, h }));
        };
        measure();
        if (typeof ResizeObserver !== "undefined") {
            const ro = new ResizeObserver(measure);
            ro.observe(el);
            return () => ro.disconnect();
        }
        window.addEventListener("resize", measure);
        return () => window.removeEventListener("resize", measure);
    }, []);

    // Unified 60 FPS Canvas draw + smart idle stop when paused & settled
    const drawVersion = useMemo(
        () => ({
            boxSize,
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
            selectedZoneId,
            hoveredZoneId,
            hideTruthBadge,
            scientificTruth,
            playing,
            stampRevision,
            activeRotation,
            cameraZoom,
            cameraPan,
            placedAssets,
            vehicles,
            livePhysicalAssets,
        }),
        [
            boxSize,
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
            selectedZoneId,
            hoveredZoneId,
            hideTruthBadge,
            scientificTruth,
            playing,
            stampRevision,
            activeRotation,
            cameraZoom,
            cameraPan,
            placedAssets,
            vehicles,
            livePhysicalAssets,
        ]
    );

    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        let rafId = 0;
        let timerId = 0;
        let cancelled = false;

        const renderOne = () => {
            if (cancelled) return;
            const cur = latestPropsRef.current;
            const dpr = typeof window !== "undefined" ? Math.min(2, window.devicePixelRatio || 1) : 1;
            const targetW = Math.round(boxSize.w * dpr);
            const targetH = Math.round(boxSize.h * dpr);
            if (canvas.width !== targetW || canvas.height !== targetH) {
                canvas.width = targetW;
                canvas.height = targetH;
            }
            const ctx = canvas.getContext("2d");
            if (!ctx) return;

            ctx.save();
            ctx.scale(dpr, dpr);

            const evalFrame = cur.playing ? cur.liveEvalRef?.current?.() : null;
            const res = renderIsometricDioramaFrame(ctx, boxSize.w, boxSize.h, {
                worldScene: cur.worldScene,
                checkpoints: cur.checkpoints,
                positionedAgents: evalFrame ? evalFrame.positionedAgents : cur.positionedAgents,
                commArcs: evalFrame ? evalFrame.activeCommArcs : cur.commArcs,
                eventBadges: evalFrame ? evalFrame.activeEventBadges : cur.eventBadges,
                speechBubbles: evalFrame ? evalFrame.activeSpeechBubbles : cur.speechBubbles,
                thoughtBubbles: evalFrame ? evalFrame.activeThoughtBubbles : cur.thoughtBubbles,
                worldEvents: evalFrame ? evalFrame.worldEvents : cur.worldEvents,
                clockHour: evalFrame ? evalFrame.clock.hour : cur.clockHour,
                showAmbience: cur.showAmbience,
                showCommArcs: cur.showCommArcs,
                showTrails: cur.showTrails,
                showCheckpoints: cur.showCheckpoints,
                showZoneLabels: cur.showZoneLabels,
                showAgentNames: cur.showAgentNames,
                showBubbles: cur.showBubbles,
                followAgentId: cur.followAgentId,
                selectedAgentId: cur.selectedAgentId,
                hoveredAgentId: cur.hoveredAgentId,
                selectedZoneId: cur.selectedZoneId,
                hoveredZoneId: cur.hoveredZoneId,
                hideTruthBadge: cur.hideTruthBadge,
                scientificTruth: cur.scientificTruth,
                motionMap: motionMapRef.current,
                assetStamps: buildSyncStampsFromCache(
                    cur.stampLoadables,
                    stampCacheRef.current,
                    cur.activeRotation
                ),
                rotation: cur.activeRotation,
                cameraZoom: cur.cameraZoom,
                cameraPanX: cur.cameraPan.x,
                cameraPanY: cur.cameraPan.y,
                placedAssets: cur.placedAssets,
                vehicles: cur.vehicles,
                livePhysicalAssets: cur.livePhysicalAssets,
                wallTimeMs: performance.now(),
            });
            ctx.restore();

            hitTargetsRef.current = res.hitTargets;
            zoneHitTargetsRef.current = res.zoneHitTargets;
            checkpointHitTargetsRef.current = res.checkpointHitTargets;
            viewportTransformRef.current = res.viewportTransform;

            const nextPos = res.selectedScreenPos;
            const prevPos = lastActionPosRef.current;
            const posChanged =
                (nextPos === null) !== (prevPos === null) ||
                (nextPos !== null &&
                    prevPos !== null &&
                    (Math.abs(nextPos.x - prevPos.x) > 2.5 || Math.abs(nextPos.y - prevPos.y) > 2.5));
            if (posChanged) {
                lastActionPosRef.current = nextPos;
                setActionBarPos(nextPos);
            }

            const nextZonePos = res.selectedZoneScreenPos;
            const prevZonePos = lastZoneActionPosRef.current;
            const zonePosChanged =
                (nextZonePos === null) !== (prevZonePos === null) ||
                (nextZonePos !== null &&
                    prevZonePos !== null &&
                    (Math.abs(nextZonePos.x - prevZonePos.x) > 2.5 ||
                        Math.abs(nextZonePos.y - prevZonePos.y) > 2.5));
            if (zonePosChanged) {
                lastZoneActionPosRef.current = nextZonePos;
                setZoneActionBarPos(nextZonePos);
            }

            const hasAnimatedArcs =
                cur.showCommArcs && (evalFrame ? evalFrame.activeCommArcs.length : cur.commArcs.length) > 0;
            const curEvents = evalFrame ? evalFrame.worldEvents : cur.worldEvents;
            const hasActiveWorldEvents = (curEvents?.active_events?.length || 0) > 0;
            const hasActiveAssetVfx = cur.livePhysicalAssets?.assets
                ? Object.values(cur.livePhysicalAssets.assets).some((a) => a.status === "BROKEN" || a.status === "UNDER_REPAIR")
                : (cur.placedAssets || []).some((a) => a.status === "BROKEN" || a.status === "UNDER_REPAIR");
            if (cur.playing || !res.settled) {
                rafId = window.requestAnimationFrame(renderOne);
            } else if (hasAnimatedArcs || hasActiveWorldEvents || hasActiveAssetVfx) {
                // Smooth 15 FPS idle pulse for active VFX/arcs without saturating CPU when paused
                timerId = window.setTimeout(() => {
                    if (!cancelled) rafId = window.requestAnimationFrame(renderOne);
                }, 66);
            }
        };

        rafId = window.requestAnimationFrame(renderOne);
        return () => {
            cancelled = true;
            window.cancelAnimationFrame(rafId);
            window.clearTimeout(timerId);
        };
    }, [boxSize, drawVersion]);

    const findAgentAtPointer = useCallback((clientX: number, clientY: number): number | null => {
        const canvas = canvasRef.current;
        if (!canvas) return null;
        const rect = canvas.getBoundingClientRect();
        const px = clientX - rect.left;
        const py = clientY - rect.top;
        const targets = hitTargetsRef.current;
        // Traverse front-to-back so foreground agent wins overlap hits
        for (let i = targets.length - 1; i >= 0; i -= 1) {
            const t = targets[i];
            if (Math.hypot(px - t.screenX, py - t.screenY) <= t.radius) {
                return t.agentId;
            }
        }
        return null;
    }, []);

    const findZoneAtPointer = useCallback((clientX: number, clientY: number): string | null => {
        const canvas = canvasRef.current;
        if (!canvas) return null;
        const rect = canvas.getBoundingClientRect();
        const px = clientX - rect.left;
        const py = clientY - rect.top;
        const zTargets = zoneHitTargetsRef.current;
        // Traverse front-to-back (matching painter's order) so foreground building/stamp wins overlap hits
        for (let i = zTargets.length - 1; i >= 0; i -= 1) {
            const t = zTargets[i];
            const inBounds =
                px >= t.bounds.x &&
                px <= t.bounds.x + t.bounds.w &&
                py >= t.bounds.y &&
                py <= t.bounds.y + t.bounds.h;
            if (inBounds || isPointInIsoPolygon(px, py, t.groundPolygon)) {
                return t.zoneId;
            }
        }
        return null;
    }, []);

    // Smooth wheel-zoom anchored at cursor without scrolling page
    useEffect(() => {
        const el = canvasRef.current;
        if (!el) return;
        const onWheel = (e: WheelEvent) => {
            e.preventDefault();
            const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
            const { zoom, panX, panY, boxW, boxH } = camStateRef.current;
            const nextZoom = Math.max(0.65, Math.min(2.6, Number((zoom * factor).toFixed(3))));
            if (Math.abs(nextZoom - zoom) < 0.001) return;
            const rect = el.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;
            const dx = mx - (boxW * 0.5 + panX);
            const dy = my - (boxH * 0.5 + panY);
            const nextPanX = Math.round(mx - boxW * 0.5 - (dx / zoom) * nextZoom);
            const nextPanY = Math.round(my - boxH * 0.5 - (dy / zoom) * nextZoom);
            setCameraZoom(nextZoom);
            setCameraPan({ x: nextPanX, y: nextPanY });
        };
        el.addEventListener("wheel", onWheel, { passive: false });
        return () => el.removeEventListener("wheel", onWheel);
    }, []);

    const handlePointerDown = useCallback(
        (e: React.PointerEvent<HTMLCanvasElement>) => {
            if (e.button !== 0) return;
            dragRef.current = {
                active: true,
                startX: e.clientX,
                startY: e.clientY,
                origPanX: cameraPan.x,
                origPanY: cameraPan.y,
                moved: false,
            };
        },
        [cameraPan]
    );

    const handlePointerMove = useCallback(
        (e: React.PointerEvent<HTMLCanvasElement>) => {
            const d = dragRef.current;
            if (d.active) {
                const dx = e.clientX - d.startX;
                const dy = e.clientY - d.startY;
                if (!d.moved && Math.hypot(dx, dy) > 4) {
                    d.moved = true;
                    setIsPanning(true);
                }
                if (d.moved) {
                    setCameraPan({
                        x: Math.max(-640, Math.min(640, Math.round(d.origPanX + dx))),
                        y: Math.max(-460, Math.min(460, Math.round(d.origPanY + dy))),
                    });
                    return;
                }
            }
            if (interactionMode === "designer") {
                const hitZ = findZoneAtPointer(e.clientX, e.clientY);
                setHoveredZoneId((prev) => (prev === hitZ ? prev : hitZ));
                setHoveredAgentId((prev) => (prev === null ? prev : null));
                return;
            }
            const hitId = findAgentAtPointer(e.clientX, e.clientY);
            setHoveredAgentId((prev) => (prev === hitId ? prev : hitId));
        },
        [findAgentAtPointer, findZoneAtPointer, interactionMode]
    );

    const handlePointerUp = useCallback(() => {
        if (dragRef.current.active && dragRef.current.moved) {
            suppressNextClickRef.current = true;
        }
        dragRef.current.active = false;
        setIsPanning(false);
    }, []);

    const handleClick = useCallback(
        (e: React.MouseEvent<HTMLCanvasElement>) => {
            if (suppressNextClickRef.current) {
                suppressNextClickRef.current = false;
                return;
            }
            if (interactionMode === "designer") {
                const hitZoneId = findZoneAtPointer(e.clientX, e.clientY);
                onSelectZone?.(hitZoneId);
                return;
            }
            const hitId = findAgentAtPointer(e.clientX, e.clientY);
            if (hitId !== null) {
                onSelectAgent?.(hitId);
            }
        },
        [findAgentAtPointer, findZoneAtPointer, interactionMode, onSelectAgent, onSelectZone]
    );

    const handleRotateStep = useCallback(
        (delta: 90 | -90) => {
            const next = (((activeRotation + delta) % 360 + 360) % 360) as IsoRotationAngle;
            setRotation(next);
        },
        [activeRotation, setRotation]
    );

    const handleZoomStep = useCallback((delta: number) => {
        setCameraZoom((prev) => Math.max(0.65, Math.min(2.6, Number((prev + delta).toFixed(2)))));
    }, []);

    const handleResetView = useCallback(() => {
        setCameraZoom(1.0);
        setCameraPan({ x: 0, y: 0 });
        setRotation(0);
    }, [setRotation]);

    const rotationLabel =
        activeRotation === 0
            ? "ĐN 0°"
            : activeRotation === 90
              ? "TN 90°"
              : activeRotation === 180
                ? "TB 180°"
                : "ĐB 270°";

    const activeAgent = useMemo(() => {
        if (selectedAgentId === null) return null;
        return positionedAgents.find((p) => p.agent.agent_id === selectedAgentId)?.agent || null;
    }, [positionedAgents, selectedAgentId]);

    const activeZoneObj = useMemo(() => {
        if (!selectedZoneId) return null;
        return zones.find((z) => z.id === selectedZoneId) || null;
    }, [zones, selectedZoneId]);

    const effectiveAspect = isMobile ? "4 / 3.4" : `${Math.max(1.35, Math.min(1.75, aspectRatio || 1.6))}`;

    return (
        <div
            ref={containerRef}
            data-testid="isometric-stage-container"
            style={{
                position: "relative",
                width: "100%",
                aspectRatio: effectiveAspect,
                minHeight: minHeight ?? (isMobile ? 290 : 380),
                borderRadius: 10,
                overflow: "hidden",
                border: "1px solid #cbd5e1",
                background: "#f8f7f3",
                userSelect: "none",
            }}
        >
            <canvas
                ref={canvasRef}
                data-testid="isometric-urban-map-canvas"
                onPointerDown={handlePointerDown}
                onPointerMove={handlePointerMove}
                onPointerUp={handlePointerUp}
                onPointerCancel={handlePointerUp}
                onPointerLeave={() => {
                    handlePointerUp();
                    setHoveredAgentId(null);
                    setHoveredZoneId(null);
                }}
                onClick={handleClick}
                style={{
                    display: "block",
                    width: "100%",
                    height: "100%",
                    cursor: isPanning
                        ? "grabbing"
                        : hoveredAgentId !== null || hoveredZoneId !== null
                          ? "pointer"
                          : "grab",
                    touchAction: "none",
                }}
            />

            {/* Floating Camera Controls: 4-way 90° Orbit + Zoom + Reset */}
            <div
                data-testid="iso-camera-controls"
                style={{
                    position: "absolute",
                    top: 10,
                    right: 10,
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    background: "rgba(255, 255, 255, 0.92)",
                    backdropFilter: "blur(6px)",
                    border: "1px solid #cbd5e1",
                    borderRadius: 999,
                    padding: "2px 8px",
                    boxShadow: "0 2px 8px rgba(15, 23, 42, 0.12)",
                    zIndex: 18,
                }}
            >
                {wsStreamConnected && (
                    <Tag color="green" data-testid="iso-ws-live-badge" style={{ margin: 0, fontSize: 10, fontWeight: 700, borderRadius: 999 }}>
                        WS Live
                    </Tag>
                )}
                <Tag
                    color={activeRotation === 0 ? "default" : "geekblue"}
                    data-testid="iso-rotation-badge"
                    style={{ margin: 0, fontSize: 11, fontWeight: 600, borderRadius: 999 }}
                >
                    {rotationLabel}
                </Tag>
                <Tooltip title="Xoay trái 90°">
                    <Button
                        size="small"
                        type="text"
                        data-testid="iso-rotate-ccw-btn"
                        icon={<RotateLeftOutlined />}
                        onClick={() => handleRotateStep(-90)}
                        style={{ paddingInline: 4, height: 24 }}
                    />
                </Tooltip>
                <Tooltip title="Xoay phải 90°">
                    <Button
                        size="small"
                        type="text"
                        data-testid="iso-rotate-cw-btn"
                        icon={<RotateRightOutlined />}
                        onClick={() => handleRotateStep(90)}
                        style={{ paddingInline: 4, height: 24 }}
                    />
                </Tooltip>
                <Tooltip title="Thu nhỏ">
                    <Button
                        size="small"
                        type="text"
                        data-testid="iso-zoom-out-btn"
                        icon={<ZoomOutOutlined />}
                        onClick={() => handleZoomStep(-0.2)}
                        style={{ paddingInline: 4, height: 24 }}
                    />
                </Tooltip>
                <span
                    data-testid="iso-zoom-label"
                    style={{ fontSize: 11, fontWeight: 600, color: "#334155", minWidth: 34, textAlign: "center" }}
                >
                    {Math.round(cameraZoom * 100)}%
                </span>
                <Tooltip title="Phóng to">
                    <Button
                        size="small"
                        type="text"
                        data-testid="iso-zoom-in-btn"
                        icon={<ZoomInOutlined />}
                        onClick={() => handleZoomStep(0.2)}
                        style={{ paddingInline: 4, height: 24 }}
                    />
                </Tooltip>
                <Tooltip title="Đặt lại góc nhìn mặc định (0° · 100%)">
                    <Button
                        size="small"
                        type="text"
                        data-testid="iso-reset-view-btn"
                        icon={<AimOutlined />}
                        onClick={handleResetView}
                        style={{ paddingInline: 4, height: 24 }}
                    />
                </Tooltip>
            </div>

            {/* Floating Quick Action Bar anchored neatly above selected agent */}
            {interactionMode === "monitor" &&
                activeAgent &&
                actionBarPos &&
                (onQuickWhisperAgent || onOpenAgentTimeline || onFollowAgentChange) && (
                <div
                    data-testid="iso-agent-quick-action-bar"
                    style={{
                        position: "absolute",
                        left: Math.max(88, Math.min(boxSize.w - 88, actionBarPos.x)),
                        top: Math.max(8, actionBarPos.y - 38),
                        transform: "translateX(-50%)",
                        background: "rgba(255, 255, 255, 0.96)",
                        border: "1px solid #cbd5e1",
                        borderRadius: 999,
                        padding: "2px 8px",
                        boxShadow: "0 4px 12px rgba(15, 23, 42, 0.16)",
                        zIndex: 20,
                        pointerEvents: "auto",
                        whiteSpace: "nowrap",
                    }}
                >
                    <Space size={4}>
                        <span style={{ fontSize: 11, fontWeight: 700, color: "#0f172a" }}>
                            #{activeAgent.agent_id}
                        </span>
                        {onFollowAgentChange && (
                            <Button
                                size="small"
                                type={followAgentId === activeAgent.agent_id ? "primary" : "text"}
                                data-testid="iso-agent-follow-btn"
                                icon={<AimOutlined />}
                                onClick={() =>
                                    onFollowAgentChange(
                                        followAgentId === activeAgent.agent_id ? null : activeAgent.agent_id
                                    )
                                }
                                style={{ paddingInline: 5, height: 22, fontSize: 11 }}
                            >
                                {followAgentId === activeAgent.agent_id ? "Đang theo" : "Theo chân"}
                            </Button>
                        )}
                        {onQuickWhisperAgent && (
                            <Tooltip title="Thì thầm (G4) cho nhân vật này">
                                <Button
                                    size="small"
                                    type="text"
                                    icon={<MessageOutlined style={{ color: "#0891b2" }} />}
                                    onClick={() => onQuickWhisperAgent(activeAgent)}
                                    style={{ paddingInline: 4, height: 22, fontSize: 11 }}
                                >
                                    Thì thầm
                                </Button>
                            </Tooltip>
                        )}
                        {onOpenAgentTimeline && (
                            <Tooltip title="Mở dòng thời gian & suy nghĩ chi tiết">
                                <Button
                                    size="small"
                                    type="text"
                                    icon={<HistoryOutlined style={{ color: "#2563eb" }} />}
                                    onClick={() => onOpenAgentTimeline(activeAgent.agent_id)}
                                    style={{ paddingInline: 4, height: 22, fontSize: 11 }}
                                >
                                    Timeline
                                </Button>
                            </Tooltip>
                        )}
                    </Space>
                </div>
            )}

            {/* Floating Zone Designer Action Bar anchored above selected building */}
            {interactionMode === "designer" && activeZoneObj && activeZoneObj.id && zoneActionBarPos && (
                <div
                    data-testid="iso-zone-quick-action-bar"
                    style={{
                        position: "absolute",
                        left: Math.max(150, Math.min(boxSize.w - 150, zoneActionBarPos.x)),
                        top: Math.max(46, Math.min(boxSize.h - 48, zoneActionBarPos.y - 54)),
                        transform: "translateX(-50%)",
                        background: "rgba(255, 255, 255, 0.97)",
                        border: "1px solid #93c5fd",
                        borderRadius: 999,
                        padding: "3px 10px",
                        boxShadow: "0 4px 14px rgba(37, 99, 235, 0.18)",
                        zIndex: 21,
                        pointerEvents: "auto",
                        whiteSpace: "nowrap",
                    }}
                >
                    <Space size={4}>
                        <span
                            style={{
                                fontSize: 11,
                                fontWeight: 700,
                                color: "#1e3a8a",
                                maxWidth: 135,
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                                display: "inline-block",
                                verticalAlign: "middle",
                            }}
                            title={activeZoneObj.name}
                        >
                            {activeZoneObj.name}
                        </span>
                        {activeZoneObj.stamp_image_url && (
                            <Tag color="green" style={{ margin: 0, fontSize: 10, lineHeight: "16px", paddingInline: 4 }}>
                                {Object.keys(activeZoneObj.stamp_angle_urls || {}).length || 1}/4 góc
                            </Tag>
                        )}
                        {onOpenZoneStampStudio && (
                            <Button
                                size="small"
                                type="primary"
                                ghost
                                data-testid="iso-zone-open-studio-btn"
                                icon={<BgColorsOutlined />}
                                onClick={() => onOpenZoneStampStudio(activeZoneObj.id!)}
                                style={{ paddingInline: 6, height: 22, fontSize: 11 }}
                            >
                                Nâng cấp Landmark
                            </Button>
                        )}
                        {onEditZoneDetails && (
                            <Button
                                size="small"
                                type="text"
                                data-testid="iso-zone-edit-btn"
                                icon={<EditOutlined style={{ color: "#2563eb" }} />}
                                onClick={() => onEditZoneDetails(activeZoneObj.id!)}
                                style={{ paddingInline: 4, height: 22, fontSize: 11 }}
                            >
                                Sửa
                            </Button>
                        )}
                        {onAssignZonePersonas && (
                            <Button
                                size="small"
                                type="text"
                                data-testid="iso-zone-assign-btn"
                                icon={<TeamOutlined style={{ color: "#0f766e" }} />}
                                onClick={() => onAssignZonePersonas(activeZoneObj.id!)}
                                style={{ paddingInline: 4, height: 22, fontSize: 11 }}
                            >
                                Gắn người
                            </Button>
                        )}
                    </Space>
                </div>
            )}

            {/* Designer Footer Hint */}
            {interactionMode === "designer" && (
                <div
                    data-testid="iso-designer-hint"
                    style={{
                        position: "absolute",
                        left: 10,
                        bottom: 10,
                        background: "rgba(255, 255, 255, 0.9)",
                        border: "1px solid #cbd5e1",
                        borderRadius: 6,
                        padding: "2px 8px",
                        fontSize: 11,
                        color: "#334155",
                        pointerEvents: "none",
                        zIndex: 17,
                        maxWidth: "calc(100% - 20px)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                    }}
                >
                    Click tòa nhà để mở Studio Stamp / Sửa · Kéo để di chuyển · Lăn chuột để zoom
                </div>
            )}
        </div>
    );
};
