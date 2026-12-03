import {
    AimOutlined,
    BgColorsOutlined,
    CloseOutlined,
    CompassOutlined,
    EditOutlined,
    HistoryOutlined,
    MessageOutlined,
    TeamOutlined,
    ZoomInOutlined,
    ZoomOutOutlined,
} from "@ant-design/icons";
import { Alert, Button, Grid, Space, Tag, Tooltip } from "antd";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type {
    AgentStatusRow,
    WorldEventsState,
} from "../../../services/urbanSimApi";
import type { IsoRotationAngle } from "../utils/isometricDioramaRenderer";
import { ThreeCommArcLayerController } from "../utils/commArcVisuals";
import { IsometricStampCache, resolveZoneStampUrlForAngle } from "../utils/isometricStampLoader";
import type { ThreeCameraPose } from "../utils/playbackCanvasRenderer";
import type {
    CanvasSpeechBubble,
    CanvasThoughtBubble,
    PositionedAgent,
    ReplayCommArc,
    ReplayEventBadge,
} from "../utils/playbackEngine";
import {
    applyDioramaLightingInPlace,
    type Billboard3DController,
    buildBillboardStampGroup,
    buildCheckpointsLayer3D,
    buildDioramaTerrainGroup,
    buildParametricBuildingGroup,
    disposeThreeObject,
    loadGlbBuildingGroup,
    normalizeClient3DSpec,
    setBuildingGroupCutaway,
    ThreePhysicalAssetsLayerController,
    toWorldXZ,
    updateBillboardTowardCamera,
} from "../utils/threeDioramaBuilder";
import { ThreeEventVfxController } from "../utils/threeEventVfx";
import {
    type ArticulatedHumanoidRig,
    buildArticulatedHumanoidRig,
    resolveHumanoidAnimState,
    updateHumanoidRigPose,
} from "../utils/threeHumanoidRig";
import {
    createThreePbrPipeline,
    type ThreePbrPipelineController,
    type ThreePerfTelemetry,
    type ThreeQualityTier,
} from "../utils/threePbrPipeline";
import { compileUrbanWorldScene, type ZoneSceneInput } from "../utils/urbanWorldScene";
import type { IsometricUrbanMapCanvasProps } from "./IsometricUrbanMapCanvas";

export interface ThreeUrbanDioramaCanvasProps extends IsometricUrbanMapCanvasProps {
    onFallbackTo25D?: () => void;
    cameraPoseRef?: React.MutableRefObject<ThreeCameraPose | null>;
}

