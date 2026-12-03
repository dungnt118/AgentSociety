import * as THREE from "three";
import type { RunPlaybackPayload } from "../../../services/urbanSimApi";
import type { IsoRotationAngle } from "./isometricDioramaRenderer";
import { IsometricStampCache, resolveZoneStampUrlForAngle } from "./isometricStampLoader";
import type { ThreeExportFrameRenderer, ThreeVideoExportCameraConfig } from "./playbackCanvasRenderer";
import { ThreeCommArcLayerController } from "./commArcVisuals";
import type { EvaluatedPlaybackFrame } from "./playbackEngine";
import {
    applyDioramaLightingInPlace,
    type Billboard3DController,
    buildBillboardStampGroup,
    buildCheckpointsLayer3D,
    buildDioramaTerrainGroup,
    buildMiniHumanoid3D,
    buildParametricBuildingGroup,
    computePresetCameraVectors,
    disposeThreeObject,
    type Humanoid3DRig,
    loadGlbBuildingGroup,
    normalizeClient3DSpec,
    setBuildingGroupCutaway,
    toWorldXZ,
    updateBillboardTowardCamera,
} from "./threeDioramaBuilder";
import { compileUrbanWorldScene, type ZoneSceneInput } from "./urbanWorldScene";
import { ThreeEventVfxController } from "./threeEventVfx";
import { createThreePbrPipeline } from "./threePbrPipeline";

export interface ThreeVideoExportSessionOptions {
    data: RunPlaybackPayload;
    mapW: number;
    mapH: number;
    showAmbience: boolean;
    showCommArcs: boolean;
    showCheckpoints: boolean;
    showZoneLabels: boolean;
    showAgentNames: boolean;
    showBubbles: boolean;
    followAgentId: number | null;
    inspectedAgentId: number | null;
    threeCameraConfig?: ThreeVideoExportCameraConfig;
    signal?: AbortSignal;
}

export interface ThreeVideoExportSession {
    renderFrame: ThreeExportFrameRenderer;
    dispose: () => void;
}

interface ExportAgent3DState {
    x: number;
    z: number;
    phase: number;
    rig: Humanoid3DRig;
}

