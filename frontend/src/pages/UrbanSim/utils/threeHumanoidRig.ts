/**
 * Phase 4 (WI-09, AC-09): Articulated SkinnedMesh/Skeleton 10-State Humanoid Rig
 * with Right-Hand Held Tool/Equipment Attachment from PhysicalAssetEnv inventory.
 */

import * as THREE from "three";
import type { AgentStatusRow } from "../../../services/urbanSimApi";
import { resolveSpriteAppearance } from "./urbanWorldScene";

export type HumanoidAnimState =
    | "idle"
    | "walk"
    | "run_evacuate"
    | "repair_tool"
    | "carry_item"
    | "queue_wait"
    | "talk_radio"
    | "inspect_alert"
    | "drive_vehicle"
    | "stressed_panic";

export interface ArticulatedHumanoidRig {
    group: THREE.Group;
    bodyGroup: THREE.Group;
    hipsBone: THREE.Bone;
    spineBone: THREE.Bone;
    headBone: THREE.Bone;
    armLBone: THREE.Bone;
    armRBone: THREE.Bone;
    legLBone: THREE.Bone;
    legRBone: THREE.Bone;
    handRSocket: THREE.Group;
    ring: THREE.Mesh;
    shadow: THREE.Mesh;
    statusDot: THREE.Mesh;
    currentToolKey: string | null;
    currentState: HumanoidAnimState;
}

const STATE_DOT_COLOR: Record<HumanoidAnimState, string> = {
    idle: "#22c55e",
    walk: "#38bdf8",
    run_evacuate: "#ef4444",
    repair_tool: "#f59e0b",
    carry_item: "#0ea5e9",
    queue_wait: "#a855f7",
    talk_radio: "#2563eb",
    inspect_alert: "#f97316",
    drive_vehicle: "#14b8a6",
    stressed_panic: "#dc2626",
};

function buildHeldToolProp(toolKey: string): THREE.Group {
    const g = new THREE.Group();
    const k = toolKey.toLowerCase();

    if (k.includes("radio") || k.includes("walkie") || k.includes("bo_dam")) {
        const body = new THREE.Mesh(
            new THREE.BoxGeometry(0.14, 0.28, 0.1),
            new THREE.MeshStandardMaterial({ color: "#0f172a", roughness: 0.45, metalness: 0.3 })
        );
        const antenna = new THREE.Mesh(
            new THREE.CylinderGeometry(0.015, 0.015, 0.28, 6),
            new THREE.MeshStandardMaterial({ color: "#334155", metalness: 0.6 })
        );
        antenna.position.set(0.04, 0.24, 0);
        const led = new THREE.Mesh(
            new THREE.SphereGeometry(0.03, 6, 6),
            new THREE.MeshStandardMaterial({ color: "#22c55e", emissive: "#22c55e", emissiveIntensity: 1.6 })
        );
        led.position.set(-0.03, 0.12, 0.05);
        g.add(body, antenna, led);
    } else if (k.includes("extinguisher") || k.includes("pccc") || k.includes("binh_chua_chay")) {
        const cyl = new THREE.Mesh(
            new THREE.CylinderGeometry(0.12, 0.12, 0.48, 10),
            new THREE.MeshStandardMaterial({ color: "#dc2626", roughness: 0.35, metalness: 0.25 })
        );
        const nozzle = new THREE.Mesh(
            new THREE.BoxGeometry(0.18, 0.08, 0.08),
            new THREE.MeshStandardMaterial({ color: "#1e293b", roughness: 0.6 })
        );
        nozzle.position.set(0.06, 0.28, 0);
        g.add(cyl, nozzle);
    } else if (k.includes("wrench") || k.includes("repair") || k.includes("toolkit") || k.includes("sua")) {
        const handle = new THREE.Mesh(
            new THREE.BoxGeometry(0.08, 0.46, 0.06),
            new THREE.MeshStandardMaterial({ color: "#cbd5e1", roughness: 0.25, metalness: 0.85 })
        );
        const head = new THREE.Mesh(
            new THREE.BoxGeometry(0.22, 0.12, 0.08),
            new THREE.MeshStandardMaterial({ color: "#f59e0b", roughness: 0.35, metalness: 0.5 })
        );
        head.position.set(0, 0.24, 0);
        g.add(handle, head);
    } else if (k.includes("med") || k.includes("first_aid") || k.includes("y_te")) {
        const box = new THREE.Mesh(
            new THREE.BoxGeometry(0.32, 0.24, 0.14),
            new THREE.MeshStandardMaterial({ color: "#f8fafc", roughness: 0.5 })
        );
        const cross = new THREE.Mesh(
            new THREE.BoxGeometry(0.14, 0.05, 0.16),
            new THREE.MeshStandardMaterial({ color: "#ef4444", emissive: "#ef4444", emissiveIntensity: 0.4 })
        );
        g.add(box, cross);
    } else {
        // Clipboard / flashlight / general equipment
        const pad = new THREE.Mesh(
            new THREE.BoxGeometry(0.24, 0.32, 0.04),
            new THREE.MeshStandardMaterial({ color: "#b45309", roughness: 0.65 })
        );
        const paper = new THREE.Mesh(
            new THREE.BoxGeometry(0.2, 0.26, 0.05),
            new THREE.MeshStandardMaterial({ color: "#f8fafc", roughness: 0.8 })
        );
        g.add(pad, paper);
    }
    return g;
}

