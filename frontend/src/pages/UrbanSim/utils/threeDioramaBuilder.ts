import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { fetchCustom } from "../../../components/fetch";
import type {
    AgentStatusRow,
    ParametricBuilding3DSpec,
    PhysicalAssetsLiveSnapshot,
    UrbanSimPlacedAsset,
    UrbanSimVehicle,
} from "../../../services/urbanSimApi";
import { enforceGlbPolycountAndLodGuard } from "./threePbrPipeline";
import type {
    CheckpointLandmark,
    CompiledUrbanWorldScene,
    CompiledZoneScene,
    LampProp,
    TreeProp,
} from "./urbanWorldScene";
import { resolveSpriteAppearance } from "./urbanWorldScene";

export interface WorldXZ {
    x: number;
    z: number;
}

export function toWorldXZ(u: number, v: number, aspectRatio = 1.6): WorldXZ {
    return {
        x: (u - 50) * aspectRatio,
        z: v - 50,
    };
}

export function sanitizeHexColor(val: unknown, fallback = "#e2e8f0"): string {
    if (typeof val !== "string") return fallback;
    const raw = val.trim();
    if (/^#[0-9a-f]{6}$/i.test(raw)) return raw.toLowerCase();
    if (/^#[0-9a-f]{3}$/i.test(raw)) {
        const r = raw[1];
        const g = raw[2];
        const b = raw[3];
        return `#${r}${r}${g}${g}${b}${b}`.toLowerCase();
    }
    return fallback;
}

function clampNum(v: unknown, min: number, max: number, fallback: number): number {
    const n = typeof v === "number" ? v : Number(v);
    if (!Number.isFinite(n)) return fallback;
    return Math.max(min, Math.min(max, n));
}

export function default3DSpecForZoneType(zoneType?: string | null): ParametricBuilding3DSpec {
    const zt = (zoneType || "OTHER").toUpperCase();
    if (zt === "RESIDENTIAL" || zt === "RESIDENTIAL_TOWER") {
        return {
            schema_version: 1,
            archetype: "residential_tower",
            footprint_ratio: { w: 0.72, d: 0.66 },
            podium: { enabled: true, floors: 2, width_scale: 1.08, color: "#cbd5e1", glass_lobby: true },
            tower: {
                floors: 12,
                floor_height: 1.45,
                body_color: "#f8fafc",
                trim_color: "#64748b",
                accent_band_every: 4,
                setback_top_floors: 2,
            },
            roof: { style: "flat_parapet", color: "#94a3b8", height: 0.9, props: ["water_tank", "ac_units"] },
            facade: {
                window_cols: 6,
                window_style: "punched_blue",
                window_color: "#38bdf8",
                balconies: { enabled: true, depth: 0.35, railing_color: "#94a3b8" },
                entrance_canopy: { enabled: true, side: "south", color: "#0284c7" },
            },
            custom_blocks: [],
            style_notes: "Tổ hợp căn hộ hiện đại có khối đế sảnh kính & ban công.",
        };
    }
    if (zt === "LOBBY" || zt === "RECEPTION") {
        return {
            schema_version: 1,
            archetype: "lobby_pavilion",
            footprint_ratio: { w: 0.78, d: 0.7 },
            podium: { enabled: false, floors: 1, width_scale: 1.0, color: "#cbd5e1", glass_lobby: true },
            tower: {
                floors: 3,
                floor_height: 1.9,
                body_color: "#f1f5f9",
                trim_color: "#d97706",
                accent_band_every: 2,
                setback_top_floors: 0,
            },
            roof: { style: "glass_skylight", color: "#0ea5e9", height: 1.4, props: ["rooftop_trees"] },
            facade: {
                window_cols: 5,
                window_style: "curtain_glass",
                window_color: "#7dd3fc",
                balconies: { enabled: false, depth: 0.25, railing_color: "#94a3b8" },
                entrance_canopy: { enabled: true, side: "south", color: "#f59e0b" },
            },
            custom_blocks: [],
            style_notes: "Sảnh lễ tân mái kính đón sáng & mái sảnh đón khách.",
        };
    }
    if (zt === "OFFICE" || zt === "MANAGEMENT" || zt === "BQL") {
        return {
            schema_version: 1,
            archetype: "office_block",
            footprint_ratio: { w: 0.74, d: 0.68 },
            podium: { enabled: true, floors: 1, width_scale: 1.05, color: "#94a3b8", glass_lobby: true },
            tower: {
                floors: 5,
                floor_height: 1.6,
                body_color: "#e2e8f0",
                trim_color: "#334155",
                accent_band_every: 2,
                setback_top_floors: 1,
            },
            roof: { style: "flat_parapet", color: "#475569", height: 0.8, props: ["solar_panels", "ac_units"] },
            facade: {
                window_cols: 6,
                window_style: "ribbon_horizontal",
                window_color: "#38bdf8",
                balconies: { enabled: false, depth: 0.2, railing_color: "#64748b" },
                entrance_canopy: { enabled: true, side: "south", color: "#2563eb" },
            },
            custom_blocks: [],
            style_notes: "Văn phòng điều hành mặt kính băng ngang gọn gàng.",
        };
    }
    if (zt === "SECURITY" || zt === "GATE") {
        return {
            schema_version: 1,
            archetype: "security_gate",
            footprint_ratio: { w: 0.56, d: 0.54 },
            podium: { enabled: false, floors: 1, width_scale: 1.0, color: "#cbd5e1", glass_lobby: false },
            tower: {
                floors: 2,
                floor_height: 1.7,
                body_color: "#fff7ed",
                trim_color: "#ea580c",
                accent_band_every: 1,
                setback_top_floors: 0,
            },
            roof: { style: "sloped_metal", color: "#c2410c", height: 1.1, props: ["ac_units"] },
            facade: {
                window_cols: 3,
                window_style: "curtain_glass",
                window_color: "#93c5fd",
                balconies: { enabled: false, depth: 0.2, railing_color: "#94a3b8" },
                entrance_canopy: { enabled: true, side: "south", color: "#ef4444" },
            },
            custom_blocks: [],
            style_notes: "Nhà trực an ninh nổi bật viền cam bảo vệ.",
        };
    }
    if (zt === "TECHNICAL" || zt === "MAINTENANCE") {
        return {
            schema_version: 1,
            archetype: "technical_house",
            footprint_ratio: { w: 0.68, d: 0.62 },
            podium: { enabled: false, floors: 1, width_scale: 1.0, color: "#94a3b8", glass_lobby: false },
            tower: {
                floors: 3,
                floor_height: 1.65,
                body_color: "#cbd5e1",
                trim_color: "#475569",
                accent_band_every: 2,
                setback_top_floors: 0,
            },
            roof: { style: "sloped_metal", color: "#334155", height: 1.0, props: ["water_tank", "ac_units"] },
            facade: {
                window_cols: 4,
                window_style: "punched_blue",
                window_color: "#60a5fa",
                balconies: { enabled: false, depth: 0.2, railing_color: "#64748b" },
                entrance_canopy: { enabled: true, side: "south", color: "#475569" },
            },
            custom_blocks: [],
            style_notes: "Nhà kỹ thuật M&E với bồn nước & dàn lạnh trên mái.",
        };
    }
    if (zt === "UTILITY" || zt === "AMENITY") {
        return {
            schema_version: 1,
            archetype: "utility_complex",
            footprint_ratio: { w: 0.72, d: 0.66 },
            podium: { enabled: false, floors: 1, width_scale: 1.0, color: "#a7f3d0", glass_lobby: true },
            tower: {
                floors: 3,
                floor_height: 1.75,
                body_color: "#ecfdf5",
                trim_color: "#0d9488",
                accent_band_every: 2,
                setback_top_floors: 0,
            },
            roof: { style: "garden_terrace", color: "#10b981", height: 0.8, props: ["pergola", "rooftop_trees"] },
            facade: {
                window_cols: 5,
                window_style: "warm_residential",
                window_color: "#fef08a",
                balconies: { enabled: true, depth: 0.3, railing_color: "#14b8a6" },
                entrance_canopy: { enabled: true, side: "south", color: "#0f766e" },
            },
            custom_blocks: [],
            style_notes: "Khu tiện ích sân vườn mái xanh & giàn pergola.",
        };
    }
    return {
        schema_version: 1,
        archetype: "commercial_plaza",
        footprint_ratio: { w: 0.7, d: 0.64 },
        podium: { enabled: true, floors: 1, width_scale: 1.06, color: "#d6d3d1", glass_lobby: true },
        tower: {
            floors: 5,
            floor_height: 1.55,
            body_color: "#f5f5f4",
            trim_color: "#57534e",
            accent_band_every: 3,
            setback_top_floors: 1,
        },
        roof: { style: "hip_tile", color: "#ea580c", height: 1.6, props: ["ac_units"] },
        facade: {
            window_cols: 5,
            window_style: "punched_blue",
            window_color: "#38bdf8",
            balconies: { enabled: false, depth: 0.25, railing_color: "#78716c" },
            entrance_canopy: { enabled: true, side: "south", color: "#0284c7" },
        },
        custom_blocks: [],
        style_notes: "Khối công trình thương mại mái ngói cam ấm.",
    };
}

export function normalizeClient3DSpec(raw: unknown, zoneType?: string | null): ParametricBuilding3DSpec {
    const base = default3DSpecForZoneType(zoneType);
    if (!raw || typeof raw !== "object") return base;
    const obj = raw as Record<string, unknown>;
    const fp = (obj.footprint_ratio && typeof obj.footprint_ratio === "object"
        ? obj.footprint_ratio
        : {}) as Record<string, unknown>;
    const pod = (obj.podium && typeof obj.podium === "object" ? obj.podium : {}) as Record<string, unknown>;
    const tow = (obj.tower && typeof obj.tower === "object" ? obj.tower : {}) as Record<string, unknown>;
    const rf = (obj.roof && typeof obj.roof === "object" ? obj.roof : {}) as Record<string, unknown>;
    const fac = (obj.facade && typeof obj.facade === "object" ? obj.facade : {}) as Record<string, unknown>;
    const bal = (fac.balconies && typeof fac.balconies === "object"
        ? fac.balconies
        : {}) as Record<string, unknown>;
    const can = (fac.entrance_canopy && typeof fac.entrance_canopy === "object"
        ? fac.entrance_canopy
        : {}) as Record<string, unknown>;

    const customBlocksRaw = Array.isArray(obj.custom_blocks) ? obj.custom_blocks : [];
    const custom_blocks = customBlocksRaw
        .slice(0, 10)
        .filter((b): b is Record<string, unknown> => Boolean(b && typeof b === "object"))
        .map((b) => {
            const shape: "box" | "cylinder" | "prism" =
                b.shape === "cylinder"
                    ? "cylinder"
                    : b.shape === "prism"
                      ? "prism"
                      : "box";
            return {
                shape,
                x: clampNum(b.x, -1.5, 1.5, 0),
                y: clampNum(b.y, 0, 1.5, 0),
                z: clampNum(b.z, -1.5, 1.5, 0),
                w: clampNum(b.w, 0.08, 1.2, 0.25),
                h: clampNum(b.h, 0.08, 1.5, 0.25),
                d: clampNum(b.d, 0.08, 1.2, 0.25),
                color: sanitizeHexColor(b.color, "#94a3b8"),
            };
        });

    return {
        schema_version: 1,
        archetype: typeof obj.archetype === "string" && obj.archetype.trim() ? obj.archetype.trim() : base.archetype,
        footprint_ratio: {
            w: clampNum(fp.w, 0.35, 0.92, base.footprint_ratio.w),
            d: clampNum(fp.d, 0.35, 0.92, base.footprint_ratio.d),
        },
        podium: {
            enabled: typeof pod.enabled === "boolean" ? pod.enabled : base.podium.enabled,
            floors: Math.round(clampNum(pod.floors, 1, 4, base.podium.floors)),
            width_scale: clampNum(pod.width_scale, 0.9, 1.25, base.podium.width_scale),
            color: sanitizeHexColor(pod.color, base.podium.color),
            glass_lobby: typeof pod.glass_lobby === "boolean" ? pod.glass_lobby : base.podium.glass_lobby,
        },
        tower: {
            floors: Math.round(clampNum(tow.floors, 1, 35, base.tower.floors)),
            floor_height: clampNum(tow.floor_height, 1.1, 3.2, base.tower.floor_height),
            body_color: sanitizeHexColor(tow.body_color, base.tower.body_color),
            trim_color: sanitizeHexColor(tow.trim_color, base.tower.trim_color),
            accent_band_every: Math.round(clampNum(tow.accent_band_every, 0, 12, base.tower.accent_band_every)),
            setback_top_floors: Math.round(clampNum(tow.setback_top_floors, 0, 6, base.tower.setback_top_floors)),
        },
        roof: {
            style: typeof rf.style === "string" && rf.style.trim() ? rf.style.trim() : base.roof.style,
            color: sanitizeHexColor(rf.color, base.roof.color),
            height: clampNum(rf.height, 0.2, 5.0, base.roof.height),
            props: Array.isArray(rf.props)
                ? rf.props.filter((x): x is string => typeof x === "string").slice(0, 6)
                : base.roof.props,
        },
        facade: {
            window_cols: Math.round(clampNum(fac.window_cols, 1, 16, base.facade.window_cols)),
            window_style:
                typeof fac.window_style === "string" && fac.window_style.trim()
                    ? fac.window_style.trim()
                    : base.facade.window_style,
            window_color: sanitizeHexColor(fac.window_color, base.facade.window_color),
            balconies: {
                enabled: typeof bal.enabled === "boolean" ? bal.enabled : base.facade.balconies.enabled,
                depth: clampNum(bal.depth, 0.1, 0.8, base.facade.balconies.depth),
                railing_color: sanitizeHexColor(bal.railing_color, base.facade.balconies.railing_color),
            },
            entrance_canopy: {
                enabled: typeof can.enabled === "boolean" ? can.enabled : base.facade.entrance_canopy.enabled,
                side:
                    can.side === "north" || can.side === "south" || can.side === "east" || can.side === "west"
                        ? can.side
                        : base.facade.entrance_canopy.side,
                color: sanitizeHexColor(can.color, base.facade.entrance_canopy.color),
            },
        },
        custom_blocks,
        style_notes: typeof obj.style_notes === "string" ? obj.style_notes : base.style_notes,
    };
}

export function disposeThreeObject(root: THREE.Object3D | null | undefined): void {
    if (!root) return;
    root.traverse((obj) => {
        const mesh = obj as THREE.Mesh;
        if (mesh.geometry && typeof mesh.geometry.dispose === "function") {
            mesh.geometry.dispose();
        }
        const rawMat = (obj as { material?: THREE.Material | THREE.Material[] }).material;
        const mats = Array.isArray(rawMat) ? rawMat : rawMat ? [rawMat] : [];
        for (const mat of mats) {
            const std = mat as THREE.MeshStandardMaterial & {
                alphaMap?: THREE.Texture | null;
                roughnessMap?: THREE.Texture | null;
            };
            const textures = [std.map, std.emissiveMap, std.alphaMap, std.roughnessMap];
            for (const tex of textures) {
                if (tex && !tex.userData?.sharedTexture && typeof tex.dispose === "function") {
                    tex.dispose();
                }
            }
            if (typeof mat.dispose === "function") {
                mat.dispose();
            }
        }
    });
}

function addCrispEdges(mesh: THREE.Mesh, color = "#1e293b", opacity = 0.16): void {
    const edges = new THREE.EdgesGeometry(mesh.geometry, 28);
    const lineMat = new THREE.LineBasicMaterial({
        color,
        transparent: opacity < 1,
        opacity,
    });
    const seg = new THREE.LineSegments(edges, lineMat);
    seg.raycast = () => {};
    mesh.add(seg);
}

function populateFacadeWindows(
    parent: THREE.Group,
    boxW: number,
    boxD: number,
    baseY: number,
    floorsCount: number,
    floorH: number,
    cols: number,
    winStyle: string,
    winColor: string,
    isNight: boolean
): void {
    if (floorsCount <= 0 || cols <= 0 || boxW < 1.5 || boxD < 1.5) return;

    const isCurtain = winStyle === "curtain_glass";
    const isRibbon = winStyle === "ribbon_horizontal";
    const isWarm = winStyle === "warm_residential";

    const winGeo = new THREE.PlaneGeometry(1, 1);
    const winMat = new THREE.MeshStandardMaterial({
        color: isNight ? (isCurtain ? "#bae6fd" : "#fef08a") : winColor,
        emissive: isNight ? (isCurtain ? "#38bdf8" : "#f59e0b") : "#0f172a",
        emissiveIntensity: isNight ? (isWarm ? 1.25 : 0.95) : 0.08,
        roughness: isCurtain ? 0.12 : 0.25,
        metalness: isCurtain ? 0.55 : 0.2,
    });
    winMat.userData = { dynamicRole: "windowMesh", dayColor: winColor, winStyle };

    const colsZ = Math.max(1, cols);
    const colsX = Math.max(1, Math.round(cols * (boxD / Math.max(0.5, boxW))));
    const totalInstances = isRibbon
        ? floorsCount * 4
        : floorsCount * (colsZ * 2 + colsX * 2);

    const inst = new THREE.InstancedMesh(winGeo, winMat, Math.max(1, totalInstances));
    inst.raycast = () => {};

    const dummy = new THREE.Object3D();
    let idx = 0;

    const wH = Math.max(0.28, floorH * (isCurtain ? 0.72 : isRibbon ? 0.48 : 0.54));
    const padX = boxW * 0.1;
    const spanX = Math.max(0.5, boxW - padX * 2);
    const padZ = boxD * 0.1;
    const spanZ = Math.max(0.5, boxD - padZ * 2);
    const colW = isRibbon ? spanX : Math.max(0.24, (spanX / colsZ) * (isCurtain ? 0.8 : 0.62));
    const sideW = isRibbon ? spanZ : Math.max(0.24, (spanZ / colsX) * (isCurtain ? 0.8 : 0.62));

    for (let f = 0; f < floorsCount; f += 1) {
        const wy = baseY + (f + 0.54) * floorH;

        if (isRibbon) {
            // Front (+Z)
            dummy.position.set(0, wy, boxD / 2 + 0.03);
            dummy.rotation.set(0, 0, 0);
            dummy.scale.set(spanX, wH, 1);
            dummy.updateMatrix();
            inst.setMatrixAt(idx++, dummy.matrix);

            // Back (-Z)
            dummy.position.set(0, wy, -boxD / 2 - 0.03);
            dummy.rotation.set(0, Math.PI, 0);
            dummy.scale.set(spanX, wH, 1);
            dummy.updateMatrix();
            inst.setMatrixAt(idx++, dummy.matrix);

            // Right (+X)
            dummy.position.set(boxW / 2 + 0.03, wy, 0);
            dummy.rotation.set(0, Math.PI / 2, 0);
            dummy.scale.set(spanZ, wH, 1);
            dummy.updateMatrix();
            inst.setMatrixAt(idx++, dummy.matrix);

            // Left (-X)
            dummy.position.set(-boxW / 2 - 0.03, wy, 0);
            dummy.rotation.set(0, -Math.PI / 2, 0);
            dummy.scale.set(spanZ, wH, 1);
            dummy.updateMatrix();
            inst.setMatrixAt(idx++, dummy.matrix);
        } else {
            for (let c = 0; c < colsZ; c += 1) {
                const wx = -spanX / 2 + ((c + 0.5) / colsZ) * spanX;
                dummy.position.set(wx, wy, boxD / 2 + 0.03);
                dummy.rotation.set(0, 0, 0);
                dummy.scale.set(colW, wH, 1);
                dummy.updateMatrix();
                inst.setMatrixAt(idx++, dummy.matrix);

                dummy.position.set(wx, wy, -boxD / 2 - 0.03);
                dummy.rotation.set(0, Math.PI, 0);
                dummy.scale.set(colW, wH, 1);
                dummy.updateMatrix();
                inst.setMatrixAt(idx++, dummy.matrix);
            }
            for (let c = 0; c < colsX; c += 1) {
                const wz = -spanZ / 2 + ((c + 0.5) / colsX) * spanZ;
                dummy.position.set(boxW / 2 + 0.03, wy, wz);
                dummy.rotation.set(0, Math.PI / 2, 0);
                dummy.scale.set(sideW, wH, 1);
                dummy.updateMatrix();
                inst.setMatrixAt(idx++, dummy.matrix);

                dummy.position.set(-boxW / 2 - 0.03, wy, wz);
                dummy.rotation.set(0, -Math.PI / 2, 0);
                dummy.scale.set(sideW, wH, 1);
                dummy.updateMatrix();
                inst.setMatrixAt(idx++, dummy.matrix);
            }
        }
    }
    inst.count = idx;
    inst.instanceMatrix.needsUpdate = true;
    parent.add(inst);
}

function addRooftopProps(
    parent: THREE.Group,
    props: string[],
    topW: number,
    topD: number,
    roofY: number,
    isNight: boolean
): void {
    const placed = new Set<string>();
    for (const rawP of props) {
        if (placed.has(rawP)) continue;
        placed.add(rawP);

        if (rawP === "water_tank") {
            const tankMat = new THREE.MeshStandardMaterial({ color: "#94a3b8", metalness: 0.45, roughness: 0.35 });
            const legMat = new THREE.MeshStandardMaterial({ color: "#475569", roughness: 0.7 });
            const tankG = new THREE.Group();
            const cyl = new THREE.Mesh(
                new THREE.CylinderGeometry(Math.min(0.95, topW * 0.14), Math.min(0.95, topW * 0.14), 1.4, 14),
                tankMat
            );
            cyl.position.y = 1.05;
            cyl.castShadow = true;
            const stand = new THREE.Mesh(
                new THREE.BoxGeometry(Math.min(1.8, topW * 0.26), 0.45, Math.min(1.4, topD * 0.22)),
                legMat
            );
            stand.position.y = 0.225;
            tankG.add(stand, cyl);
            tankG.position.set(-topW * 0.24, roofY, -topD * 0.2);
            parent.add(tankG);
        } else if (rawP === "ac_units") {
            const acMat = new THREE.MeshStandardMaterial({ color: "#e2e8f0", roughness: 0.5 });
            const fanMat = new THREE.MeshStandardMaterial({ color: "#334155", roughness: 0.6 });
            for (let i = 0; i < 2; i += 1) {
                const box = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.55, 0.7), acMat);
                box.position.set(topW * 0.22 - i * 1.2, roofY + 0.28, topD * 0.2);
                box.castShadow = true;
                const fan = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.08, 12), fanMat);
                fan.position.y = 0.3;
                box.add(fan);
                parent.add(box);
            }
        } else if (rawP === "solar_panels") {
            const panelMat = new THREE.MeshStandardMaterial({
                color: "#1e3a8a",
                roughness: 0.22,
                metalness: 0.55,
                emissive: isNight ? "#0f172a" : "#172554",
                emissiveIntensity: 0.2,
            });
            const count = Math.max(2, Math.min(4, Math.floor(topW / 2.6)));
            for (let i = 0; i < count; i += 1) {
                const p = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.08, 1.05), panelMat);
                p.rotation.x = -0.32;
                p.position.set(
                    -((count - 1) * 1.9) / 2 + i * 1.9,
                    roofY + 0.35,
                    0
                );
                p.castShadow = true;
                parent.add(p);
            }
        } else if (rawP === "pergola") {
            const woodMat = new THREE.MeshStandardMaterial({ color: "#92400e", roughness: 0.78 });
            const pw = Math.min(topW * 0.65, 6);
            const pd = Math.min(topD * 0.55, 4.2);
            const pg = new THREE.Group();
            const postGeo = new THREE.BoxGeometry(0.16, 1.35, 0.16);
            for (const sx of [-1, 1]) {
                for (const sz of [-1, 1]) {
                    const post = new THREE.Mesh(postGeo, woodMat);
                    post.position.set((sx * pw) / 2, 0.68, (sz * pd) / 2);
                    pg.add(post);
                }
            }
            for (let k = 0; k < 4; k += 1) {
                const beam = new THREE.Mesh(new THREE.BoxGeometry(pw + 0.3, 0.1, 0.16), woodMat);
                beam.position.set(0, 1.38, -pd / 2 + (k / 3) * pd);
                pg.add(beam);
            }
            pg.position.set(0, roofY, 0);
            parent.add(pg);
        } else if (rawP === "helipad") {
            const padMat = new THREE.MeshStandardMaterial({ color: "#334155", roughness: 0.85 });
            const ringMat = new THREE.MeshStandardMaterial({
                color: "#facc15",
                emissive: isNight ? "#eab308" : "#000000",
                emissiveIntensity: isNight ? 0.6 : 0,
            });
            const rad = Math.min(topW, topD) * 0.28;
            if (rad >= 1.2) {
                const disc = new THREE.Mesh(new THREE.CylinderGeometry(rad, rad, 0.12, 24), padMat);
                disc.position.set(0, roofY + 0.06, 0);
                const ring = new THREE.Mesh(new THREE.RingGeometry(rad * 0.68, rad * 0.85, 24), ringMat);
                ring.rotation.x = -Math.PI / 2;
                ring.position.set(0, roofY + 0.13, 0);
                parent.add(disc, ring);
            }
        } else if (rawP === "rooftop_trees") {
            const leafMat = new THREE.MeshStandardMaterial({ color: "#22c55e", roughness: 0.85 });
            const potMat = new THREE.MeshStandardMaterial({ color: "#78716c", roughness: 0.8 });
            const positions: Array<[number, number]> = [
                [-topW * 0.3, topD * 0.24],
                [topW * 0.3, -topD * 0.24],
            ];
            for (const [tx, tz] of positions) {
                const pot = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.4, 0.9), potMat);
                pot.position.set(tx, roofY + 0.2, tz);
                const bush = new THREE.Mesh(new THREE.IcosahedronGeometry(0.62, 0), leafMat);
                bush.position.set(tx, roofY + 0.72, tz);
                bush.castShadow = true;
                parent.add(pot, bush);
            }
        }
    }
}

