/**
 * Phase 4 (WI-09, AC-09, DEC-06): Three.js PBR/IBL Pipeline, Selective Bloom Post-Processing,
 * Adaptive Quality Tier Governor (auto-downgrade < 35 FPS) & GLB Polycount/LOD Guard.
 */

import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";

export type ThreeQualityTier = "HIGH" | "MEDIUM" | "LOW";

export interface ThreePerfTelemetry {
    fps: number;
    qualityTier: ThreeQualityTier;
    drawCalls: number;
    triangles: number;
    autoDowngraded: boolean;
    bloomEnabled: boolean;
}

export interface ThreePbrPipelineController {
    applyLightingTier: (bucket: "day" | "dusk" | "night", hazardIntensity?: number) => void;
    setQualityTier: (tier: ThreeQualityTier, manual?: boolean) => void;
    resize: (width: number, height: number) => void;
    renderFrame: (dtSec: number) => ThreePerfTelemetry;
    getTelemetry: () => ThreePerfTelemetry;
    dispose: () => void;
}

const EXPOSURE_BY_BUCKET: Record<"day" | "dusk" | "night", number> = {
    day: 1.06,
    dusk: 1.02,
    night: 1.18,
};

const FOG_COLOR_BY_BUCKET: Record<"day" | "dusk" | "night", string> = {
    day: "#e6f0fa",
    dusk: "#f0cfa8",
    night: "#0b1326",
};

export function createThreePbrPipeline(
    renderer: THREE.WebGLRenderer,
    scene: THREE.Scene,
    camera: THREE.PerspectiveCamera,
    initialWidth: number,
    initialHeight: number,
    initialTier: ThreeQualityTier = "HIGH"
): ThreePbrPipelineController {
    // 1. Physically Based ACES Filmic Tone Mapping & IBL via RoomEnvironment PMREM
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = EXPOSURE_BY_BUCKET.day;
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    let envRT: THREE.WebGLRenderTarget | null = null;
    try {
        const pmrem = new THREE.PMREMGenerator(renderer);
        const roomEnv = new RoomEnvironment();
        envRT = pmrem.fromScene(roomEnv, 0.04);
        scene.environment = envRT.texture;
        scene.environmentIntensity = 0.42;
        roomEnv.dispose();
        pmrem.dispose();
    } catch {
        // Software WebGL fallback: proceed without PMREM environment map
        scene.environment = null;
    }

    const fog = new THREE.FogExp2(FOG_COLOR_BY_BUCKET.day, 0.0005);
    scene.fog = fog;

    // 2. EffectComposer (RenderPass + Selective UnrealBloomPass + OutputPass)
    const composer = new EffectComposer(renderer);
    const renderPass = new RenderPass(scene, camera);
    const bloomPass = new UnrealBloomPass(
        new THREE.Vector2(Math.max(128, initialWidth), Math.max(128, initialHeight)),
        0.24, // strength — subtle selective glow on HDR emissive beacons, fire & night lamps
        0.4,  // radius
        1.05  // threshold > 1.0 so ONLY HDR emissive beacons/lamps bloom, never daylight sky!
    );
    const outputPass = new OutputPass();
    composer.addPass(renderPass);
    composer.addPass(bloomPass);
    composer.addPass(outputPass);

    let qualityTier: ThreeQualityTier = initialTier;
    let manualOverride = false;
    let autoDowngraded = false;
    let currentBucket: "day" | "dusk" | "night" = "day";

    let fpsSmooth = 60;
    let lowFpsAccumSec = 0;

    const applyTierSettings = (tier: ThreeQualityTier) => {
        qualityTier = tier;
        const baseDpr = Math.min(window.devicePixelRatio || 1, 2);
        if (tier === "HIGH") {
            renderer.setPixelRatio(baseDpr);
            renderer.shadowMap.enabled = true;
            bloomPass.enabled = true;
            bloomPass.strength = currentBucket === "night" ? 0.38 : 0.24;
        } else if (tier === "MEDIUM") {
            renderer.setPixelRatio(Math.min(baseDpr, 1.5));
            renderer.shadowMap.enabled = true;
            bloomPass.enabled = false;
        } else {
            renderer.setPixelRatio(1);
            renderer.shadowMap.enabled = false;
            bloomPass.enabled = false;
        }
    };

    applyTierSettings(initialTier);

    const applyLightingTier = (bucket: "day" | "dusk" | "night", hazardIntensity = 0) => {
        currentBucket = bucket;
        renderer.toneMappingExposure = EXPOSURE_BY_BUCKET[bucket];
        if (scene.environment) {
            scene.environmentIntensity = bucket === "night" ? 0.28 : bucket === "dusk" ? 0.38 : 0.42;
        }
        fog.color.set(hazardIntensity > 0.5 ? "#cbd5e1" : FOG_COLOR_BY_BUCKET[bucket]);
        fog.density = 0.00045 + Math.max(0, Math.min(1, hazardIntensity)) * 0.0008;
        if (qualityTier === "HIGH") {
            bloomPass.strength = bucket === "night" ? 0.38 : hazardIntensity > 0.3 ? 0.28 : 0.2;
        }
    };

    const setQualityTier = (tier: ThreeQualityTier, manual = true) => {
        manualOverride = manual;
        if (manual) autoDowngraded = false;
        lowFpsAccumSec = 0;
        applyTierSettings(tier);
    };

    const resize = (width: number, height: number) => {
        const nw = Math.max(128, Math.round(width));
        const nh = Math.max(128, Math.round(height));
        renderer.setSize(nw, nh);
        composer.setSize(nw, nh);
        bloomPass.resolution.set(nw, nh);
    };

    const getTelemetry = (): ThreePerfTelemetry => ({
        fps: Math.round(fpsSmooth),
        qualityTier,
        drawCalls: renderer.info.render.calls,
        triangles: renderer.info.render.triangles,
        autoDowngraded,
        bloomEnabled: qualityTier === "HIGH" && bloomPass.enabled,
    });

    renderer.info.autoReset = false;

    const renderFrame = (dtSec: number): ThreePerfTelemetry => {
        const instFps = dtSec > 0.0005 ? Math.min(120, 1 / dtSec) : 60;
        fpsSmooth = fpsSmooth * 0.9 + instFps * 0.1;

        // Auto-downgrade post-processing if sustained FPS < 35 for >= 2.5s
        if (!manualOverride && qualityTier !== "LOW") {
            if (fpsSmooth < 35) {
                lowFpsAccumSec += dtSec;
                if (lowFpsAccumSec >= 2.5) {
                    lowFpsAccumSec = 0;
                    autoDowngraded = true;
                    applyTierSettings(qualityTier === "HIGH" ? "MEDIUM" : "LOW");
                }
            } else {
                lowFpsAccumSec = Math.max(0, lowFpsAccumSec - dtSec * 0.5);
            }
        }

        renderer.info.reset();
        if (qualityTier === "HIGH" && bloomPass.enabled) {
            composer.render();
        } else {
            renderer.render(scene, camera);
        }

        return getTelemetry();
    };

    const dispose = () => {
        composer.dispose();
        if (envRT) {
            envRT.dispose();
            envRT = null;
        }
        scene.environment = null;
        scene.fog = null;
    };

    return {
        applyLightingTier,
        setQualityTier,
        resize,
        renderFrame,
        getTelemetry,
        dispose,
    };
}

