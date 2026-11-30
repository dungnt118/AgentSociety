import {
    ApiOutlined,
    CaretRightOutlined,
    DownloadOutlined,
    EyeOutlined,
    FastBackwardOutlined,
    FastForwardOutlined,
    FireOutlined,
    HistoryOutlined,
    MoonOutlined,
    PauseOutlined,
    ReloadOutlined,
    StopOutlined,
    SunOutlined,
    VideoCameraOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Grid,
    Modal,
    Progress,
    Row,
    Segmented,
    Select,
    Space,
    Spin,
    Switch,
    Tag,
    Tooltip,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchCustom, WITH_AUTH } from "../../../components/fetch";
import {
    AgentStatusRow,
    RunPlaybackPayload,
    urbanSimApi,
    UrbanSimZone,
} from "../../../services/urbanSimApi";
import {
    advancePlayhead,
    buildPlaybackIndex,
    evaluatePlaybackFrame,
    formatReplayClock,
    getCueEpochMs,
    REPLAY_SPEED_OPTIONS,
    ReplayPacingMode,
} from "../utils/playbackEngine";
import {
    estimateExportDurationSeconds,
    exportPlaybackVideo,
    ExportResolution,
    pickSupportedVideoMimeType,
    triggerBlobDownload,
} from "../utils/playbackVideoExporter";
import { DigitalUrbanMapCanvas } from "./DigitalUrbanMapCanvas";
import { DockedMindXRayPanel } from "./DockedMindXRayPanel";

const { Text } = Typography;

interface RunCinemaReplayPlayerProps {
    active: boolean;
    projectId: string;
    runId: string;
    runStatus: string;
    runStepCount: number;
    externalRefreshNonce?: number;
    onOpenAgentTimeline: (agentId: number) => void;
    onOpenLightbox: (filename: string, caption: string) => void;
    onQuickWhisperAgent?: (agent: AgentStatusRow) => void;
}

interface LoadedPlaybackState {
    key: string;
    payload: RunPlaybackPayload;
    loadedStepCount: number;
}

const HOTSPOT_COLOR: Record<string, string> = {
    WORLD: "#ef4444",
    INCIDENT: "#f97316",
    WEB_ERROR: "#dc2626",
    ATLAS: "#06b6d4",
    REFLECTION: "#9333ea",
    SAY_DO_GAP: "#eab308",
    DISRUPTION: "#f59e0b",
    WHISPER: "#0891b2",
};

const HOTSPOT_LEGEND: Array<{ kind: string; label: string; color: string }> = [
    { kind: "WHISPER", label: "Thì thầm G4", color: "#0891b2" },
    { kind: "REFLECTION", label: "Phản tư G2", color: "#9333ea" },
    { kind: "SAY_DO_GAP", label: "Nói–Làm G3", color: "#eab308" },
    { kind: "DISRUPTION", label: "Gián đoạn G1", color: "#f59e0b" },
    { kind: "WORLD", label: "Sự kiện", color: "#ef4444" },
    { kind: "WEB_ERROR", label: "Lỗi Web", color: "#dc2626" },
    { kind: "ATLAS", label: "CSKH Atlas", color: "#06b6d4" },
];

const EXPORT_SPEED_OPTIONS = [0.5, 1, 2, 3, 5, 10, 15, 30, 60] as const;

const STREAM_BADGE_COLOR: Record<string, string> = {
    WORLD: "red",
    INCIDENT: "volcano",
    WEB: "blue",
    ATLAS: "cyan",
    COMM: "purple",
    SOCIAL: "magenta",
    CHANNEL: "geekblue",
    HUMAN: "green",
    WHISPER: "cyan",
};

function isEditableTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName.toUpperCase();
    return (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target.isContentEditable ||
        Boolean(target.closest(".ant-select-dropdown"))
    );
}

interface ReplayTimelineScrubberProps {
    min: number;
    max: number;
    value: number;
    playing: boolean;
    tzOffset: number;
    onSeek: (nextMs: number) => void;
}