export function buildParametricBuildingGroup(
    specInput: ParametricBuilding3DSpec,
    zoneWidth: number,
    zoneDepth: number,
    opts?: { isNight?: boolean; baseFillColor?: string | null }
): THREE.Group {
    const spec = normalizeClient3DSpec(specInput);
    const isNight = Boolean(opts?.isNight);
    const group = new THREE.Group();

    const maxFootW = Math.max(3.2, zoneWidth * 0.84);
    const maxFootD = Math.max(3.2, zoneDepth * 0.84);
    const bW = Math.max(2.6, maxFootW * spec.footprint_ratio.w);
    const bD = Math.max(2.6, maxFootD * spec.footprint_ratio.d);

    const scaleFactor = clampNum(Math.min(zoneWidth, zoneDepth) / 14, 0.72, 1.65, 1.0);
    const floorH = clampNum(spec.tower.floor_height * 0.82 * scaleFactor, 0.95, 2.8, 1.25);

    let cursorY = 0;

    // 1. Podium
    if (spec.podium.enabled && spec.podium.floors > 0) {
        const podH = spec.podium.floors * floorH * 1.08;
        const podW = bW * spec.podium.width_scale;
        const podD = bD * spec.podium.width_scale;
        const podColor = spec.podium.glass_lobby ? "#bae6fd" : spec.podium.color;
        const podMat = new THREE.MeshStandardMaterial({
            color: podColor,
            roughness: spec.podium.glass_lobby ? 0.22 : 0.68,
            metalness: spec.podium.glass_lobby ? 0.35 : 0.08,
            emissive: isNight && spec.podium.glass_lobby ? "#f59e0b" : "#000000",
            emissiveIntensity: isNight && spec.podium.glass_lobby ? 0.55 : 0,
        });
        if (spec.podium.glass_lobby) {
            podMat.userData = { dynamicRole: "podiumGlass" };
        }
        const podMesh = new THREE.Mesh(new THREE.BoxGeometry(podW, podH, podD), podMat);
        podMesh.position.y = podH / 2;
        podMesh.castShadow = true;
        podMesh.receiveShadow = true;
        addCrispEdges(podMesh, spec.tower.trim_color, 0.22);
        group.add(podMesh);

        // Podium slab cornice
        const trimMat = new THREE.MeshStandardMaterial({ color: spec.tower.trim_color, roughness: 0.55 });
        const cornice = new THREE.Mesh(new THREE.BoxGeometry(podW + 0.25, 0.22, podD + 0.25), trimMat);
        cornice.position.y = podH;
        cornice.castShadow = true;
        group.add(cornice);

        cursorY = podH;
    }

    // 2. Main Tower & Setback
    const totalFloors = Math.max(1, spec.tower.floors);
    const setbackFloors = Math.min(Math.max(0, totalFloors - 1), spec.tower.setback_top_floors);
    const mainFloors = totalFloors - setbackFloors;

    const bodyMat = new THREE.MeshStandardMaterial({
        color: spec.tower.body_color,
        roughness: 0.62,
        metalness: 0.05,
    });
    const trimMat = new THREE.MeshStandardMaterial({
        color: spec.tower.trim_color,
        roughness: 0.5,
        metalness: 0.12,
    });

    const mainH = mainFloors * floorH;
    const mainMesh = new THREE.Mesh(new THREE.BoxGeometry(bW, mainH, bD), bodyMat);
    mainMesh.position.y = cursorY + mainH / 2;
    mainMesh.castShadow = true;
    mainMesh.receiveShadow = true;
    addCrispEdges(mainMesh, spec.tower.trim_color, 0.16);
    group.add(mainMesh);

    // Accent trim bands every N floors
    const bandStep = spec.tower.accent_band_every;
    if (bandStep > 0) {
        for (let f = bandStep; f < mainFloors; f += bandStep) {
            const band = new THREE.Mesh(new THREE.BoxGeometry(bW + 0.18, 0.18, bD + 0.18), trimMat);
            band.position.y = cursorY + f * floorH;
            band.castShadow = true;
            group.add(band);
        }
    }

    // Windows on main shaft
    populateFacadeWindows(
        group,
        bW,
        bD,
        cursorY,
        mainFloors,
        floorH,
        spec.facade.window_cols,
        spec.facade.window_style,
        spec.facade.window_color,
        isNight
    );

    // Optional balconies on front/back of main shaft
    if (spec.facade.balconies.enabled && mainFloors >= 2) {
        const railMat = new THREE.MeshStandardMaterial({
            color: spec.facade.balconies.railing_color,
            roughness: 0.45,
        });
        const bDepth = clampNum(spec.facade.balconies.depth * scaleFactor, 0.2, 0.9, 0.35);
        const balW = bW * 0.72;
        const startF = spec.podium.enabled ? 0 : 1;
        for (let f = startF; f < mainFloors; f += 1) {
            const by = cursorY + f * floorH + 0.1;
            for (const dir of [-1, 1]) {
                const slab = new THREE.Mesh(new THREE.BoxGeometry(balW, 0.12, bDepth), railMat);
                slab.position.set(0, by, dir * (bD / 2 + bDepth / 2));
                slab.castShadow = true;
                group.add(slab);
            }
        }
    }

    cursorY += mainH;

    let topW = bW;
    let topD = bD;
    if (setbackFloors > 0) {
        topW = bW * 0.78;
        topD = bD * 0.78;
        const setH = setbackFloors * floorH;
        const setMesh = new THREE.Mesh(new THREE.BoxGeometry(topW, setH, topD), bodyMat);
        setMesh.position.y = cursorY + setH / 2;
        setMesh.castShadow = true;
        setMesh.receiveShadow = true;
        addCrispEdges(setMesh, spec.tower.trim_color, 0.18);
        group.add(setMesh);

        populateFacadeWindows(
            group,
            topW,
            topD,
            cursorY,
            setbackFloors,
            floorH,
            Math.max(2, Math.round(spec.facade.window_cols * 0.75)),
            spec.facade.window_style,
            spec.facade.window_color,
            isNight
        );
        cursorY += setH;
    }

    // 3. Entrance canopy (at ground level Y ~ floorH * 0.78)
    if (spec.facade.entrance_canopy.enabled) {
        const canMat = new THREE.MeshStandardMaterial({
            color: spec.facade.entrance_canopy.color,
            roughness: 0.38,
            metalness: 0.15,
        });
        const side = spec.facade.entrance_canopy.side;
        const baseW = spec.podium.enabled ? bW * spec.podium.width_scale : bW;
        const baseD = spec.podium.enabled ? bD * spec.podium.width_scale : bD;
        const canY = Math.min(cursorY * 0.7, Math.max(1.0, floorH * 0.85));
        const isNS = side === "north" || side === "south";
        const cW = isNS ? Math.min(baseW * 0.44, 4.5) : 1.3;
        const cD = isNS ? 1.3 : Math.min(baseD * 0.44, 4.5);
        const canopy = new THREE.Mesh(new THREE.BoxGeometry(cW, 0.18, cD), canMat);
        if (side === "south") canopy.position.set(0, canY, baseD / 2 + 0.65);
        else if (side === "north") canopy.position.set(0, canY, -baseD / 2 - 0.65);
        else if (side === "east") canopy.position.set(baseW / 2 + 0.65, canY, 0);
        else canopy.position.set(-baseW / 2 - 0.65, canY, 0);
        canopy.castShadow = true;
        group.add(canopy);
    }

    // 4. Roof styles (6 variants)
    const roofH = clampNum(spec.roof.height * scaleFactor, 0.35, 5.5, 1.1);
    const roofMat = new THREE.MeshStandardMaterial({
        color: spec.roof.color,
        roughness: spec.roof.style === "glass_skylight" ? 0.18 : 0.65,
        metalness: spec.roof.style === "sloped_metal" ? 0.45 : 0.1,
        transparent: spec.roof.style === "glass_skylight",
        opacity: spec.roof.style === "glass_skylight" ? 0.82 : 1,
        emissive: isNight && spec.roof.style === "glass_skylight" ? "#38bdf8" : "#000000",
        emissiveIntensity: isNight && spec.roof.style === "glass_skylight" ? 0.45 : 0,
    });
    if (spec.roof.style === "glass_skylight") {
        roofMat.userData = { dynamicRole: "skylightRoof" };
    }

    let propDeckY = cursorY;

    if (spec.roof.style === "hip_tile") {
        // ConeGeometry(1/sqrt(2), 1, 4) rotated 45deg has an exact 1x1x1 axis-aligned footprint
        const hipMesh = new THREE.Mesh(new THREE.ConeGeometry(Math.SQRT1_2, 1, 4), roofMat);
        hipMesh.rotation.y = Math.PI / 4;
        hipMesh.castShadow = true;
        addCrispEdges(hipMesh, "#1e293b", 0.2);

        const hipGroup = new THREE.Group();
        const clampedHipH = Math.min(Math.max(0.85, roofH * 1.15), Math.min(topW, topD) * 0.42 + 0.6);
        hipGroup.add(hipMesh);
        hipGroup.scale.set(topW + 0.4, clampedHipH, topD + 0.4);
        hipGroup.position.y = cursorY + clampedHipH / 2;
        group.add(hipGroup);
        propDeckY = cursorY;
    } else if (spec.roof.style === "gable_tile" || spec.roof.style === "sloped_metal") {
        const shape = new THREE.Shape();
        shape.moveTo(-topW / 2 - 0.15, 0);
        shape.lineTo(0, roofH * 1.25);
        shape.lineTo(topW / 2 + 0.15, 0);
        shape.closePath();
        const geo = new THREE.ExtrudeGeometry(shape, { depth: topD + 0.3, bevelEnabled: false });
        geo.translate(0, 0, -(topD + 0.3) / 2);
        const gable = new THREE.Mesh(geo, roofMat);
        gable.position.y = cursorY;
        gable.castShadow = true;
        addCrispEdges(gable, "#1e293b", 0.18);
        group.add(gable);
    } else if (spec.roof.style === "glass_skylight") {
        const parapet = new THREE.Mesh(new THREE.BoxGeometry(topW + 0.25, 0.35, topD + 0.25), trimMat);
        parapet.position.y = cursorY + 0.175;
        const dome = new THREE.Mesh(new THREE.CylinderGeometry(Math.min(topW, topD) * 0.32, Math.min(topW, topD) * 0.42, roofH, 8), roofMat);
        dome.position.y = cursorY + 0.35 + roofH / 2;
        dome.castShadow = true;
        group.add(parapet, dome);
        propDeckY = cursorY + 0.35;
    } else if (spec.roof.style === "garden_terrace") {
        const slab = new THREE.Mesh(new THREE.BoxGeometry(topW + 0.24, 0.3, topD + 0.24), trimMat);
        slab.position.y = cursorY + 0.15;
        const lawn = new THREE.Mesh(
            new THREE.BoxGeometry(topW * 0.86, 0.16, topD * 0.86),
            new THREE.MeshStandardMaterial({ color: isNight ? "#15803d" : "#4ade80", roughness: 0.9 })
        );
        lawn.position.y = cursorY + 0.34;
        lawn.receiveShadow = true;
        group.add(slab, lawn);
        propDeckY = cursorY + 0.42;
    } else {
        // flat_parapet (with slightly inset roof cap)
        const parapet = new THREE.Mesh(new THREE.BoxGeometry(topW + 0.28, 0.38, topD + 0.28), roofMat);
        parapet.position.y = cursorY + 0.19;
        parapet.castShadow = true;
        parapet.receiveShadow = true;
        addCrispEdges(parapet, "#1e293b", 0.2);
        group.add(parapet);
        propDeckY = cursorY + 0.38;
    }

    // Rooftop props on flat / terrace / skylight roofs
    if (spec.roof.style === "flat_parapet" || spec.roof.style === "garden_terrace" || spec.roof.style === "glass_skylight") {
        addRooftopProps(group, spec.roof.props || [], topW, topD, propDeckY, isNight);
    }

    // 5. Custom accent blocks
    for (const blk of spec.custom_blocks || []) {
        const bw = Math.max(0.3, blk.w * bW);
        const bd = Math.max(0.3, blk.d * bD);
        const bh = Math.max(0.3, blk.h * cursorY);
        const mat = new THREE.MeshStandardMaterial({ color: blk.color, roughness: 0.55 });
        let geo: THREE.BufferGeometry;
        if (blk.shape === "cylinder") {
            geo = new THREE.CylinderGeometry(Math.min(bw, bd) / 2, Math.min(bw, bd) / 2, bh, 16);
        } else if (blk.shape === "prism") {
            geo = new THREE.ConeGeometry(Math.min(bw, bd) * 0.65, bh, 4);
        } else {
            geo = new THREE.BoxGeometry(bw, bh, bd);
        }
        const m = new THREE.Mesh(geo, mat);
        m.position.set(blk.x * (bW / 2), blk.y * cursorY + bh / 2, blk.z * (bD / 2));
        m.castShadow = true;
        m.receiveShadow = true;
        group.add(m);
    }

    return group;
}

