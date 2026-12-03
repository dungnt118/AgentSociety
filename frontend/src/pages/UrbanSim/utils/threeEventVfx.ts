/**
 * Phase 4 (WI-09, AC-09, Phương án B): Volumetric 3D Event VFX Controller
 * Renders animated Flood Water Shader, Rain Particles, Fire/Smoke Embers,
 * Power/Water Outage Hazard Domes, Broken Asset Rotating Beacons + Shockwaves,
 * Patrol Radar Sweeps & Congestion Flow Ribbons — all updated smoothly at 60fps.
 */

import * as THREE from "three";
import type {
    PhysicalAssetsLiveSnapshot,
    UrbanSimPlacedAsset,
    UrbanSimVehicle,
    WorldEventsState,
} from "../../../services/urbanSimApi";
import type { CompiledUrbanWorldScene } from "./urbanWorldScene";
import { disposeThreeObject, toWorldXZ } from "./threeDioramaBuilder";

export interface EventVfxUpdateInput {
    dt: number;
    timeSec: number;
    compiledScene: CompiledUrbanWorldScene;
    worldEvents?: WorldEventsState;
    livePhysicalAssets?: PhysicalAssetsLiveSnapshot | null;
    staticAssets?: UrbanSimPlacedAsset[];
    staticVehicles?: UrbanSimVehicle[];
}

export interface EventVfxSummary {
    activeCount: number;
    maxHazardIntensity: number;
    kinds: string[];
}

const FLOOD_VERTEX_SHADER = `
uniform float uTime;
varying vec2 vUv;
varying float vWave;
void main() {
    vUv = uv;
    vec3 pos = position;
    float wave = sin(pos.x * 0.45 + uTime * 2.8) * 0.09 + cos(pos.y * 0.55 - uTime * 2.2) * 0.07;
    pos.z += wave;
    vWave = wave;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`;

const FLOOD_FRAGMENT_SHADER = `
uniform float uTime;
uniform float uSeverity;
varying vec2 vUv;
varying float vWave;
void main() {
    float ripple = sin(vUv.x * 26.0 + uTime * 3.5) * cos(vUv.y * 26.0 - uTime * 2.9);
    vec3 deepCol = vec3(0.06, 0.34, 0.62);
    vec3 crestCol = vec3(0.38, 0.78, 0.98);
    float highlight = smoothstep(0.04, 0.14, vWave + ripple * 0.04);
    vec3 col = mix(deepCol, crestCol, highlight * 0.72);
    float alpha = clamp(0.45 + uSeverity * 0.32 + highlight * 0.15, 0.35, 0.85);
    gl_FragColor = vec4(col, alpha);
}
`;

interface BrokenAssetVfxNode {
    group: THREE.Group;
    beaconArm: THREE.Group;
    ring: THREE.Mesh;
    sparks: THREE.Points;
    isRepair: boolean;
}

interface OutageDomeNode {
    group: THREE.Group;
    dome: THREE.Mesh;
    ring: THREE.Mesh;
    severity: number;
}

interface FireVfxNode {
    group: THREE.Group;
    embers: THREE.Points;
    smoke: THREE.Points;
    light: THREE.PointLight;
}

export class ThreeEventVfxController {
    readonly root = new THREE.Group();

    private floodShaders: THREE.ShaderMaterial[] = [];
    private floodGroup = new THREE.Group();
    private outageGroup = new THREE.Group();
    private outageNodes: OutageDomeNode[] = [];
    private fireGroup = new THREE.Group();
    private fireNodes: FireVfxNode[] = [];
    private brokenGroup = new THREE.Group();
    private brokenNodes: BrokenAssetVfxNode[] = [];
    private radarGroup = new THREE.Group();
    private radarRings: THREE.Mesh[] = [];
    private congestionGroup = new THREE.Group();
    private congestionRibbons: THREE.Mesh[] = [];

    private rainPoints: THREE.Points | null = null;
    private rainActive = false;

    private lastTopologySig = "";
    private summary: EventVfxSummary = { activeCount: 0, maxHazardIntensity: 0, kinds: [] };