/**
 * Build an articulated bone-driven humanoid with SkinnedMesh torso + hierarchical limbs & tool socket.
 */
export function buildArticulatedHumanoidRig(
    agent: Pick<AgentStatusRow, "agent_id" | "full_name" | "role_code" | "group_type" | "life_state">,
    isSelected = false
): ArticulatedHumanoidRig {
    const app = resolveSpriteAppearance(agent);
    const group = new THREE.Group();
    group.userData = { pickKind: "agent", agentId: agent.agent_id };

    const shadow = new THREE.Mesh(
        new THREE.CircleGeometry(0.95, 16),
        new THREE.MeshBasicMaterial({ color: "#0f172a", transparent: true, opacity: 0.28 })
    );
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.06;
    shadow.userData = { pickKind: "agent", agentId: agent.agent_id };
    group.add(shadow);

    const ring = new THREE.Mesh(
        new THREE.RingGeometry(1.05, 1.4, 24),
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

    // Hierarchical Skeleton
    const hipsBone = new THREE.Bone();
    hipsBone.position.set(0, 0.82, 0);

    const spineBone = new THREE.Bone();
    spineBone.position.set(0, 0.44, 0);
    hipsBone.add(spineBone);

    const headBone = new THREE.Bone();
    headBone.position.set(0, 0.82, 0);
    spineBone.add(headBone);

    const armLBone = new THREE.Bone();
    armLBone.position.set(-0.54, 0.36, 0);
    spineBone.add(armLBone);

    const armRBone = new THREE.Bone();
    armRBone.position.set(0.54, 0.36, 0);
    spineBone.add(armRBone);

    const legLBone = new THREE.Bone();
    legLBone.position.set(-0.2, 0, 0);
    hipsBone.add(legLBone);

    const legRBone = new THREE.Bone();
    legRBone.position.set(0.2, 0, 0);
    hipsBone.add(legRBone);

    const skeleton = new THREE.Skeleton([hipsBone, spineBone, headBone, armLBone, armRBone, legLBone, legRBone]);

    const pantsMat = new THREE.MeshStandardMaterial({ color: app.pants, roughness: 0.78, metalness: 0.06 });
    const shirtMat = new THREE.MeshStandardMaterial({ color: app.shirt, roughness: 0.6, metalness: 0.08 });
    const skinMat = new THREE.MeshStandardMaterial({ color: app.skin, roughness: 0.68 });
    const hairMat = new THREE.MeshStandardMaterial({ color: app.hair, roughness: 0.82 });

    // SkinnedMesh Torso bound to hips (0) & spine (1) for smooth breathing / leaning deformation
    const torsoGeo = new THREE.BoxGeometry(0.84, 0.96, 0.48, 2, 4, 2);
    const posAttr = torsoGeo.attributes.position;
    const skinIndices: number[] = [];
    const skinWeights: number[] = [];
    for (let i = 0; i < posAttr.count; i += 1) {
        const y = posAttr.getY(i); // -0.48 .. +0.48
        const upperWeight = Math.max(0, Math.min(1, (y + 0.48) / 0.96));
        skinIndices.push(0, 1, 0, 0);
        skinWeights.push(1 - upperWeight, upperWeight, 0, 0);
    }
    torsoGeo.setAttribute("skinIndex", new THREE.Uint16BufferAttribute(skinIndices, 4));
    torsoGeo.setAttribute("skinWeight", new THREE.Float32BufferAttribute(skinWeights, 4));

    const skinnedTorso = new THREE.SkinnedMesh(torsoGeo, shirtMat);
    skinnedTorso.castShadow = true;
    skinnedTorso.add(hipsBone);
    skinnedTorso.bind(skeleton);
    skinnedTorso.position.set(0, 0, 0);
    bodyGroup.add(skinnedTorso);

    // Legs attached to leg bones
    const legGeo = new THREE.BoxGeometry(0.27, 0.78, 0.27);
    const legLMesh = new THREE.Mesh(legGeo, pantsMat);
    legLMesh.position.set(0, -0.39, 0);
    legLMesh.castShadow = true;
    legLBone.add(legLMesh);

    const legRMesh = new THREE.Mesh(legGeo, pantsMat);
    legRMesh.position.set(0, -0.39, 0);
    legRMesh.castShadow = true;
    legRBone.add(legRMesh);

    // Arms attached to arm bones
    const armGeo = new THREE.BoxGeometry(0.21, 0.74, 0.21);
    const armLMesh = new THREE.Mesh(armGeo, shirtMat);
    armLMesh.position.set(0, -0.34, 0);
    armLMesh.castShadow = true;
    armLBone.add(armLMesh);

    const armRMesh = new THREE.Mesh(armGeo, shirtMat);
    armRMesh.position.set(0, -0.34, 0);
    armRMesh.castShadow = true;
    armRBone.add(armRMesh);

    // Right-hand tool attachment socket
    const handRSocket = new THREE.Group();
    handRSocket.position.set(0, -0.68, 0.16);
    armRBone.add(handRSocket);

    // Head + hat/hair attached to headBone
    const headMesh = new THREE.Mesh(new THREE.SphereGeometry(0.37, 14, 12), skinMat);
    headMesh.castShadow = true;
    headBone.add(headMesh);

    if (app.hatKind === "hardhat") {
        const hat = new THREE.Mesh(
            new THREE.SphereGeometry(0.41, 12, 8, 0, Math.PI * 2, 0, Math.PI * 0.55),
            new THREE.MeshStandardMaterial({ color: "#facc15", roughness: 0.35, metalness: 0.15 })
        );
        hat.position.set(0, 0.08, 0);
        headBone.add(hat);
    } else if (app.hatKind === "security_cap") {
        const cap = new THREE.Mesh(
            new THREE.CylinderGeometry(0.38, 0.38, 0.22, 12),
            new THREE.MeshStandardMaterial({ color: "#1d4ed8", roughness: 0.45 })
        );
        cap.position.set(0, 0.3, 0);
        headBone.add(cap);
    } else {
        const hair = new THREE.Mesh(
            new THREE.SphereGeometry(0.39, 10, 8, 0, Math.PI * 2, 0, Math.PI * 0.58),
            hairMat
        );
        hair.position.set(0, 0.05, 0);
        headBone.add(hair);
    }

    // Floating behavioral state indicator bead above head
    const statusDot = new THREE.Mesh(
        new THREE.SphereGeometry(0.11, 8, 8),
        new THREE.MeshStandardMaterial({
            color: "#22c55e",
            emissive: "#22c55e",
            emissiveIntensity: 1.1,
            roughness: 0.3,
        })
    );
    statusDot.position.set(0, 0.62, 0);
    headBone.add(statusDot);

    bodyGroup.traverse((n) => {
        n.userData = { pickKind: "agent", agentId: agent.agent_id };
    });

    group.add(bodyGroup);
    return {
        group,
        bodyGroup,
        hipsBone,
        spineBone,
        headBone,
        armLBone,
        armRBone,
        legLBone,
        legRBone,
        handRSocket,
        ring,
        shadow,
        statusDot,
        currentToolKey: null,
        currentState: "idle",
    };
}

export function resolveHumanoidAnimState(params: {
    lifeState?: string | null;
    inMotion: boolean;
    inventory?: string[];
    hasVehicle?: boolean;
    hasQueueWait?: boolean;
    zoneHazardLevel?: number;
    hasSpeech?: boolean;
}): HumanoidAnimState {
    const ls = String(params.lifeState || "normal").toLowerCase();
    const inv = params.inventory || [];
    const hz = Number(params.zoneHazardLevel || 0);

    if (params.hasVehicle) return "drive_vehicle";
    if (ls.includes("panic") || ls.includes("injured") || ls.includes("critical")) return "stressed_panic";
    if (params.inMotion && (hz >= 0.45 || ls.includes("evac") || ls.includes("alert"))) return "run_evacuate";
    if (inv.some((t) => /wrench|repair|toolkit|sua/i.test(t))) return "repair_tool";
    if (params.hasSpeech || inv.some((t) => /radio|walkie|bo_dam/i.test(t))) return "talk_radio";
    if (params.hasQueueWait) return "queue_wait";
    if (inv.length > 0) return "carry_item";
    if (hz >= 0.3 || ls.includes("alert")) return "inspect_alert";
    if (params.inMotion) return "walk";
    return "idle";
}

export function updateHumanoidRigPose(
    rig: ArticulatedHumanoidRig,
    state: HumanoidAnimState,
    phase: number,
    timeSec: number,
    heldToolKey: string | null
): void {
    // Sync right-hand held prop only when toolKey changes
    if (rig.currentToolKey !== heldToolKey) {
        while (rig.handRSocket.children.length > 0) {
            const ch = rig.handRSocket.children[0];
            rig.handRSocket.remove(ch);
        }
        if (heldToolKey) {
            rig.handRSocket.add(buildHeldToolProp(heldToolKey));
        }
        rig.currentToolKey = heldToolKey;
    }

    if (rig.currentState !== state) {
        rig.currentState = state;
        const dotMat = rig.statusDot.material as THREE.MeshStandardMaterial;
        const col = STATE_DOT_COLOR[state] || "#22c55e";
        dotMat.color.set(col);
        dotMat.emissive.set(col);
    }

    // Reset baseline
    rig.hipsBone.position.y = 0.82;
    rig.spineBone.rotation.set(0, 0, 0);
    rig.headBone.rotation.set(0, 0, 0);
    rig.armLBone.rotation.set(0, 0, 0);
    rig.armRBone.rotation.set(0, 0, 0);
    rig.legLBone.rotation.set(0, 0, 0);
    rig.legRBone.rotation.set(0, 0, 0);

    switch (state) {
        case "walk": {
            rig.hipsBone.position.y = 0.82 + Math.abs(Math.sin(phase)) * 0.14;
            rig.legLBone.rotation.x = Math.sin(phase) * 0.52;
            rig.legRBone.rotation.x = -Math.sin(phase) * 0.52;
            rig.armLBone.rotation.x = -Math.sin(phase) * 0.42;
            rig.armRBone.rotation.x = Math.sin(phase) * 0.42;
            break;
        }
        case "run_evacuate": {
            rig.hipsBone.position.y = 0.8 + Math.abs(Math.sin(phase * 1.5)) * 0.24;
            rig.spineBone.rotation.x = 0.28;
            rig.legLBone.rotation.x = Math.sin(phase * 1.5) * 0.82;
            rig.legRBone.rotation.x = -Math.sin(phase * 1.5) * 0.82;
            rig.armLBone.rotation.x = -Math.sin(phase * 1.5) * 0.78;
            rig.armRBone.rotation.x = Math.sin(phase * 1.5) * 0.78;
            break;
        }
        case "repair_tool": {
            rig.spineBone.rotation.x = 0.34;
            rig.armRBone.rotation.x = -1.15 + Math.sin(timeSec * 8.0) * 0.35;
            rig.armLBone.rotation.x = -0.65;
            rig.headBone.rotation.x = 0.2;
            break;
        }
        case "carry_item": {
            rig.armRBone.rotation.x = -0.85;
            rig.armLBone.rotation.x = -0.45;
            rig.hipsBone.position.y = 0.82 + Math.sin(timeSec * 3.0) * 0.03;
            break;
        }
        case "queue_wait": {
            rig.hipsBone.position.y = 0.82 + Math.sin(timeSec * 1.8) * 0.02;
            rig.headBone.rotation.y = Math.sin(timeSec * 1.2) * 0.28;
            rig.armLBone.rotation.x = -0.25;
            rig.armRBone.rotation.x = -0.25;
            break;
        }
        case "talk_radio": {
            rig.armRBone.rotation.x = -1.35;
            rig.armRBone.rotation.z = 0.22;
            rig.headBone.rotation.y = Math.sin(timeSec * 3.5) * 0.14;
            break;
        }
        case "inspect_alert": {
            rig.spineBone.rotation.x = 0.12;
            rig.headBone.rotation.y = Math.sin(timeSec * 2.6) * 0.55;
            rig.armLBone.rotation.z = 0.22;
            rig.armRBone.rotation.z = -0.22;
            break;
        }
        case "drive_vehicle": {
            rig.hipsBone.position.y = 0.65;
            rig.legLBone.rotation.x = -1.1;
            rig.legRBone.rotation.x = -1.1;
            rig.armLBone.rotation.x = -0.95;
            rig.armRBone.rotation.x = -0.95;
            break;
        }
        case "stressed_panic": {
            rig.hipsBone.position.y = 0.82 + Math.abs(Math.sin(timeSec * 9.0)) * 0.12;
            rig.armLBone.rotation.x = -2.35 + Math.sin(timeSec * 10.0) * 0.25;
            rig.armRBone.rotation.x = -2.35 - Math.sin(timeSec * 10.0) * 0.25;
            rig.headBone.rotation.y = Math.sin(timeSec * 7.0) * 0.35;
            break;
        }
        case "idle":
        default: {
            rig.hipsBone.position.y = 0.82 + Math.sin(timeSec * 2.1) * 0.025;
            rig.armLBone.rotation.z = 0.06;
            rig.armRBone.rotation.z = -0.06;
            break;
        }
    }
}