const sharedGltfLoader = new GLTFLoader();

export async function loadGlbBuildingGroup(
    glbUrl: string,
    targetWidth: number,
    targetDepth: number,
    signal?: AbortSignal
): Promise<THREE.Group> {
    const resp = await fetchCustom(glbUrl, { signal });
    if (!resp.ok) {
        throw new Error(`Không tải được tệp .glb (${resp.status})`);
    }
    const buffer = await resp.arrayBuffer();
    if (signal?.aborted) {
        throw new DOMException("Đã hủy tải .glb", "AbortError");
    }
    const gltf = await new Promise<{ scene: THREE.Group }>((resolve, reject) => {
        sharedGltfLoader.parse(
            buffer,
            "",
            (parsed) => resolve(parsed),
            (err) => reject(err instanceof Error ? err : new Error("Không giải mã được tệp .glb"))
        );
    });

    const wrapper = new THREE.Group();
    const model = gltf.scene;
    model.updateMatrixWorld(true);

    const box = new THREE.Box3().setFromObject(model);
    const size = new THREE.Vector3();
    const center = new THREE.Vector3();
    box.getSize(size);
    box.getCenter(center);

    const maxSpanX = Math.max(0.01, size.x);
    const maxSpanZ = Math.max(0.01, size.z);
    const fitW = Math.max(2.5, targetWidth * 0.82);
    const fitD = Math.max(2.5, targetDepth * 0.82);
    const scale = Math.min(fitW / maxSpanX, fitD / maxSpanZ);

    model.scale.setScalar(scale);
    model.position.set(-center.x * scale, -box.min.y * scale, -center.z * scale);
    model.traverse((node) => {
        const m = node as THREE.Mesh;
        if (m.isMesh) {
            m.castShadow = true;
            m.receiveShadow = true;
        }
    });
    const guarded = enforceGlbPolycountAndLodGuard(model, 35000);
    wrapper.userData = {
        ...wrapper.userData,
        glbTriangleCount: guarded.triangleCount,
        lodWrapped: guarded.lodWrapped,
    };
    wrapper.add(guarded.object);
    return wrapper;
}

