import React, { useId } from "react";
import type { UrbanSimZone, WorldEventsState, ZoneTopologyCard } from "../../../services/urbanSimApi";
import type { CompiledUrbanWorldScene } from "../utils/urbanWorldScene";

interface UrbanWorldTerrainSvgProps {
    scene: CompiledUrbanWorldScene;
    zones: Array<UrbanSimZone | ZoneTopologyCard>;
    hasBgImage: boolean;
    clockHour: number;
    showAmbience: boolean;
    worldEvents?: WorldEventsState;
    mode: "edit" | "live";
}

export const UrbanWorldTerrainSvg: React.FC<UrbanWorldTerrainSvgProps> = ({
    scene,
    zones,
    hasBgImage,
    clockHour,
    showAmbience,
    worldEvents,
    mode,
}) => {
    const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
    const ar = scene.aspectRatio || 1.6;
    const W = Number((100 * ar).toFixed(2));
    const sx = (x: number) => Number((x * ar).toFixed(2));
    const sy = (y: number) => Number(y.toFixed(2));

    const isNight = showAmbience && (clockHour >= 19 || clockHour < 5);
    const isDuskOrDawn = showAmbience && !isNight && ((clockHour >= 17 && clockHour < 19) || (clockHour >= 5 && clockHour < 7));

    const lawnBase = isNight ? "#243140" : isDuskOrDawn ? "#e4e3d4" : "#e7efe3";
    const lawnPatch = isNight ? "#2b3a4b" : isDuskOrDawn ? "#dce0cd" : "#dce8d6";
    const pathCurb = isNight ? "#475569" : "#c7d0c0";
    const pathFill = isNight ? "#64748b" : "#efeadf";

    const zoneIncidentMap = new Map<string, { openCnt: number; hazardLvl: number }>();
    for (const z of zones) {
        const openCnt = "open_incidents" in z ? z.open_incidents.length : 0;
        const hz = mode === "live" ? worldEvents?.zone_hazards?.[z.zone_key] : undefined;
        zoneIncidentMap.set(z.zone_key, {
            openCnt,
            hazardLvl: Number(hz?.hazard_level || 0),
        });
    }

    if (hasBgImage) {
        // Respect user-uploaded architectural blueprint: render subtle night lamps only
        if (!isNight && !isDuskOrDawn) return null;
        return (
            <svg
                data-testid="urban-world-terrain-svg"
                viewBox={`0 0 ${W} 100`}
                preserveAspectRatio="none"
                style={{
                    position: "absolute",
                    inset: 0,
                    width: "100%",
                    height: "100%",
                    pointerEvents: "none",
                }}
            >
                {scene.lamps.map((lp) => (
                    <circle
                        key={lp.id}
                        cx={sx(lp.x)}
                        cy={sy(lp.y)}
                        r={3.2}
                        fill="rgba(253, 224, 71, 0.28)"
                    />
                ))}
            </svg>
        );
    }

    return (
        <svg
            data-testid="urban-world-terrain-svg"
            viewBox={`0 0 ${W} 100`}
            preserveAspectRatio="none"
            style={{
                position: "absolute",
                inset: 0,
                width: "100%",
                height: "100%",
                pointerEvents: "none",
            }}
        >
            <defs>
                <style>{`
                    @keyframes mulberryWaterRipple {
                        0%, 100% { transform: translateX(0px); opacity: 0.72; }
                        50% { transform: translateX(0.6px); opacity: 0.95; }
                    }
                    .mulberry-pool-wave {
                        animation: mulberryWaterRipple 2.4s ease-in-out infinite;
                    }
                `}</style>
                {scene.zones.map((z, idx) => (
                    <clipPath key={`clip-${z.zoneKey}-${idx}`} id={`terrain-clip-${uid}-${idx}`}>
                        <polygon points={z.points.map((p) => `${sx(p[0])},${sy(p[1])}`).join(" ")} />
                    </clipPath>
                ))}
            </defs>

            {/* Layer A: Organic Park Grounds */}
            <rect x={0} y={0} width={W} height={100} fill={lawnBase} />
            <ellipse cx={W * 0.24} cy={30} rx={22} ry={16} fill={lawnPatch} opacity={0.75} />
            <ellipse cx={W * 0.76} cy={72} rx={26} ry={18} fill={lawnPatch} opacity={0.75} />
            <ellipse cx={W * 0.52} cy={48} rx={18} ry={14} fill={lawnPatch} opacity={0.55} />

            {/* Subtle architectural paving rhythm */}
            {Array.from({ length: 7 }).map((_, i) => (
                <line
                    key={`lawn-grid-h-${i}`}
                    x1={0}
                    y1={(i + 1) * 12.5}
                    x2={W}
                    y2={(i + 1) * 12.5}
                    stroke={isNight ? "rgba(148,163,184,0.08)" : "rgba(100,116,139,0.06)"}
                    strokeWidth={0.18}
                />
            ))}

            {/* Layer B: Paved Campus Walkways */}
            {scene.walkways.map((w) => (
                <g key={w.id}>
                    <line
                        x1={sx(w.x1)}
                        y1={sy(w.y1)}
                        x2={sx(w.x2)}
                        y2={sy(w.y2)}
                        stroke={pathCurb}
                        strokeWidth={w.width + 0.7}
                        strokeLinecap="round"
                    />
                    <line
                        x1={sx(w.x1)}
                        y1={sy(w.y1)}
                        x2={sx(w.x2)}
                        y2={sy(w.y2)}
                        stroke={pathFill}
                        strokeWidth={w.width}
                        strokeLinecap="round"
                    />
                    {w.isPrimary && (
                        <line
                            x1={sx(w.x1)}
                            y1={sy(w.y1)}
                            x2={sx(w.x2)}
                            y2={sy(w.y2)}
                            stroke={isNight ? "rgba(226,232,240,0.22)" : "rgba(148,163,184,0.34)"}
                            strokeWidth={0.22}
                            strokeDasharray="1.6 1.8"
                        />
                    )}
                </g>
            ))}

            {/* Layer C: 2.5D Buildings, Floor Interiors, Doors & Night Windows */}
            {scene.zones.map((z, idx) => {
                const polyStr = z.points.map((p) => `${sx(p[0])},${sy(p[1])}`).join(" ");
                const bx = sx(z.bbox.minX);
                const by = sy(z.bbox.minY);
                const bw = sx(z.bbox.w);
                const bh = sy(z.bbox.h);
                const bcx = sx(z.bbox.cx);
                const bcy = sy(z.bbox.cy);
                const inc = zoneIncidentMap.get(z.zoneKey);
                const hasIssue = Boolean(inc && (inc.openCnt > 0 || inc.hazardLvl > 0));

                return (
                    <g key={`bldg-${z.zoneKey}-${idx}`}>
                        {/* 2.5D Soft Ground Drop Shadow */}
                        <polygon
                            points={z.points
                                .map((p) => `${(p[0] * ar + 1.2).toFixed(2)},${(p[1] + 1.35).toFixed(2)}`)
                                .join(" ")}
                            fill={z.material.shadowFill}
                        />

                        {/* Floor Base */}
                        <polygon
                            points={polyStr}
                            fill={isNight ? "#334155" : z.material.floorFill}
                            stroke={hasIssue ? "#ef4444" : z.material.wallStroke}
                            strokeWidth={hasIssue ? 0.62 : 0.48}
                        />

                        {/* Clipped Micro-Interior Details by Semantic ZoneType */}
                        <g clipPath={`url(#terrain-clip-${uid}-${idx})`}>
                            {/* Top 2.5D Roof / Header Trim */}
                            <rect
                                x={bx}
                                y={by}
                                width={bw}
                                height={Math.min(4.2, bh * 0.22)}
                                fill={isNight ? "#475569" : z.material.roofTrim}
                                opacity={0.42}
                            />

                            {z.zoneType === "LOBBY" && (
                                <g opacity={isNight ? 0.72 : 0.92}>
                                    {/* Marble tile lines */}
                                    <line x1={bx + bw * 0.25} y1={by} x2={bx + bw * 0.25} y2={by + bh} stroke={z.material.floorAccent} strokeWidth={0.25} />
                                    <line x1={bx + bw * 0.5} y1={by} x2={bx + bw * 0.5} y2={by + bh} stroke={z.material.floorAccent} strokeWidth={0.25} />
                                    <line x1={bx + bw * 0.75} y1={by} x2={bx + bw * 0.75} y2={by + bh} stroke={z.material.floorAccent} strokeWidth={0.25} />
                                    {/* Curved reception desk */}
                                    <rect
                                        x={bcx - Math.min(7, bw * 0.2)}
                                        y={by + bh * 0.36}
                                        width={Math.min(14, bw * 0.4)}
                                        height={2.3}
                                        rx={1.1}
                                        fill="#9a6b48"
                                        stroke="#784f31"
                                        strokeWidth={0.25}
                                    />
                                    {/* Lounge seating */}
                                    <rect x={bx + bw * 0.14} y={by + bh * 0.62} width={4.2} height={1.8} rx={0.5} fill="#cbd5e1" stroke="#64748b" strokeWidth={0.2} />
                                    <rect x={bx + bw * 0.72} y={by + bh * 0.62} width={4.2} height={1.8} rx={0.5} fill="#cbd5e1" stroke="#64748b" strokeWidth={0.2} />
                                </g>
                            )}

                            {z.zoneType === "OFFICE" && (
                                <g opacity={isNight ? 0.7 : 0.9}>
                                    {/* Work desks */}
                                    <rect x={bx + bw * 0.16} y={by + bh * 0.38} width={5.2} height={2.2} rx={0.4} fill="#d6b48a" stroke="#8c6239" strokeWidth={0.22} />
                                    <rect x={bx + bw * 0.2} y={by + bh * 0.4} width={1.8} height={0.9} rx={0.2} fill="#38bdf8" />
                                    <rect x={bx + bw * 0.58} y={by + bh * 0.38} width={5.2} height={2.2} rx={0.4} fill="#d6b48a" stroke="#8c6239" strokeWidth={0.22} />
                                    <rect x={bx + bw * 0.62} y={by + bh * 0.4} width={1.8} height={0.9} rx={0.2} fill="#38bdf8" />
                                    {/* Meeting table */}
                                    <ellipse cx={bcx} cy={by + bh * 0.74} rx={Math.min(4.2, bw * 0.14)} ry={1.8} fill="#c49a6c" stroke="#8c6239" strokeWidth={0.22} />
                                </g>
                            )}

                            {z.zoneType === "TECHNICAL" && (
                                <g opacity={isNight ? 0.78 : 0.92}>
                                    {/* Floor industrial tiles */}
                                    <line x1={bx} y1={bcy} x2={bx + bw} y2={bcy} stroke="#cbd5e1" strokeWidth={0.25} strokeDasharray="1.2 1.2" />
                                    {/* Pump / M&E units */}
                                    <rect x={bx + bw * 0.16} y={by + bh * 0.42} width={4.4} height={3.2} rx={0.5} fill="#64748b" stroke="#334155" strokeWidth={0.25} />
                                    <rect x={bx + bw * 0.54} y={by + bh * 0.42} width={4.4} height={3.2} rx={0.5} fill="#64748b" stroke="#334155" strokeWidth={0.25} />
                                    <circle cx={bx + bw * 0.22} cy={by + bh * 0.47} r={0.55} fill={hasIssue ? "#ef4444" : "#22c55e"} />
                                    <circle cx={bx + bw * 0.60} cy={by + bh * 0.47} r={0.55} fill={hasIssue ? "#f97316" : "#22c55e"} />
                                    {/* Pipes */}
                                    <line x1={bx + bw * 0.25} y1={by + bh * 0.64} x2={bx + bw * 0.82} y2={by + bh * 0.64} stroke="#0284c7" strokeWidth={0.55} />
                                </g>
                            )}

                            {(z.zoneType === "SECURITY" || z.zoneType === "PARKING") && (
                                <g opacity={isNight ? 0.78 : 0.92}>
                                    {/* Asphalt drive lane */}
                                    <rect x={bx + 1.5} y={by + bh * 0.5} width={Math.max(2, bw - 3)} height={bh * 0.42} rx={1} fill={isNight ? "#1e293b" : "#cbd5e1"} opacity={0.75} />
                                    <line x1={bx + 2.5} y1={by + bh * 0.7} x2={bx + bw - 2.5} y2={by + bh * 0.7} stroke="#f8fafc" strokeWidth={0.3} strokeDasharray="1.8 1.5" />
                                    {/* Guard booth */}
                                    <rect x={bx + bw * 0.15} y={by + bh * 0.28} width={4.5} height={3.2} rx={0.6} fill="#f59e0b" stroke="#92400e" strokeWidth={0.25} />
                                    <rect x={bx + bw * 0.19} y={by + bh * 0.31} width={2.4} height={1.1} rx={0.2} fill={isNight ? "#fef08a" : "#e0f2fe"} />
                                </g>
                            )}

                            {z.zoneType === "TOWER" && (
                                <g>
                                    {/* Architectural apartment wing partitions */}
                                    <rect x={bx + bw * 0.08} y={by + bh * 0.28} width={bw * 0.84} height={bh * 0.62} rx={1.2} fill={isNight ? "#1e293b" : "#ffffff"} opacity={isNight ? 0.45 : 0.42} stroke={z.material.wallStroke} strokeOpacity={0.25} strokeWidth={0.22} />
                                    {/* Subtle tower windows grid */}
                                    {[0.18, 0.38, 0.62, 0.82].map((fx, wi) => (
                                        <React.Fragment key={`win-${z.zoneKey}-${wi}`}>
                                            <rect
                                                x={bx + bw * fx - 1.0}
                                                y={by + bh * 0.33}
                                                width={2.0}
                                                height={1.3}
                                                rx={0.25}
                                                fill={isNight || isDuskOrDawn ? (wi % 2 === idx % 2 ? z.material.nightWindowGlow : "#475569") : "#bae6fd"}
                                                opacity={isNight || isDuskOrDawn ? 0.92 : 0.65}
                                            />
                                            <rect
                                                x={bx + bw * fx - 1.0}
                                                y={by + bh * 0.78}
                                                width={2.0}
                                                height={1.3}
                                                rx={0.25}
                                                fill={isNight || isDuskOrDawn ? (wi % 3 !== 0 ? z.material.nightWindowGlow : "#475569") : "#bae6fd"}
                                                opacity={isNight || isDuskOrDawn ? 0.85 : 0.65}
                                            />
                                        </React.Fragment>
                                    ))}
                                </g>
                            )}
                        </g>

                        {/* Inner Wall Highlight */}
                        <polygon
                            points={polyStr}
                            fill="none"
                            stroke="rgba(255,255,255,0.45)"
                            strokeWidth={0.2}
                        />

                        {/* Zone Entrance Door Threshold */}
                        <circle
                            cx={sx(z.door.x)}
                            cy={sy(z.door.y)}
                            r={1.15}
                            fill="#fef3c7"
                            stroke="#92400e"
                            strokeWidth={0.28}
                        />
                    </g>
                );
            })}

            {/* Layer D: Checkpoint Architectural Landmarks */}
            {scene.landmarks.map((lm) => {
                const lx = sx(lm.x);
                const ly = sy(lm.y);
                const isClosed = Boolean(
                    mode === "live" && worldEvents?.closed_checkpoints?.includes(lm.checkpointKey)
                );

                if (lm.kind === "pool") {
                    return (
                        <g key={`lm-${lm.id}`} opacity={isClosed ? 0.45 : 0.95}>
                            <rect x={lx - 7.5} y={ly - 3.6} width={15} height={7.2} rx={2.2} fill="#f1f5f9" stroke="#94a3b8" strokeWidth={0.3} />
                            <rect x={lx - 6.7} y={ly - 2.9} width={13.4} height={5.8} rx={1.6} fill="#38bdf8" stroke="#0284c7" strokeWidth={0.25} />
                            <path d={`M ${lx - 4.8} ${ly - 0.8} Q ${lx - 2.4} ${ly - 1.6} ${lx} ${ly - 0.8} T ${lx + 4.8} ${ly - 0.8}`} fill="none" stroke="#e0f2fe" strokeWidth={0.35} className="mulberry-pool-wave" />
                            <path d={`M ${lx - 4.2} ${ly + 1.1} Q ${lx - 1.8} ${ly + 0.3} ${lx + 0.6} ${ly + 1.1} T ${lx + 4.6} ${ly + 1.1}`} fill="none" stroke="#bae6fd" strokeWidth={0.32} className="mulberry-pool-wave" />
                        </g>
                    );
                }
                if (lm.kind === "gym") {
                    return (
                        <g key={`lm-${lm.id}`}>
                            <rect x={lx - 5.2} y={ly - 2.8} width={10.4} height={5.6} rx={1.1} fill="#e0e7ff" stroke="#6366f1" strokeWidth={0.28} />
                            <rect x={lx - 3.5} y={ly - 1.3} width={2.2} height={2.6} rx={0.4} fill="#4f46e5" opacity={0.75} />
                            <rect x={lx + 1.1} y={ly - 1.3} width={2.2} height={2.6} rx={0.4} fill="#4f46e5" opacity={0.75} />
                        </g>
                    );
                }
                if (lm.kind === "playground") {
                    return (
                        <g key={`lm-${lm.id}`}>
                            <circle cx={lx} cy={ly} r={4.2} fill="#fef3c7" stroke="#f59e0b" strokeWidth={0.3} strokeDasharray="1.2 0.8" />
                            <circle cx={lx - 1.3} cy={ly - 0.4} r={1.1} fill="#fb7185" opacity={0.8} />
                            <circle cx={lx + 1.4} cy={ly + 0.6} r={1.0} fill="#34d399" opacity={0.85} />
                        </g>
                    );
                }
                if (lm.kind === "bbq") {
                    return (
                        <g key={`lm-${lm.id}`}>
                            <circle cx={lx} cy={ly} r={4.0} fill="#f5ebe0" stroke="#a98467" strokeWidth={0.28} />
                            <circle cx={lx - 1.6} cy={ly} r={0.9} fill="#9a3412" />
                            <circle cx={lx - 1.6} cy={ly} r={0.45} fill="#fb923c" />
                            <rect x={lx + 0.5} y={ly - 1.2} width={2.2} height={2.4} rx={0.4} fill="#b08968" />
                        </g>
                    );
                }
                if (lm.kind === "gate_barie") {
                    return (
                        <g key={`lm-${lm.id}`}>
                            <rect x={lx - 4.2} y={ly - 1.2} width={8.4} height={2.4} rx={0.6} fill="#334155" opacity={0.85} />
                            <line x1={lx - 3.4} y1={ly} x2={lx + 3.4} y2={ly} stroke="#facc15" strokeWidth={0.7} strokeDasharray="1.2 0.9" />
                            <circle cx={lx - 3.6} cy={ly} r={0.95} fill="#ef4444" stroke="#ffffff" strokeWidth={0.22} />
                        </g>
                    );
                }
                if (lm.kind === "pump") {
                    return (
                        <g key={`lm-${lm.id}`}>
                            <rect x={lx - 3.6} y={ly - 2.2} width={7.2} height={4.4} rx={0.8} fill="#cbd5e1" stroke="#475569" strokeWidth={0.3} />
                            <circle cx={lx - 1.3} cy={ly} r={1.1} fill="#0284c7" stroke="#e2e8f0" strokeWidth={0.22} />
                            <circle cx={lx + 1.4} cy={ly} r={1.1} fill="#0284c7" stroke="#e2e8f0" strokeWidth={0.22} />
                        </g>
                    );
                }
                return null;
            })}

            {/* Layer E: Organic Campus Trees (with subtle contact shadows) */}
            {scene.trees.map((tr) => {
                const tx = sx(tr.x);
                const ty = sy(tr.y);
                const r = tr.radius;
                const outerFill =
                    tr.variant === 0
                        ? isNight ? "#1e4620" : "#7cb369"
                        : tr.variant === 1
                          ? isNight ? "#1b4332" : "#68a357"
                          : isNight ? "#264e36" : "#89be74";
                const innerFill = isNight ? "#2d6a4f" : "#a3d18d";
                return (
                    <g key={tr.id}>
                        <ellipse cx={tx + 0.55} cy={ty + 0.75} rx={r * 0.95} ry={r * 0.78} fill="rgba(15,23,42,0.16)" />
                        <circle cx={tx} cy={ty} r={r} fill={outerFill} stroke="rgba(20,83,45,0.28)" strokeWidth={0.22} />
                        <circle cx={tx - r * 0.24} cy={ty - r * 0.24} r={r * 0.58} fill={innerFill} opacity={0.82} />
                    </g>
                );
            })}

            {/* Layer F: Walkway Street Lamps (warm glow in evening/night) */}
            {scene.lamps.map((lp) => {
                const lx = sx(lp.x);
                const ly = sy(lp.y);
                return (
                    <g key={lp.id}>
                        {(isNight || isDuskOrDawn) && (
                            <circle
                                cx={lx}
                                cy={ly}
                                r={isNight ? 3.8 : 2.5}
                                fill={isNight ? "rgba(253, 224, 71, 0.32)" : "rgba(253, 224, 71, 0.18)"}
                            />
                        )}
                        <circle cx={lx} cy={ly} r={0.55} fill="#475569" stroke="#f8fafc" strokeWidth={0.18} />
                    </g>
                );
            })}
        </svg>
    );
};