/**
 * DEC-06 GLB Polycount & 3-Tier LOD Guard:
 * Audits triangle count on custom/API-generated GLB models and wraps heavy models in a 3-tier THREE.LOD
 * (LOD0 full detail < 95u, LOD1 simplified proxy 95..165u, LOD2 low-poly box > 165u) to protect 60fps.
 */
export function enforceGlbPolycountAndLodGuard(
    glbRoot: THREE.Object3D,
    maxTriangles = 35000
): { object: THREE.Object3D; triangleCount: number; lodWrapped: boolean } {
    let triCount = 0;
    glbRoot.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (!mesh.isMesh || !mesh.geometry) return;
        const geom = mesh.geometry;
        if (geom.index) {
            triCount += Math.floor(geom.index.count / 3);
        } else {
            const pos = geom.getAttribute("position");
            if (pos) triCount += Math.floor(pos.count / 3);
        }
    });

    const box = new THREE.Box3().setFromObject(glbRoot);
    const size = new THREE.Vector3();
    const center = new THREE.Vector3();
    box.getSize(size);
    box.getCenter(center);

    const sx = Math.max(1.2, size.x || 4);
    const sy = Math.max(1.5, size.y || 5);
    const sz = Math.max(1.2, size.z || 4);

    const lod = new THREE.LOD();
    lod.addLevel(glbRoot, 0);

    // LOD1 (medium distance 95..165u): clean beveled architectural silhouette
    const midGeo = new THREE.BoxGeometry(sx * 0.96, sy * 0.98, sz * 0.96);
    const midMat = new THREE.MeshStandardMaterial({
        color: "#cbd5e1",
        roughness: 0.72,
        metalness: 0.12,
    });
    const midMesh = new THREE.Mesh(midGeo, midMat);
    midMesh.position.copy(center);
    midMesh.castShadow = true;
    midMesh.receiveShadow = true;
    lod.addLevel(midMesh, triCount > maxTriangles ? 72 : 105);

    // LOD2 (far distance > 165u): ultra-lightweight proxy (12 triangles)
    const farGeo = new THREE.BoxGeometry(sx * 0.92, sy * 0.94, sz * 0.92);
    const farMat = new THREE.MeshBasicMaterial({ color: "#94a3b8" });
    const farMesh = new THREE.Mesh(farGeo, farMat);
    farMesh.position.copy(center);
    lod.addLevel(farMesh, triCount > maxTriangles ? 135 : 175);

    lod.userData = {
        ...glbRoot.userData,
        glbTriangleCount: triCount,
        glbOverBudget: triCount > maxTriangles,
        lodGuardApplied: true,
    };

    return { object: lod, triangleCount: triCount, lodWrapped: true };
}