export interface Billboard3DController {
    group: THREE.Group;
    planeMesh: THREE.Mesh;
    material: THREE.MeshBasicMaterial;
    texturesByAngle: Partial<Record<"0" | "90" | "180" | "270", THREE.Texture>>;
    baseAngle: "0" | "90" | "180" | "270";
}

export function buildBillboardStampGroup(
    cz: CompiledZoneScene,
    zoneWidth: number,
    zoneDepth: number,
    texturesByAngle: Partial<Record<"0" | "90" | "180" | "270", THREE.Texture>>
): Billboard3DController {
    const group = new THREE.Group();
    const plinth = new THREE.Mesh(
        new THREE.BoxGeometry(zoneWidth * 0.72, 0.36, zoneDepth * 0.72),
        new THREE.MeshStandardMaterial({ color: cz.material.floorFill, roughness: 0.75 })
    );
    plinth.position.y = 0.18;
    plinth.receiveShadow = true;
    group.add(plinth);

    const initTex =
        texturesByAngle["0"] ||
        texturesByAngle["90"] ||
        texturesByAngle["180"] ||
        texturesByAngle["270"] ||
        null;

    const scale = clampNum(cz.stampScale, 0.45, 2.2, 1.0);
    const span = Math.max(zoneWidth, zoneDepth) * 0.92 * scale;
    const aspect =
        initTex?.image && (initTex.image as { width?: number; height?: number }).width
            ? ((initTex.image as { width: number; height: number }).height /
                  Math.max(1, (initTex.image as { width: number; height: number }).width))
            : 1.0;

    const planeMat = new THREE.MeshBasicMaterial({
        map: initTex,
        transparent: true,
        alphaTest: 0.08,
        side: THREE.DoubleSide,
    });
    const planeH = span * clampNum(aspect, 0.65, 1.65, 1.0);
    const planeMesh = new THREE.Mesh(new THREE.PlaneGeometry(span, planeH), planeMat);
    planeMesh.position.y = 0.36 + planeH * 0.5 * 0.92;
    planeMesh.castShadow = false;
    group.add(planeMesh);

    return {
        group,
        planeMesh,
        material: planeMat,
        texturesByAngle,
        baseAngle: "0",
    };
}