    constructor() {
        this.root.name = "ThreeEventVfxRoot";
        this.root.add(
            this.floodGroup,
            this.outageGroup,
            this.fireGroup,
            this.brokenGroup,
            this.radarGroup,
            this.congestionGroup
        );
    }

    private clearGroup(g: THREE.Group): void {
        while (g.children.length > 0) {
            const ch = g.children[0];
            g.remove(ch);
            disposeThreeObject(ch);
        }
    }

    private ensureRainSystem(worldW: number, worldD: number): void {
        if (this.rainPoints) return;
        const count = 600;
        const positions = new Float32Array(count * 3);
        for (let i = 0; i < count; i += 1) {
            positions[i * 3] = (Math.random() - 0.5) * worldW;
            positions[i * 3 + 1] = 2 + Math.random() * 42;
            positions[i * 3 + 2] = (Math.random() - 0.5) * worldD;
        }
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
        const mat = new THREE.PointsMaterial({
            color: "#bae6fd",
            size: 0.42,
            transparent: true,
            opacity: 0.72,
            depthWrite: false,
        });
        this.rainPoints = new THREE.Points(geo, mat);
        this.rainPoints.visible = false;
        this.root.add(this.rainPoints);
    }

    private rebuildLayers(input: EventVfxUpdateInput): void {
        this.clearGroup(this.floodGroup);
        this.clearGroup(this.outageGroup);
        this.clearGroup(this.fireGroup);
        this.clearGroup(this.brokenGroup);
        this.clearGroup(this.radarGroup);
        this.clearGroup(this.congestionGroup);

        this.floodShaders = [];
        this.outageNodes = [];
        this.fireNodes = [];
        this.brokenNodes = [];
        this.radarRings = [];
        this.congestionRibbons = [];

        const ar = input.compiledScene.aspectRatio || 1.6;
        const zoneByKey = new Map(input.compiledScene.zones.map((z) => [z.zoneKey, z]));
        const kinds = new Set<string>();
        let maxHazard = 0;
        let hasRain = false;

        // 1. World Events VFX (Flood, Fire, Outage, Hazard)
        const rawActiveEvs = input.worldEvents?.active_events as unknown;
        const activeEvents = Array.isArray(rawActiveEvs)
            ? rawActiveEvs
            : rawActiveEvs && typeof rawActiveEvs === "object"
            ? (Object.values(rawActiveEvs as Record<string, unknown>) as NonNullable<WorldEventsState["active_events"]>)
            : [];
        for (const ev of activeEvents) {
            const tkey = `${ev.template_key || ""} ${ev.name || ""}`.toLowerCase();
            const sev = Math.max(0.2, Math.min(1.0, Number(ev.severity ?? 0.75)));
            maxHazard = Math.max(maxHazard, sev);

            const isFlood = /flood|ngập|mưa|storm/.test(tkey);
            const isFire = /fire|cháy|gas|explosion|nổ/.test(tkey);
            const isOutage = /power|outage|mất điện|mất nước|water/.test(tkey);

            if (isFlood) {
                hasRain = true;
                kinds.add("flood");
            } else if (isFire) {
                kinds.add("fire");
            } else if (isOutage) {
                kinds.add("power_water_outage");
            } else {
                kinds.add("hazard_alert");
            }

            const targets = ev.target_zones && ev.target_zones.length > 0 ? ev.target_zones : [];
            for (const zk of targets) {
                const cz = zoneByKey.get(zk);
                if (!cz) continue;
                const center = toWorldXZ(cz.bbox.cx, cz.bbox.cy, ar);
                const wWorld = Math.max(6, cz.bbox.w * ar);
                const dWorld = Math.max(6, cz.bbox.h);

                if (isFlood) {
                    const mat = new THREE.ShaderMaterial({
                        vertexShader: FLOOD_VERTEX_SHADER,
                        fragmentShader: FLOOD_FRAGMENT_SHADER,
                        transparent: true,
                        side: THREE.DoubleSide,
                        depthWrite: false,
                        uniforms: {
                            uTime: { value: 0 },
                            uSeverity: { value: sev },
                        },
                    });
                    const waterPlane = new THREE.Mesh(new THREE.PlaneGeometry(wWorld * 1.04, dWorld * 1.04, 18, 18), mat);
                    waterPlane.rotation.x = -Math.PI / 2;
                    waterPlane.position.set(center.x, 0.42 + sev * 0.35, center.z);
                    this.floodGroup.add(waterPlane);
                    this.floodShaders.push(mat);
                } else if (isFire) {
                    const fg = new THREE.Group();
                    fg.position.set(center.x, 0.6, center.z);

                    // Glowing blast core + ground shockwave ring for unmistakable 3D fire/explosion visibility
                    const blastCore = new THREE.Mesh(
                        new THREE.SphereGeometry(Math.max(2.6, Math.min(5.2, wWorld * 0.22)), 16, 12),
                        new THREE.MeshBasicMaterial({
                            color: new THREE.Color(2.2, 0.65, 0.12),
                            transparent: true,
                            opacity: 0.72,
                        })
                    );
                    blastCore.position.set(0, 2.2, 0);

                    const blastRing = new THREE.Mesh(
                        new THREE.RingGeometry(Math.max(3.5, wWorld * 0.28), Math.max(5.0, wWorld * 0.42), 28),
                        new THREE.MeshBasicMaterial({
                            color: "#ef4444",
                            transparent: true,
                            opacity: 0.58,
                            side: THREE.DoubleSide,
                        })
                    );
                    blastRing.rotation.x = -Math.PI / 2;
                    blastRing.position.set(0, 0.25, 0);

                    const emberCount = 110;
                    const ePos = new Float32Array(emberCount * 3);
                    for (let i = 0; i < emberCount; i += 1) {
                        ePos[i * 3] = (Math.random() - 0.5) * Math.min(10, wWorld * 0.72);
                        ePos[i * 3 + 1] = Math.random() * 9.5;
                        ePos[i * 3 + 2] = (Math.random() - 0.5) * Math.min(10, dWorld * 0.72);
                    }
                    const eGeo = new THREE.BufferGeometry();
                    eGeo.setAttribute("position", new THREE.BufferAttribute(ePos, 3));
                    const embers = new THREE.Points(
                        eGeo,
                        new THREE.PointsMaterial({ color: "#fb923c", size: 0.95, transparent: true, opacity: 0.96 })
                    );

                    const smokeCount = 72;
                    const sPos = new Float32Array(smokeCount * 3);
                    for (let i = 0; i < smokeCount; i += 1) {
                        sPos[i * 3] = (Math.random() - 0.5) * Math.min(11, wWorld * 0.78);
                        sPos[i * 3 + 1] = 2.8 + Math.random() * 12.5;
                        sPos[i * 3 + 2] = (Math.random() - 0.5) * Math.min(11, dWorld * 0.78);
                    }
                    const sGeo = new THREE.BufferGeometry();
                    sGeo.setAttribute("position", new THREE.BufferAttribute(sPos, 3));
                    const smoke = new THREE.Points(
                        sGeo,
                        new THREE.PointsMaterial({ color: "#1e293b", size: 1.95, transparent: true, opacity: 0.68 })
                    );

                    const light = new THREE.PointLight("#f97316", 4.8 * sev, 32);
                    light.position.set(0, 4.2, 0);

                    fg.add(blastCore, blastRing, embers, smoke, light);
                    this.fireGroup.add(fg);
                    this.fireNodes.push({ group: fg, embers, smoke, light });
                } else {
                    // Power/Water Outage or General Hazard Pulsing Dome + Perimeter Ring
                    const og = new THREE.Group();
                    og.position.set(center.x, 0.3, center.z);
                    const rad = Math.max(4.5, Math.min(18, Math.max(wWorld, dWorld) * 0.56));
                    const domeColor = isOutage ? "#f59e0b" : "#ef4444";

                    const dome = new THREE.Mesh(
                        new THREE.SphereGeometry(rad, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.5),
                        new THREE.MeshBasicMaterial({
                            color: domeColor,
                            transparent: true,
                            opacity: 0.16,
                            side: THREE.DoubleSide,
                            depthWrite: false,
                        })
                    );
                    const ring = new THREE.Mesh(
                        new THREE.RingGeometry(rad * 0.88, rad * 1.02, 32),
                        new THREE.MeshBasicMaterial({
                            color: domeColor,
                            transparent: true,
                            opacity: 0.85,
                            side: THREE.DoubleSide,
                            depthWrite: false,
                        })
                    );
                    ring.rotation.x = -Math.PI / 2;
                    ring.position.y = 0.12;
                    og.add(dome, ring);
                    this.outageGroup.add(og);
                    this.outageNodes.push({ group: og, dome, ring, severity: sev });
                }
            }
        }

        // 2. Broken / Under-Repair Physical Assets Beacons + Shockwaves + Congestion Ribbons
        const liveAssets = input.livePhysicalAssets?.assets
            ? Object.values(input.livePhysicalAssets.assets)
            : (input.staticAssets || []).map((a) => ({
                  asset_code: a.asset_code,
                  name: a.name,
                  x_pct: a.x_pct,
                  y_pct: a.y_pct,
                  status: a.status,
                  queue: [] as number[],
              }));

        for (const a of liveAssets) {
            const st = String(a.status || "AVAILABLE").toUpperCase();
            const wp = toWorldXZ(Number(a.x_pct || 50), Number(a.y_pct || 50), ar);

            if (st === "BROKEN" || st === "UNDER_REPAIR") {
                const isRepair = st === "UNDER_REPAIR";
                kinds.add(isRepair ? "under_repair_asset" : "broken_asset");
                maxHazard = Math.max(maxHazard, isRepair ? 0.5 : 0.9);

                const bg = new THREE.Group();
                bg.position.set(wp.x, 0.28, wp.z);

                const primaryCol = isRepair ? "#f59e0b" : "#ef4444";

                // Rotating emergency beacon tower
                const pole = new THREE.Mesh(
                    new THREE.CylinderGeometry(0.08, 0.12, 3.6, 8),
                    new THREE.MeshStandardMaterial({ color: "#334155", metalness: 0.6, roughness: 0.4 })
                );
                pole.position.y = 1.8;
                bg.add(pole);

                const beaconArm = new THREE.Group();
                beaconArm.position.y = 3.7;
                const bulb = new THREE.Mesh(
                    new THREE.OctahedronGeometry(0.45, 0),
                    new THREE.MeshStandardMaterial({
                        color: primaryCol,
                        emissive: primaryCol,
                        emissiveIntensity: 2.2,
                        roughness: 0.2,
                    })
                );
                const beam = new THREE.Mesh(
                    new THREE.ConeGeometry(1.1, 3.2, 12, 1, true),
                    new THREE.MeshBasicMaterial({
                        color: primaryCol,
                        transparent: true,
                        opacity: 0.25,
                        side: THREE.DoubleSide,
                        depthWrite: false,
                    })
                );
                beam.rotation.z = Math.PI / 2;
                beam.position.x = 1.6;
                beaconArm.add(bulb, beam);
                bg.add(beaconArm);

                // Expanding shockwave ground ring
                const ring = new THREE.Mesh(
                    new THREE.RingGeometry(1.4, 2.0, 28),
                    new THREE.MeshBasicMaterial({
                        color: primaryCol,
                        transparent: true,
                        opacity: 0.88,
                        side: THREE.DoubleSide,
                        depthWrite: false,
                    })
                );
                ring.rotation.x = -Math.PI / 2;
                ring.position.y = 0.08;
                bg.add(ring);

                // Electric sparks
                const spCount = 24;
                const spPos = new Float32Array(spCount * 3);
                for (let i = 0; i < spCount; i += 1) {
                    spPos[i * 3] = (Math.random() - 0.5) * 2.2;
                    spPos[i * 3 + 1] = 0.5 + Math.random() * 2.8;
                    spPos[i * 3 + 2] = (Math.random() - 0.5) * 2.2;
                }
                const spGeo = new THREE.BufferGeometry();
                spGeo.setAttribute("position", new THREE.BufferAttribute(spPos, 3));
                const sparks = new THREE.Points(
                    spGeo,
                    new THREE.PointsMaterial({ color: isRepair ? "#fde047" : "#fca5a5", size: 0.45, transparent: true, opacity: 0.9 })
                );
                bg.add(sparks);

                this.brokenGroup.add(bg);
                this.brokenNodes.push({ group: bg, beaconArm, ring, sparks, isRepair });
            }

            const qLen = Array.isArray(a.queue) ? a.queue.length : 0;
            if (qLen >= 2) {
                kinds.add("congestion_queue");
                const ribbon = new THREE.Mesh(
                    new THREE.RingGeometry(2.2, 2.85, 24),
                    new THREE.MeshBasicMaterial({
                        color: "#f97316",
                        transparent: true,
                        opacity: 0.72,
                        side: THREE.DoubleSide,
                        depthWrite: false,
                    })
                );
                ribbon.rotation.x = -Math.PI / 2;
                ribbon.position.set(wp.x, 0.22, wp.z);
                this.congestionGroup.add(ribbon);
                this.congestionRibbons.push(ribbon);
            }
        }

        // 3. Patrol Radar Rings around active Vehicles
        const liveVehicles = input.livePhysicalAssets?.vehicles
            ? Object.values(input.livePhysicalAssets.vehicles)
            : (input.staticVehicles || []).map((v) => ({
                  vehicle_code: v.vehicle_code,
                  x_pct: v.x_pct,
                  y_pct: v.y_pct,
                  status: v.status,
              }));
        for (const v of liveVehicles) {
            if (String(v.status || "").toUpperCase() === "IN_TRANSIT") {
                kinds.add("patrol_radar");
                const wp = toWorldXZ(Number(v.x_pct || 50), Number(v.y_pct || 50), ar);
                const radar = new THREE.Mesh(
                    new THREE.RingGeometry(1.6, 2.1, 24),
                    new THREE.MeshBasicMaterial({
                        color: "#06b6d4",
                        transparent: true,
                        opacity: 0.65,
                        side: THREE.DoubleSide,
                        depthWrite: false,
                    })
                );
                radar.rotation.x = -Math.PI / 2;
                radar.position.set(wp.x, 0.2, wp.z);
                this.radarGroup.add(radar);
                this.radarRings.push(radar);
            }
        }

        this.rainActive = hasRain;
        if (hasRain) {
            this.ensureRainSystem(104 * ar, 104);
        }
        if (this.rainPoints) {
            this.rainPoints.visible = hasRain;
        }

        this.summary = {
            activeCount:
                this.floodShaders.length +
                this.outageNodes.length +
                this.fireNodes.length +
                this.brokenNodes.length +
                this.congestionRibbons.length +
                this.radarRings.length,
            maxHazardIntensity: maxHazard,
            kinds: Array.from(kinds),
        };
    }