const ReplayTimelineScrubber: React.FC<ReplayTimelineScrubberProps> = ({
    min,
    max,
    value,
    playing,
    tzOffset,
    onSeek,
}) => {
    const trackRef = useRef<HTMLDivElement | null>(null);
    const draggingRef = useRef(false);
    const onSeekRef = useRef(onSeek);
    useEffect(() => {
        onSeekRef.current = onSeek;
    }, [onSeek]);

    const [hoverInfo, setHoverInfo] = useState<{ pct: number; ms: number } | null>(null);

    const safeMax = Math.max(min + 1, max);
    const span = Math.max(1, safeMax - min);
    const clampedValue = Math.min(safeMax, Math.max(min, value));
    const pct = Math.max(0, Math.min(100, ((clampedValue - min) / span) * 100));

    const computePositionFromClientX = useCallback(
        (clientX: number): { pct: number; ms: number } => {
            const el = trackRef.current;
            if (!el) {
                return { pct, ms: clampedValue };
            }
            const rect = el.getBoundingClientRect();
            if (rect.width <= 0) {
                return { pct, ms: clampedValue };
            }
            const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
            const rawMs = min + ratio * span;
            const snapped = Math.round(rawMs / 1000) * 1000;
            const nextMs = Math.min(safeMax, Math.max(min, snapped));
            return { pct: ratio * 100, ms: nextMs };
        },
        [min, safeMax, span, pct, clampedValue]
    );

    useEffect(() => {
        const handleWindowMouseMove = (e: MouseEvent) => {
            if (!draggingRef.current) return;
            const pos = computePositionFromClientX(e.clientX);
            onSeekRef.current(pos.ms);
        };
        const handleWindowMouseUp = () => {
            draggingRef.current = false;
        };
        const handleWindowTouchMove = (e: TouchEvent) => {
            if (!draggingRef.current) return;
            const touch = e.touches[0];
            if (!touch) return;
            const pos = computePositionFromClientX(touch.clientX);
            onSeekRef.current(pos.ms);
        };
        const handleWindowTouchEnd = () => {
            draggingRef.current = false;
        };

        window.addEventListener("mousemove", handleWindowMouseMove);
        window.addEventListener("mouseup", handleWindowMouseUp);
        window.addEventListener("touchmove", handleWindowTouchMove, { passive: true });
        window.addEventListener("touchend", handleWindowTouchEnd);
        return () => {
            window.removeEventListener("mousemove", handleWindowMouseMove);
            window.removeEventListener("mouseup", handleWindowMouseUp);
            window.removeEventListener("touchmove", handleWindowTouchMove);
            window.removeEventListener("touchend", handleWindowTouchEnd);
        };
    }, [computePositionFromClientX]);

    const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
        if (e.button !== 0) return;
        e.preventDefault();
        draggingRef.current = true;
        const pos = computePositionFromClientX(e.clientX);
        onSeekRef.current(pos.ms);
    };

    const handleTouchStart = (e: React.TouchEvent<HTMLDivElement>) => {
        const touch = e.touches[0];
        if (!touch) return;
        draggingRef.current = true;
        const pos = computePositionFromClientX(touch.clientX);
        onSeekRef.current(pos.ms);
    };

    const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
        if (playing) return;
        const pos = computePositionFromClientX(e.clientX);
        setHoverInfo(pos);
    };

    const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
        const deltaUnit = e.shiftKey ? 5000 : 1000;
        if (e.key === "ArrowLeft") {
            e.preventDefault();
            e.stopPropagation();
            onSeekRef.current(Math.max(min, clampedValue - deltaUnit));
        } else if (e.key === "ArrowRight") {
            e.preventDefault();
            e.stopPropagation();
            onSeekRef.current(Math.min(safeMax, clampedValue + deltaUnit));
        } else if (e.key === "Home") {
            e.preventDefault();
            e.stopPropagation();
            onSeekRef.current(min);
        } else if (e.key === "End") {
            e.preventDefault();
            e.stopPropagation();
            onSeekRef.current(safeMax);
        }
    };

    return (
        <div
            ref={trackRef}
            role="slider"
            tabIndex={0}
            className="ant-slider replay-custom-slider"
            aria-label="Thanh tua thời gian Cinema Replay"
            aria-valuemin={min}
            aria-valuemax={safeMax}
            aria-valuenow={clampedValue}
            onMouseDown={handleMouseDown}
            onTouchStart={handleTouchStart}
            onMouseMove={handleMouseMove}
            onMouseLeave={() => setHoverInfo(null)}
            onKeyDown={handleKeyDown}
            style={{
                position: "relative",
                width: "100%",
                height: 22,
                display: "flex",
                alignItems: "center",
                cursor: "pointer",
                userSelect: "none",
                touchAction: "none",
                margin: "4px 0 2px",
                outline: "none",
            }}
        >
            <div
                style={{
                    position: "absolute",
                    left: 0,
                    right: 0,
                    height: 4,
                    borderRadius: 999,
                    background: "#e2e8f0",
                }}
            />
            <div
                style={{
                    position: "absolute",
                    left: 0,
                    width: `${pct}%`,
                    height: 4,
                    borderRadius: 999,
                    background: "#1677ff",
                }}
            />
            <div
                style={{
                    position: "absolute",
                    left: `${pct}%`,
                    top: "50%",
                    width: 14,
                    height: 14,
                    borderRadius: "50%",
                    background: "#ffffff",
                    border: "2px solid #1677ff",
                    boxShadow: "0 1px 4px rgba(22,119,255,0.35)",
                    transform: "translate(-50%, -50%)",
                }}
            />
            {!playing && hoverInfo !== null && (
                <div
                    data-testid="replay-scrubber-hover-pill"
                    style={{
                        position: "absolute",
                        bottom: 22,
                        left: `${hoverInfo.pct}%`,
                        transform: "translateX(-50%)",
                        padding: "2px 6px",
                        borderRadius: 4,
                        background: "rgba(15, 23, 42, 0.88)",
                        color: "#ffffff",
                        fontSize: 11,
                        lineHeight: "16px",
                        whiteSpace: "nowrap",
                        pointerEvents: "none",
                        zIndex: 5,
                    }}
                >
                    {formatReplayClock(hoverInfo.ms, tzOffset).timeWithSeconds}
                </div>
            )}
        </div>
    );
};