export function updateBillboardTowardCamera(
    ctrl: Billboard3DController,
    cameraPos: THREE.Vector3,
    worldPos: THREE.Vector3
): void {
    const dx = cameraPos.x - worldPos.x;
    const dz = cameraPos.z - worldPos.z;
    const azRad = Math.atan2(dx, dz);
    ctrl.planeMesh.rotation.y = azRad;

    const deg = ((azRad * 180) / Math.PI + 360) % 360;
    let bucket: "0" | "90" | "180" | "270" = "0";
    if (deg >= 45 && deg < 135) bucket = "90";
    else if (deg >= 135 && deg < 225) bucket = "180";
    else if (deg >= 225 && deg < 315) bucket = "270";

    const tex =
        ctrl.texturesByAngle[bucket] ||
        ctrl.texturesByAngle["0"] ||
        ctrl.texturesByAngle["90"] ||
        ctrl.texturesByAngle["180"] ||
        ctrl.texturesByAngle["270"];
    if (tex && ctrl.material.map !== tex) {
        ctrl.material.map = tex;
        ctrl.material.needsUpdate = true;
    }
}

export function buildCheckpointLandmark3D(cp: CheckpointLandmark, closed = false): THREE.Group {
    const g = new THREE.Group();
    g.userData = { pickKind: "checkpoint", checkpointKey: cp.checkpointKey };

    const kind = cp.kind;
    if (kind === "pool") {
        const rim = new THREE.Mesh(
            new THREE.BoxGeometry(5.6, 0.25, 3.6),
            new THREE.MeshStandardMaterial({ color: "#e2e8f0", roughness: 0.7 })
        );
        rim.position.y = 0.125;
        const water = new THREE.Mesh(
            new THREE.BoxGeometry(4.8, 0.28, 2.8),
            new THREE.MeshStandardMaterial({ color: "#38bdf8", roughness: 0.15, emissive: "#0284c7", emissiveIntensity: 0.22 })
        );
        water.position.y = 0.15;
        g.add(rim, water);
    } else if (kind === "gate_barie") {
        const booth = new THREE.Mesh(
            new THREE.BoxGeometry(1.7, 1.85, 1.5),
            new THREE.MeshStandardMaterial({ color: "#f97316", roughness: 0.55 })
        );
        booth.position.set(-1.1, 0.92, 0);
        booth.castShadow = true;
        const cap = new THREE.Mesh(
            new THREE.BoxGeometry(1.95, 0.22, 1.75),
            new THREE.MeshStandardMaterial({ color: "#334155", roughness: 0.5 })
        );
        cap.position.set(-1.1, 1.92, 0);
        const post = new THREE.Mesh(
            new THREE.BoxGeometry(0.32, 1.15, 0.32),
            new THREE.MeshStandardMaterial({ color: "#dc2626", roughness: 0.5 })
        );
        post.position.set(0.35, 0.57, 0);
        const arm = new THREE.Mesh(
            new THREE.BoxGeometry(2.6, 0.12, 0.12),
            new THREE.MeshStandardMaterial({ color: closed ? "#ef4444" : "#f8fafc", roughness: 0.4 })
        );
        arm.position.set(1.55, closed ? 0.98 : 1.55, 0);
        arm.rotation.z = closed ? 0 : 0.65;
        g.add(booth, cap, post, arm);
    } else if (kind === "bbq") {
        const deck = new THREE.Mesh(
            new THREE.CylinderGeometry(2.2, 2.3, 0.18, 12),
            new THREE.MeshStandardMaterial({ color: "#d6d3d1", roughness: 0.85 })
        );
        deck.position.y = 0.09;
        const grill = new THREE.Mesh(
            new THREE.CylinderGeometry(0.65, 0.55, 0.9, 10),
            new THREE.MeshStandardMaterial({ color: "#b45309", roughness: 0.6 })
        );
        grill.position.y = 0.55;
        grill.castShadow = true;
        g.add(deck, grill);
    } else if (kind === "pump") {
        const base = new THREE.Mesh(
            new THREE.BoxGeometry(2.4, 1.35, 1.8),
            new THREE.MeshStandardMaterial({ color: "#64748b", roughness: 0.5 })
        );
        base.position.y = 0.68;
        base.castShadow = true;
        const pipe = new THREE.Mesh(
            new THREE.CylinderGeometry(0.28, 0.28, 1.9, 10),
            new THREE.MeshStandardMaterial({ color: "#f59e0b", roughness: 0.4 })
        );
        pipe.rotation.z = Math.PI / 2;
        pipe.position.y = 1.45;
        g.add(base, pipe);
    } else if (kind === "playground") {
        const pad = new THREE.Mesh(
            new THREE.CylinderGeometry(2.1, 2.2, 0.16, 16),
            new THREE.MeshStandardMaterial({ color: "#fde68a", roughness: 0.9 })
        );
        pad.position.y = 0.08;
        const slide = new THREE.Mesh(
            new THREE.BoxGeometry(1.4, 1.25, 1.1),
            new THREE.MeshStandardMaterial({ color: "#ec4899", roughness: 0.55 })
        );
        slide.position.y = 0.7;
        slide.castShadow = true;
        g.add(pad, slide);
    } else {
        const kiosk = new THREE.Mesh(
            new THREE.BoxGeometry(2.2, 1.3, 1.6),
            new THREE.MeshStandardMaterial({
                color: kind === "gym" ? "#06b6d4" : kind === "reception" ? "#3b82f6" : "#8b5cf6",
                roughness: 0.45,
            })
        );
        kiosk.position.y = 0.65;
        kiosk.castShadow = true;
        g.add(kiosk);
    }

    if (closed) {
        const warn = new THREE.Mesh(
            new THREE.OctahedronGeometry(0.45, 0),
            new THREE.MeshStandardMaterial({ color: "#ef4444", emissive: "#dc2626", emissiveIntensity: 0.7 })
        );
        warn.position.y = 2.4;
        g.add(warn);
    }
    return g;
}

export function buildLowPolyTree3D(tree: TreeProp): THREE.Group {
    const g = new THREE.Group();
    const s = clampNum(tree.radius, 0.7, 2.4, 1.2);
    const trunk = new THREE.Mesh(
        new THREE.CylinderGeometry(0.18 * s, 0.26 * s, 1.25 * s, 6),
        new THREE.MeshStandardMaterial({ color: "#78350f", roughness: 0.9 })
    );
    trunk.position.y = 0.62 * s;
    trunk.castShadow = true;

    const leafColors = ["#22c55e", "#16a34a", "#10b981"];
    const leafMat = new THREE.MeshStandardMaterial({
        color: leafColors[tree.variant % leafColors.length],
        roughness: 0.85,
    });
    if (tree.variant === 1) {
        const c1 = new THREE.Mesh(new THREE.ConeGeometry(0.95 * s, 1.8 * s, 7), leafMat);
        c1.position.y = 1.9 * s;
        c1.castShadow = true;
        g.add(trunk, c1);
    } else {
        const crown = new THREE.Mesh(new THREE.DodecahedronGeometry(0.92 * s, 0), leafMat);
        crown.position.y = 1.75 * s;
        crown.castShadow = true;
        g.add(trunk, crown);
    }
    return g;
}

export function buildStreetLamp3D(lamp: LampProp, isNight: boolean): THREE.Group {
    void lamp;
    const g = new THREE.Group();
    const poleMat = new THREE.MeshStandardMaterial({ color: "#334155", metalness: 0.4, roughness: 0.5 });
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 2.8, 6), poleMat);
    pole.position.y = 1.4;
    pole.castShadow = true;
    const bulbMat = new THREE.MeshStandardMaterial({
        color: isNight ? "#fef08a" : "#e2e8f0",
        emissive: isNight ? "#facc15" : "#000000",
        emissiveIntensity: isNight ? 1.5 : 0,
    });
    bulbMat.userData = { dynamicRole: "lampBulb" };
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.24, 8, 8), bulbMat);
    bulb.position.y = 2.85;
    g.add(pole, bulb);
    return g;
}

export function buildCheckpointsLayer3D(
    scene: CompiledUrbanWorldScene,
    closedCheckpointKeys?: Set<string>
): THREE.Group {
    const group = new THREE.Group();
    const ar = scene.aspectRatio || 1.6;
    for (const cp of scene.landmarks) {
        const wp = toWorldXZ(cp.x, cp.y, ar);
        const isClosed = closedCheckpointKeys ? closedCheckpointKeys.has(cp.checkpointKey) : false;
        const cg = buildCheckpointLandmark3D(cp, isClosed);
        cg.position.set(wp.x, 0.14, wp.z);
        group.add(cg);
    }
    return group;
}

export function applyDioramaLightingInPlace(
    scene: THREE.Scene,
    hemi: THREE.HemisphereLight,
    dir: THREE.DirectionalLight,
    isNight: boolean,
    isDusk: boolean
): void {
    scene.background = new THREE.Color(isNight ? "#0b1326" : isDusk ? "#f3d5b5" : "#eaf3fb");

    hemi.color.set(isNight ? "#64748b" : isDusk ? "#fde68a" : "#ffffff");
    hemi.groundColor.set(isNight ? "#0f172a" : "#64748b");
    hemi.intensity = isNight ? 0.52 : 0.96;

    dir.color.set(isNight ? "#93c5fd" : isDusk ? "#fdba74" : "#fffbeb");
    dir.intensity = isNight ? 0.55 : 1.3;

    const grassColor = isNight ? "#1e3a2f" : isDusk ? "#a9bf95" : "#d8efc8";
    const roadColor = isNight ? "#334155" : isDusk ? "#94a3b8" : "#cbd5e1";
    const stripeColor = isNight ? "#94a3b8" : "#f8fafc";
    const lampActive = isNight || isDusk;

    scene.traverse((obj) => {
        const rawMat = (obj as { material?: THREE.Material | THREE.Material[] }).material;
        const mats = Array.isArray(rawMat) ? rawMat : rawMat ? [rawMat] : [];
        for (const m of mats) {
            const mat = m as THREE.MeshStandardMaterial;
            const role = mat.userData?.dynamicRole;
            if (!role) continue;
            if (role === "grass") {
                mat.color.set(grassColor);
            } else if (role === "road") {
                mat.color.set(roadColor);
            } else if (role === "roadStripe") {
                mat.color.set(stripeColor);
            } else if (role === "zonePad") {
                mat.color.set(isNight ? "#334155" : String(mat.userData.dayColor || "#e2e8f0"));
            } else if (role === "lampBulb") {
                mat.color.set(lampActive ? "#fef08a" : "#e2e8f0");
                mat.emissive.set(lampActive ? "#facc15" : "#000000");
                mat.emissiveIntensity = lampActive ? 1.5 : 0;
            } else if (role === "windowMesh") {
                const winStyle = String(mat.userData.winStyle || "");
                const isCurtain = winStyle === "curtain_glass";
                const isWarm = winStyle === "warm_residential";
                const dayCol = String(mat.userData.dayColor || "#38bdf8");
                mat.color.set(isNight ? (isCurtain ? "#bae6fd" : "#fef08a") : dayCol);
                mat.emissive.set(isNight ? (isCurtain ? "#38bdf8" : "#f59e0b") : "#0f172a");
                mat.emissiveIntensity = isNight ? (isWarm ? 1.25 : 0.95) : 0.08;
            } else if (role === "podiumGlass") {
                mat.emissive.set(isNight ? "#f59e0b" : "#000000");
                mat.emissiveIntensity = isNight ? 0.55 : 0;
            } else if (role === "skylightRoof") {
                mat.emissive.set(isNight ? "#38bdf8" : "#000000");
                mat.emissiveIntensity = isNight ? 0.45 : 0;
            }
        }
    });
}