    update(input: EventVfxUpdateInput): EventVfxSummary {
        const rawEvs = input.worldEvents?.active_events as unknown;
        const evList = Array.isArray(rawEvs)
            ? rawEvs
            : rawEvs && typeof rawEvs === "object"
            ? (Object.values(rawEvs as Record<string, unknown>) as NonNullable<WorldEventsState["active_events"]>)
            : [];
        const evSig = evList
            .map((e) => `${e.event_id}:${e.template_key}:${e.current_phase || ""}:${(e.target_zones || []).join(",")}`)
            .join("|");
        const assetSig = input.livePhysicalAssets?.assets
            ? Object.values(input.livePhysicalAssets.assets)
                  .filter((a) => a.status !== "AVAILABLE" || (a.queue && a.queue.length >= 2))
                  .map((a) => `${a.asset_code}:${a.status}:${a.queue?.length || 0}`)
                  .join("|")
            : (input.staticAssets || [])
                  .filter((a) => a.status !== "AVAILABLE")
                  .map((a) => `${a.asset_code}:${a.status}`)
                  .join("|");
        const vehSig = input.livePhysicalAssets?.vehicles
            ? Object.values(input.livePhysicalAssets.vehicles)
                  .filter((v) => v.status === "IN_TRANSIT")
                  .map((v) => `${v.vehicle_code}:${Math.round(v.x_pct)},${Math.round(v.y_pct)}`)
                  .join("|")
            : "";
        const nextSig = `${evSig}::${assetSig}::${vehSig}`;
        if (nextSig !== this.lastTopologySig) {
            this.lastTopologySig = nextSig;
            this.rebuildLayers(input);
        }

        const { dt, timeSec } = input;

        // Animate Flood water shader
        for (const mat of this.floodShaders) {
            mat.uniforms.uTime.value = timeSec;
        }

        // Animate Rain particles
        if (this.rainActive && this.rainPoints) {
            const pos = this.rainPoints.geometry.getAttribute("position") as THREE.BufferAttribute;
            for (let i = 0; i < pos.count; i += 1) {
                let y = pos.getY(i) - dt * 26;
                if (y < 0.3) y = 42;
                pos.setY(i, y);
            }
            pos.needsUpdate = true;
        }

        // Animate Fire/Smoke
        for (const fn of this.fireNodes) {
            fn.light.intensity = 2.6 + Math.sin(timeSec * 14) * 1.1;
            const ep = fn.embers.geometry.getAttribute("position") as THREE.BufferAttribute;
            for (let i = 0; i < ep.count; i += 1) {
                let y = ep.getY(i) + dt * 3.8;
                if (y > 7.0) y = 0.2;
                ep.setY(i, y);
            }
            ep.needsUpdate = true;
            const sp = fn.smoke.geometry.getAttribute("position") as THREE.BufferAttribute;
            for (let i = 0; i < sp.count; i += 1) {
                let y = sp.getY(i) + dt * 2.2;
                if (y > 12.5) y = 2.2;
                sp.setY(i, y);
            }
            sp.needsUpdate = true;
        }

        // Animate Outage Domes
        for (const on of this.outageNodes) {
            const pulse = 0.5 + 0.5 * Math.sin(timeSec * 4.2);
            (on.dome.material as THREE.MeshBasicMaterial).opacity = 0.1 + pulse * 0.14;
            const sc = 0.96 + pulse * 0.1;
            on.ring.scale.set(sc, sc, 1);
            (on.ring.material as THREE.MeshBasicMaterial).opacity = 0.45 + pulse * 0.45;
        }

        // Animate Broken / Under-Repair Asset Beacons + Shockwaves + Sparks
        for (const bn of this.brokenNodes) {
            bn.beaconArm.rotation.y = timeSec * (bn.isRepair ? 2.4 : 5.2);
            const cycle = (timeSec * 1.35) % 1;
            const s = 0.8 + cycle * 2.6;
            bn.ring.scale.set(s, s, 1);
            (bn.ring.material as THREE.MeshBasicMaterial).opacity = Math.max(0.05, 0.92 * (1 - cycle));

            const sp = bn.sparks.geometry.getAttribute("position") as THREE.BufferAttribute;
            for (let i = 0; i < sp.count; i += 1) {
                let y = sp.getY(i) + dt * 2.4;
                if (y > 3.6) y = 0.4;
                sp.setY(i, y);
            }
            sp.needsUpdate = true;
        }

        // Animate Patrol Radar & Congestion Ribbons
        for (const rr of this.radarRings) {
            const cyc = (timeSec * 0.9) % 1;
            rr.scale.set(0.7 + cyc * 1.9, 0.7 + cyc * 1.9, 1);
            (rr.material as THREE.MeshBasicMaterial).opacity = 0.72 * (1 - cyc);
        }
        for (const cr of this.congestionRibbons) {
            const p = 0.5 + 0.5 * Math.sin(timeSec * 5.0);
            cr.scale.set(0.92 + p * 0.16, 0.92 + p * 0.16, 1);
        }

        return this.summary;
    }

    dispose(): void {
        this.clearGroup(this.floodGroup);
        this.clearGroup(this.outageGroup);
        this.clearGroup(this.fireGroup);
        this.clearGroup(this.brokenGroup);
        this.clearGroup(this.radarGroup);
        this.clearGroup(this.congestionGroup);
        if (this.rainPoints) {
            disposeThreeObject(this.rainPoints);
            this.rainPoints = null;
        }
    }
}