export const RunCinemaReplayPlayer: React.FC<RunCinemaReplayPlayerProps> = ({
    active,
    projectId,
    runId,
    runStatus,
    runStepCount,
    externalRefreshNonce = 0,
    onOpenAgentTimeline,
    onOpenLightbox,
    onQuickWhisperAgent,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;
    const isDesktopDocked = Boolean(screens.lg);
    const currentKey = `${projectId}:${runId}`;

    const [loadedState, setLoadedState] = useState<LoadedPlaybackState | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [refreshNonce, setRefreshNonce] = useState<number>(0);

    const [playing, setPlaying] = useState(false);
    const [playheadMs, setPlayheadMs] = useState<number>(0);
    const playheadMsRef = useRef<number>(0);
    const setPlayheadSync = useCallback((nextMs: number) => {
        playheadMsRef.current = nextMs;
        setPlayheadMs(nextMs);
    }, []);
    const [speed, setSpeed] = useState<number>(10);
    const [pacingMode, setPacingMode] = useState<ReplayPacingMode>("paced");
    const [skipIdle, setSkipIdle] = useState<boolean>(true);
    const [followAgentId, setFollowAgentId] = useState<number | null>(null);
    const [inspectedAgentId, setInspectedAgentId] = useState<number | null>(null);
    const [hotspotFilter, setHotspotFilter] = useState<"ALL" | "G1_G4" | "OPS">("ALL");

    const [showCommArcs, setShowCommArcs] = useState<boolean>(true);
    const [showTrails, setShowTrails] = useState<boolean>(false);
    const [showCheckpoints, setShowCheckpoints] = useState<boolean>(true);
    const [showZoneLabels, setShowZoneLabels] = useState<boolean>(true);
    const [showAgentNames, setShowAgentNames] = useState<boolean>(true);
    const [showBubbles, setShowBubbles] = useState<boolean>(true);
    const [showAmbience, setShowAmbience] = useState<boolean>(true);
    const [showPip, setShowPip] = useState<boolean>(true);

    const [pipAuthBlob, setPipAuthBlob] = useState<{ srcUrl: string; objectUrl: string } | null>(null);

    const [exportModalOpen, setExportModalOpen] = useState(false);
    const [exportRes, setExportRes] = useState<ExportResolution>("720p");
    const [exportSpeed, setExportSpeed] = useState<number>(2);
    const [exportPacing, setExportPacing] = useState<ReplayPacingMode>("paced");
    const [exportSkipIdle, setExportSkipIdle] = useState<boolean>(true);
    const [exportShowPip, setExportShowPip] = useState<boolean>(true);
    const [exportShowComm, setExportShowComm] = useState<boolean>(true);
    const [exportShowTrails, setExportShowTrails] = useState<boolean>(true);
    const [exportFollow, setExportFollow] = useState<boolean>(false);
    const [exporting, setExporting] = useState(false);
    const [exportPct, setExportPct] = useState(0);
    const [exportStatusText, setExportStatusText] = useState("");
    const [exportError, setExportError] = useState<string | null>(null);
    const [tabHiddenWarn, setTabHiddenWarn] = useState(false);

    const exportAbortRef = useRef<AbortController | null>(null);
    const loadedRef = useRef<LoadedPlaybackState | null>(null);
    useEffect(() => {
        loadedRef.current = loadedState;
    }, [loadedState]);

    const payload = loadedState?.key === currentKey ? loadedState.payload : null;
    const loadedStepCount = loadedState?.key === currentKey ? loadedState.loadedStepCount : -1;
    const isInitialLoading = Boolean(active && projectId && runId && !payload && !loadError);
    const isRunning = ["STARTING", "RUNNING", "PAUSING", "RESUMING"].includes(runStatus);
    const hasNewStepsAvailable = Boolean(
        payload && loadedStepCount >= 0 && runStepCount > loadedStepCount
    );

    const stepsSnapshotRef = useRef(runStepCount);
    useEffect(() => {
        stepsSnapshotRef.current = runStepCount;
    }, [runStepCount]);

    const combinedRefreshNonce = refreshNonce + externalRefreshNonce;

    // Lazy fetch only when tab Replay becomes active, run changes, or user clicks manual refresh / sends Whisper
    useEffect(() => {
        if (!active || !projectId || !runId) return;
        const alreadyHaveCurrent = loadedRef.current?.key === currentKey;
        if (alreadyHaveCurrent && combinedRefreshNonce === 0) return;

        const ctrl = new AbortController();
        const snapshotSteps = stepsSnapshotRef.current;

        void urbanSimApi
            .getRunPlayback(projectId, runId, { signal: ctrl.signal })
            .then((res) => {
                if (ctrl.signal.aborted) return;
                setLoadError(null);
                setLoadedState({
                    key: currentKey,
                    payload: res,
                    loadedStepCount: Math.max(snapshotSteps, res.meta.step_count),
                });
                const s = Number(res.meta.start_ms || 0);
                const e = Math.max(s, Number(res.meta.end_ms || s));
                const cur = playheadMsRef.current;
                if (!alreadyHaveCurrent || cur < s || cur > e) {
                    setPlayheadSync(s);
                }
            })
            .catch((err) => {
                if (ctrl.signal.aborted) return;
                setLoadError(err instanceof Error ? err.message : "Không tải được dữ liệu Cinema Replay.");
            });

        return () => ctrl.abort();
    }, [active, projectId, runId, currentKey, combinedRefreshNonce, setPlayheadSync]);

    const index = useMemo(() => (payload ? buildPlaybackIndex(payload) : null), [payload]);
    const minPlayheadMs = index ? index.minPlayheadMs : 0;
    const maxPlayheadMs = index ? index.maxPlayheadMs : 0;

    const clampedPlayheadMs = useMemo(() => {
        if (!payload) return 0;
        if (playheadMs < minPlayheadMs) return minPlayheadMs;
        if (playheadMs > maxPlayheadMs) return maxPlayheadMs;
        return playheadMs;
    }, [payload, playheadMs, minPlayheadMs, maxPlayheadMs]);

    // 30 FPS playback loop (ref-backed playhead + ~32ms frame pacing avoids React 19 nested update cascades)
    useEffect(() => {
        if (!playing || !active || !payload) return;
        const MIN_FRAME_COMMIT_MS = 32;
        let rafId = 0;
        let cancelled = false;
        let lastCommitTs = performance.now();

        const step = (now: number) => {
            if (cancelled) return;
            const elapsed = now - lastCommitTs;
            if (elapsed < MIN_FRAME_COMMIT_MS) {
                rafId = window.requestAnimationFrame(step);
                return;
            }
            const deltaWallMs = Math.min(120, Math.max(4, elapsed));
            lastCommitTs = now;
            const startVal = playheadMsRef.current < minPlayheadMs ? minPlayheadMs : playheadMsRef.current;
            const res = advancePlayhead(payload, startVal, deltaWallMs, speed, pacingMode, skipIdle);
            setPlayheadSync(res.nextMs);
            if (res.reachedEnd) {
                setPlaying(false);
                return;
            }
            rafId = window.requestAnimationFrame(step);
        };

        rafId = window.requestAnimationFrame(step);
        return () => {
            cancelled = true;
            window.cancelAnimationFrame(rafId);
        };
    }, [playing, active, payload, speed, pacingMode, skipIdle, minPlayheadMs, setPlayheadSync]);

    const frame = useMemo(() => {
        if (!payload || !index) return null;
        return evaluatePlaybackFrame(payload, index, clampedPlayheadMs, {
            pacingMode,
            isMobile,
            followAgentId,
        });
    }, [payload, index, clampedPlayheadMs, pacingMode, isMobile, followAgentId]);

    // Auth-safe PiP screenshot URL (only fetch via Blob when WITH_AUTH is true)
    const activePipSrcUrl = frame?.activePipCue?.screenshot_url || null;
    useEffect(() => {
        if (!WITH_AUTH || !activePipSrcUrl) return;
        const ctrl = new AbortController();
        let createdObjUrl: string | null = null;
        void fetchCustom(activePipSrcUrl, { signal: ctrl.signal })
            .then(async (res) => {
                if (!res.ok || ctrl.signal.aborted) return;
                const blob = await res.blob();
                if (ctrl.signal.aborted || blob.size <= 0) return;
                createdObjUrl = URL.createObjectURL(blob);
                setPipAuthBlob({ srcUrl: activePipSrcUrl, objectUrl: createdObjUrl });
            })
            .catch(() => {
                // ignore aborted fetch
            });
        return () => {
            ctrl.abort();
            if (createdObjUrl) {
                URL.revokeObjectURL(createdObjUrl);
            }
        };
    }, [activePipSrcUrl]);

    const resolvedPipImgUrl = useMemo(() => {
        if (!activePipSrcUrl) return null;
        if (!WITH_AUTH) return activePipSrcUrl;
        return pipAuthBlob?.srcUrl === activePipSrcUrl ? pipAuthBlob.objectUrl : null;
    }, [activePipSrcUrl, pipAuthBlob]);

    const togglePlayPause = useCallback(() => {
        if (!payload || payload.ticks.length === 0) return;
        if (playing) {
            setPlaying(false);
            return;
        }
        if (playheadMsRef.current >= maxPlayheadMs - 500) {
            setPlayheadSync(minPlayheadMs);
        }
        setPlaying(true);
    }, [payload, playing, maxPlayheadMs, minPlayheadMs, setPlayheadSync]);

    const jumpTick = useCallback(
        (delta: -1 | 1) => {
            if (!payload || payload.ticks.length === 0) return;
            setPlaying(false);
            const curIdx = Math.max(0, (frame?.metrics.stepIndex || 1) - 1);
            const nextIdx = Math.max(0, Math.min(payload.ticks.length - 1, curIdx + delta));
            setPlayheadSync(payload.ticks[nextIdx].t_ms);
        },
        [payload, frame?.metrics.stepIndex, setPlayheadSync]
    );

    // Scoped keyboard shortcuts (only active when player tab visible & no modal/input focused) (FND-09)
    useEffect(() => {
        if (!active || exportModalOpen) return;
        const onKeyDown = (e: KeyboardEvent) => {
            if (isEditableTarget(e.target)) return;
            if (e.code === "Space") {
                e.preventDefault();
                togglePlayPause();
            } else if (e.code === "ArrowLeft") {
                e.preventDefault();
                jumpTick(-1);
            } else if (e.code === "ArrowRight") {
                e.preventDefault();
                jumpTick(1);
            }
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, [active, exportModalOpen, togglePlayPause, jumpTick]);

    // Cleanup ongoing export on unmount
    useEffect(() => {
        return () => {
            exportAbortRef.current?.abort();
        };
    }, []);

    const mappedZones: UrbanSimZone[] = useMemo(() => {
        if (!payload) return [];
        return (payload.zones || []).map((z) => ({
            id: z.id || z.zone_key,
            project_id: payload.meta.project_id,
            zone_key: z.zone_key,
            name: z.name,
            zone_type: (z.zone_type || "OTHER") as UrbanSimZone["zone_type"],
            description: "",
            ambient_signals: "",
            center_x_pct: z.center_x_pct ?? null,
            center_y_pct: z.center_y_pct ?? null,
            polygon_points: z.polygon_points ?? null,
            fill_color: z.fill_color ?? null,
            sort_order: 0,
            created_at: "",
            updated_at: "",
        }));
    }, [payload]);

    const sampledHotspots = useMemo(() => {
        if (!payload || !payload.hotspots) return [];
        const g1g4Kinds = new Set(["REFLECTION", "SAY_DO_GAP", "DISRUPTION", "WHISPER"]);
        const filtered = payload.hotspots.filter((h) => {
            if (hotspotFilter === "G1_G4") return g1g4Kinds.has(h.kind);
            if (hotspotFilter === "OPS") return !g1g4Kinds.has(h.kind);
            return true;
        });
        if (filtered.length <= 48) return filtered;
        const priority = filtered.filter((h) =>
            h.kind === "WHISPER" || h.kind === "SAY_DO_GAP" || h.kind === "WORLD" || h.kind === "REFLECTION"
        );
        const out = priority.slice(0, 28);
        const seenSeq = new Set(out.map((h) => h.seq));
        const rem = filtered.filter((h) => !seenSeq.has(h.seq));
        const slots = Math.max(0, 48 - out.length);
        if (slots > 0 && rem.length > 0) {
            const step = rem.length / slots;
            for (let i = 0; i < slots; i += 1) {
                const idx = Math.min(rem.length - 1, Math.floor(i * step));
                if (rem[idx] && !seenSeq.has(rem[idx].seq)) {
                    seenSeq.add(rem[idx].seq);
                    out.push(rem[idx]);
                }
            }
        }
        return out.sort((a, b) => a.sim_epoch_ms - b.sim_epoch_ms);
    }, [payload, hotspotFilter]);

    const exportEstimate = useMemo(() => {
        if (!payload) return null;
        return estimateExportDurationSeconds(payload, exportSpeed, exportPacing, exportSkipIdle);
    }, [payload, exportSpeed, exportPacing, exportSkipIdle]);

    const supportedCodec = useMemo(() => pickSupportedVideoMimeType(), []);

    const handleStartExport = async () => {
        if (!payload || exporting) return;
        setExportError(null);
        setTabHiddenWarn(false);
        setExportPct(1);
        setExportStatusText("Đang chuẩn bị trình ghi hình...");
        setExporting(true);

        const ctrl = new AbortController();
        exportAbortRef.current = ctrl;

        try {
            const res = await exportPlaybackVideo({
                data: payload,
                resolution: exportRes,
                speed: exportSpeed,
                pacingMode: exportPacing,
                skipIdle: exportSkipIdle,
                showPip: exportShowPip,
                showCommArcs: exportShowComm,
                showTrails: exportShowTrails,
                showCheckpoints,
                showZoneLabels,
                showAgentNames,
                showBubbles,
                followAgentId: exportFollow ? followAgentId : null,
                inspectedAgentId: activeInspectedAgentId,
                signal: ctrl.signal,
                onProgress: (pct, txt) => {
                    setExportPct(pct);
                    setExportStatusText(txt);
                },
                onVisibilityChange: (hidden) => setTabHiddenWarn(hidden),
            });
            triggerBlobDownload(res.blob, res.filename);
            message.success(`Đã xuất xong Video ${res.filename} (${Math.round(res.durationSec)}s, ${res.frameCount} khung hình).`);
        } catch (err) {
            if (err instanceof DOMException && err.name === "AbortError") {
                message.info("Đã hủy xuất Video và giải phóng bộ nhớ.");
            } else {
                const msg = err instanceof Error ? err.message : "Xuất Video thất bại";
                setExportError(msg);
                message.error(msg);
            }
        } finally {
            exportAbortRef.current = null;
            setExporting(false);
        }
    };

    const handleCancelExport = () => {
        exportAbortRef.current?.abort();
        exportAbortRef.current = null;
        setExporting(false);
        setExportPct(0);
        setExportStatusText("");
    };

    const activeInspectedAgentId = inspectedAgentId ?? followAgentId ?? null;
    const inspectedAgentObj = useMemo(() => {
        if (!frame) return null;
        if (activeInspectedAgentId !== null) {
            const found = frame.positionedAgents.find((p) => p.agent.agent_id === activeInspectedAgentId);
            if (found) return found.agent;
        }
        return frame.followedAgent?.agent || frame.positionedAgents[0]?.agent || null;
    }, [frame, activeInspectedAgentId]);

    if (isInitialLoading) {
        return (
            <div style={{ padding: 48, textAlign: "center" }} data-testid="replay-loading">
                <Spin size="large" />
                <div style={{ marginTop: 12 }}>
                    <Text type="secondary">Đang biên dịch dữ liệu Cinema Replay (t_ms + Polylines + Screenshots)...</Text>
                </div>
            </div>
        );
    }

    if (loadError) {
        return (
            <Alert
                type="error"
                showIcon
                message="Không tải được Cinema Replay"
                description={loadError}
                action={
                    <Button size="small" icon={<ReloadOutlined />} onClick={() => setRefreshNonce((n) => n + 1)}>
                        Thử lại
                    </Button>
                }
            />
        );
    }

    if (!payload || !frame || payload.ticks.length === 0 || payload.meta.step_count === 0) {
        return (
            <Card size="small" data-testid="replay-empty-state">
                <Empty description="Run này chưa có dữ liệu bước mô phỏng (0 tick) để phát lại như Video." />
            </Card>
        );
    }

    const tzOffset = Number(payload.meta.tz_offset_minutes ?? 420);
    const totalSpanMs = Math.max(1, maxPlayheadMs - minPlayheadMs);

    const pipCue = frame.activePipCue;
    const followedAgentMeta =
        followAgentId !== null ? payload.agents.find((a) => a.agent_id === followAgentId) || null : null;

    return (
        <div
            data-testid="run-cinema-replay-player"
            style={{ width: "100%", maxWidth: "100%", overflowX: "clip" }}
        >
            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                {hasNewStepsAvailable && (
                    <Alert
                        type="info"
                        showIcon
                        data-testid="replay-new-steps-banner"
                        message={
                            isRunning
                                ? `Run đang chạy — đã ghi nhận bước mới (${runStepCount}/${payload.meta.total_steps}). Vị trí phát hiện tại vẫn được giữ nguyên.`
                                : `Run đã có bước cập nhật mới (${runStepCount}/${payload.meta.total_steps}).`
                        }
                        action={
                            <Button
                                size="small"
                                type="primary"
                                icon={<ReloadOutlined />}
                                onClick={() => setRefreshNonce((n) => n + 1)}
                            >
                                Nạp bước mới
                            </Button>
                        }
                    />
                )}

                {/* Control Bar */}
                <Card size="small" styles={{ body: { padding: isMobile ? "10px 10px" : "10px 14px" } }}>
                    <Space direction="vertical" size={8} style={{ width: "100%" }}>
                        <Row gutter={[8, 8]} align="middle" justify="space-between">
                            <Col xs={24} xl={15} style={{ minWidth: 0 }}>
                                <Space wrap size={[6, 6]}>
                                    <Button
                                        type="primary"
                                        data-testid="replay-play-pause-btn"
                                        icon={playing ? <PauseOutlined /> : <CaretRightOutlined />}
                                        onClick={togglePlayPause}
                                    >
                                        {playing ? "Tạm dừng" : clampedPlayheadMs >= maxPlayheadMs - 500 ? "Phát lại" : "Phát"}
                                    </Button>
                                    <Tooltip title="Lùi 1 Tick (Phím mũi tên Trái)">
                                        <Button
                                            data-testid="replay-prev-tick-btn"
                                            icon={<FastBackwardOutlined />}
                                            onClick={() => jumpTick(-1)}
                                        />
                                    </Tooltip>
                                    <Tooltip title="Tiến 1 Tick (Phím mũi tên Phải)">
                                        <Button
                                            data-testid="replay-next-tick-btn"
                                            icon={<FastForwardOutlined />}
                                            onClick={() => jumpTick(1)}
                                        />
                                    </Tooltip>
                                    <Select
                                        size="middle"
                                        aria-label="Tốc độ phát lại"
                                        data-testid="replay-speed-select"
                                        value={speed}
                                        style={{ width: 92 }}
                                        onChange={(v) => setSpeed(Number(v))}
                                        options={REPLAY_SPEED_OPTIONS.map((sp) => ({
                                            value: sp,
                                            label: `${sp}x`,
                                        }))}
                                    />
                                    <Segmented
                                        size="middle"
                                        data-testid="replay-pacing-toggle"
                                        value={pacingMode}
                                        onChange={(v) => setPacingMode(v as ReplayPacingMode)}
                                        options={[
                                            { label: "Nhịp điện ảnh", value: "paced" },
                                            { label: "1:1 Sim-Time", value: "raw" },
                                        ]}
                                    />
                                    <Space size={4}>
                                        <Switch
                                            size="small"
                                            data-testid="replay-skip-idle-switch"
                                            checked={skipIdle}
                                            onChange={setSkipIdle}
                                        />
                                        <Text style={{ fontSize: 12 }}>Bỏ qua khoảng lặng</Text>
                                    </Space>
                                </Space>
                            </Col>

                            <Col
                                xs={24}
                                xl={9}
                                style={{
                                    display: "flex",
                                    justifyContent: isMobile ? "flex-start" : "flex-end",
                                    minWidth: 0,
                                }}
                            >
                                <Space wrap size={[6, 6]}>
                                    <Select
                                        size="middle"
                                        allowClear
                                        placeholder="Theo chân Persona (Tất cả)"
                                        data-testid="replay-follow-select"
                                        value={followAgentId ?? undefined}
                                        style={{ width: isMobile ? 210 : 230, maxWidth: "100%" }}
                                        onChange={(val) => {
                                            const next = val ?? null;
                                            setFollowAgentId(next);
                                            if (next !== null) setInspectedAgentId(next);
                                        }}
                                        options={payload.agents.map((ag) => ({
                                            value: ag.agent_id,
                                            label: `#${ag.agent_id} ${ag.full_name}`,
                                        }))}
                                    />
                                    {followedAgentMeta && (
                                        <Tooltip title="Mở Hành trình & Tư duy Persona này">
                                            <Button
                                                icon={<HistoryOutlined />}
                                                onClick={() => onOpenAgentTimeline(followedAgentMeta.agent_id)}
                                            >
                                                {!isMobile && "Hành trình"}
                                            </Button>
                                        </Tooltip>
                                    )}
                                    <Button
                                        type="default"
                                        data-testid="replay-open-export-btn"
                                        icon={<VideoCameraOutlined />}
                                        onClick={() => {
                                            setPlaying(false);
                                            setExportError(null);
                                            const spanMin = totalSpanMs / 60_000;
                                            const suggestedSpeed =
                                                spanMin <= 35 ? 1 : spanMin <= 90 ? 3 : spanMin <= 240 ? 10 : 15;
                                            setExportSpeed(suggestedSpeed);
                                            setExportModalOpen(true);
                                        }}
                                    >
                                        {isMobile ? "Xuất Video" : "Xuất Video (.webm/.mp4)"}
                                    </Button>
                                </Space>
                            </Col>
                        </Row>

                        {/* HUD + Layer Toggles */}
                        <Row gutter={[8, 6]} align="middle" justify="space-between">
                            <Col xs={24} lg={14}>
                                <Space wrap size={[6, 4]}>
                                    <Tag
                                        data-testid="replay-clock-display"
                                        icon={frame.clock.isDaytime ? <SunOutlined /> : <MoonOutlined />}
                                        color={frame.clock.isDaytime ? "gold" : "geekblue"}
                                        style={{ fontSize: 13, fontWeight: 700, padding: "2px 10px", marginInlineEnd: 0 }}
                                    >
                                        {frame.clock.timeWithSeconds} · {frame.clock.date}
                                    </Tag>
                                    <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                                        Bước {frame.metrics.stepIndex}/{frame.metrics.totalTicks}
                                    </Tag>
                                    <Tag style={{ marginInlineEnd: 0 }}>
                                        Di chuyển: {frame.metrics.movingCount}
                                    </Tag>
                                    <Tag color="purple" style={{ marginInlineEnd: 0 }}>
                                        COMM: {frame.metrics.commCount}
                                    </Tag>
                                    <Tag color="cyan" style={{ marginInlineEnd: 0 }}>
                                        Web: {frame.metrics.webCount} · Atlas: {frame.metrics.atlasCount}
                                    </Tag>
                                    {frame.activeWorldEvents.length > 0 && (
                                        <Tag color="red" icon={<FireOutlined />} style={{ marginInlineEnd: 0 }}>
                                            {frame.activeWorldEvents[0].name}
                                        </Tag>
                                    )}
                                </Space>
                            </Col>
                            <Col
                                xs={24}
                                lg={10}
                                style={{
                                    display: "flex",
                                    justifyContent: isMobile ? "flex-start" : "flex-end",
                                }}
                            >
                                <Space wrap size={[10, 4]}>
                                    <Space size={4}>
                                        <Switch size="small" checked={showCommArcs} onChange={setShowCommArcs} />
                                        <Text style={{ fontSize: 12 }}>Tia COMM</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showTrails} onChange={setShowTrails} />
                                        <Text style={{ fontSize: 12 }}>Quỹ đạo</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showCheckpoints} onChange={setShowCheckpoints} />
                                        <Text style={{ fontSize: 12 }}>Chốt</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showZoneLabels} onChange={setShowZoneLabels} />
                                        <Text style={{ fontSize: 12 }}>Nhãn Khu vực</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showAgentNames} onChange={setShowAgentNames} />
                                        <Text style={{ fontSize: 12 }}>Tên Agent</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showBubbles} onChange={setShowBubbles} />
                                        <Text style={{ fontSize: 12 }}>Bong bóng</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showAmbience} onChange={setShowAmbience} />
                                        <Text style={{ fontSize: 12 }}>Ngày/Đêm</Text>
                                    </Space>
                                    <Space size={4}>
                                        <Switch size="small" checked={showPip} onChange={setShowPip} />
                                        <Text style={{ fontSize: 12 }}>X-Quang &amp; PiP</Text>
                                    </Space>
                                </Space>
                            </Col>
                        </Row>

                        {/* Scrubber Slider & Event Markers */}
                        <div data-testid="replay-scrubber" style={{ padding: "0 4px" }}>
                            <ReplayTimelineScrubber
                                min={minPlayheadMs}
                                max={Math.max(minPlayheadMs + 1, maxPlayheadMs)}
                                value={clampedPlayheadMs}
                                playing={playing}
                                tzOffset={tzOffset}
                                onSeek={(nextMs) => {
                                    setPlaying(false);
                                    setPlayheadSync(nextMs);
                                }}
                            />
                            <div
                                style={{
                                    position: "relative",
                                    height: 16,
                                    background: "#f1f5f9",
                                    borderRadius: 6,
                                    marginTop: 2,
                                }}
                            >
                                {sampledHotspots.map((hs) => {
                                    const targetMs = pacingMode === "paced" ? hs.paced_epoch_ms : hs.sim_epoch_ms;
                                    const leftPct = Math.max(
                                        1,
                                        Math.min(99, ((targetMs - minPlayheadMs) / totalSpanMs) * 100)
                                    );
                                    const col = HOTSPOT_COLOR[hs.kind] || "#64748b";
                                    const tStr = formatReplayClock(targetMs, tzOffset).time;
                                    return (
                                        <Tooltip key={`hs-${hs.seq}`} title={`${tStr} · ${hs.kind}: ${hs.label}`}>
                                            <button
                                                type="button"
                                                data-testid="replay-hotspot-marker"
                                                aria-label={`${hs.kind} ${tStr}: ${hs.label}`}
                                                onClick={() => {
                                                    setPlaying(false);
                                                    setPlayheadSync(targetMs);
                                                    if (hs.agent_id !== null && hs.agent_id !== undefined) {
                                                        setInspectedAgentId(hs.agent_id);
                                                    }
                                                }}
                                                style={{
                                                    position: "absolute",
                                                    left: `${leftPct}%`,
                                                    top: 3,
                                                    width: 10,
                                                    height: 10,
                                                    transform: "translateX(-50%)",
                                                    borderRadius: "50%",
                                                    background: col,
                                                    border: "1.5px solid #ffffff",
                                                    cursor: "pointer",
                                                    padding: 0,
                                                }}
                                            />
                                        </Tooltip>
                                    );
                                })}
                            </div>
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    flexWrap: "wrap",
                                    gap: 6,
                                    fontSize: 11,
                                    color: "#64748b",
                                    marginTop: 4,
                                }}
                            >
                                <span>{formatReplayClock(minPlayheadMs, tzOffset).time}</span>
                                <Space wrap size={[6, 4]}>
                                    <Segmented
                                        size="small"
                                        data-testid="replay-hotspot-filter"
                                        value={hotspotFilter}
                                        onChange={(v) => setHotspotFilter(v as "ALL" | "G1_G4" | "OPS")}
                                        options={[
                                            { label: "Tất cả mốc", value: "ALL" },
                                            { label: "Khoa học G1–G4", value: "G1_G4" },
                                            { label: "Vận hành", value: "OPS" },
                                        ]}
                                    />
                                    {HOTSPOT_LEGEND.map((item) => (
                                        <span
                                            key={item.kind}
                                            style={{ display: "inline-flex", alignItems: "center", gap: 3, fontSize: 10.5 }}
                                        >
                                            <span
                                                style={{
                                                    width: 7,
                                                    height: 7,
                                                    borderRadius: "50%",
                                                    background: item.color,
                                                    display: "inline-block",
                                                }}
                                            />
                                            {item.label}
                                        </span>
                                    ))}
                                </Space>
                                <span>
                                    {payload.meta.stats.total_events_count} sự kiện · {payload.meta.stats.total_movements} lượt di chuyển · {payload.meta.stats.total_screenshots} ảnh Web
                                </span>
                                <span>{formatReplayClock(maxPlayheadMs, tzOffset).time}</span>
                            </div>
                        </div>
                    </Space>
                </Card>

                {/* Main Map + Side / Docked X-Ray Mind Inspector Panel (390px Mobile stacks cleanly below Map) */}
                <Row gutter={[12, 12]} align="stretch">
                    <Col xs={24} lg={showPip ? 15 : 24} style={{ minWidth: 0 }}>
                        <div
                            data-testid="replay-map-container"
                            style={{
                                width: "100%",
                                maxWidth: "100%",
                                position: isDesktopDocked ? "sticky" : "relative",
                                top: isDesktopDocked ? 12 : undefined,
                                alignSelf: "flex-start",
                            }}
                        >
                            <DigitalUrbanMapCanvas
                                mode="live"
                                replayMode
                                hideToolbar
                                hideRecentMovements
                                projectId={projectId}
                                runId={runId}
                                zones={mappedZones}
                                checkpoints={payload.checkpoints}
                                digitalMap={{
                                    has_digital_map: payload.map.has_digital_map,
                                    map_prompt: "",
                                    map_aspect_ratio: payload.map.map_aspect_ratio,
                                    map_width_m: payload.map.map_width_m,
                                    map_image_version: 1,
                                    has_map_image: payload.map.has_map_image,
                                    image_url: payload.map.image_url,
                                }}
                                hasZoneMapImage={payload.map.has_map_image}
                                hasDigitalMap={payload.map.has_digital_map}
                                replayPositionedAgents={frame.positionedAgents}
                                replayCommArcs={frame.activeCommArcs}
                                replayEventBadges={frame.activeEventBadges}
                                followAgentId={followAgentId}
                                selectedAgentId={activeInspectedAgentId}
                                simClockHour={frame.clock.hour}
                                scientificTruth={payload.meta.scientific_truth}
                                showCommArcs={showCommArcs}
                                showTrailsOverride={showTrails}
                                showCheckpointsOverride={showCheckpoints}
                                showZoneLabelsOverride={showZoneLabels}
                                showAgentNamesOverride={showAgentNames}
                                showBubblesOverride={showBubbles}
                                showAmbienceOverride={showAmbience}
                                speechBubbles={frame.activeSpeechBubbles}
                                thoughtBubbles={frame.activeThoughtBubbles}
                                worldEvents={frame.worldEvents}
                                onSelectAgent={(aid) => setInspectedAgentId(aid)}
                                onQuickWhisperAgent={onQuickWhisperAgent}
                                onOpenAgentTimeline={onOpenAgentTimeline}
                            />
                        </div>
                    </Col>

                    {showPip && (
                        <Col xs={24} lg={9} style={{ minWidth: 0 }}>
                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                <DockedMindXRayPanel
                                    projectId={projectId}
                                    runId={runId}
                                    mode="replay"
                                    agent={inspectedAgentObj}
                                    allAgents={frame.positionedAgents.map((p) => p.agent)}
                                    currentStepIndex={frame.metrics.stepIndex}
                                    currentClockLabel={frame.clock.timeWithSeconds}
                                    pipCue={pipCue}
                                    pipImgUrl={resolvedPipImgUrl}
                                    webAppEnabled={payload.meta.web_app_enabled}
                                    webAppName={payload.meta.web_app_name}
                                    onSelectAgent={(aid) => setInspectedAgentId(aid)}
                                    onQuickWhisper={onQuickWhisperAgent}
                                    onOpenFullTimeline={onOpenAgentTimeline}
                                    onOpenLightbox={onOpenLightbox}
                                    scrollBodyMaxHeight={
                                        isDesktopDocked ? "clamp(340px, calc(100vh - 350px), 470px)" : undefined
                                    }
                                />

                                {/* Live Ticker at Playhead */}
                                <Card
                                    size="small"
                                    data-testid="replay-live-ticker"
                                    title={
                                        <Space size={6}>
                                            <EyeOutlined />
                                            <span>Diễn biến tại mốc ({frame.recentCues.length})</span>
                                        </Space>
                                    }
                                >
                                    {frame.recentCues.length === 0 ? (
                                        <Text type="secondary" style={{ fontSize: 12 }}>
                                            Chưa có sự kiện nào trước mốc hiện tại.
                                        </Text>
                                    ) : (
                                        <div style={{ maxHeight: 260, overflowY: "auto", overscrollBehavior: "contain" }}>
                                            {frame.recentCues.map((c) => (
                                                <div
                                                    key={`ticker-${c.seq}`}
                                                    style={{
                                                        padding: "5px 0",
                                                        borderBottom: "1px dashed #e2e8f0",
                                                        fontSize: 12,
                                                    }}
                                                >
                                                    <Space wrap size={4}>
                                                        <Tag
                                                            color={STREAM_BADGE_COLOR[c.stream] || "default"}
                                                            style={{ marginInlineEnd: 0, fontSize: 10 }}
                                                        >
                                                            {c.stream}
                                                        </Tag>
                                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                                            {formatReplayClock(getCueEpochMs(c, pacingMode), tzOffset).time}
                                                        </Text>
                                                        <Text
                                                            strong
                                                            style={{
                                                                fontSize: 12,
                                                                cursor: c.agent_id !== null ? "pointer" : "default",
                                                                color: c.agent_id !== null ? "#1d4ed8" : "#0f172a",
                                                            }}
                                                            onClick={() => {
                                                                if (c.agent_id !== null) onOpenAgentTimeline(c.agent_id);
                                                            }}
                                                        >
                                                            {c.agent_name}
                                                        </Text>
                                                    </Space>
                                                    <div style={{ color: "#334155", marginTop: 2 }}>{c.summary}</div>
                                                </div>
                                            ))}
                                        </div>
                                    )}
                                </Card>
                            </Space>
                        </Col>
                    )}
                </Row>
            </Space>

            {/* Export Video Modal */}
            <Modal
                title={
                    <Space>
                        <VideoCameraOutlined />
                        <span>Xuất Video Trình chiếu (.webm / .mp4)</span>
                    </Space>
                }
                open={exportModalOpen}
                onCancel={() => {
                    if (exporting) {
                        handleCancelExport();
                    }
                    setExportModalOpen(false);
                }}
                footer={null}
                destroyOnHidden
                width={isMobile ? "96%" : 540}
                data-testid="replay-export-modal"
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    {!supportedCodec && (
                        <Alert
                            type="error"
                            showIcon
                            message="Trình duyệt không hỗ trợ Canvas captureStream / MediaRecorder"
                            description="Vui lòng dùng Chrome, Edge hoặc Firefox bản mới trên máy tính để xuất Video."
                        />
                    )}
                    {supportedCodec && (
                        <Alert
                            type="info"
                            showIcon
                            message={`Bộ mã hóa trình duyệt sẵn sàng (${supportedCodec.mimeType} -> .${supportedCodec.extension})`}
                            description="Video được dựng trực tiếp trên trình duyệt (Canvas2D + MediaRecorder, origin-clean), không cần cài FFmpeg trên máy chủ."
                        />
                    )}

                    <Row gutter={[12, 12]}>
                        <Col xs={24} sm={12}>
                            <Text strong style={{ display: "block", marginBottom: 4 }}>Độ phân giải:</Text>
                            <Segmented
                                block
                                value={exportRes}
                                disabled={exporting}
                                onChange={(v) => setExportRes(v as ExportResolution)}
                                options={[
                                    { label: "720p (1280×720)", value: "720p" },
                                    { label: "1080p (1920×1080)", value: "1080p" },
                                ]}
                            />
                        </Col>
                        <Col xs={24} sm={12}>
                            <Text strong style={{ display: "block", marginBottom: 4 }}>Tốc độ nén Video:</Text>
                            <Select
                                data-testid="replay-export-speed-select"
                                value={exportSpeed}
                                disabled={exporting}
                                style={{ width: "100%" }}
                                onChange={(v) => setExportSpeed(Number(v))}
                                options={EXPORT_SPEED_OPTIONS.map((sp) => ({
                                    value: sp,
                                    label:
                                        sp < 1
                                            ? `${sp}x (${Math.round(sp * 60)} giây mô phỏng / giây)`
                                            : `${sp}x (${sp} phút mô phỏng / giây)`,
                                }))}
                            />
                        </Col>
                        <Col xs={24} sm={12}>
                            <Text strong style={{ display: "block", marginBottom: 4 }}>Chế độ nhịp:</Text>
                            <Segmented
                                block
                                value={exportPacing}
                                disabled={exporting}
                                onChange={(v) => setExportPacing(v as ReplayPacingMode)}
                                options={[
                                    { label: "Nhịp điện ảnh", value: "paced" },
                                    { label: "1:1 Sim-Time", value: "raw" },
                                ]}
                            />
                        </Col>
                        <Col xs={24} sm={12} style={{ display: "flex", alignItems: "flex-end" }}>
                            <Space>
                                <Switch checked={exportSkipIdle} disabled={exporting} onChange={setExportSkipIdle} />
                                <Text>Bỏ qua khoảng lặng</Text>
                            </Space>
                        </Col>
                    </Row>

                    <Card size="small" styles={{ body: { padding: "8px 12px" } }}>
                        <Space wrap size={[14, 8]}>
                            <Space size={4}>
                                <Switch size="small" checked={exportShowPip} disabled={exporting} onChange={setExportShowPip} />
                                <Text style={{ fontSize: 12 }}>PiP Web App</Text>
                            </Space>
                            <Space size={4}>
                                <Switch size="small" checked={exportShowComm} disabled={exporting} onChange={setExportShowComm} />
                                <Text style={{ fontSize: 12 }}>Tia COMM</Text>
                            </Space>
                            <Space size={4}>
                                <Switch size="small" checked={exportShowTrails} disabled={exporting} onChange={setExportShowTrails} />
                                <Text style={{ fontSize: 12 }}>Quỹ đạo</Text>
                            </Space>
                            <Space size={4}>
                                <Switch
                                    size="small"
                                    checked={exportFollow}
                                    disabled={exporting || followAgentId === null}
                                    onChange={setExportFollow}
                                />
                                <Text style={{ fontSize: 12 }}>
                                    {followAgentId !== null ? `Theo chân #${followAgentId}` : "Theo chân Persona"}
                                </Text>
                            </Space>
                        </Space>
                    </Card>

                    {exportEstimate && (
                        <Alert
                            type={exportEstimate.exceedsMax ? "error" : exportEstimate.exceedsWarn ? "warning" : "success"}
                            showIcon
                            message={`Thời lượng Video ước tính: ~${Math.round(exportEstimate.estimatedSeconds)} giây`}
                            description={
                                exportEstimate.exceedsMax
                                    ? `Vượt trần an toàn 300s tránh tràn RAM. Hãy chọn tốc độ >= ${exportEstimate.recommendedMinSpeed}x.`
                                    : exportEstimate.exceedsWarn
                                      ? "Video > 3 phút: giữ tab trình duyệt mở trong lúc xuất để đảm bảo nhịp khung hình ổn định."
                                      : "Sẵn sàng xuất ở 30 FPS. Hệ thống tự gắn nhãn thời gian & nhật ký trực tiếp."
                            }
                        />
                    )}

                    {tabHiddenWarn && exporting && (
                        <Alert
                            type="warning"
                            showIcon
                            message="Tab đang ở chế độ nền — trình duyệt có thể giảm tốc độ ghi hình. Vui lòng giữ tab hiển thị để Video đạt chất lượng tốt nhất."
                        />
                    )}

                    {exportError && <Alert type="error" showIcon message={exportError} />}

                    {exporting && (
                        <div>
                            <Progress percent={exportPct} status="active" />
                            <Text type="secondary" style={{ fontSize: 12 }}>{exportStatusText}</Text>
                        </div>
                    )}

                    <Space style={{ width: "100%", justifyContent: "flex-end" }}>
                        {exporting ? (
                            <Button
                                danger
                                data-testid="replay-export-cancel-btn"
                                icon={<StopOutlined />}
                                onClick={handleCancelExport}
                            >
                                Hủy xuất
                            </Button>
                        ) : (
                            <Button onClick={() => setExportModalOpen(false)}>Đóng</Button>
                        )}
                        <Button
                            type="primary"
                            data-testid="replay-export-start-btn"
                            icon={supportedCodec ? <DownloadOutlined /> : <ApiOutlined />}
                            loading={exporting}
                            disabled={!supportedCodec || Boolean(exportEstimate?.exceedsMax)}
                            onClick={() => void handleStartExport()}
                        >
                            Bắt đầu Xuất
                        </Button>
                    </Space>
                </Space>
            </Modal>
        </div>
    );
};