export function computePresetCameraVectors(
    angleDeg: 0 | 90 | 180 | 270 = 0,
    tilt: "perspective" | "birdseye" = "perspective",
    radius = 126,
    targetY = 3
): { position: [number, number, number]; target: [number, number, number] } {
    const az = ((45 + angleDeg) * Math.PI) / 180;
    const polar = tilt === "birdseye" ? 0.42 : 0.92;
    const sinP = Math.sin(polar);
    return {
        position: [
            radius * sinP * Math.sin(az),
            targetY + radius * Math.cos(polar),
            radius * sinP * Math.cos(az),
        ],
        target: [0, targetY, 0],
    };
}

export function setBuildingGroupCutaway(group: THREE.Object3D, cutaway: boolean): void {
    group.traverse((obj) => {
        const rawMat = (obj as { material?: THREE.Material | THREE.Material[] }).material;
        const mats = Array.isArray(rawMat) ? rawMat : rawMat ? [rawMat] : [];
        for (const mat of mats) {
            if (mat.userData.origOpacity === undefined) {
                mat.userData.origOpacity = mat.opacity;
                mat.userData.origTransparent = mat.transparent;
                mat.userData.origDepthWrite = mat.depthWrite;
            }
            const origOpacity = Number(mat.userData.origOpacity ?? 1);
            const origTransparent = Boolean(mat.userData.origTransparent ?? false);
            const origDepthWrite = Boolean(mat.userData.origDepthWrite ?? true);

            if (cutaway) {
                mat.transparent = true;
                mat.opacity = Math.min(origOpacity, 0.26);
                mat.depthWrite = false;
            } else {
                mat.transparent = origTransparent;
                mat.opacity = origOpacity;
                mat.depthWrite = origDepthWrite;
            }
            mat.needsUpdate = true;
        }
    });
}

export function buildDioramaTerrainGroup(
    scene: CompiledUrbanWorldScene,
    isNight: boolean,
    isDusk: boolean,
    closedCheckpointKeys?: Set<string>,
    includeCheckpoints = true
): THREE.Group {
    const group = new THREE.Group();
    const ar = scene.aspectRatio || 1.6;
    const worldW = 104 * ar;
    const worldD = 104;

    // 1. Thick layered diorama earth island slab (Y = -4.5 .. 0)
    const lowerEarth = new THREE.Mesh(
        new THREE.BoxGeometry(worldW, 2.6, worldD),
        new THREE.MeshStandardMaterial({ color: "#6d4528", roughness: 0.95 })
    );
    lowerEarth.position.y = -3.3;
    lowerEarth.receiveShadow = true;

    const upperEarth = new THREE.Mesh(
        new THREE.BoxGeometry(worldW + 0.4, 2.0, worldD + 0.4),
        new THREE.MeshStandardMaterial({ color: "#8b5e3c", roughness: 0.9 })
    );
    upperEarth.position.y = -1.0;
    upperEarth.receiveShadow = true;

    const grassColor = isNight ? "#1e3a2f" : isDusk ? "#a9bf95" : "#d8efc8";
    const grassMat = new THREE.MeshStandardMaterial({ color: grassColor, roughness: 0.92 });
    grassMat.userData = { dynamicRole: "grass" };
    const grassTop = new THREE.Mesh(
        new THREE.BoxGeometry(worldW + 0.7, 0.3, worldD + 0.7),
        grassMat
    );
    grassTop.position.y = -0.05;
    grassTop.receiveShadow = true;
    group.add(lowerEarth, upperEarth, grassTop);

    // 2. Walkways / internal roads
    const roadColor = isNight ? "#334155" : isDusk ? "#94a3b8" : "#cbd5e1";
    const roadMat = new THREE.MeshStandardMaterial({ color: roadColor, roughness: 0.85 });
    roadMat.userData = { dynamicRole: "road" };
    const stripeMat = new THREE.MeshStandardMaterial({ color: isNight ? "#94a3b8" : "#f8fafc", roughness: 0.7 });
    stripeMat.userData = { dynamicRole: "roadStripe" };

    for (const w of scene.walkways) {
        const p1 = toWorldXZ(w.x1, w.y1, ar);
        const p2 = toWorldXZ(w.x2, w.y2, ar);
        const dx = p2.x - p1.x;
        const dz = p2.z - p1.z;
        const len = Math.hypot(dx, dz);
        if (len < 0.2) continue;
        const width = Math.max(1.8, w.width * 1.12);
        const strip = new THREE.Mesh(new THREE.BoxGeometry(len + width * 0.45, 0.1, width), roadMat);
        strip.position.set((p1.x + p2.x) / 2, 0.06, (p1.z + p2.z) / 2);
        strip.rotation.y = -Math.atan2(dz, dx);
        strip.receiveShadow = true;
        group.add(strip);

        if (w.isPrimary && len > 5) {
            const dashes = Math.floor(len / 3.4);
            for (let d = 0; d < dashes; d += 1) {
                const t = (d + 0.5) / dashes;
                const dash = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.02, 0.16), stripeMat);
                dash.position.set(p1.x + dx * t, 0.115, p1.z + dz * t);
                dash.rotation.y = -Math.atan2(dz, dx);
                group.add(dash);
            }
        }
    }

    // 3. Zone extruded pads (pickable!)
    for (const cz of scene.zones) {
        if (!cz.points || cz.points.length < 3) continue;
        const shape = new THREE.Shape();
        cz.points.forEach((pt, idx) => {
            const wp = toWorldXZ(Number(pt[0]), Number(pt[1]), ar);
            if (idx === 0) shape.moveTo(wp.x, -wp.z);
            else shape.lineTo(wp.x, -wp.z);
        });
        shape.closePath();

        const padGeo = new THREE.ExtrudeGeometry(shape, { depth: 0.22, bevelEnabled: false });
        padGeo.rotateX(-Math.PI / 2);
        const padMat = new THREE.MeshStandardMaterial({
            color: isNight ? "#334155" : cz.material.floorFill,
            roughness: 0.85,
        });
        padMat.userData = { dynamicRole: "zonePad", dayColor: cz.material.floorFill };
        const padMesh = new THREE.Mesh(padGeo, padMat);
        padMesh.position.y = 0.02;
        padMesh.receiveShadow = true;
        padMesh.userData = { pickKind: "zone", zoneId: cz.id, zoneKey: cz.zoneKey };
        addCrispEdges(padMesh, cz.material.wallStroke, 0.55);
        group.add(padMesh);
    }

    // 4. InstancedMesh Trees & Street Lamps (WI-09: collapses 100+ draw calls into 4 instanced draw calls)
    if (scene.trees.length > 0) {
        const count = scene.trees.length;
        const trunkInst = new THREE.InstancedMesh(
            new THREE.CylinderGeometry(0.14, 0.22, 1.3, 6),
            new THREE.MeshStandardMaterial({ color: "#78350f", roughness: 0.92 }),
            count
        );
        trunkInst.castShadow = true;
        const crownInst = new THREE.InstancedMesh(
            new THREE.DodecahedronGeometry(0.95, 0),
            new THREE.MeshStandardMaterial({ color: "#22c55e", roughness: 0.8 }),
            count
        );
        crownInst.castShadow = true;
        const dummy = new THREE.Object3D();
        const col = new THREE.Color();
        const palette = ["#16a34a", "#22c55e", "#15803d", "#4ade80"];
        scene.trees.forEach((tree, idx) => {
            const wp = toWorldXZ(tree.x, tree.y, ar);
            const sc = Math.max(0.7, Math.min(1.5, Number(tree.radius || 1.0)));
            dummy.position.set(wp.x, 0.08 + 0.65 * sc, wp.z);
            dummy.scale.set(sc, sc, sc);
            dummy.rotation.set(0, (idx * 1.1) % 6.28, 0);
            dummy.updateMatrix();
            trunkInst.setMatrixAt(idx, dummy.matrix);

            dummy.position.set(wp.x, 0.08 + 1.85 * sc, wp.z);
            dummy.scale.set(sc * 1.05, sc * 1.12, sc * 1.05);
            dummy.updateMatrix();
            crownInst.setMatrixAt(idx, dummy.matrix);
            col.set(palette[idx % palette.length]);
            crownInst.setColorAt(idx, col);
        });
        trunkInst.instanceMatrix.needsUpdate = true;
        crownInst.instanceMatrix.needsUpdate = true;
        if (crownInst.instanceColor) crownInst.instanceColor.needsUpdate = true;
        group.add(trunkInst, crownInst);
    }

    if (scene.lamps.length > 0) {
        const lcount = scene.lamps.length;
        const poleInst = new THREE.InstancedMesh(
            new THREE.CylinderGeometry(0.07, 0.1, 3.2, 6),
            new THREE.MeshStandardMaterial({ color: "#475569", roughness: 0.5, metalness: 0.55 }),
            lcount
        );
        const lampActive = isNight || isDusk;
        const bulbMat = new THREE.MeshStandardMaterial({
            color: lampActive ? "#fef08a" : "#e2e8f0",
            emissive: lampActive ? "#facc15" : "#000000",
            emissiveIntensity: lampActive ? 1.5 : 0,
            roughness: 0.25,
        });
        bulbMat.userData = { dynamicRole: "lampBulb" };
        const bulbInst = new THREE.InstancedMesh(new THREE.SphereGeometry(0.24, 8, 8), bulbMat, lcount);
        const dummy = new THREE.Object3D();
        scene.lamps.forEach((lamp, idx) => {
            const wp = toWorldXZ(lamp.x, lamp.y, ar);
            dummy.position.set(wp.x, 0.08 + 1.6, wp.z);
            dummy.scale.set(1, 1, 1);
            dummy.rotation.set(0, 0, 0);
            dummy.updateMatrix();
            poleInst.setMatrixAt(idx, dummy.matrix);

            dummy.position.set(wp.x, 0.08 + 3.25, wp.z);
            dummy.updateMatrix();
            bulbInst.setMatrixAt(idx, dummy.matrix);
        });
        poleInst.instanceMatrix.needsUpdate = true;
        bulbInst.instanceMatrix.needsUpdate = true;
        group.add(poleInst, bulbInst);
    }

    // 5. Ground Checkpoints
    if (includeCheckpoints) {
        group.add(buildCheckpointsLayer3D(scene, closedCheckpointKeys));
    }

    return group;
}

export interface Humanoid3DRig {
    group: THREE.Group;
    bodyGroup: THREE.Group;
    legL: THREE.Mesh;
    legR: THREE.Mesh;
    ring: THREE.Mesh;
    shadow: THREE.Mesh;
}