function detectWebGLSupported(): boolean {
    try {
        const c = document.createElement("canvas");
        return Boolean(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
    } catch {
        return false;
    }
}

interface AgentMotion3DState {
    x: number;
    z: number;
    targetX: number;
    targetZ: number;
    phase: number;
    rig: ArticulatedHumanoidRig;
    agent: AgentStatusRow;
}

interface HudFrameData {
    agents: PositionedAgent[];
    commArcs: ReplayCommArc[];
    speechBubbles: CanvasSpeechBubble[];
    thoughtBubbles: CanvasThoughtBubble[];
    eventBadges: ReplayEventBadge[];
    worldEvents?: WorldEventsState;
}

function drawRoundedHudRect(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    r: number
): void {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
}

export const ThreeUrbanDioramaCanvas: React.FC<ThreeUrbanDioramaCanvasProps> = ({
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
    showCheckpoints = true,
    showZoneLabels = true,
    showAgentNames = true,
    showBubbles = true,
    followAgentId = null,
    selectedAgentId = null,
    scientificTruth = null,
    aspectRatio = 1.6,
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
    minHeight = 460,
    placedAssets,
    vehicles,
    livePhysicalAssets = null,
    wsStreamConnected = false,
    onFallbackTo25D,
    cameraPoseRef,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = !screens.md;
    const containerRef = useRef<HTMLDivElement | null>(null);
    const hudCanvasRef = useRef<HTMLCanvasElement | null>(null);
    const pbrPipelineRef = useRef<ThreePbrPipelineController | null>(null);

    const [webglOk] = useState<boolean>(() => detectWebGLSupported());
    const [webglLost, setWebglLost] = useState<boolean>(false);
    const [tiltMode, setTiltMode] = useState<"perspective" | "birdseye">("perspective");
    const [activeAngleDeg, setActiveAngleDeg] = useState<IsoRotationAngle>(0);
    const [perfHud, setPerfHud] = useState<ThreePerfTelemetry & { vfxCount: number }>({
        fps: 60,
        qualityTier: "HIGH",
        drawCalls: 0,
        triangles: 0,
        autoDowngraded: false,
        bloomEnabled: true,
        vfxCount: 0,
    });

    const handleCycleQuality = useCallback(() => {
        const order: ThreeQualityTier[] = ["HIGH", "MEDIUM", "LOW"];
        const next = order[(order.indexOf(perfHud.qualityTier) + 1) % order.length];
        pbrPipelineRef.current?.setQualityTier(next, true);
        setPerfHud((prev) => ({ ...prev, qualityTier: next, autoDowngraded: false }));
    }, [perfHud.qualityTier]);

    const compiledScene = useMemo(() => {
        const inputs: ZoneSceneInput[] = (zones || []).map((z) => ({ ...z }));
        return compileUrbanWorldScene(inputs, checkpoints || [], aspectRatio || 1.6);
    }, [zones, checkpoints, aspectRatio]);

    const lightingBucket = useMemo<"day" | "dusk" | "night">(() => {
        if (!showAmbience) return "day";
        const h = Number(clockHour ?? 10);
        if (h < 6 || h >= 19) return "night";
        if (h >= 17 || h < 7) return "dusk";
        return "day";
    }, [clockHour, showAmbience]);

    const closedCheckpointKeys = useMemo(() => {
        const closed = new Set<string>(worldEvents?.closed_checkpoints || []);
        const hazards = worldEvents?.zone_hazards || {};
        for (const cp of checkpoints || []) {
            if (cp.zone_key && hazards[cp.zone_key]?.close_checkpoints) {
                closed.add(cp.checkpoint_key);
            }
        }
        return closed;
    }, [worldEvents, checkpoints]);

    const closedCheckpointSig = useMemo(
        () => Array.from(closedCheckpointKeys).sort().join("|"),
        [closedCheckpointKeys]
    );

    // Live mutable refs read at 60 FPS inside WebGL loop without triggering scene rebuilds
    const livePropsRef = useRef({
        positionedAgents,
        commArcs,
        eventBadges,
        speechBubbles,
        thoughtBubbles,
        worldEvents,
        clockHour,
        showAmbience,
        showCommArcs,
        showCheckpoints,
        showZoneLabels,
        showAgentNames,
        showBubbles,
        followAgentId,
        selectedAgentId,
        selectedZoneId,
        interactionMode,
        checkpoints,
        lightingBucket,
        closedCheckpointKeys,
        closedCheckpointSig,
        placedAssets,
        vehicles,
        livePhysicalAssets,
    });

    useEffect(() => {
        livePropsRef.current = {
            positionedAgents,
            commArcs,
            eventBadges,
            speechBubbles,
            thoughtBubbles,
            worldEvents,
            clockHour,
            showAmbience,
            showCommArcs,
            showCheckpoints,
            showZoneLabels,
            showAgentNames,
            showBubbles,
            followAgentId,
            selectedAgentId,
            selectedZoneId,
            interactionMode,
            checkpoints,
            lightingBucket,
            closedCheckpointKeys,
            closedCheckpointSig,
            placedAssets,
            vehicles,
            livePhysicalAssets,
        };
    });

    const callbacksRef = useRef({
        onSelectAgent,
        onSelectZone,
        liveEvalRef,
        cameraPoseRef,
    });
    useEffect(() => {
        callbacksRef.current = { onSelectAgent, onSelectZone, liveEvalRef, cameraPoseRef };
    });

    const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
    const controlsRef = useRef<OrbitControls | null>(null);
    const stampCache = useMemo(() => new IsometricStampCache(), []);

    const followAgentObj = useMemo(() => {
        if (followAgentId == null) return null;
        return positionedAgents.find((p) => p.agent.agent_id === followAgentId)?.agent || null;
    }, [positionedAgents, followAgentId]);

    const selectedAgentObj = useMemo(() => {
        if (selectedAgentId == null) return null;
        return positionedAgents.find((p) => p.agent.agent_id === selectedAgentId)?.agent || null;
    }, [positionedAgents, selectedAgentId]);

    const selectedZoneObj = useMemo(() => {
        if (!selectedZoneId) return null;
        return (
            zones.find((z) => z.id === selectedZoneId || z.zone_key === selectedZoneId) || null
        );
    }, [zones, selectedZoneId]);

    // Orbit camera helper controls
    const snapCameraAngle = useCallback((deg: IsoRotationAngle, modeOverride?: "perspective" | "birdseye") => {
        const cam = cameraRef.current;
        const ctrl = controlsRef.current;
        if (!cam || !ctrl) return;
        const target = ctrl.target;
        const offset = cam.position.clone().sub(target);
        const minRad = livePropsRef.current.followAgentId != null ? 18 : 42;
        const radius = Math.max(minRad, Math.min(200, offset.length()));
        const az = ((45 + deg) * Math.PI) / 180;
        const mode = modeOverride || tiltMode;
        const polar = mode === "birdseye" ? 0.42 : 0.92;
        const sinP = Math.sin(polar);
        cam.position.set(
            target.x + radius * sinP * Math.sin(az),
            target.y + radius * Math.cos(polar),
            target.z + radius * sinP * Math.cos(az)
        );
        ctrl.update();
        setActiveAngleDeg(deg);
    }, [tiltMode]);

    const applyFollowDistancePreset = useCallback((preset: "closeup" | "medium") => {
        const cam = cameraRef.current;
        const ctrl = controlsRef.current;
        if (!cam || !ctrl) return;
        const offset = cam.position.clone().sub(ctrl.target);
        const currentAz = Math.atan2(offset.x, offset.z);
        const radius = preset === "closeup" ? 22 : 48;
        const polar = preset === "closeup" ? 1.04 : 0.88;
        const sinP = Math.sin(polar);
        cam.position.set(
            ctrl.target.x + radius * sinP * Math.sin(currentAz),
            ctrl.target.y + radius * Math.cos(polar),
            ctrl.target.z + radius * sinP * Math.cos(currentAz)
        );
        ctrl.update();
    }, []);

    const handleToggleTilt = useCallback(() => {
        const nextMode = tiltMode === "perspective" ? "birdseye" : "perspective";
        setTiltMode(nextMode);
        snapCameraAngle(activeAngleDeg, nextMode);
    }, [tiltMode, activeAngleDeg, snapCameraAngle]);

    const handleZoomDelta = useCallback((factor: number) => {
        const cam = cameraRef.current;
        const ctrl = controlsRef.current;
        if (!cam || !ctrl) return;
        const offset = cam.position.clone().sub(ctrl.target);
        const dist = offset.length();
        const nextDist = Math.max(14, Math.min(230, dist * factor));
        offset.setLength(nextDist);
        cam.position.copy(ctrl.target).add(offset);
        ctrl.update();
    }, []);

    const handleResetView = useCallback(() => {
        const ctrl = controlsRef.current;
        const cam = cameraRef.current;
        if (!ctrl || !cam) return;
        ctrl.target.set(0, 3, 0);
        setTiltMode("perspective");
        setActiveAngleDeg(0);
        const radius = isMobile ? 148 : 126;
        const az = (45 * Math.PI) / 180;
        const polar = 0.92;
        cam.position.set(
            radius * Math.sin(polar) * Math.sin(az),
            3 + radius * Math.cos(polar),
            radius * Math.sin(polar) * Math.cos(az)
        );
        ctrl.update();
    }, [isMobile]);

    // Main WebGL Scene + 60fps Loop
    const zoneTopYRef = useRef<Map<string, number>>(new Map());
    const highlightGroupRef = useRef<THREE.Group | null>(null);

    useEffect(() => {
        const host = containerRef.current;
        if (!host || !webglOk || webglLost) return;

        let cancelled = false;
        const abortCtrl = new AbortController();
        const initLighting = livePropsRef.current.lightingBucket;
        const initClosedKeys = livePropsRef.current.closedCheckpointKeys;
        const initClosedSig = livePropsRef.current.closedCheckpointSig;
        const isNight = initLighting === "night";
        const isDusk = initLighting === "dusk";

        const rectW = Math.max(320, host.clientWidth || 720);
        const rectH = Math.max(minHeight, host.clientHeight || minHeight);

        const scene = new THREE.Scene();
        scene.background = new THREE.Color(isNight ? "#0b1326" : isDusk ? "#f3d5b5" : "#eaf3fb");

        const camera = new THREE.PerspectiveCamera(40, rectW / rectH, 0.5, 650);
        cameraRef.current = camera;

        const renderer = new THREE.WebGLRenderer({
            antialias: true,
            alpha: false,
            preserveDrawingBuffer: true,
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(rectW, rectH);
        renderer.shadowMap.enabled = true;
        renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        renderer.outputColorSpace = THREE.SRGBColorSpace;

        const pbrPipeline = createThreePbrPipeline(renderer, scene, camera, rectW, rectH, "HIGH");
        pbrPipeline.applyLightingTier(initLighting, 0);
        pbrPipelineRef.current = pbrPipeline;

        const domEl = renderer.domElement;
        domEl.style.display = "block";
        domEl.style.width = "100%";
        domEl.style.height = "100%";
        host.replaceChildren(domEl);

        const onContextLost = (e: Event) => {
            e.preventDefault();
            setWebglLost(true);
        };
        domEl.addEventListener("webglcontextlost", onContextLost);

        const controls = new OrbitControls(camera, domEl);
        controls.enableDamping = true;
        controls.dampingFactor = 0.08;
        controls.minPolarAngle = 0.25;
        controls.maxPolarAngle = 1.35;
        controls.minDistance = 14;
        controls.maxDistance = 235;
        controls.target.set(0, 3, 0);
        controlsRef.current = controls;

        const initRadius = isMobile ? 148 : 126;
        const initAz = (45 * Math.PI) / 180;
        const initPolar = 0.92;
        camera.position.set(
            initRadius * Math.sin(initPolar) * Math.sin(initAz),
            3 + initRadius * Math.cos(initPolar),
            initRadius * Math.sin(initPolar) * Math.cos(initAz)
        );
        controls.update();

        // Atmospheric Lighting
        const hemi = new THREE.HemisphereLight(
            isNight ? "#64748b" : isDusk ? "#fde68a" : "#ffffff",
            isNight ? "#0f172a" : "#64748b",
            isNight ? 0.52 : 0.96
        );
        const dir = new THREE.DirectionalLight(
            isNight ? "#93c5fd" : isDusk ? "#fdba74" : "#fffbeb",
            isNight ? 0.55 : 1.3
        );
        dir.position.set(68, 105, 58);
        dir.castShadow = true;
        dir.shadow.mapSize.set(1024, 1024);
        dir.shadow.camera.near = 10;
        dir.shadow.camera.far = 320;
        dir.shadow.camera.left = -100;
        dir.shadow.camera.right = 100;
        dir.shadow.camera.top = 100;
        dir.shadow.camera.bottom = -100;
        scene.add(hemi, dir);

        // Terrain, walkways, zone pads, trees, lamps + separate updatable Checkpoints layer
        const terrainGroup = buildDioramaTerrainGroup(compiledScene, isNight, isDusk, initClosedKeys, false);
        scene.add(terrainGroup);
        const checkpointsLayer = buildCheckpointsLayer3D(compiledScene, initClosedKeys);
        scene.add(checkpointsLayer);

        let lastAppliedLighting = initLighting;
        let lastAppliedClosedSig = initClosedSig;
        let lastFollowedId: number | null = null;

        // Buildings Layer (3-tier: GLB -> stamp_billboard -> Parametric 3D)
        const buildingsGroup = new THREE.Group();
        scene.add(buildingsGroup);
        const billboardControllers: Array<{ ctrl: Billboard3DController; worldPos: THREE.Vector3 }> = [];
        const zoneTopMap = new Map<string, number>();
        const zoneHolderByKey = new Map<string, THREE.Group>();
        let activeCutawayZoneKey: string | null = null;

        const ar = compiledScene.aspectRatio || 1.6;
        for (const cz of compiledScene.zones) {
            const center = toWorldXZ(cz.bbox.cx, cz.bbox.cy, ar);
            const wWorld = Math.max(4, cz.bbox.w * ar);
            const dWorld = Math.max(4, cz.bbox.h);

            const holder = new THREE.Group();
            holder.position.set(center.x, 0.24, center.z);
            holder.userData = { pickKind: "zone", zoneId: cz.id, zoneKey: cz.zoneKey };
            buildingsGroup.add(holder);
            zoneHolderByKey.set(cz.zoneKey, holder);

            const fallbackSpec = normalizeClient3DSpec(cz.model3dSpec, cz.zoneType);
            const estHeight = Math.max(5, fallbackSpec.tower.floors * fallbackSpec.tower.floor_height * 0.95);
            zoneTopMap.set(cz.zoneKey, estHeight);

            const attachParametric = () => {
                const paramGroup = buildParametricBuildingGroup(fallbackSpec, wWorld, dWorld, {
                    isNight: livePropsRef.current.lightingBucket === "night",
                    baseFillColor: cz.material.wallStroke,
                });
                paramGroup.traverse((n) => {
                    n.userData = { ...n.userData, pickKind: "zone", zoneId: cz.id, zoneKey: cz.zoneKey };
                });
                holder.add(paramGroup);
                const box = new THREE.Box3().setFromObject(paramGroup);
                zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
            };

            if (cz.model3dSource === "glb_upload" && cz.model3dGlbUrl) {
                loadGlbBuildingGroup(cz.model3dGlbUrl, wWorld, dWorld, abortCtrl.signal)
                    .then((glbG) => {
                        if (cancelled) {
                            disposeThreeObject(glbG);
                            return;
                        }
                        glbG.traverse((n) => {
                            n.userData = { ...n.userData, pickKind: "zone", zoneId: cz.id, zoneKey: cz.zoneKey };
                        });
                        holder.add(glbG);
                        const box = new THREE.Box3().setFromObject(glbG);
                        zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
                    })
                    .catch(() => {
                        if (!cancelled && !abortCtrl.signal.aborted) {
                            attachParametric();
                        }
                    });
            } else if (cz.model3dSource === "stamp_billboard" && (cz.stampUrl || cz.stampAngleUrls)) {
                const angles: IsoRotationAngle[] = [0, 90, 180, 270];
                const stampInput = {
                    zone_key: cz.zoneKey,
                    stamp_image_url: cz.stampUrl,
                    stamp_angle_urls: cz.stampAngleUrls,
                    stamp_scale: cz.stampScale,
                    stamp_anchor_x: cz.stampAnchorX,
                    stamp_anchor_y: cz.stampAnchorY,
                    stamp_version: cz.stampVersion,
                };
                Promise.all(
                    angles.map(async (ang) => {
                        const key = String(ang) as "0" | "90" | "180" | "270";
                        const url = resolveZoneStampUrlForAngle(stampInput, ang);
                        if (!url) return [key, null] as const;
                        try {
                            const loaded = await stampCache.load(url, abortCtrl.signal);
                            if (!loaded) return [key, null] as const;
                            const tex = new THREE.CanvasTexture(loaded);
                            tex.colorSpace = THREE.SRGBColorSpace;
                            tex.needsUpdate = true;
                            return [key, tex] as const;
                        } catch {
                            return [key, null] as const;
                        }
                    })
                )
                    .then((pairs) => {
                        if (cancelled || abortCtrl.signal.aborted) {
                            pairs.forEach(([, t]) => t?.dispose());
                            return;
                        }
                        const texMap: Partial<Record<"0" | "90" | "180" | "270", THREE.Texture>> = {};
                        for (const [ang, t] of pairs) {
                            if (t) texMap[ang] = t;
                        }
                        if (Object.keys(texMap).length === 0) {
                            attachParametric();
                            return;
                        }
                        const ctrl = buildBillboardStampGroup(cz, wWorld, dWorld, texMap);
                        ctrl.group.traverse((n) => {
                            n.userData = { ...n.userData, pickKind: "zone", zoneId: cz.id, zoneKey: cz.zoneKey };
                        });
                        holder.add(ctrl.group);
                        billboardControllers.push({ ctrl, worldPos: new THREE.Vector3(center.x, 0.24, center.z) });
                        const box = new THREE.Box3().setFromObject(ctrl.group);
                        zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
                    })
                    .catch(() => {
                        if (!cancelled && !abortCtrl.signal.aborted) attachParametric();
                    });
            } else {
                attachParametric();
            }
        }
        zoneTopYRef.current = zoneTopMap;

        // Designer selected zone highlight ring
        const highlightGroup = new THREE.Group();
        highlightGroupRef.current = highlightGroup;
        scene.add(highlightGroup);

        // Agents, Physical Assets/Vehicles, Volumetric Event VFX & Dynamic COMM Arcs Layers
        const agentsLayer = new THREE.Group();
        const commLayer = new THREE.Group();
        const assetsLayerCtrl = new ThreePhysicalAssetsLayerController();
        const eventVfxCtrl = new ThreeEventVfxController();
        scene.add(agentsLayer, commLayer, assetsLayerCtrl.root, eventVfxCtrl.root);
        const commArcController = new ThreeCommArcLayerController(commLayer);
        const agentMotionMap = new Map<number, AgentMotion3DState>();
        let lastPerfPushTs = 0;

        // Raycaster click-vs-drag picking
        const raycaster = new THREE.Raycaster();
        let downPos: { x: number; y: number } | null = null;
        const onPointerDown = (e: PointerEvent) => {
            downPos = { x: e.clientX, y: e.clientY };
        };
        const onPointerUp = (e: PointerEvent) => {
            if (!downPos) return;
            const dist = Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y);
            downPos = null;
            if (dist > 5) return; // drag orbit/pan, not click

            const rect = domEl.getBoundingClientRect();
            const ndcX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
            const ndcY = -((e.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1;
            raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), camera);

            const lp = livePropsRef.current;
            const cbs = callbacksRef.current;

            if (lp.interactionMode === "designer") {
                const hits = raycaster.intersectObjects([buildingsGroup, terrainGroup], true);
                let pickedZoneId: string | null = null;
                for (const hit of hits) {
                    let obj: THREE.Object3D | null = hit.object;
                    while (obj) {
                        if (obj.userData?.pickKind === "zone" && obj.userData.zoneId) {
                            pickedZoneId = String(obj.userData.zoneId);
                            break;
                        }
                        obj = obj.parent;
                    }
                    if (pickedZoneId) break;
                }
                cbs.onSelectZone?.(pickedZoneId);
                return;
            }

            // Monitor mode: pick agent first
            const agentHits = raycaster.intersectObjects(agentsLayer.children, true);
            for (const hit of agentHits) {
                let obj: THREE.Object3D | null = hit.object;
                while (obj) {
                    if (obj.userData?.pickKind === "agent" && typeof obj.userData.agentId === "number") {
                        cbs.onSelectAgent?.(obj.userData.agentId);
                        return;
                    }
                    obj = obj.parent;
                }
            }
        };
        domEl.addEventListener("pointerdown", onPointerDown);
        domEl.addEventListener("pointerup", onPointerUp);

        const resizeObserver = new ResizeObserver(() => {
            if (!containerRef.current) return;
            const nw = Math.max(240, containerRef.current.clientWidth || rectW);
            const nh = Math.max(240, containerRef.current.clientHeight || rectH);
            camera.aspect = nw / nh;
            camera.updateProjectionMatrix();
            pbrPipeline.resize(nw, nh);
        });
        resizeObserver.observe(host);

        let lastTs = performance.now();
        let raf = 0;
        const projVec = new THREE.Vector3();

        const syncDesignerZoneHighlight = (selId: string | null | undefined) => {
            while (highlightGroup.children.length > 0) {
                const ch = highlightGroup.children[0];
                highlightGroup.remove(ch);
                disposeThreeObject(ch);
            }
            if (!selId) return;
            const targetZone = compiledScene.zones.find((cz) => cz.id === selId || cz.zoneKey === selId);
            if (!targetZone) return;
            const c = toWorldXZ(targetZone.bbox.cx, targetZone.bbox.cy, ar);
            const w = targetZone.bbox.w * ar + 1.4;
            const d = targetZone.bbox.h + 1.4;
            const ringGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(w, 0.7, d));
            const ringMat = new THREE.LineBasicMaterial({ color: "#f59e0b" });
            const wire = new THREE.LineSegments(ringGeo, ringMat);
            wire.position.set(c.x, 0.55, c.z);
            highlightGroup.add(wire);
        };
        let lastHighlightedZoneId: string | null | undefined = undefined;

        const renderHudOverlay = (hudData: HudFrameData) => {
            const hud = hudCanvasRef.current;
            if (!hud) return;
            const cw = Math.max(240, domEl.clientWidth || rectW);
            const ch = Math.max(240, domEl.clientHeight || rectH);
            const dpr = Math.min(window.devicePixelRatio || 1, 2);
            if (hud.width !== Math.round(cw * dpr) || hud.height !== Math.round(ch * dpr)) {
                hud.width = Math.round(cw * dpr);
                hud.height = Math.round(ch * dpr);
            }
            const ctx = hud.getContext("2d");
            if (!ctx) return;
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, cw, ch);

            const lp = livePropsRef.current;
            const placedLabels: Array<{ x: number; y: number; w: number; h: number }> = [];
            const overlapsLabel = (rx: number, ry: number, rw: number, rh: number) =>
                placedLabels.some((r) => !(rx + rw < r.x || rx > r.x + r.w || ry + rh < r.y || ry > r.y + r.h));

            const toScreen = (wx: number, wy: number, wz: number) => {
                projVec.set(wx, wy, wz).project(camera);
                if (projVec.z < -1 || projVec.z > 1) return null;
                return {
                    sx: (projVec.x * 0.5 + 0.5) * cw,
                    sy: (-projVec.y * 0.5 + 0.5) * ch,
                };
            };

            // 1. Zone labels
            if (lp.showZoneLabels) {
                ctx.font = "600 11px Inter, system-ui, sans-serif";
                ctx.textBaseline = "middle";
                for (const cz of compiledScene.zones) {
                    const c = toWorldXZ(cz.bbox.cx, cz.bbox.cy, ar);
                    const topY = (zoneTopMap.get(cz.zoneKey) || 8) + 1.8;
                    const pt = toScreen(c.x, topY, c.z);
                    if (!pt || pt.sx < -40 || pt.sx > cw + 40 || pt.sy < 12 || pt.sy > ch - 12) continue;
                    const txt = cz.name.length > 26 ? `${cz.name.slice(0, 24)}…` : cz.name;
                    const tw = ctx.measureText(txt).width + 14;
                    const th = 20;
                    const rx = pt.sx - tw / 2;
                    const ry = pt.sy - th / 2;
                    if (overlapsLabel(rx, ry, tw, th)) continue;
                    placedLabels.push({ x: rx, y: ry, w: tw, h: th });

                    const isSel = lp.selectedZoneId && (cz.id === lp.selectedZoneId || cz.zoneKey === lp.selectedZoneId);
                    ctx.save();
                    drawRoundedHudRect(ctx, rx, ry, tw, th, 9);
                    ctx.fillStyle = isSel ? "rgba(254, 243, 199, 0.96)" : "rgba(255, 255, 255, 0.9)";
                    ctx.fill();
                    ctx.lineWidth = isSel ? 1.8 : 1;
                    ctx.strokeStyle = isSel ? "#d97706" : cz.material.wallStroke;
                    ctx.stroke();
                    ctx.fillStyle = "#0f172a";
                    ctx.textAlign = "center";
                    ctx.fillText(txt, pt.sx, pt.sy + 0.5);
                    ctx.restore();
                }
            }

            // 2. Closed checkpoints badge
            if (lp.showCheckpoints) {
                ctx.font = "700 10px Inter, system-ui, sans-serif";
                for (const cp of compiledScene.landmarks) {
                    if (!lp.closedCheckpointKeys.has(cp.checkpointKey)) continue;
                    const wp = toWorldXZ(cp.x, cp.y, ar);
                    const pt = toScreen(wp.x, 3.6, wp.z);
                    if (!pt) continue;
                    ctx.save();
                    drawRoundedHudRect(ctx, pt.sx - 28, pt.sy - 10, 56, 18, 6);
                    ctx.fillStyle = "rgba(220, 38, 38, 0.92)";
                    ctx.fill();
                    ctx.fillStyle = "#ffffff";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    ctx.fillText("⚠ Đóng", pt.sx, pt.sy - 1);
                    ctx.restore();
                }
            }

            // 3. Agent names & speech/thought bubbles
            const bubbleTextByAgent = new Map<number, { kind: "speech" | "thought"; text: string }>();
            if (lp.showBubbles) {
                for (const sp of hudData.speechBubbles) {
                    if (!bubbleTextByAgent.has(sp.agentId)) {
                        bubbleTextByAgent.set(sp.agentId, { kind: "speech", text: sp.text });
                    }
                }
                for (const th of hudData.thoughtBubbles) {
                    if (!bubbleTextByAgent.has(th.agentId)) {
                        bubbleTextByAgent.set(th.agentId, { kind: "thought", text: th.text });
                    }
                }
            }

            ctx.font = "600 10px Inter, system-ui, sans-serif";
            for (const p of hudData.agents) {
                const st = agentMotionMap.get(p.agent.agent_id);
                if (!st) continue;
                const pt = toScreen(st.x, 3.0, st.z);
                if (!pt || pt.sx < -30 || pt.sx > cw + 30 || pt.sy < 12 || pt.sy > ch - 12) continue;

                const isSel = lp.selectedAgentId === p.agent.agent_id;
                if (lp.showAgentNames || isSel) {
                    const shortName = p.agent.full_name.split(" ").slice(-2).join(" ");
                    const tw = ctx.measureText(shortName).width + 10;
                    const rx = pt.sx - tw / 2;
                    const ry = pt.sy - 8;
                    if (!overlapsLabel(rx, ry, tw, 16) || isSel) {
                        placedLabels.push({ x: rx, y: ry, w: tw, h: 16 });
                        ctx.save();
                        drawRoundedHudRect(ctx, rx, ry, tw, 16, 6);
                        ctx.fillStyle = isSel ? "rgba(245, 158, 11, 0.95)" : "rgba(15, 23, 42, 0.78)";
                        ctx.fill();
                        ctx.fillStyle = "#ffffff";
                        ctx.textAlign = "center";
                        ctx.textBaseline = "middle";
                        ctx.fillText(shortName, pt.sx, ry + 8.5);
                        ctx.restore();
                    }
                }

                const bub = bubbleTextByAgent.get(p.agent.agent_id);
                if (bub && bub.text) {
                    const snippet = bub.text.length > 34 ? `${bub.text.slice(0, 32)}…` : bub.text;
                    const bw = ctx.measureText(snippet).width + 14;
                    const rx = pt.sx - bw / 2;
                    const ry = pt.sy - 30;
                    if (!overlapsLabel(rx, ry, bw, 18)) {
                        placedLabels.push({ x: rx, y: ry, w: bw, h: 18 });
                        ctx.save();
                        drawRoundedHudRect(ctx, rx, ry, bw, 18, 8);
                        ctx.fillStyle = bub.kind === "speech" ? "rgba(255,255,255,0.95)" : "rgba(243,232,255,0.95)";
                        ctx.fill();
                        ctx.lineWidth = 1;
                        ctx.strokeStyle = bub.kind === "speech" ? "#3b82f6" : "#9333ea";
                        ctx.stroke();
                        ctx.fillStyle = "#1e293b";
                        ctx.textAlign = "center";
                        ctx.textBaseline = "middle";
                        ctx.fillText(snippet, pt.sx, ry + 9.5);
                        ctx.restore();
                    }
                }
            }
        };

        const resolveCommEndpoint = (agentId: number, fallbackX: number, fallbackY: number, out: THREE.Vector3) => {
            const st = agentMotionMap.get(agentId);
            if (st) {
                out.set(st.x, 2.2, st.z);
                return;
            }
            const wp = toWorldXZ(fallbackX, fallbackY, ar);
            out.set(wp.x, 2.2, wp.z);
        };

        const animate = (now: number) => {
            if (cancelled) return;
            raf = window.requestAnimationFrame(animate);
            const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
            lastTs = now;

            const lp = livePropsRef.current;
            const liveFn = callbacksRef.current.liveEvalRef?.current;
            const liveFrame = liveFn ? liveFn() : null;

            const frameAgents = liveFrame ? liveFrame.positionedAgents : lp.positionedAgents;
            const frameArcs = liveFrame ? liveFrame.activeCommArcs : lp.commArcs;
            const frameSpeech = liveFrame ? liveFrame.activeSpeechBubbles : lp.speechBubbles;
            const frameThought = liveFrame ? liveFrame.activeThoughtBubbles : lp.thoughtBubbles;
            const frameEvents = liveFrame ? liveFrame.activeEventBadges : lp.eventBadges;

            // Sync articulated 10-state SkinnedMesh humanoid rigs with live held tools
            const activeIds = new Set<number>();
            const timeSec = now / 1000;
            const speechSet = new Set(frameSpeech.map((s) => s.agentId));
            const invMap = lp.livePhysicalAssets?.agent_inventory || {};
            const vehMap = lp.livePhysicalAssets?.agent_vehicles || {};
            const qMap = lp.livePhysicalAssets?.agent_queue_waits || {};
            const zoneHazards = lp.worldEvents?.zone_hazards || {};

            for (const pa of frameAgents) {
                const aid = pa.agent.agent_id;
                activeIds.add(aid);
                const wp = toWorldXZ(pa.renderX, pa.renderY, ar);
                let st = agentMotionMap.get(aid);
                if (!st) {
                    const rig = buildArticulatedHumanoidRig(pa.agent, lp.selectedAgentId === aid);
                    rig.group.position.set(wp.x, 0.22, wp.z);
                    agentsLayer.add(rig.group);
                    st = { x: wp.x, z: wp.z, targetX: wp.x, targetZ: wp.z, phase: (aid * 1.3) % 6.28, rig, agent: pa.agent };
                    agentMotionMap.set(aid, st);
                } else {
                    st.targetX = wp.x;
                    st.targetZ = wp.z;
                    st.agent = pa.agent;
                }

                const dx = st.targetX - st.x;
                const dz = st.targetZ - st.z;
                const dist = Math.hypot(dx, dz);
                const inMotion = dist > 0.04;
                if (inMotion) {
                    const step = Math.min(1, dt * 7.5);
                    st.x += dx * step;
                    st.z += dz * step;
                    st.phase += dt * 11;
                    st.rig.bodyGroup.rotation.y = Math.atan2(dx, dz);
                } else {
                    st.x = st.targetX;
                    st.z = st.targetZ;
                }
                st.rig.group.position.set(st.x, 0.22, st.z);

                const aidKey = String(aid);
                const inv = invMap[aidKey] || [];
                const hzLevel = Number(zoneHazards[pa.agent.current_zone || ""]?.hazard_level || 0);
                const animState = resolveHumanoidAnimState({
                    lifeState: pa.agent.life_state,
                    inMotion,
                    inventory: inv,
                    hasVehicle: Boolean(vehMap[aidKey]),
                    hasQueueWait: Boolean(qMap[aidKey]),
                    zoneHazardLevel: hzLevel,
                    hasSpeech: speechSet.has(aid),
                });
                updateHumanoidRigPose(st.rig, animState, st.phase, timeSec, inv[0] || null);

                const isSel = lp.selectedAgentId === aid || lp.followAgentId === aid;
                const ringMat = st.rig.ring.material as THREE.MeshBasicMaterial;
                ringMat.opacity = isSel ? 0.95 : 0;
                ringMat.color.set(lp.selectedAgentId === aid ? "#f59e0b" : "#38bdf8");
            }

            for (const [aid, st] of agentMotionMap.entries()) {
                if (!activeIds.has(aid)) {
                    agentsLayer.remove(st.rig.group);
                    disposeThreeObject(st.rig.group);
                    agentMotionMap.delete(aid);
                }
            }

            // Update live 3D Physical Assets/Vehicles & Volumetric Event VFX (Playhead-accurate for INV-H03)
            const activePhysicalAssets = liveFrame?.physicalAssets ?? lp.livePhysicalAssets;
            assetsLayerCtrl.update({
                dt,
                aspectRatio: ar,
                isNightOrDusk: lp.lightingBucket !== "day",
                livePhysicalAssets: activePhysicalAssets,
                staticAssets: lp.placedAssets,
                staticVehicles: lp.vehicles,
            });
            const vfxSummary = eventVfxCtrl.update({
                dt,
                timeSec,
                compiledScene,
                worldEvents: liveFrame ? liveFrame.worldEvents : lp.worldEvents,
                livePhysicalAssets: activePhysicalAssets,
                staticAssets: lp.placedAssets,
                staticVehicles: lp.vehicles,
            });

            // Update lighting & checkpoints in-place without recreating camera/renderer!
            if (lp.lightingBucket !== lastAppliedLighting) {
                lastAppliedLighting = lp.lightingBucket;
                applyDioramaLightingInPlace(
                    scene,
                    hemi,
                    dir,
                    lp.lightingBucket === "night",
                    lp.lightingBucket === "dusk"
                );
                pbrPipeline.applyLightingTier(lp.lightingBucket, vfxSummary.maxHazardIntensity);
            }

            if (lp.closedCheckpointSig !== lastAppliedClosedSig) {
                lastAppliedClosedSig = lp.closedCheckpointSig;
                while (checkpointsLayer.children.length > 0) {
                    const ch = checkpointsLayer.children[0];
                    checkpointsLayer.remove(ch);
                    disposeThreeObject(ch);
                }
                checkpointsLayer.add(buildCheckpointsLayer3D(compiledScene, lp.closedCheckpointKeys));
            }

            // Designer selection box highlight
            if (lp.selectedZoneId !== lastHighlightedZoneId) {
                lastHighlightedZoneId = lp.selectedZoneId;
                syncDesignerZoneHighlight(lp.selectedZoneId);
            }

            // Follow agent smooth camera translation (preserves user's custom orbit azimuth/polar/zoom!)
            if (lp.followAgentId != null) {
                controls.enablePan = false;
                const fst = agentMotionMap.get(lp.followAgentId);
                if (fst) {
                    if (lastFollowedId !== lp.followAgentId) {
                        lastFollowedId = lp.followAgentId;
                        const initOffset = camera.position.clone().sub(controls.target);
                        if (initOffset.length() > 68) {
                            initOffset.setLength(44);
                            camera.position.copy(controls.target).add(initOffset);
                        }
                    }
                    const prevTarget = controls.target.clone();
                    controls.target.lerp(new THREE.Vector3(fst.x, 1.5, fst.z), Math.min(1, dt * 6.5));
                    const delta = controls.target.clone().sub(prevTarget);
                    camera.position.add(delta);
                }
            } else {
                controls.enablePan = true;
                lastFollowedId = null;
            }

            // Cutaway X-Ray translucency on building containing followed persona
            let nextCutawayZoneKey: string | null = null;
            if (lp.followAgentId != null) {
                const followedPa = frameAgents.find((pa) => pa.agent.agent_id === lp.followAgentId);
                if (followedPa && !followedPa.inTransit) {
                    const hitCz = compiledScene.zones.find(
                        (cz) =>
                            followedPa.renderX >= cz.bbox.minX - 0.5 &&
                            followedPa.renderX <= cz.bbox.maxX + 0.5 &&
                            followedPa.renderY >= cz.bbox.minY - 0.5 &&
                            followedPa.renderY <= cz.bbox.maxY + 0.5
                    );
                    if (hitCz) nextCutawayZoneKey = hitCz.zoneKey;
                }
            }
            if (nextCutawayZoneKey !== activeCutawayZoneKey) {
                if (activeCutawayZoneKey) {
                    const prevHolder = zoneHolderByKey.get(activeCutawayZoneKey);
                    if (prevHolder) setBuildingGroupCutaway(prevHolder, false);
                }
                if (nextCutawayZoneKey) {
                    const nextHolder = zoneHolderByKey.get(nextCutawayZoneKey);
                    if (nextHolder) setBuildingGroupCutaway(nextHolder, true);
                }
                activeCutawayZoneKey = nextCutawayZoneKey;
            }

            // Update billboards facing camera
            for (const item of billboardControllers) {
                updateBillboardTowardCamera(item.ctrl, camera.position, item.worldPos);
            }

            // Update COMM dashed arcs & screen-space clamped pulse beads every frame
            commArcController.update({
                arcs: frameArcs,
                showCommArcs: lp.showCommArcs,
                camera,
                viewportWidth: renderer.domElement.clientWidth || rectW,
                viewportHeight: renderer.domElement.clientHeight || rectH,
                timeSec: now / 1000,
                focusedAgentId: lp.followAgentId ?? lp.selectedAgentId ?? null,
                resolveEndpoint: resolveCommEndpoint,
            });

            controls.update();

            // Expose live camera pose for 3D Video Export without React re-renders
            const poseRef = callbacksRef.current.cameraPoseRef;
            if (poseRef) {
                const off = camera.position.clone().sub(controls.target);
                const d = Math.max(1, off.length());
                const pol = Math.acos(Math.max(-1, Math.min(1, off.y / d)));
                const azDeg = ((Math.atan2(off.x, off.z) * 180) / Math.PI - 45 + 360) % 360;
                poseRef.current = {
                    position: [camera.position.x, camera.position.y, camera.position.z],
                    target: [controls.target.x, controls.target.y, controls.target.z],
                    azimuthDeg: azDeg,
                    polarRad: pol,
                    distance: d,
                };
            }

            const telemetry = pbrPipeline.renderFrame(dt);
            if (now - lastPerfPushTs > 450) {
                lastPerfPushTs = now;
                setPerfHud({
                    ...telemetry,
                    vfxCount: vfxSummary.activeCount,
                });
            }

            renderHudOverlay({
                agents: frameAgents,
                commArcs: frameArcs,
                speechBubbles: frameSpeech,
                thoughtBubbles: frameThought,
                eventBadges: frameEvents,
                worldEvents: lp.worldEvents,
            });
        };

        raf = window.requestAnimationFrame(animate);

        return () => {
            cancelled = true;
            abortCtrl.abort();
            window.cancelAnimationFrame(raf);
            resizeObserver.disconnect();
            domEl.removeEventListener("webglcontextlost", onContextLost);
            domEl.removeEventListener("pointerdown", onPointerDown);
            domEl.removeEventListener("pointerup", onPointerUp);
            controls.dispose();
            commArcController.dispose();
            assetsLayerCtrl.dispose();
            eventVfxCtrl.dispose();
            pbrPipeline.dispose();
            pbrPipelineRef.current = null;
            disposeThreeObject(scene);
            renderer.dispose();
            if (domEl.parentNode === host) {
                host.removeChild(domEl);
            }
            cameraRef.current = null;
            controlsRef.current = null;
            highlightGroupRef.current = null;
        };
    }, [compiledScene, minHeight, isMobile, webglOk, webglLost, stampCache]);

    if (!webglOk || webglLost) {
        return (
            <div
                data-testid="three-webgl-fallback"
                style={{
                    minHeight,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    padding: 24,
                    background: "#f8fafc",
                    borderRadius: 12,
                    border: "1px solid #cbd5e1",
                }}
            >
                <Alert
                    type="warning"
                    showIcon
                    style={{ maxWidth: 520 }}
                    message="WebGL 3D không khả dụng trên thiết bị hoặc ngữ cảnh đồ họa vừa bị reset"
                    description="Bạn có thể chuyển về chế độ 2.5D Isometric mượt mà mà không mất dữ liệu bản đồ hay mô phỏng."
                    action={
                        onFallbackTo25D ? (
                            <Button size="small" type="primary" onClick={onFallbackTo25D}>
                                Quay về 2.5D Isometric
                            </Button>
                        ) : undefined
                    }
                />
            </div>
        );
    }

    return (
        <div
            data-testid="three-urban-diorama-canvas"
            style={{
                position: "relative",
                width: "100%",
                minHeight,
                height: "100%",
                borderRadius: 12,
                overflow: "hidden",
                border: "1px solid #cbd5e1",
                background: lightingBucket === "night" ? "#0b1326" : "#eaf3fb",
            }}
        >
            <div ref={containerRef} style={{ width: "100%", height: "100%", minHeight }} />
            <canvas
                ref={hudCanvasRef}
                style={{
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    pointerEvents: "none",
                }}
            />

            {/* Top-left Scientific Truth / Follow Camera Controls Banner */}
            <div
                style={{
                    position: "absolute",
                    top: 10,
                    left: 10,
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "flex-start",
                    gap: 6,
                    maxWidth: "calc(100% - 260px)",
                    pointerEvents: "none",
                }}
            >
                {!hideTruthBadge && scientificTruth && (
                    <Tag color={scientificTruth.dual_model_active ? "blue" : "gold"} style={{ margin: 0 }}>
                        {scientificTruth.calibration_label || "Mô phỏng 3D Tự do"}
                    </Tag>
                )}
                {/* Phase 4 (WI-09): Live 3D PBR Performance & Volumetric VFX HUD */}
                <div
                    data-testid="three-perf-hud"
                    style={{
                        pointerEvents: "auto",
                        display: "flex",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: 4,
                        padding: "3px 8px",
                        borderRadius: 8,
                        background: "rgba(15, 23, 42, 0.86)",
                        color: "#f8fafc",
                        border: "1px solid rgba(56, 189, 248, 0.45)",
                        fontSize: 11,
                        fontWeight: 600,
                    }}
                >
                    <span style={{ color: perfHud.fps >= 45 ? "#4ade80" : perfHud.fps >= 30 ? "#fbbf24" : "#f87171" }}>
                        {perfHud.fps} FPS
                    </span>
                    <span style={{ opacity: 0.45 }}>·</span>
                    <Tooltip title="Bấm để chuyển mức chất lượng PBR (HIGH / MEDIUM / LOW)">
                        <button
                            type="button"
                            data-testid="three-quality-tier-btn"
                            onClick={handleCycleQuality}
                            style={{
                                background: "rgba(56, 189, 248, 0.2)",
                                color: "#7dd3fc",
                                border: "1px solid rgba(56, 189, 248, 0.5)",
                                borderRadius: 4,
                                padding: "0 5px",
                                fontSize: 10,
                                fontWeight: 700,
                                cursor: "pointer",
                            }}
                        >
                            PBR {perfHud.qualityTier}
                        </button>
                    </Tooltip>
                    <span style={{ opacity: 0.45 }}>·</span>
                    <span>DC {perfHud.drawCalls}</span>
                    <span style={{ opacity: 0.45 }}>·</span>
                    <span>{(perfHud.triangles / 1000).toFixed(1)}k tris</span>
                    {perfHud.vfxCount > 0 && (
                        <>
                            <span style={{ opacity: 0.45 }}>·</span>
                            <span style={{ color: "#fb923c" }}>VFX {perfHud.vfxCount}</span>
                        </>
                    )}
                    {wsStreamConnected && (
                        <>
                            <span style={{ opacity: 0.45 }}>·</span>
                            <span data-testid="three-ws-live-badge" style={{ color: "#4ade80" }}>● WS Live</span>
                        </>
                    )}
                </div>
                {interactionMode === "monitor" && followAgentId != null && (
                    <div
                        data-testid="three-follow-banner"
                        style={{
                            pointerEvents: "auto",
                            display: "flex",
                            alignItems: "center",
                            flexWrap: "wrap",
                            gap: 4,
                            padding: "4px 8px",
                            borderRadius: 10,
                            background: "rgba(239, 246, 255, 0.96)",
                            border: "1px solid #3b82f6",
                            boxShadow: "0 2px 10px rgba(37, 99, 235, 0.16)",
                        }}
                    >
                        <Tag color="blue" style={{ margin: 0, fontWeight: 600 }}>
                            🎯 Đang theo chân: #{followAgentId}
                            {followAgentObj ? ` ${followAgentObj.full_name}` : ""}
                        </Tag>
                        <Button
                            size="small"
                            data-testid="three-follow-closeup-btn"
                            onClick={() => applyFollowDistancePreset("closeup")}
                            style={{ fontSize: 11, paddingInline: 6 }}
                        >
                            Cận cảnh
                        </Button>
                        <Button
                            size="small"
                            data-testid="three-follow-medium-btn"
                            onClick={() => applyFollowDistancePreset("medium")}
                            style={{ fontSize: 11, paddingInline: 6 }}
                        >
                            Trung cảnh
                        </Button>
                        {onFollowAgentChange && (
                            <Button
                                size="small"
                                danger
                                data-testid="three-follow-stop-btn"
                                icon={<CloseOutlined />}
                                onClick={() => onFollowAgentChange(null)}
                                style={{ fontSize: 11, paddingInline: 6 }}
                            >
                                Dừng
                            </Button>
                        )}
                    </div>
                )}
            </div>

            {/* Top-right 3D Camera Controls */}
            <div
                data-testid="three-camera-controls"
                style={{
                    position: "absolute",
                    top: 10,
                    right: 10,
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    padding: "4px 6px",
                    borderRadius: 10,
                    background: "rgba(255, 255, 255, 0.92)",
                    backdropFilter: "blur(6px)",
                    border: "1px solid #e2e8f0",
                    boxShadow: "0 2px 10px rgba(15,23,42,0.12)",
                }}
            >
                {([0, 90, 180, 270] as IsoRotationAngle[]).map((ang) => (
                    <Button
                        key={ang}
                        size="small"
                        type={activeAngleDeg === ang ? "primary" : "text"}
                        onClick={() => snapCameraAngle(ang)}
                        style={{ minWidth: 32, padding: "0 5px", fontSize: 11 }}
                    >
                        {ang}°
                    </Button>
                ))}
                <Tooltip title="Đổi góc nghiêng Chim bay / Phối cảnh">
                    <Button
                        size="small"
                        data-testid="three-tilt-toggle-btn"
                        icon={<CompassOutlined />}
                        onClick={handleToggleTilt}
                    >
                        {tiltMode === "birdseye" ? "Chim bay" : "Phối cảnh"}
                    </Button>
                </Tooltip>
                <Tooltip title="Thu nhỏ">
                    <Button size="small" icon={<ZoomOutOutlined />} onClick={() => handleZoomDelta(1.18)} />
                </Tooltip>
                <Tooltip title="Phóng to">
                    <Button size="small" icon={<ZoomInOutlined />} onClick={() => handleZoomDelta(0.84)} />
                </Tooltip>
                <Tooltip title="Đặt lại góc nhìn 3D">
                    <Button
                        size="small"
                        data-testid="three-reset-view-btn"
                        icon={<AimOutlined />}
                        onClick={handleResetView}
                    >
                        Reset 3D
                    </Button>
                </Tooltip>
            </div>

            {/* Bottom-center quick action bar in monitor mode */}
            {interactionMode === "monitor" && selectedAgentObj && (
                <div
                    data-testid="three-agent-quick-action-bar"
                    style={{
                        position: "absolute",
                        bottom: 12,
                        left: "50%",
                        transform: "translateX(-50%)",
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        padding: "6px 12px",
                        borderRadius: 10,
                        background: "rgba(255, 255, 255, 0.96)",
                        border: "1px solid #cbd5e1",
                        boxShadow: "0 6px 18px rgba(15, 23, 42, 0.16)",
                    }}
                >
                    <Space size={6} wrap>
                        <Tag color="blue" style={{ margin: 0 }}>
                            #{selectedAgentObj.agent_id} · {selectedAgentObj.full_name}
                        </Tag>
                        {onFollowAgentChange && (
                            <Button
                                size="small"
                                type={followAgentId === selectedAgentObj.agent_id ? "default" : "primary"}
                                danger={followAgentId === selectedAgentObj.agent_id}
                                data-testid="three-agent-follow-btn"
                                icon={<AimOutlined />}
                                onClick={() =>
                                    onFollowAgentChange(
                                        followAgentId === selectedAgentObj.agent_id
                                            ? null
                                            : selectedAgentObj.agent_id
                                    )
                                }
                            >
                                {followAgentId === selectedAgentObj.agent_id ? "Dừng theo chân" : "Theo chân"}
                            </Button>
                        )}
                        {onQuickWhisperAgent && (
                            <Button
                                size="small"
                                type="default"
                                icon={<MessageOutlined />}
                                onClick={() => onQuickWhisperAgent(selectedAgentObj)}
                            >
                                Nhắn thầm
                            </Button>
                        )}
                        {onOpenAgentTimeline && (
                            <Button
                                size="small"
                                icon={<HistoryOutlined />}
                                onClick={() => onOpenAgentTimeline(selectedAgentObj.agent_id)}
                            >
                                Dòng thời gian
                            </Button>
                        )}
                    </Space>
                </div>
            )}

            {/* Bottom-center quick action bar in designer mode */}
            {interactionMode === "designer" && selectedZoneObj && (
                <div
                    data-testid="three-zone-quick-action-bar"
                    style={{
                        position: "absolute",
                        bottom: 12,
                        left: "50%",
                        transform: "translateX(-50%)",
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        padding: "6px 12px",
                        borderRadius: 10,
                        background: "rgba(255, 255, 255, 0.96)",
                        border: "1px solid #fbbf24",
                        boxShadow: "0 6px 18px rgba(15, 23, 42, 0.16)",
                    }}
                >
                    <Space size={6} wrap>
                        <Tag color="gold" style={{ margin: 0 }}>
                            {selectedZoneObj.name}
                        </Tag>
                        {onOpenZoneStampStudio && selectedZoneObj.id && (
                            <Button
                                size="small"
                                type="primary"
                                icon={<BgColorsOutlined />}
                                onClick={() => onOpenZoneStampStudio(selectedZoneObj.id!)}
                            >
                                Nâng cấp Landmark / 3D
                            </Button>
                        )}
                        {onEditZoneDetails && selectedZoneObj.id && (
                            <Button
                                size="small"
                                icon={<EditOutlined />}
                                onClick={() => onEditZoneDetails(selectedZoneObj.id!)}
                            >
                                Sửa
                            </Button>
                        )}
                        {onAssignZonePersonas && selectedZoneObj.id && (
                            <Button
                                size="small"
                                icon={<TeamOutlined />}
                                onClick={() => onAssignZonePersonas(selectedZoneObj.id!)}
                            >
                                Gắn người
                            </Button>
                        )}
                    </Space>
                </div>
            )}
        </div>
    );
};

export default ThreeUrbanDioramaCanvas;