function drawHudRoundedRect(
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

export async function createThreeVideoExportSession(
    opts: ThreeVideoExportSessionOptions
): Promise<ThreeVideoExportSession> {
    const {
        data,
        mapW,
        mapH,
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
    } = opts;

    const testCanvas = document.createElement("canvas");
    const gl = window.WebGLRenderingContext && (testCanvas.getContext("webgl2") || testCanvas.getContext("webgl"));
    if (!gl) {
        throw new Error("Trình duyệt không hỗ trợ WebGL để xuất Video 3D.");
    }

    const w = Math.max(320, Math.round(mapW));
    const h = Math.max(240, Math.round(mapH));
    const ar = Number(data.map?.map_aspect_ratio || 1.6);

    const renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: false,
        preserveDrawingBuffer: true,
    });
    renderer.setPixelRatio(1);
    renderer.setSize(w, h, false);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    const compositeCanvas = document.createElement("canvas");
    compositeCanvas.width = w;
    compositeCanvas.height = h;
    const hudCtx = compositeCanvas.getContext("2d");
    if (!hudCtx) {
        renderer.dispose();
        throw new Error("Không khởi tạo được Canvas2D composite cho Video 3D.");
    }

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, w / h, 0.5, 650);
    const pbrPipeline = createThreePbrPipeline(renderer, scene, camera, w, h, "HIGH");
    const eventVfxCtrl = new ThreeEventVfxController();
    scene.add(eventVfxCtrl.root);

    const compiledScene = compileUrbanWorldScene(
        (data.zones || []).map((z): ZoneSceneInput => ({ ...z })),
        data.checkpoints || [],
        ar
    );

    const hemi = new THREE.HemisphereLight("#ffffff", "#64748b", 0.96);
    const dir = new THREE.DirectionalLight("#fffbeb", 1.3);
    dir.position.set(68, 105, 58);
    dir.castShadow = true;
    const shadowRes = w >= 1400 ? 2048 : 1024;
    dir.shadow.mapSize.set(shadowRes, shadowRes);
    dir.shadow.camera.near = 10;
    dir.shadow.camera.far = 320;
    dir.shadow.camera.left = -100;
    dir.shadow.camera.right = 100;
    dir.shadow.camera.top = 100;
    dir.shadow.camera.bottom = -100;
    scene.add(hemi, dir);

    const terrainGroup = buildDioramaTerrainGroup(compiledScene, false, false, new Set(), false);
    scene.add(terrainGroup);

    const checkpointsLayer = buildCheckpointsLayer3D(compiledScene, new Set());
    scene.add(checkpointsLayer);

    const buildingsGroup = new THREE.Group();
    scene.add(buildingsGroup);
    const stampCache = new IsometricStampCache();
    const billboardControllers: Array<{ ctrl: Billboard3DController; worldPos: THREE.Vector3 }> = [];
    const zoneTopMap = new Map<string, number>();
    const zoneHolderByKey = new Map<string, THREE.Group>();
    let activeCutawayZoneKey: string | null = null;

    // Wait for all GLB & Billboard textures so Frame 0 captures cleanly
    const assetLoadPromises: Array<Promise<void>> = [];

    for (const cz of compiledScene.zones) {
        const center = toWorldXZ(cz.bbox.cx, cz.bbox.cy, ar);
        const wWorld = Math.max(4, cz.bbox.w * ar);
        const dWorld = Math.max(4, cz.bbox.h);

        const holder = new THREE.Group();
        holder.position.set(center.x, 0.24, center.z);
        buildingsGroup.add(holder);
        zoneHolderByKey.set(cz.zoneKey, holder);

        const fallbackSpec = normalizeClient3DSpec(cz.model3dSpec, cz.zoneType);
        zoneTopMap.set(cz.zoneKey, Math.max(5, fallbackSpec.tower.floors * fallbackSpec.tower.floor_height * 0.95));

        const attachParametric = () => {
            const pg = buildParametricBuildingGroup(fallbackSpec, wWorld, dWorld, {
                isNight: false,
                baseFillColor: cz.material.wallStroke,
            });
            holder.add(pg);
            const box = new THREE.Box3().setFromObject(pg);
            zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
        };

        if (cz.model3dSource === "glb_upload" && cz.model3dGlbUrl) {
            assetLoadPromises.push(
                loadGlbBuildingGroup(cz.model3dGlbUrl, wWorld, dWorld, signal)
                    .then((glbG) => {
                        holder.add(glbG);
                        const box = new THREE.Box3().setFromObject(glbG);
                        zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
                    })
                    .catch(() => {
                        if (!signal?.aborted) attachParametric();
                    })
            );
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
            assetLoadPromises.push(
                Promise.all(
                    angles.map(async (ang) => {
                        const key = String(ang) as "0" | "90" | "180" | "270";
                        const url = resolveZoneStampUrlForAngle(stampInput, ang);
                        if (!url) return [key, null] as const;
                        try {
                            const loaded = await stampCache.load(url, signal);
                            if (!loaded) return [key, null] as const;
                            const tex = new THREE.CanvasTexture(loaded);
                            tex.colorSpace = THREE.SRGBColorSpace;
                            tex.needsUpdate = true;
                            return [key, tex] as const;
                        } catch {
                            return [key, null] as const;
                        }
                    })
                ).then((pairs) => {
                    const texMap: Partial<Record<"0" | "90" | "180" | "270", THREE.Texture>> = {};
                    for (const [k, t] of pairs) {
                        if (t) texMap[k] = t;
                    }
                    if (Object.keys(texMap).length === 0) {
                        attachParametric();
                        return;
                    }
                    const ctrl = buildBillboardStampGroup(cz, wWorld, dWorld, texMap);
                    holder.add(ctrl.group);
                    billboardControllers.push({ ctrl, worldPos: new THREE.Vector3(center.x, 0.24, center.z) });
                    const box = new THREE.Box3().setFromObject(ctrl.group);
                    zoneTopMap.set(cz.zoneKey, Math.max(4, box.max.y - box.min.y + 1.2));
                })
            );
        } else {
            attachParametric();
        }
    }

    await Promise.all(assetLoadPromises);

    const agentsLayer = new THREE.Group();
    const commLayer = new THREE.Group();
    scene.add(agentsLayer, commLayer);
    const commArcController = new ThreeCommArcLayerController(commLayer);
    const agentStateMap = new Map<number, ExportAgent3DState>();

    // Camera state initialization
    const camCfg = threeCameraConfig;
    const camMode =
        camCfg?.mode ||
        (followAgentId != null ? "follow" : camCfg?.currentPose ? "current" : "preset");

    const presetVecs = computePresetCameraVectors(
        camCfg?.presetAngle ?? 0,
        camCfg?.presetTilt ?? "perspective",
        126,
        3
    );

    const camTarget = new THREE.Vector3(
        ...(camCfg?.currentPose && (camMode === "current" || camMode === "follow" || camMode === "orbit")
            ? camCfg.currentPose.target
            : presetVecs.target)
    );
    const camPos = new THREE.Vector3(
        ...(camCfg?.currentPose && (camMode === "current" || camMode === "follow" || camMode === "orbit")
            ? camCfg.currentPose.position
            : presetVecs.position)
    );

    const followOffset = camPos.clone().sub(camTarget);
    if (camMode === "follow") {
        const currentAz = Math.atan2(followOffset.x, followOffset.z);
        if (camCfg?.followDistance === "closeup") {
            const rad = 22;
            const pol = 1.04;
            followOffset.set(rad * Math.sin(pol) * Math.sin(currentAz), rad * Math.cos(pol), rad * Math.sin(pol) * Math.cos(currentAz));
        } else if (camCfg?.followDistance === "medium") {
            const rad = 48;
            const pol = 0.88;
            followOffset.set(rad * Math.sin(pol) * Math.sin(currentAz), rad * Math.cos(pol), rad * Math.sin(pol) * Math.cos(currentAz));
        } else if (followOffset.length() > 75) {
            followOffset.setLength(44);
        }
    }

    const orbitInitOff = camPos.clone().sub(camTarget);
    const orbitRadius = followAgentId != null ? Math.max(38, Math.min(60, orbitInitOff.length())) : Math.max(60, orbitInitOff.length() || 122);
    const orbitPolar = camCfg?.presetTilt === "birdseye" ? 0.45 : Math.max(0.38, Math.min(1.18, Math.acos(Math.max(-1, Math.min(1, orbitInitOff.y / Math.max(1, orbitInitOff.length()))))));
    const orbitBaseAz = Math.atan2(orbitInitOff.x, orbitInitOff.z);
    const orbitSpeedRad = ((camCfg?.orbitSpeedDegPerSec ?? 14) * Math.PI) / 180;

    let lastLightingBucket = "";
    let lastClosedSig = "";
    let followTargetInitialized = false;
    const projVec = new THREE.Vector3();

    const resolveCommEndpoint = (agentId: number, fallbackX: number, fallbackY: number, out: THREE.Vector3) => {
        const st = agentStateMap.get(agentId);
        if (st) {
            out.set(st.x, 2.2, st.z);
            return;
        }
        const wp = toWorldXZ(fallbackX, fallbackY, ar);
        out.set(wp.x, 2.2, wp.z);
    };

    const renderFrame: ThreeExportFrameRenderer = (
        frame: EvaluatedPlaybackFrame,
        elapsedSec: number,
        dtSec: number
    ): HTMLCanvasElement | null => {
        if (signal?.aborted) return null;

        const dt = Math.max(0.016, Math.min(0.1, dtSec || 1 / 30));
        const hour = Number(frame.clock?.hour ?? 10);
        const bucket = !showAmbience ? "day" : hour < 6 || hour >= 19 ? "night" : hour >= 17 || hour < 7 ? "dusk" : "day";

        if (bucket !== lastLightingBucket) {
            lastLightingBucket = bucket;
            applyDioramaLightingInPlace(scene, hemi, dir, bucket === "night", bucket === "dusk");
        }

        const closedKeys = new Set<string>(frame.worldEvents?.closed_checkpoints || []);
        const hazards = frame.worldEvents?.zone_hazards || {};
        for (const cp of data.checkpoints || []) {
            if (cp.zone_key && hazards[cp.zone_key]?.close_checkpoints) {
                closedKeys.add(cp.checkpoint_key);
            }
        }
        const closedSig = Array.from(closedKeys).sort().join("|");
        if (closedSig !== lastClosedSig) {
            lastClosedSig = closedSig;
            while (checkpointsLayer.children.length > 0) {
                const ch = checkpointsLayer.children[0];
                checkpointsLayer.remove(ch);
                disposeThreeObject(ch);
            }
            checkpointsLayer.add(buildCheckpointsLayer3D(compiledScene, closedKeys));
        }

        // Sync agents
        const activeIds = new Set<number>();
        for (const pa of frame.positionedAgents) {
            const aid = pa.agent.agent_id;
            activeIds.add(aid);
            const wp = toWorldXZ(pa.renderX, pa.renderY, ar);
            let st = agentStateMap.get(aid);
            if (!st) {
                const rig = buildMiniHumanoid3D(pa.agent, inspectedAgentId === aid || followAgentId === aid);
                rig.group.position.set(wp.x, 0.22, wp.z);
                agentsLayer.add(rig.group);
                st = { x: wp.x, z: wp.z, phase: (aid * 1.3) % 6.28, rig };
                agentStateMap.set(aid, st);
            } else {
                const dx = wp.x - st.x;
                const dz = wp.z - st.z;
                const dist = Math.hypot(dx, dz);
                if (dist > 0.03) {
                    const step = Math.min(1, dt * 8);
                    st.x += dx * step;
                    st.z += dz * step;
                    st.phase += dt * 11;
                    st.rig.bodyGroup.rotation.y = Math.atan2(dx, dz);
                    st.rig.bodyGroup.position.y = Math.abs(Math.sin(st.phase)) * 0.24;
                    st.rig.legL.rotation.x = Math.sin(st.phase) * 0.45;
                    st.rig.legR.rotation.x = -Math.sin(st.phase) * 0.45;
                } else {
                    st.x = wp.x;
                    st.z = wp.z;
                    st.rig.bodyGroup.position.y = 0;
                    st.rig.legL.rotation.x = 0;
                    st.rig.legR.rotation.x = 0;
                }
                st.rig.group.position.set(st.x, 0.22, st.z);
            }

            const isSel = followAgentId === aid || inspectedAgentId === aid;
            const ringMat = st.rig.ring.material as THREE.MeshBasicMaterial;
            ringMat.opacity = isSel ? 0.95 : 0;
            ringMat.color.set(followAgentId === aid ? "#38bdf8" : "#f59e0b");
        }

        for (const [aid, st] of agentStateMap.entries()) {
            if (!activeIds.has(aid)) {
                agentsLayer.remove(st.rig.group);
                disposeThreeObject(st.rig.group);
                agentStateMap.delete(aid);
            }
        }

        // Apply Camera Mode
        if (camMode === "orbit") {
            const fSt = followAgentId != null ? agentStateMap.get(followAgentId) : undefined;
            if (fSt) {
                camTarget.lerp(new THREE.Vector3(fSt.x, 1.5, fSt.z), followTargetInitialized ? Math.min(1, dt * 6) : 1);
                followTargetInitialized = true;
            } else {
                camTarget.set(0, 3, 0);
            }
            const az = orbitBaseAz + elapsedSec * orbitSpeedRad;
            camera.position.set(
                camTarget.x + orbitRadius * Math.sin(orbitPolar) * Math.sin(az),
                camTarget.y + orbitRadius * Math.cos(orbitPolar),
                camTarget.z + orbitRadius * Math.sin(orbitPolar) * Math.cos(az)
            );
            camera.lookAt(camTarget);
        } else if (camMode === "follow" && followAgentId != null) {
            const fSt = agentStateMap.get(followAgentId);
            if (fSt) {
                camTarget.lerp(
                    new THREE.Vector3(fSt.x, 1.5, fSt.z),
                    followTargetInitialized ? Math.min(1, dt * 6.5) : 1
                );
                followTargetInitialized = true;
            }
            camera.position.copy(camTarget).add(followOffset);
            camera.lookAt(camTarget);
        } else {
            camera.position.copy(camPos);
            camera.lookAt(camTarget);
        }

        // Cutaway X-Ray translucency on building containing followed persona during video export
        let nextCutawayZoneKey: string | null = null;
        if (followAgentId != null && (camMode === "follow" || camMode === "orbit")) {
            const followedPa = frame.positionedAgents.find((pa) => pa.agent.agent_id === followAgentId);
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

        for (const item of billboardControllers) {
            updateBillboardTowardCamera(item.ctrl, camera.position, item.worldPos);
        }

        commArcController.update({
            arcs: frame.activeCommArcs,
            showCommArcs,
            camera,
            viewportWidth: w,
            viewportHeight: h,
            timeSec: elapsedSec,
            focusedAgentId: followAgentId ?? null,
            resolveEndpoint: resolveCommEndpoint,
            scaleHint: Math.max(1, h / 600),
        });

        eventVfxCtrl.update({
            dt: 1 / 30,
            timeSec: elapsedSec,
            compiledScene,
            worldEvents: frame.worldEvents,
        });

        pbrPipeline.renderFrame(1 / 30);

        // Composite WebGL frame + 2D HUD Labels
        hudCtx.clearRect(0, 0, w, h);
        hudCtx.drawImage(renderer.domElement, 0, 0, w, h);

        const hudScale = Math.max(1, Math.min(2, h / 600));
        const placed: Array<{ x: number; y: number; w: number; h: number }> = [];
        const overlaps = (rx: number, ry: number, rw: number, rh: number) =>
            placed.some((r) => !(rx + rw < r.x || rx > r.x + r.w || ry + rh < r.y || ry > r.y + r.h));
        const toScreen = (wx: number, wy: number, wz: number) => {
            projVec.set(wx, wy, wz).project(camera);
            if (projVec.z < -1 || projVec.z > 1) return null;
            return { sx: (projVec.x * 0.5 + 0.5) * w, sy: (-projVec.y * 0.5 + 0.5) * h };
        };

        if (showZoneLabels) {
            const zFontPx = Math.round(11 * hudScale);
            const zBoxH = Math.round(20 * hudScale);
            hudCtx.font = `600 ${zFontPx}px Inter, system-ui, sans-serif`;
            hudCtx.textBaseline = "middle";
            for (const cz of compiledScene.zones) {
                const c = toWorldXZ(cz.bbox.cx, cz.bbox.cy, ar);
                const pt = toScreen(c.x, (zoneTopMap.get(cz.zoneKey) || 8) + 1.8, c.z);
                if (!pt || pt.sx < -40 || pt.sx > w + 40 || pt.sy < 12 || pt.sy > h - 12) continue;
                const txt = cz.name.length > 26 ? `${cz.name.slice(0, 24)}…` : cz.name;
                const tw = hudCtx.measureText(txt).width + 14 * hudScale;
                const rx = pt.sx - tw / 2;
                const ry = pt.sy - zBoxH / 2;
                if (overlaps(rx, ry, tw, zBoxH)) continue;
                placed.push({ x: rx, y: ry, w: tw, h: zBoxH });
                hudCtx.save();
                drawHudRoundedRect(hudCtx, rx, ry, tw, zBoxH, 9 * hudScale);
                hudCtx.fillStyle = "rgba(255, 255, 255, 0.9)";
                hudCtx.fill();
                hudCtx.lineWidth = Math.max(1, hudScale * 0.9);
                hudCtx.strokeStyle = cz.material.wallStroke;
                hudCtx.stroke();
                hudCtx.fillStyle = "#0f172a";
                hudCtx.textAlign = "center";
                hudCtx.fillText(txt, pt.sx, pt.sy + 0.5);
                hudCtx.restore();
            }
        }

        if (showCheckpoints) {
            const cFontPx = Math.round(10 * hudScale);
            const cBoxW = Math.round(56 * hudScale);
            const cBoxH = Math.round(18 * hudScale);
            hudCtx.font = `700 ${cFontPx}px Inter, system-ui, sans-serif`;
            for (const cp of compiledScene.landmarks) {
                if (!closedKeys.has(cp.checkpointKey)) continue;
                const wp = toWorldXZ(cp.x, cp.y, ar);
                const pt = toScreen(wp.x, 3.6, wp.z);
                if (!pt) continue;
                hudCtx.save();
                drawHudRoundedRect(hudCtx, pt.sx - cBoxW / 2, pt.sy - cBoxH / 2, cBoxW, cBoxH, 6 * hudScale);
                hudCtx.fillStyle = "rgba(220, 38, 38, 0.92)";
                hudCtx.fill();
                hudCtx.fillStyle = "#ffffff";
                hudCtx.textAlign = "center";
                hudCtx.textBaseline = "middle";
                hudCtx.fillText("⚠ Đóng", pt.sx, pt.sy - 1);
                hudCtx.restore();
            }
        }

        const bubbleByAgent = new Map<number, { kind: "speech" | "thought"; text: string }>();
        if (showBubbles) {
            for (const sp of frame.activeSpeechBubbles) {
                if (!bubbleByAgent.has(sp.agentId)) bubbleByAgent.set(sp.agentId, { kind: "speech", text: sp.text });
            }
            for (const th of frame.activeThoughtBubbles) {
                if (!bubbleByAgent.has(th.agentId)) bubbleByAgent.set(th.agentId, { kind: "thought", text: th.text });
            }
        }

        const aFontPx = Math.round(10 * hudScale);
        const aBoxH = Math.round(16 * hudScale);
        const bBoxH = Math.round(18 * hudScale);
        hudCtx.font = `600 ${aFontPx}px Inter, system-ui, sans-serif`;
        for (const pa of frame.positionedAgents) {
            const st = agentStateMap.get(pa.agent.agent_id);
            if (!st) continue;
            const pt = toScreen(st.x, 3.0, st.z);
            if (!pt || pt.sx < -30 || pt.sx > w + 30 || pt.sy < 12 || pt.sy > h - 12) continue;
            const isSel = followAgentId === pa.agent.agent_id || inspectedAgentId === pa.agent.agent_id;

            if (showAgentNames || isSel) {
                const shortName = pa.agent.full_name.split(" ").slice(-2).join(" ");
                const tw = hudCtx.measureText(shortName).width + 10 * hudScale;
                const rx = pt.sx - tw / 2;
                const ry = pt.sy - aBoxH / 2;
                if (!overlaps(rx, ry, tw, aBoxH) || isSel) {
                    placed.push({ x: rx, y: ry, w: tw, h: aBoxH });
                    hudCtx.save();
                    drawHudRoundedRect(hudCtx, rx, ry, tw, aBoxH, 6 * hudScale);
                    hudCtx.fillStyle = isSel ? "rgba(37, 99, 235, 0.95)" : "rgba(15, 23, 42, 0.78)";
                    hudCtx.fill();
                    hudCtx.fillStyle = "#ffffff";
                    hudCtx.textAlign = "center";
                    hudCtx.textBaseline = "middle";
                    hudCtx.fillText(shortName, pt.sx, ry + aBoxH * 0.53);
                    hudCtx.restore();
                }
            }

            const bub = bubbleByAgent.get(pa.agent.agent_id);
            if (bub && bub.text) {
                const snippet = bub.text.length > 34 ? `${bub.text.slice(0, 32)}…` : bub.text;
                const bw = hudCtx.measureText(snippet).width + 14 * hudScale;
                const rx = pt.sx - bw / 2;
                const ry = pt.sy - Math.round(30 * hudScale);
                if (!overlaps(rx, ry, bw, bBoxH)) {
                    placed.push({ x: rx, y: ry, w: bw, h: bBoxH });
                    hudCtx.save();
                    drawHudRoundedRect(hudCtx, rx, ry, bw, bBoxH, 8 * hudScale);
                    hudCtx.fillStyle = bub.kind === "speech" ? "rgba(255,255,255,0.95)" : "rgba(243,232,255,0.95)";
                    hudCtx.fill();
                    hudCtx.lineWidth = Math.max(1, hudScale * 0.9);
                    hudCtx.strokeStyle = bub.kind === "speech" ? "#3b82f6" : "#9333ea";
                    hudCtx.stroke();
                    hudCtx.fillStyle = "#1e293b";
                    hudCtx.textAlign = "center";
                    hudCtx.textBaseline = "middle";
                    hudCtx.fillText(snippet, pt.sx, ry + bBoxH * 0.53);
                    hudCtx.restore();
                }
            }
        }

        return compositeCanvas;
    };

    const dispose = () => {
        commArcController.dispose();
        eventVfxCtrl.dispose();
        pbrPipeline.dispose();
        disposeThreeObject(scene);
        renderer.dispose();
        stampCache.dispose();
        compositeCanvas.width = 0;
        compositeCanvas.height = 0;
        testCanvas.width = 0;
        testCanvas.height = 0;
    };

    return { renderFrame, dispose };
}