export function buildMiniHumanoid3D(
    agent: Pick<AgentStatusRow, "agent_id" | "full_name" | "role_code" | "group_type" | "life_state">,
    isSelected = false
): Humanoid3DRig {
    const app = resolveSpriteAppearance(agent);
    const group = new THREE.Group();
    group.userData = { pickKind: "agent", agentId: agent.agent_id };

    const shadow = new THREE.Mesh(
        new THREE.CircleGeometry(0.95, 16),
        new THREE.MeshBasicMaterial({ color: "#0f172a", transparent: true, opacity: 0.25 })
    );
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.06;
    shadow.userData = { pickKind: "agent", agentId: agent.agent_id };
    group.add(shadow);

    const ring = new THREE.Mesh(
        new THREE.RingGeometry(1.05, 1.38, 24),
        new THREE.MeshBasicMaterial({
            color: isSelected ? "#f59e0b" : "#38bdf8",
            side: THREE.DoubleSide,
            transparent: true,
            opacity: isSelected ? 0.95 : 0,
        })
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.08;
    group.add(ring);

    const bodyGroup = new THREE.Group();
    bodyGroup.userData = { pickKind: "agent", agentId: agent.agent_id };

    const pantsMat = new THREE.MeshStandardMaterial({ color: app.pants, roughness: 0.8 });
    const shirtMat = new THREE.MeshStandardMaterial({ color: app.shirt, roughness: 0.65 });
    const skinMat = new THREE.MeshStandardMaterial({ color: app.skin, roughness: 0.7 });
    const hairMat = new THREE.MeshStandardMaterial({ color: app.hair, roughness: 0.8 });

    const legGeo = new THREE.BoxGeometry(0.28, 0.78, 0.28);
    const legL = new THREE.Mesh(legGeo, pantsMat);
    legL.position.set(-0.2, 0.42, 0);
    legL.castShadow = true;
    const legR = new THREE.Mesh(legGeo, pantsMat);
    legR.position.set(0.2, 0.42, 0);
    legR.castShadow = true;

    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.84, 0.96, 0.48), shirtMat);
    torso.position.set(0, 1.26, 0);
    torso.castShadow = true;

    const armGeo = new THREE.BoxGeometry(0.22, 0.75, 0.22);
    const armL = new THREE.Mesh(armGeo, shirtMat);
    armL.position.set(-0.56, 1.24, 0);
    const armR = new THREE.Mesh(armGeo, shirtMat);
    armR.position.set(0.56, 1.24, 0);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.38, 12, 10), skinMat);
    head.position.set(0, 2.08, 0);
    head.castShadow = true;

    bodyGroup.add(legL, legR, torso, armL, armR, head);

    if (app.hatKind === "hardhat") {
        const hat = new THREE.Mesh(
            new THREE.SphereGeometry(0.41, 12, 8, 0, Math.PI * 2, 0, Math.PI * 0.55),
            new THREE.MeshStandardMaterial({ color: "#facc15", roughness: 0.4 })
        );
        hat.position.set(0, 2.15, 0);
        bodyGroup.add(hat);
    } else if (app.hatKind === "security_cap") {
        const cap = new THREE.Mesh(
            new THREE.CylinderGeometry(0.39, 0.39, 0.22, 12),
            new THREE.MeshStandardMaterial({ color: "#1d4ed8", roughness: 0.5 })
        );
        cap.position.set(0, 2.38, 0);
        bodyGroup.add(cap);
    } else {
        const hair = new THREE.Mesh(
            new THREE.SphereGeometry(0.4, 10, 8, 0, Math.PI * 2, 0, Math.PI * 0.58),
            hairMat
        );
        hair.position.set(0, 2.12, 0);
        bodyGroup.add(hair);
    }

    bodyGroup.traverse((n) => {
        n.userData = { pickKind: "agent", agentId: agent.agent_id };
    });

    group.add(bodyGroup);
    return { group, bodyGroup, legL, legR, ring, shadow };
}

/**
 * Phase 4 (WI-09, Phương án B): Dynamic 3D Physical Assets & Vehicle Fleet Layer Controller.
 * Renders real-time PhysicalAssetEnv state (AVAILABLE / IN_USE / BROKEN / UNDER_REPAIR)
 * and smoothly interpolated Vehicles in 3D without rebuilding the scene.
 */
interface RenderedAsset3DItem {
    group: THREE.Group;
    status: string;
    armMesh?: THREE.Mesh;
    statusMat: THREE.MeshStandardMaterial;
}

interface RenderedVehicle3DItem {
    group: THREE.Group;
    x: number;
    z: number;
    targetX: number;
    targetZ: number;
    headlightMat: THREE.MeshStandardMaterial;
    beaconRedMat?: THREE.MeshStandardMaterial;
    beaconBlueMat?: THREE.MeshStandardMaterial;
    sirenPhase: number;
    subtype: string;
}

const ASSET_STATUS_COLOR: Record<string, string> = {
    AVAILABLE: "#22c55e",
    IN_USE: "#0ea5e9",
    UNDER_REPAIR: "#f59e0b",
    BROKEN: "#ef4444",
    DEPLETED: "#64748b",
};

function buildAssetMesh3D(assetKey: string, status: string): RenderedAsset3DItem {
    const g = new THREE.Group();
    const key = assetKey.toLowerCase();
    const st = status.toUpperCase();
    const col = ASSET_STATUS_COLOR[st] || "#38bdf8";
    const statusMat = new THREE.MeshStandardMaterial({
        color: col,
        emissive: st === "BROKEN" || st === "UNDER_REPAIR" ? col : "#000000",
        emissiveIntensity: st === "BROKEN" ? 1.5 : st === "UNDER_REPAIR" ? 0.9 : 0.15,
        roughness: 0.35,
        metalness: 0.25,
    });

    let armMesh: THREE.Mesh | undefined;
    if (key.includes("barrier") || key.includes("gate") || key.includes("barie")) {
        const post = new THREE.Mesh(
            new THREE.BoxGeometry(0.55, 1.45, 0.55),
            new THREE.MeshStandardMaterial({ color: "#f97316", roughness: 0.5, metalness: 0.3 })
        );
        post.position.y = 0.72;
        post.castShadow = true;
        armMesh = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.18, 0.18), statusMat);
        armMesh.position.set(1.6, st === "BROKEN" ? 0.85 : 1.25, 0);
        armMesh.rotation.z = st === "BROKEN" ? -0.42 : st === "IN_USE" ? 0.8 : 0.05;
        armMesh.castShadow = true;
        g.add(post, armMesh);
    } else if (key.includes("pump") || key.includes("generator") || key.includes("hvac") || key.includes("chiller")) {
        const body = new THREE.Mesh(
            new THREE.BoxGeometry(1.9, 1.35, 1.3),
            new THREE.MeshStandardMaterial({ color: "#475569", roughness: 0.45, metalness: 0.55 })
        );
        body.position.y = 0.68;
        body.castShadow = true;
        const indicator = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.32, 0.28, 12), statusMat);
        indicator.position.y = 1.48;
        g.add(body, indicator);
    } else if (key.includes("ev_charger") || key.includes("charger") || key.includes("sac")) {
        const kiosk = new THREE.Mesh(
            new THREE.BoxGeometry(0.75, 1.75, 0.55),
            new THREE.MeshStandardMaterial({ color: "#e2e8f0", roughness: 0.35, metalness: 0.2 })
        );
        kiosk.position.y = 0.88;
        kiosk.castShadow = true;
        const screen = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.52, 0.08), statusMat);
        screen.position.set(0, 1.25, 0.28);
        g.add(kiosk, screen);
    } else if (key.includes("elevator") || key.includes("thang_may")) {
        const cabin = new THREE.Mesh(
            new THREE.BoxGeometry(1.6, 2.2, 1.6),
            new THREE.MeshStandardMaterial({ color: "#94a3b8", roughness: 0.3, metalness: 0.65 })
        );
        cabin.position.y = 1.1;
        const crown = new THREE.Mesh(new THREE.BoxGeometry(1.68, 0.24, 1.68), statusMat);
        crown.position.y = 2.3;
        g.add(cabin, crown);
    } else {
        const plinth = new THREE.Mesh(
            new THREE.CylinderGeometry(0.65, 0.78, 0.35, 10),
            new THREE.MeshStandardMaterial({ color: "#334155", roughness: 0.6, metalness: 0.3 })
        );
        plinth.position.y = 0.18;
        const core = new THREE.Mesh(new THREE.BoxGeometry(0.82, 0.85, 0.82), statusMat);
        core.position.y = 0.78;
        core.castShadow = true;
        g.add(plinth, core);
    }

    return { group: g, status: st, armMesh, statusMat };
}

