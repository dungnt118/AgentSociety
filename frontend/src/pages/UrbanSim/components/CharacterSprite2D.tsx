import React from "react";
import type { AgentStatusRow } from "../../../services/urbanSimApi";

interface CharacterSprite2DProps {
    agent: Pick<
        AgentStatusRow,
        | "agent_id"
        | "full_name"
        | "role_code"
        | "group_type"
        | "life_state"
    >;
    size?: number;
    inTransit?: boolean;
    facingLeft?: boolean;
}

const RESIDENT_SHIRT_PALETTE = [
    "#0ea5e9",
    "#10b981",
    "#f59e0b",
    "#ec4899",
    "#8b5cf6",
    "#14b8a6",
    "#f97316",
    "#6366f1",
];

const SKIN_PALETTE = ["#f6d5b8", "#f1c7a6", "#e8b892", "#f5ceb0"];

const HAIR_PALETTE = ["#1e293b", "#3f2e21", "#292524", "#4b5563"];

interface SpriteAppearance {
    shirt: string;
    pants: string;
    skin: string;
    hair: string;
    hatKind: "none" | "security_cap" | "hardhat";
    longHair: boolean;
}

function resolveSpriteAppearance(
    agent: CharacterSprite2DProps["agent"]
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

export const CharacterSprite2D: React.FC<CharacterSprite2DProps> = ({
    agent,
    size = 32,
    inTransit = false,
    facingLeft = false,
}) => {
    const app = resolveSpriteAppearance(agent);
    const w = size;
    const h = Math.round(size * 1.15);

    return (
        <svg
            data-testid={`character-sprite-${agent.agent_id}`}
            width={w}
            height={h}
            viewBox="0 0 32 37"
            aria-hidden="true"
            style={{
                display: "block",
                transform: facingLeft ? "scaleX(-1)" : undefined,
                filter: "drop-shadow(0 1px 1.5px rgba(15,23,42,0.34))",
                overflow: "visible",
            }}
        >
            {/* Soft contact oval */}
            <ellipse cx={16} cy={34.5} rx={7.5} ry={2.2} fill="rgba(15,23,42,0.22)" />

            {/* Left & Right legs with animated walk stride */}
            <g className={inTransit ? "mulberry-leg-left" : undefined} style={{ transformOrigin: "13px 26px" }}>
                <rect x={10.8} y={25.5} width={4.2} height={8.0} rx={2.0} fill={app.pants} stroke="#0f172a" strokeWidth={0.7} />
            </g>
            <g className={inTransit ? "mulberry-leg-right" : undefined} style={{ transformOrigin: "19px 26px" }}>
                <rect x={17.0} y={25.5} width={4.2} height={8.0} rx={2.0} fill={app.pants} stroke="#0f172a" strokeWidth={0.7} />
            </g>

            {/* Torso & shoulders */}
            <rect
                x={8.2}
                y={15.2}
                width={15.6}
                height={12.0}
                rx={5.0}
                fill={app.shirt}
                stroke="#0f172a"
                strokeWidth={0.9}
            />
            {/* Collar V highlight */}
            <path d="M 13.5 15.6 L 16 18.8 L 18.5 15.6" fill="none" stroke="#ffffff" strokeWidth={1.1} strokeLinecap="round" opacity={0.88} />

            {/* Arms */}
            <rect x={5.4} y={16.5} width={3.4} height={8.2} rx={1.7} fill={app.shirt} stroke="#0f172a" strokeWidth={0.75} />
            <rect x={23.2} y={16.5} width={3.4} height={8.2} rx={1.7} fill={app.shirt} stroke="#0f172a" strokeWidth={0.75} />
            <circle cx={7.1} cy={24.8} r={1.45} fill={app.skin} stroke="#0f172a" strokeWidth={0.65} />
            <circle cx={24.9} cy={24.8} r={1.45} fill={app.skin} stroke="#0f172a" strokeWidth={0.65} />

            {/* Long hair back layer if female */}
            {app.longHair && (
                <ellipse cx={15.4} cy={11.5} rx={7.4} ry={6.5} fill={app.hair} stroke="#0f172a" strokeWidth={0.75} />
            )}

            {/* Head */}
            <circle cx={16} cy={9.6} r={6.3} fill={app.skin} stroke="#0f172a" strokeWidth={0.9} />

            {/* Hair crown */}
            <path
                d="M 9.9 8.6 C 10.2 3.8, 21.8 3.8, 22.1 8.6 C 19.8 6.4, 12.6 6.4, 9.9 8.6 Z"
                fill={app.hair}
            />

            {/* Role headwear */}
            {app.hatKind === "security_cap" && (
                <g>
                    <path d="M 9.6 7.0 C 10.5 2.8, 21.5 2.8, 22.4 7.0 Z" fill="#1e3a8a" stroke="#0f172a" strokeWidth={0.75} />
                    <rect x={15.2} y={6.2} width={8.4} height={1.9} rx={0.9} fill="#0f172a" />
                </g>
            )}
            {app.hatKind === "hardhat" && (
                <g>
                    <path d="M 9.3 7.2 C 9.8 2.2, 22.2 2.2, 22.7 7.2 Z" fill="#facc15" stroke="#854d0e" strokeWidth={0.8} />
                    <rect x={8.6} y={6.5} width={14.8} height={1.6} rx={0.8} fill="#eab308" />
                </g>
            )}

            {/* Directional eyes facing slightly right (flipped smoothly when facingLeft) */}
            <circle cx={17.3} cy={10.2} r={0.95} fill="#0f172a" />
            <circle cx={20.2} cy={10.2} r={0.95} fill="#0f172a" />
        </svg>
    );
};