function buildVehicleMesh3D(
    vehicleType: string,
    isNightOrDusk: boolean,
    vehicleSubtype?: string
): RenderedVehicle3DItem {
    const g = new THREE.Group();
    const vt = vehicleType.toLowerCase();
    const st = (vehicleSubtype || "").toLowerCase();
    const isFire = st === "fire_truck" || vt.includes("fire");
    const isAmbulance = st === "ambulance" || vt.includes("ambul") || vt.includes("ems");
    const isRescue = st === "rescue_van" || vt.includes("rescue");
    const isPolice = st === "police_car" || vt.includes("police");
    const isEmergency = isFire || isAmbulance || isRescue || isPolice || vt === "emergency";

    const bodyColor = isFire
        ? "#dc2626"
        : isAmbulance
          ? "#f8fafc"
          : isRescue
            ? "#ea580c"
            : isPolice
              ? "#1e3a8a"
              : vt.includes("patrol") || vt.includes("security")
                ? "#1d4ed8"
                : vt.includes("truck") || vt.includes("maint")
                  ? "#f59e0b"
                  : vt.includes("shuttle")
                    ? "#0f766e"
                    : "#0284c7";

    const lenZ = isFire ? 3.45 : isAmbulance || isRescue ? 3.05 : 2.65;
    const widX = isFire ? 1.68 : isAmbulance || isRescue ? 1.54 : 1.45;
    const hY = isFire ? 0.92 : isAmbulance || isRescue ? 0.88 : 0.68;

    const chassis = new THREE.Mesh(
        new THREE.BoxGeometry(widX, hY, lenZ),
        new THREE.MeshStandardMaterial({ color: bodyColor, roughness: 0.32, metalness: 0.35 })
    );
    chassis.position.y = hY * 0.5 + 0.18;
    chassis.castShadow = true;

    const cabinColor = isFire ? "#b91c1c" : isAmbulance ? "#ffffff" : isPolice ? "#f8fafc" : "#e2e8f0";
    const cabin = new THREE.Mesh(
        new THREE.BoxGeometry(widX * 0.88, 0.58, isFire ? 1.15 : isAmbulance ? 2.1 : 1.35),
        new THREE.MeshStandardMaterial({ color: cabinColor, roughness: 0.22, metalness: 0.28 })
    );
    cabin.position.set(0, hY + 0.44, isFire ? 0.88 : -0.1);
    cabin.castShadow = true;

    if (isFire) {
        // White reflective stripe + extendable silver roof ladder
        const stripe = new THREE.Mesh(
            new THREE.BoxGeometry(widX + 0.04, 0.16, lenZ * 0.92),
            new THREE.MeshStandardMaterial({ color: "#f8fafc", roughness: 0.25 })
        );
        stripe.position.set(0, hY * 0.52 + 0.18, 0);
        const ladder = new THREE.Mesh(
            new THREE.BoxGeometry(0.42, 0.18, 2.25),
            new THREE.MeshStandardMaterial({ color: "#cbd5e1", roughness: 0.3, metalness: 0.75 })
        );
        ladder.position.set(0, hY + 0.34, -0.45);
        g.add(stripe, ladder);
    } else if (isAmbulance) {
        // Red medical stripe & roof cross
        const stripe = new THREE.Mesh(
            new THREE.BoxGeometry(widX + 0.04, 0.2, lenZ * 0.88),
            new THREE.MeshStandardMaterial({ color: "#ef4444", roughness: 0.3 })
        );
        stripe.position.set(0, hY * 0.52 + 0.18, 0);
        const crossA = new THREE.Mesh(
            new THREE.BoxGeometry(0.75, 0.08, 0.22),
            new THREE.MeshStandardMaterial({ color: "#ef4444", emissive: "#ef4444", emissiveIntensity: 0.25 })
        );
        crossA.position.set(0, hY + 0.76, -0.2);
        const crossB = new THREE.Mesh(
            new THREE.BoxGeometry(0.22, 0.08, 0.75),
            new THREE.MeshStandardMaterial({ color: "#ef4444", emissive: "#ef4444", emissiveIntensity: 0.25 })
        );
        crossB.position.set(0, hY + 0.76, -0.2);
        g.add(stripe, crossA, crossB);
    }

    let beaconRedMat: THREE.MeshStandardMaterial | undefined;
    let beaconBlueMat: THREE.MeshStandardMaterial | undefined;
    if (isEmergency) {
        const roofY = hY + 0.8;
        const barZ = isFire ? 0.92 : 0.45;
        beaconRedMat = new THREE.MeshStandardMaterial({
            color: "#ef4444",
            emissive: "#ef4444",
            emissiveIntensity: 2.2,
            roughness: 0.15,
        });
        beaconBlueMat = new THREE.MeshStandardMaterial({
            color: "#3b82f6",
            emissive: "#3b82f6",
            emissiveIntensity: 0.4,
            roughness: 0.15,
        });
        const bRed = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.22, 0.28), beaconRedMat);
        bRed.position.set(-0.28, roofY, barZ);
        const bBlue = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.22, 0.28), beaconBlueMat);
        bBlue.position.set(0.28, roofY, barZ);
        g.add(bRed, bBlue);
    }

    const wheelGeo = new THREE.CylinderGeometry(0.28, 0.28, 0.22, 10);
    wheelGeo.rotateZ(Math.PI / 2);
    const wheelMat = new THREE.MeshStandardMaterial({ color: "#0f172a", roughness: 0.85 });
    const wxOff = widX * 0.5;
    const wzOff = lenZ * 0.32;
    for (const [wx, wz] of [
        [-wxOff, wzOff],
        [wxOff, wzOff],
        [-wxOff, -wzOff],
        [wxOff, -wzOff],
    ]) {
        const wh = new THREE.Mesh(wheelGeo, wheelMat);
        wh.position.set(wx, 0.28, wz);
        g.add(wh);
    }

    const headlightMat = new THREE.MeshStandardMaterial({
        color: "#fef08a",
        emissive: "#fef08a",
        emissiveIntensity: isNightOrDusk ? 1.8 : 0.2,
    });
    const hlL = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.16, 0.08), headlightMat);
    hlL.position.set(-widX * 0.32, 0.55, lenZ * 0.5 + 0.02);
    const hlR = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.16, 0.08), headlightMat);
    hlR.position.set(widX * 0.32, 0.55, lenZ * 0.5 + 0.02);

    g.add(chassis, cabin, hlL, hlR);
    return {
        group: g,
        x: 0,
        z: 0,
        targetX: 0,
        targetZ: 0,
        headlightMat,
        beaconRedMat,
        beaconBlueMat,
        sirenPhase: 0,
        subtype: st || vt,
    };
}

export class ThreePhysicalAssetsLayerController {
    readonly root = new THREE.Group();
    private assetMap = new Map<string, RenderedAsset3DItem>();
    private vehicleMap = new Map<string, RenderedVehicle3DItem>();

    constructor() {
        this.root.name = "ThreePhysicalAssetsLayer";
    }

    update(params: {
        dt: number;
        aspectRatio: number;
        isNightOrDusk: boolean;
        livePhysicalAssets?: PhysicalAssetsLiveSnapshot | null;
        staticAssets?: UrbanSimPlacedAsset[];
        staticVehicles?: UrbanSimVehicle[];
    }): void {
        const { dt, aspectRatio, isNightOrDusk, livePhysicalAssets, staticAssets, staticVehicles } = params;

        const assetRows = livePhysicalAssets?.assets
            ? Object.values(livePhysicalAssets.assets)
            : (staticAssets || []).map((a) => ({
                  asset_code: a.asset_code,
                  asset_key: a.asset_key,
                  x_pct: a.x_pct,
                  y_pct: a.y_pct,
                  status: a.status,
              }));

        const seenAssets = new Set<string>();
        for (const a of assetRows) {
            seenAssets.add(a.asset_code);
            const wp = toWorldXZ(Number(a.x_pct || 50), Number(a.y_pct || 50), aspectRatio);
            const st = String(a.status || "AVAILABLE").toUpperCase();
            let item = this.assetMap.get(a.asset_code);
            if (!item) {
                item = buildAssetMesh3D(a.asset_key || a.asset_code, st);
                item.group.position.set(wp.x, 0.22, wp.z);
                this.root.add(item.group);
                this.assetMap.set(a.asset_code, item);
            } else {
                item.group.position.set(wp.x, 0.22, wp.z);
                if (item.status !== st) {
                    item.status = st;
                    const col = ASSET_STATUS_COLOR[st] || "#38bdf8";
                    item.statusMat.color.set(col);
                    item.statusMat.emissive.set(st === "BROKEN" || st === "UNDER_REPAIR" ? col : "#000000");
                    item.statusMat.emissiveIntensity = st === "BROKEN" ? 1.5 : st === "UNDER_REPAIR" ? 0.9 : 0.15;
                    if (item.armMesh) {
                        item.armMesh.position.y = st === "BROKEN" ? 0.85 : 1.25;
                        item.armMesh.rotation.z = st === "BROKEN" ? -0.42 : st === "IN_USE" ? 0.8 : 0.05;
                    }
                }
            }
        }
        for (const [code, item] of this.assetMap.entries()) {
            if (!seenAssets.has(code)) {
                this.root.remove(item.group);
                disposeThreeObject(item.group);
                this.assetMap.delete(code);
            }
        }

        const vehRows = livePhysicalAssets?.vehicles
            ? Object.values(livePhysicalAssets.vehicles).map((v) => ({
                  vehicle_code: v.vehicle_code,
                  vehicle_type: v.vehicle_type,
                  vehicle_subtype: v.vehicle_subtype,
                  standby_only: Boolean(v.standby_only),
                  lifecycle_status: v.lifecycle_status,
                  status: v.status,
                  siren_active: Boolean(v.siren_active),
                  x_pct: v.x_pct,
                  y_pct: v.y_pct,
              }))
            : (staticVehicles || []).map((v) => ({
                  vehicle_code: v.vehicle_code,
                  vehicle_type: v.vehicle_type,
                  vehicle_subtype: v.vehicle_subtype,
                  standby_only: Boolean(v.standby_only),
                  lifecycle_status: v.standby_only ? "STANDBY_OFFMAP" : undefined,
                  status: v.status,
                  siren_active: false,
                  x_pct: v.x_pct,
                  y_pct: v.y_pct,
              }));

        const seenVehs = new Set<string>();
        for (const v of vehRows) {
            const lc = String(v.lifecycle_status || v.status || "").toUpperCase();
            if (lc === "STANDBY_OFFMAP" || (v.standby_only && !v.lifecycle_status)) {
                continue;
            }
            seenVehs.add(v.vehicle_code);
            const wp = toWorldXZ(Number(v.x_pct || 50), Number(v.y_pct || 50), aspectRatio);
            const desiredSub = (v.vehicle_subtype || v.vehicle_type || "service_ev").toLowerCase();
            let item = this.vehicleMap.get(v.vehicle_code);
            if (item && item.subtype !== desiredSub) {
                this.root.remove(item.group);
                disposeThreeObject(item.group);
                this.vehicleMap.delete(v.vehicle_code);
                item = undefined;
            }
            if (!item) {
                item = buildVehicleMesh3D(v.vehicle_type || "service_ev", isNightOrDusk, v.vehicle_subtype);
                item.x = wp.x;
                item.z = wp.z;
                item.targetX = wp.x;
                item.targetZ = wp.z;
                item.group.position.set(wp.x, 0.22, wp.z);
                this.root.add(item.group);
                this.vehicleMap.set(v.vehicle_code, item);
            } else {
                item.targetX = wp.x;
                item.targetZ = wp.z;
                const dx = item.targetX - item.x;
                const dz = item.targetZ - item.z;
                if (Math.hypot(dx, dz) > 0.04) {
                    const step = Math.min(1, dt * 6.0);
                    item.x += dx * step;
                    item.z += dz * step;
                    item.group.rotation.y = Math.atan2(dx, dz);
                }
                item.group.position.set(item.x, 0.22, item.z);
                item.headlightMat.emissiveIntensity = isNightOrDusk ? 1.8 : 0.2;
            }
            if (item.beaconRedMat && item.beaconBlueMat) {
                const sirenOn =
                    v.siren_active ||
                    lc === "EN_ROUTE" ||
                    lc === "ON_SCENE" ||
                    lc === "DISPATCHED";
                if (sirenOn) {
                    item.sirenPhase += dt * 10.0;
                    const redHigh = Math.sin(item.sirenPhase) >= 0;
                    item.beaconRedMat.emissiveIntensity = redHigh ? 3.6 : 0.25;
                    item.beaconBlueMat.emissiveIntensity = redHigh ? 0.25 : 3.6;
                } else {
                    item.beaconRedMat.emissiveIntensity = 0.2;
                    item.beaconBlueMat.emissiveIntensity = 0.2;
                }
            }
        }
        for (const [code, item] of this.vehicleMap.entries()) {
            if (!seenVehs.has(code)) {
                this.root.remove(item.group);
                disposeThreeObject(item.group);
                this.vehicleMap.delete(code);
            }
        }
    }

    dispose(): void {
        for (const item of this.assetMap.values()) {
            this.root.remove(item.group);
            disposeThreeObject(item.group);
        }
        this.assetMap.clear();
        for (const item of this.vehicleMap.values()) {
            this.root.remove(item.group);
            disposeThreeObject(item.group);
        }
        this.vehicleMap.clear();
    }
}

