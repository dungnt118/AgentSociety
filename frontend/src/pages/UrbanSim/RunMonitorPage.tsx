import {
    ApiOutlined,
    ArrowLeftOutlined,
    CaretRightOutlined,
    ClockCircleOutlined,
    CommentOutlined,
    DollarOutlined,
    ExperimentOutlined,
    FileMarkdownOutlined,
    FileTextOutlined,
    FireOutlined,
    GlobalOutlined,
    HistoryOutlined,
    LikeOutlined,
    DislikeOutlined,
    MoonOutlined,
    PauseOutlined,
    PictureOutlined,
    ReloadOutlined,
    SafetyCertificateOutlined,
    SortAscendingOutlined,
    SortDescendingOutlined,
    SunOutlined,
    TeamOutlined,
    ThunderboltOutlined,
    VideoCameraOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Descriptions,
    Drawer,
    Empty,
    Grid,
    Input,
    InputNumber,
    Modal,
    Progress,
    Row,
    Segmented,
    Select,
    Space,
    Spin,
    Switch,
    Table,
    Tabs,
    Tag,
    Tooltip,
    Typography,
    message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { formatAtlasText } from "../../components/markdownHelpers";
import { MarkdownWithMermaid } from "../../components/MarkdownWithMermaid";
import {
    AgentStatusRow,
    getScreenshotUrl,
    ModelCostBreakdown,
    urbanSimApi,
    UrbanEventItem,
    UrbanIncident,
    UrbanSimEventTemplate,
    UrbanSimRunState,
    WhisperRecordItem,
} from "../../services/urbanSimApi";
import { CompetencyEvaluationTab } from "./components/CompetencyEvaluationTab";
import { DockedMindXRayPanel, SocietyXRayItem } from "./components/DockedMindXRayPanel";
import { PersonaTimelineDrawer } from "./components/PersonaTimelineDrawer";
import { RunCinemaReplayPlayer } from "./components/RunCinemaReplayPlayer";
import { RunResearchDashboardsTab } from "./components/RunResearchDashboardsTab";
import { RunScientificAuditTab } from "./components/RunScientificAuditTab";
import { UrbanZoneMap } from "./components/UrbanZoneMap";
import type { CanvasSpeechBubble, ReplayCommArc } from "./utils/playbackEngine";
import { sanitizeStageBubbleText } from "./utils/urbanWorldScene";

const { Title, Text, Paragraph } = Typography;

const STATUS_TAG_COLORS: Record<string, string> = {
    STARTING: "processing",
    RUNNING: "processing",
    PAUSING: "warning",
    PAUSED: "orange",
    RESUMING: "processing",
    COMPLETED: "success",
    COMPLETED_WITH_ERRORS: "gold",
    FAILED: "error",
};

interface ModelRowItem extends ModelCostBreakdown {
    model: string;
}

interface ParsedSimClock {
    epochMs: number;
    offsetMinutes: number;
    hour: number;
    time: string;
    timeWithSeconds: string;
    date: string;
    shortDate: string;
    full: string;
    fullWithSeconds: string;
}

function formatEpochPreservingOffset(epochMs: number, offsetMinutes: number): ParsedSimClock {
    const d = new Date(epochMs + offsetMinutes * 60_000);
    const hourNum = d.getUTCHours();
    const hh = String(hourNum).padStart(2, "0");
    const mm = String(d.getUTCMinutes()).padStart(2, "0");
    const ss = String(d.getUTCSeconds()).padStart(2, "0");
    const dd = String(d.getUTCDate()).padStart(2, "0");
    const mo = String(d.getUTCMonth() + 1).padStart(2, "0");
    const yyyy = d.getUTCFullYear();
    return {
        epochMs,
        offsetMinutes,
        hour: hourNum,
        time: `${hh}:${mm}`,
        timeWithSeconds: `${hh}:${mm}:${ss}`,
        date: `${dd}/${mo}/${yyyy}`,
        shortDate: `${dd}/${mo}`,
        full: `${hh}:${mm} · ${dd}/${mo}/${yyyy}`,
        fullWithSeconds: `${hh}:${mm}:${ss} · ${dd}/${mo}/${yyyy}`,
    };
}

function parseIsoPreservingTz(iso?: string | null): ParsedSimClock | null {
    if (!iso) return null;
    const raw = String(iso).trim();
    const epochMs = Date.parse(raw);
    if (Number.isNaN(epochMs)) return null;

    let offsetMinutes = -new Date(epochMs).getTimezoneOffset();
    const tzMatch = raw.match(/(Z|[+-]\d{2}:?\d{2})$/i);
    if (tzMatch) {
        const tz = tzMatch[1];
        if (tz.toUpperCase() === "Z") {
            offsetMinutes = 0;
        } else {
            const sign = tz[0] === "-" ? -1 : 1;
            const digits = tz.slice(1).replace(":", "");
            const hh = Number(digits.slice(0, 2));
            const mm = Number(digits.slice(2, 4));
            if (Number.isFinite(hh) && Number.isFinite(mm)) {
                offsetMinutes = sign * (hh * 60 + mm);
            }
        }
    }

    return formatEpochPreservingOffset(epochMs, offsetMinutes);
}

function computeInterpolatedSimState(
    runState: UrbanSimRunState,
    nowWallMs: number
): { epochMs: number; subTickFrac: number } | null {
    const sc = runState.sim_clock;
    const rawSim = sc?.current_sim_time || runState.run.current_sim_time;
    if (!rawSim) return null;
    const baseMs = Date.parse(rawSim);
    if (Number.isNaN(baseMs)) return null;

    if (!["RUNNING", "STARTING"].includes(runState.run.status)) {
        return { epochMs: baseMs, subTickFrac: 0 };
    }

    const tickMs = Math.max(1000, Number(sc?.tick_seconds || 900) * 1000);
    const tickStartedMs = Date.parse(sc?.tick_started_at || runState.run.started_at || "");
    const estWallMs = Math.max(15_000, Number(sc?.estimated_tick_wall_seconds || 60) * 1000);
    const elapsedWall = Number.isFinite(tickStartedMs) ? Math.max(0, nowWallMs - tickStartedMs) : 0;
    const timeFrac = elapsedWall / estWallMs;
    const activeTotal = Number(sc?.active_agent_count ?? runState.run.active_agent_count ?? 0);
    const completedAgents = Number(sc?.agents_completed_in_tick ?? 0);
    const agentFrac = activeTotal > 0 ? (completedAgents / activeTotal) * 0.9 : 0;
    const rawFrac = Math.max(agentFrac, timeFrac);
    const smoothFrac =
        rawFrac <= 0.85 ? rawFrac : 0.85 + 0.1 * (1 - Math.exp(-(rawFrac - 0.85) * 2.0));
    const subTickFrac = Math.min(0.95, Math.max(0, smoothFrac));
    return {
        epochMs: baseMs + Math.round(subTickFrac * tickMs),
        subTickFrac,
    };
}

function formatTickShort(seconds?: number | null): string {
    if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return "";
    const sec = Math.round(seconds);
    if (sec % 3600 === 0) return `+${sec / 3600} giờ/bước`;
    if (sec >= 60 && sec % 60 === 0) return `+${sec / 60} phút/bước`;
    return `+${sec} giây/bước`;
}

function formatEventSimTime(iso?: string | null): string {
    const parsed = parseIsoPreservingTz(iso);
    if (!parsed) return iso ? String(iso) : "";
    return `${parsed.time} · ${parsed.shortDate}`;
}

function getAgentTotalActions(row: AgentStatusRow): number {
    if (typeof row.total_actions_count === "number") return row.total_actions_count;
    return (
        (row.web_actions_count || 0) +
        (row.atlas_asks_count || 0) +
        (row.comm_actions_count || 0) +
        (row.incident_actions_count || 0)
    );
}

function getAgentLearningScore(row: AgentStatusRow): number {
    return (row.episodes_count || 0) + (row.todos_total || 0) + (row.notes_count || 0);
}

const STREAM_TAG_COLORS: Record<string, string> = {
    WEB: "blue",
    ATLAS: "cyan",
    COMM: "purple",
    INCIDENT: "volcano",
    CHANNEL: "geekblue",
    WORLD: "red",
    SOCIAL: "magenta",
    HUMAN: "green",
    SYSTEM: "gold",
};

interface DayNightVisualTheme {
    cardBackground: string;
    cardBorder: string;
    primaryText: string;
    secondaryText: string;
    pillBackground: string;
    pillText: string;
    pillBorder: string;
    progressStroke: string;
    progressTrail: string;
}

function getDayNightVisualTheme(
    isDaytime: boolean,
    timeBand?: string | null
): DayNightVisualTheme {
    if (!isDaytime) {
        return {
            cardBackground: "linear-gradient(135deg, #0f172a 0%, #1e1b4b 55%, #312e81 100%)",
            cardBorder: "1px solid #4338ca",
            primaryText: "#f8fafc",
            secondaryText: "#cbd5e1",
            pillBackground: "linear-gradient(90deg, #1e1b4b 0%, #3730a3 100%)",
            pillText: "#eef2ff",
            pillBorder: "1px solid #6366f1",
            progressStroke: "#a5b4fc",
            progressTrail: "rgba(255, 255, 255, 0.2)",
        };
    }
    if (timeBand === "EVENING_RUSH") {
        // Chiều tối / Hoàng hôn (17:00 - 17:59)
        return {
            cardBackground: "linear-gradient(135deg, #fff1f2 0%, #fed7aa 55%, #fdba74 100%)",
            cardBorder: "1px solid #fb923c",
            primaryText: "#7c2d12",
            secondaryText: "#9a3412",
            pillBackground: "linear-gradient(90deg, #f97316 0%, #fb923c 100%)",
            pillText: "#ffffff",
            pillBorder: "1px solid #ea580c",
            progressStroke: "#ea580c",
            progressTrail: "rgba(124, 45, 18, 0.14)",
        };
    }
    if (timeBand === "NOON_REST" || timeBand === "AFTERNOON_OPS") {
        // Trưa / Chiều nắng ấm + trời xanh dịu
        return {
            cardBackground: "linear-gradient(135deg, #fffbeb 0%, #fef3c7 52%, #e0f2fe 100%)",
            cardBorder: "1px solid #f59e0b",
            primaryText: "#78350f",
            secondaryText: "#92400e",
            pillBackground: "linear-gradient(90deg, #f59e0b 0%, #fbbf24 100%)",
            pillText: "#451a03",
            pillBorder: "1px solid #d97706",
            progressStroke: "#d97706",
            progressTrail: "rgba(120, 53, 15, 0.14)",
        };
    }
    // Buổi sáng
    return {
        cardBackground: "linear-gradient(135deg, #fefce8 0%, #fef3c7 55%, #fde68a 100%)",
        cardBorder: "1px solid #f59e0b",
        primaryText: "#78350f",
        secondaryText: "#92400e",
        pillBackground: "linear-gradient(90deg, #fbbf24 0%, #f59e0b 100%)",
        pillText: "#451a03",
        pillBorder: "1px solid #d97706",
        progressStroke: "#d97706",
        progressTrail: "rgba(120, 53, 15, 0.14)",
    };
}

const ALLOWED_MONITOR_TABS = new Set([
    "overview",
    "replay",
    "web",
    "atlas",
    "comm",
    "social",
    "world",
    "competency",
    "scientific_audit",
    "research_dashboards",
]);

export default function RunMonitorPage() {
    const { projectId = "", runId = "" } = useParams();
    const navigate = useNavigate();
    const [searchParams, setSearchParams] = useSearchParams();
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;
    const isDesktopDocked = Boolean(screens.lg);

    const [loading, setLoading] = useState(true);
    const [runState, setRunState] = useState<UrbanSimRunState | null>(null);
    const [events, setEvents] = useState<UrbanEventItem[]>([]);
    const [agentFilter, setAgentFilter] = useState<number | "ALL">("ALL");
    const tabParam = searchParams.get("tab") || "";
    const activeTab = ALLOWED_MONITOR_TABS.has(tabParam) ? tabParam : "overview";
    const setActiveTab = useCallback(
        (nextTab: string) => {
            const valid = ALLOWED_MONITOR_TABS.has(nextTab) ? nextTab : "overview";
            setSearchParams(
                (prev) => {
                    const next = new URLSearchParams(prev);
                    if (valid === "overview") next.delete("tab");
                    else next.set("tab", valid);
                    return next;
                },
                { replace: true }
            );
        },
        [setSearchParams]
    );
    const [timelineAgentId, setTimelineAgentId] = useState<number | null>(null);
    const [costDrawerOpen, setCostDrawerOpen] = useState(false);
    const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);
    const [lightboxCaption, setLightboxCaption] = useState<string>("");
    const [actionBusy, setActionBusy] = useState(false);
    const [feedbackSent, setFeedbackSent] = useState<Record<string, "LIKE" | "DISLIKE">>({});
    const [exportingFormat, setExportingFormat] = useState<"markdown" | "json" | null>(null);
    const [exportFilteredOnly, setExportFilteredOnly] = useState(false);
    const [externalStreamFilter, setExternalStreamFilter] = useState<"ALL" | "CHANNEL" | "ATLAS">("ALL");
    const [agentTableGroupFilter, setAgentTableGroupFilter] = useState<
        "ALL" | "BQL" | "RESIDENT" | "ACTIVE"
    >("ALL");
    const [agentSortMode, setAgentSortMode] = useState<"ACTIVITY" | "ID">("ACTIVITY");
    const [liveClockOverride, setLiveClockOverride] = useState<{
        runId: string;
        epochMs: number;
        visualEpochMs: number;
        subTickFrac: number;
    } | null>(null);
    const [injectDrawerOpen, setInjectDrawerOpen] = useState(false);
    const [eventTemplates, setEventTemplates] = useState<UrbanSimEventTemplate[]>([]);
    const [injectTemplateKey, setInjectTemplateKey] = useState<string>("flood_basement_b1");
    const [injectTier, setInjectTier] = useState<"zone" | "point_asset" | "agent_group" | "domino">("zone");
    const [injectZones, setInjectZones] = useState<string[]>([]);
    const [injectCheckpoints, setInjectCheckpoints] = useState<string[]>([]);
    const [injectAssetCode, setInjectAssetCode] = useState<string | undefined>(undefined);
    const [injectX, setInjectX] = useState<number>(50);
    const [injectY, setInjectY] = useState<number>(50);
    const [injectFloor, setInjectFloor] = useState<number>(0);
    const [injectTargetAgents, setInjectTargetAgents] = useState<number[]>([]);
    const [injectWhisperThought, setInjectWhisperThought] = useState<string>("");
    const [injectSightRadius, setInjectSightRadius] = useState<number>(18);
    const [injectHearRadius, setInjectHearRadius] = useState<number>(28);
    const [injectDigitalBroadcast, setInjectDigitalBroadcast] = useState<boolean>(false);
    const [injectDominoDelay, setInjectDominoDelay] = useState<number>(15);
    const [injectDominoSpawn, setInjectDominoSpawn] = useState<string>("power_water_outage");
    const [injectSeverity, setInjectSeverity] = useState<number>(0.8);
    const [injectNote, setInjectNote] = useState<string>("");
    const [injectBusy, setInjectBusy] = useState(false);
    const [whisperModalOpen, setWhisperModalOpen] = useState(false);
    const [whisperAgents, setWhisperAgents] = useState<number[]>([]);
    const [whisperThought, setWhisperThought] = useState("");
    const [whisperPoignancy, setWhisperPoignancy] = useState<number>(0.85);
    const [whisperBranch, setWhisperBranch] = useState("nhanh_g4_phan_thuc_te");
    const [whisperBusy, setWhisperBusy] = useState(false);
    const [whisperHistory, setWhisperHistory] = useState<WhisperRecordItem[]>([]);
    const [liveSelectedAgentId, setLiveSelectedAgentId] = useState<number | "ALL">("ALL");
    const [liveXRayOpen, setLiveXRayOpen] = useState<boolean>(true);
    const [syncStandbyBusy, setSyncStandbyBusy] = useState<boolean>(false);
    const [replayRefreshNonce, setReplayRefreshNonce] = useState<number>(0);

    const latestSeqRef = useRef<number>(0);
    const stateDigestRef = useRef<string>("");

    const fetchIncremental = useCallback(async (forceFull = false) => {
        if (!projectId || !runId) return;
        const [st, firstEvRes] = await Promise.all([
            urbanSimApi.getRunState(projectId, runId),
            urbanSimApi.getRunEvents(projectId, runId, {
                since_seq: forceFull ? 0 : latestSeqRef.current,
                limit: 500,
                stream: "ALL",
            }),
        ]);

        const agentActivityDigest = (st.agent_statuses || []).reduce(
            (acc, ag) =>
                acc +
                getAgentTotalActions(ag) +
                (ag.episodes_count || 0) +
                (ag.todos_total || 0) +
                (ag.todos_completed || 0) +
                (ag.notes_count || 0) +
                (ag.unread_messages_count || 0) +
                (ag.incidents_open_count || 0),
            0
        );
        const posDigest = (st.agent_statuses || [])
            .map((ag) => `${ag.agent_id}:${ag.current_x_pct ?? ""},${ag.current_y_pct ?? ""},${ag.current_checkpoint_key ?? ""},${ag.movement_status ?? ""},${ag.current_activity ?? ""},${(ag.recent_trail || []).length}`)
            .join("|");
        const mapDigest = `${st.digital_map?.map_image_version ?? 0}:${st.zones.length}:${(st.checkpoints || []).length}:${st.recent_movements?.[0]?.seq ?? 0}`;
        const nextDigest = JSON.stringify({
            status: st.run.status,
            step: st.run.step_count,
            simTime: st.sim_clock?.current_sim_time || st.run.current_sim_time || "",
            tok: st.run.total_tokens,
            cost: st.run.total_cost_usd,
            seq: st.latest_seq,
            inc: st.incidents.length,
            whispers: st.scientific_truth?.whispers_count ?? 0,
            act: agentActivityDigest,
            pos: posDigest,
            map: mapDigest,
        });
        if (forceFull || nextDigest !== stateDigestRef.current) {
            stateDigestRef.current = nextDigest;
            setRunState(st);
        }

        if (forceFull) {
            const collected: UrbanEventItem[] = [...(firstEvRes.items || [])];
            let cursorSeq = firstEvRes.latest_seq || 0;
            let hasMore = Boolean(firstEvRes.has_more);
            for (let page = 1; page < 5 && hasMore; page += 1) {
                const nextRes = await urbanSimApi.getRunEvents(projectId, runId, {
                    since_seq: cursorSeq,
                    limit: 500,
                    stream: "ALL",
                });
                if (nextRes.items && nextRes.items.length > 0) {
                    collected.push(...nextRes.items);
                }
                if ((nextRes.latest_seq || 0) <= cursorSeq) break;
                cursorSeq = nextRes.latest_seq || cursorSeq;
                hasMore = Boolean(nextRes.has_more);
            }
            setEvents(collected.slice(-2500));
            latestSeqRef.current = cursorSeq;
        } else if (firstEvRes.items && firstEvRes.items.length > 0) {
            setEvents((prev) => {
                const seen = new Set(prev.map((x) => x.seq));
                const additions = firstEvRes.items.filter((x) => !seen.has(x.seq));
                if (additions.length === 0) return prev;
                return [...prev, ...additions].slice(-2500);
            });
            latestSeqRef.current = Math.max(latestSeqRef.current, firstEvRes.latest_seq || 0);
        }
    }, [projectId, runId]);

    // Phase 4 (WI-10): Live 10Hz State Stream WebSocket for instant 2.5D/3D VFX & Asset updates
    const [wsStreamConnected, setWsStreamConnected] = useState(false);
    useEffect(() => {
        if (!projectId || !runId || typeof WebSocket === "undefined") return;
        let closed = false;
        let ws: WebSocket | null = null;
        try {
            const url = urbanSimApi.buildRunStateStreamWsUrl(projectId, runId, { hz: 10 });
            ws = new WebSocket(url);
            ws.onopen = () => {
                if (!closed) setWsStreamConnected(true);
            };
            ws.onmessage = (evt) => {
                if (closed) return;
                try {
                    const frame = JSON.parse(String(evt.data || "{}"));
                    if (frame.type === "delta" || frame.type === "snapshot") {
                        setRunState((prev) => {
                            if (!prev) return prev;
                            const nextWe = frame.world_events
                                ? { ...(prev.world_events || {}), ...frame.world_events }
                                : prev.world_events;
                            const nextPa =
                                frame.assets || frame.vehicles
                                    ? {
                                          ...(prev.physical_assets || {
                                              step_idx: prev.run.step_count,
                                              assets: {},
                                              vehicles: {},
                                              agent_inventory: {},
                                              agent_vehicles: {},
                                              agent_queue_waits: {},
                                          }),
                                          assets: {
                                              ...(prev.physical_assets?.assets || {}),
                                              ...(frame.assets || {}),
                                          },
                                          vehicles: {
                                              ...(prev.physical_assets?.vehicles || {}),
                                              ...(frame.vehicles || {}),
                                          },
                                      }
                                    : prev.physical_assets;
                            return {
                                ...prev,
                                world_events: nextWe,
                                physical_assets: nextPa,
                            };
                        });
                    }
                } catch {
                    // ignore non-JSON frame
                }
            };
            ws.onclose = () => {
                if (!closed) setWsStreamConnected(false);
            };
            ws.onerror = () => {
                if (!closed) setWsStreamConnected(false);
            };
        } catch {
            // WebSocket unavailable — HTTP polling remains active
        }
        return () => {
            closed = true;
            setWsStreamConnected(false);
            if (ws && ws.readyState <= WebSocket.OPEN) {
                ws.close();
            }
        };
    }, [projectId, runId]);

    useEffect(() => {
        let active = true;
        latestSeqRef.current = 0;
        stateDigestRef.current = "";
        async function initLoad() {
            try {
                await fetchIncremental(true);
            } catch (err) {
                if (active) {
                    message.error(err instanceof Error ? err.message : "Không tải được dữ liệu Run");
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void initLoad();
        return () => {
            active = false;
        };
    }, [fetchIncremental]);

    const runStatus = runState?.run.status || "";
    const isRunning = ["STARTING", "RUNNING", "PAUSING", "RESUMING"].includes(runStatus);

    useEffect(() => {
        if (!isRunning) return;
        const timer = window.setInterval(() => {
            void fetchIncremental(false).catch(() => {});
        }, 2500);
        return () => window.clearInterval(timer);
    }, [fetchIncremental, isRunning]);

    const handleControl = async (action: "pause" | "resume") => {
        if (!projectId || !runId) return;
        setActionBusy(true);
        try {
            if (action === "pause") {
                await urbanSimApi.pauseRun(projectId, runId);
                message.info("Đã gửi yêu cầu Pause — đợi hoàn tất tick hiện tại.");
            } else {
                await urbanSimApi.resumeRun(projectId, runId);
                message.success("Đã kích hoạt tiếp tục (Resume).");
            }
            await fetchIncremental(true);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Thao tác thất bại");
        } finally {
            setActionBusy(false);
        }
    };

    const handleVote = async (
        ev: UrbanEventItem,
        vote: "LIKE" | "DISLIKE"
    ) => {
        const msgId = String(ev.details?.assistant_message_id || "");
        const sessId = String(ev.details?.bot_session_id || "");
        if (!msgId) {
            message.warning("Sự kiện này chưa có assistant_message_id để đánh giá lên Atlas.");
            return;
        }
        try {
            await urbanSimApi.sendSupportFeedback(projectId, runId, {
                message_id: msgId,
                session_id: sessId,
                vote,
            });
            setFeedbackSent((prev) => ({ ...prev, [String(ev.seq)]: vote }));
            message.success(`Đã gửi đánh giá ${vote} đồng bộ về EvidenceAtlas.`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Gửi đánh giá thất bại");
        }
    };

    const handleExportAtlasQa = async (format: "markdown" | "json") => {
        if (!projectId || !runId) return;
        setExportingFormat(format);
        try {
            const scopedAgent = exportFilteredOnly && agentFilter !== "ALL" ? agentFilter : null;
            const { blob, filename } = await urbanSimApi.exportAtlasQa(
                projectId,
                runId,
                format,
                scopedAgent
            );
            const objectUrl = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = objectUrl;
            link.download = filename;
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
            URL.revokeObjectURL(objectUrl);
            message.success(`Đã xuất toàn bộ Hỏi Đáp CSKH (${filename}).`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xuất nội dung Hỏi Đáp CSKH thất bại");
        } finally {
            setExportingFormat(null);
        }
    };

    const filteredEvents = useMemo(() => {
        const ordered = [...events].reverse();
        if (agentFilter === "ALL") return ordered;
        return ordered.filter((e) => e.agent_id === agentFilter);
    }, [agentFilter, events]);

    const webEvents = useMemo(() => filteredEvents.filter((e) => e.stream === "WEB"), [filteredEvents]);
    const atlasEvents = useMemo(() => filteredEvents.filter((e) => e.stream === "ATLAS"), [filteredEvents]);
    const channelEvents = useMemo(() => filteredEvents.filter((e) => e.stream === "CHANNEL"), [filteredEvents]);
    const externalEvents = useMemo(
        () =>
            filteredEvents.filter((e) => {
                if (externalStreamFilter === "ATLAS") return e.stream === "ATLAS";
                if (externalStreamFilter === "CHANNEL") return e.stream === "CHANNEL";
                return e.stream === "ATLAS" || e.stream === "CHANNEL";
            }),
        [externalStreamFilter, filteredEvents]
    );
    const commEvents = useMemo(
        () => filteredEvents.filter((e) => e.stream === "COMM" || e.stream === "INCIDENT"),
        [filteredEvents]
    );
    const worldEventsStream = useMemo(
        () => filteredEvents.filter((e) => e.stream === "WORLD"),
        [filteredEvents]
    );
    const socialEventsStream = useMemo(
        () => filteredEvents.filter((e) => e.stream === "SOCIAL"),
        [filteredEvents]
    );

    const openInjectDrawer = async () => {
        setInjectDrawerOpen(true);
        if (eventTemplates.length === 0 && projectId) {
            try {
                const tpls = await urbanSimApi.listEventTemplates(projectId);
                setEventTemplates(tpls);
                if (tpls.length > 0 && !tpls.some((t) => t.template_key === injectTemplateKey)) {
                    setInjectTemplateKey(tpls[0].template_key);
                }
            } catch {
                // ignore optional preload failure
            }
        }
    };

    const handleInjectSubmit = async () => {
        if (!projectId || !runId || !injectTemplateKey) return;
        setInjectBusy(true);
        try {
            const cmdId = `ui_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
            const res = await urbanSimApi.injectWorldEvent(projectId, runId, {
                command_id: cmdId,
                injection_tier: injectTier,
                template_key: injectTemplateKey,
                target_zones: injectZones,
                target_checkpoints: injectCheckpoints,
                target_x_pct: injectTier === "point_asset" ? injectX : undefined,
                target_y_pct: injectTier === "point_asset" ? injectY : undefined,
                target_floor: injectTier === "point_asset" ? injectFloor : undefined,
                target_asset_code: injectTier === "point_asset" ? injectAssetCode : undefined,
                asset_force_status: injectTier === "point_asset" && injectAssetCode ? "BROKEN" : undefined,
                target_agent_ids: injectTier === "agent_group" ? injectTargetAgents : undefined,
                whisper_thought: injectTier === "agent_group" && injectWhisperThought.trim() ? injectWhisperThought.trim() : undefined,
                sensory_profile: {
                    sight_radius_pct: injectSightRadius,
                    hearing_radius_pct: injectHearRadius,
                    smell_radius_pct: 22,
                    digital_broadcast: injectDigitalBroadcast,
                    same_floor_only_sight: true,
                },
                domino_rules:
                    injectTier === "domino"
                        ? [
                              {
                                  delay_minutes: injectDominoDelay,
                                  spawn_template_key: injectDominoSpawn,
                                  target_zones: injectZones,
                              },
                          ]
                        : undefined,
                severity: injectSeverity,
                note: injectNote,
            });
            message.success(
                `Đã gửi lệnh bơm sự kiện '${res.command.template_key}' (${res.command.status}) — áp tại biên tick kế tiếp.`
            );
            setInjectNote("");
            await fetchIncremental(true);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Bơm sự kiện thất bại");
        } finally {
            setInjectBusy(false);
        }
    };

    const modelRows: ModelRowItem[] = useMemo(() => {
        const models = runState?.cost?.models || {};
        return Object.entries(models).map(([model, info]) => ({
            model,
            ...info,
        }));
    }, [runState]);

    const displayedAgents = useMemo(() => {
        const list = runState?.agent_statuses || [];
        const filtered = list.filter((ag) => {
            if (agentTableGroupFilter === "BQL") return ag.group_type === "BQL";
            if (agentTableGroupFilter === "RESIDENT") return ag.group_type === "RESIDENT";
            if (agentTableGroupFilter === "ACTIVE") return getAgentTotalActions(ag) > 0;
            return true;
        });
        return [...filtered].sort((a, b) => {
            if (agentSortMode === "ACTIVITY") {
                const diff = getAgentTotalActions(b) - getAgentTotalActions(a);
                if (diff !== 0) return diff;
            }
            return a.agent_id - b.agent_id;
        });
    }, [runState, agentTableGroupFilter, agentSortMode]);

    useEffect(() => {
        if (!runState || !["RUNNING", "STARTING"].includes(runState.run.status)) {
            return;
        }
        const updateClock = () => {
            const next = computeInterpolatedSimState(runState, Date.now());
            if (!next) return;
            const sc = runState.sim_clock;
            const tickMs = Math.max(1000, Number(sc?.tick_seconds || 300) * 1000);
            const estWallMs = Math.max(8_000, Number(sc?.estimated_tick_wall_seconds || 45) * 1000);
            const tickStartedMs = Date.parse(sc?.tick_started_at || runState.run.started_at || "");
            const baseMs = Date.parse(sc?.current_sim_time || runState.run.current_sim_time || "");
            const rawElapsed = Number.isFinite(tickStartedMs) ? Math.max(0, Date.now() - tickStartedMs) : 0;
            // Independent smooth trajectory clock (unbounded past 0.95 cap for continuous walking)
            const trajectoryEpochMs = Number.isNaN(baseMs)
                ? next.epochMs
                : baseMs + Math.round(Math.min(1.0, rawElapsed / estWallMs) * tickMs);

            setLiveClockOverride((prev) => {
                const sameRun = prev && prev.runId === runId;
                const capMs = Number.isNaN(baseMs) ? next.epochMs : baseMs + Math.round(0.95 * tickMs);
                const monoMs = sameRun ? Math.min(capMs, Math.max(prev.epochMs, next.epochMs)) : next.epochMs;
                const monoVisualMs = sameRun ? Math.max(prev.visualEpochMs, trajectoryEpochMs) : trajectoryEpochMs;
                const monoFrac = sameRun ? Math.min(0.95, Math.max(prev.subTickFrac, next.subTickFrac)) : next.subTickFrac;
                return { runId, epochMs: monoMs, visualEpochMs: monoVisualMs, subTickFrac: monoFrac };
            });
        };
        const bootTimer = window.setTimeout(updateClock, 40);
        const timer = window.setInterval(updateClock, 250);
        return () => {
            window.clearTimeout(bootTimer);
            window.clearInterval(timer);
        };
    }, [runState, runId]);

    const mostActiveAgent = useMemo(() => {
        const list = runState?.agent_statuses || [];
        let best: AgentStatusRow | null = null;
        let bestCount = 0;
        for (const ag of list) {
            const cnt = getAgentTotalActions(ag);
            if (cnt > bestCount) {
                bestCount = cnt;
                best = ag;
            }
        }
        return best;
    }, [runState]);

    if (loading || !runState) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
                <div style={{ marginTop: 12 }}><Text type="secondary">Đang tải bảng giám sát Live Monitor...</Text></div>
            </div>
        );
    }

    const { run, sim_clock, cost, project, digital_map, stream_counts, world_events, physical_assets, zones, checkpoints, recent_movements, recent_comm_arcs, scientific_truth, incidents, agent_statuses } = runState;
    const webAppName = project.web_app_name || "Ứng dụng Web";
    const openIncidentsCount = incidents.filter((i) => i.status !== "RESOLVED").length;
    const budget = Number(project.max_cost_usd_per_run || 0);
    const budgetPct = budget > 0 ? Math.min(100, Math.round((cost.cost_usd / budget) * 100)) : 0;

    const currentSimParsed = parseIsoPreservingTz(sim_clock?.current_sim_time || run.current_sim_time);
    const isRunningActive = ["RUNNING", "STARTING"].includes(run.status);
    const displayClock =
        isRunningActive &&
        currentSimParsed &&
        liveClockOverride &&
        liveClockOverride.runId === runId
            ? formatEpochPreservingOffset(
                  Math.max(currentSimParsed.epochMs, liveClockOverride.epochMs),
                  currentSimParsed.offsetMinutes
              )
            : currentSimParsed;
    const subTickFrac =
        isRunningActive && liveClockOverride && liveClockOverride.runId === runId
            ? liveClockOverride.subTickFrac
            : 0;
    const completedInTick = sim_clock?.agents_completed_in_tick ?? 0;
    const activeTotalInTick = sim_clock?.active_agent_count ?? run.active_agent_count ?? agent_statuses.length;
    const startSimParsed = parseIsoPreservingTz(sim_clock?.start_sim_time);
    const endSimParsed = parseIsoPreservingTz(sim_clock?.end_sim_time);
    const tickLabel = formatTickShort(sim_clock?.tick_seconds);
    const simWindowRange =
        startSimParsed && endSimParsed
            ? startSimParsed.shortDate === endSimParsed.shortDate
                ? `${startSimParsed.time} → ${endSimParsed.time}`
                : `${startSimParsed.time} ${startSimParsed.shortDate} → ${endSimParsed.time} ${endSimParsed.shortDate}`
            : null;
    const isDaytime = sim_clock?.is_daytime ?? true;
    const dayNightLabel = sim_clock?.day_night_label_vi || (isDaytime ? "Ban ngày" : "Ban đêm");
    const dayIndex = Math.max(1, sim_clock?.day_index ?? 1);
    const totalSimDays = Math.max(1, sim_clock?.total_sim_days ?? 1);
    const dayLabel = totalSimDays > 1 ? `Ngày ${dayIndex}/${totalSimDays}` : `Ngày thứ ${dayIndex}`;
    const clockTheme = getDayNightVisualTheme(isDaytime, sim_clock?.time_band);

    const openLightbox = (filename: string, caption: string) => {
        setLightboxSrc(getScreenshotUrl(projectId, runId, filename));
        setLightboxCaption(caption);
    };

    const openPersonaTimeline = (aid: number) => {
        setTimelineAgentId(aid);
    };

    const handleQuickWhisperAgent = async (agent: AgentStatusRow) => {
        if (!projectId || !runId) return;
        setWhisperAgents([agent.agent_id]);
        setWhisperModalOpen(true);
        try {
            const items = await urbanSimApi.listRunWhispers(projectId, runId);
            setWhisperHistory(items);
        } catch {
            setWhisperHistory([]);
        }
    };

    const agentByIdMap = new Map<number, AgentStatusRow>();
    for (const ag of agent_statuses) {
        agentByIdMap.set(ag.agent_id, ag);
    }
    const zoneCenterLookup = new Map<string, [number, number]>();
    for (const z of zones) {
        if (typeof z.center_x_pct === "number" && typeof z.center_y_pct === "number") {
            zoneCenterLookup.set(z.zone_key, [z.center_x_pct, z.center_y_pct]);
        }
    }
    const resolveLiveXY = (ag: AgentStatusRow): [number, number] => {
        if (typeof ag.current_x_pct === "number" && typeof ag.current_y_pct === "number") {
            return [ag.current_x_pct, ag.current_y_pct];
        }
        return zoneCenterLookup.get(ag.current_zone) || [50, 50];
    };
    const liveCommArcs: ReplayCommArc[] = [];
    const liveSpeechBubbles: CanvasSpeechBubble[] = [];
    const prioritizedArcs = [...(recent_comm_arcs || [])].sort((a, b) => {
        const aFocus = liveSelectedAgentId !== null && (a.from_agent_id === liveSelectedAgentId || a.to_agent_id === liveSelectedAgentId) ? 0 : 1;
        const bFocus = liveSelectedAgentId !== null && (b.from_agent_id === liveSelectedAgentId || b.to_agent_id === liveSelectedAgentId) ? 0 : 1;
        return aFocus - bFocus || b.seq - a.seq;
    });
    for (const arc of prioritizedArcs.slice(0, 3)) {
        const fromAg = agentByIdMap.get(arc.from_agent_id);
        const toAg = agentByIdMap.get(arc.to_agent_id);
        if (!fromAg || !toAg) continue;
        const [fx, fy] = resolveLiveXY(fromAg);
        const [tx, ty] = resolveLiveXY(toAg);
        const st = (arc.stream || "").toUpperCase();
        const color = st === "INCIDENT" ? "#fa541c" : st === "SOCIAL" ? "#eb2f96" : "#722ed1";
        const cleanSummary = sanitizeStageBubbleText(arc.summary || "", "speech");
        liveCommArcs.push({
            seq: arc.seq,
            stream: st,
            fromAgentId: arc.from_agent_id,
            toAgentId: arc.to_agent_id,
            fromX: fx,
            fromY: fy,
            toX: tx,
            toY: ty,
            progress: 0.72,
            label: cleanSummary,
            color,
        });
        if (
            liveSpeechBubbles.length < 1 &&
            cleanSummary
        ) {
            liveSpeechBubbles.push({
                id: `live-sp-${arc.seq}`,
                agentId: arc.from_agent_id,
                recipientId: arc.to_agent_id,
                x: fx,
                y: fy,
                text: cleanSummary,
                stream: st,
                color,
            });
        }
    }
    const liveCanvasSelectedAgentId: number | null =
        liveSelectedAgentId === "ALL" ? null : liveSelectedAgentId;
    const liveSelectedAgentObj =
        liveSelectedAgentId !== "ALL" ? agentByIdMap.get(liveSelectedAgentId) || null : null;

    const liveSocietyItems: SocietyXRayItem[] = events.map((ev) => {
        const ag = ev.agent_id !== null ? agentByIdMap.get(ev.agent_id) : undefined;
        const actLower = String(ev.action || "").toLowerCase();
        const isStandby =
            ag?.group_type === "EMERGENCY_STANDBY" ||
            actLower.includes("standby") ||
            actLower.includes("emergency_response") ||
            actLower.includes("call_emergency");
        const isAlert =
            ev.stream === "WORLD" ||
            ev.stream === "INCIDENT" ||
            actLower.includes("evacuate") ||
            actLower.includes("inject") ||
            isStandby;
        return {
            id: `ev-${ev.seq}`,
            seq: ev.seq,
            clock_label: formatEventSimTime(ev.sim_time) || `#${ev.seq}`,
            agent_id: ev.agent_id,
            agent_name: ev.agent_name || ag?.full_name || "Hệ thống",
            group_type: ag?.group_type || (ev.agent_id === null ? "SYSTEM" : "RESIDENT"),
            avatar_icon: ag?.avatar_icon || undefined,
            stream: ev.stream,
            action: ev.action,
            summary: ev.summary || ev.action,
            zone_key: ag?.current_zone || null,
            ok: ev.ok,
            is_alert: isAlert,
            is_standby_dispatch: isStandby,
        };
    });

    const incidentColumns: ColumnsType<UrbanIncident> = [
        { title: "Mã", dataIndex: "incident_id", key: "incident_id", width: 95 },
        { title: "Sự vụ", dataIndex: "title", key: "title" },
        { title: "Khu vực", dataIndex: "zone_key", key: "zone_key", width: 120 },
        { title: "Người báo", dataIndex: "reporter_name", key: "reporter_name" },
        {
            title: "Trạng thái",
            dataIndex: "status",
            key: "status",
            render: (st: string) => <Tag color={st === "RESOLVED" ? "green" : "volcano"}>{st}</Tag>,
        },
        { title: "Ghi chú xử lý", dataIndex: "resolution_note", key: "resolution_note" },
    ];

    const agentColumns: ColumnsType<AgentStatusRow> = [
        {
            title: "Tác nhân",
            key: "name",
            sorter: (a, b) => a.agent_id - b.agent_id,
            render: (_, row) => (
                <Space direction="vertical" size={2}>
                    <Space size={6} wrap>
                        <Text strong>#{row.agent_id} {row.full_name}</Text>
                        <Tag color={row.group_type === "BQL" ? "blue" : "purple"} style={{ marginInlineEnd: 0 }}>
                            {row.group_type === "BQL" ? "BQL" : "Cư dân"}
                        </Tag>
                    </Space>
                    <Text type="secondary" style={{ fontSize: 12 }}>{row.role_title}</Text>
                </Space>
            ),
        },
        {
            title: "Tổng hành động",
            key: "total_actions",
            width: 140,
            sorter: (a, b) => getAgentTotalActions(a) - getAgentTotalActions(b),
            render: (_, row) => {
                const total = getAgentTotalActions(row);
                const comm = row.comm_actions_count || 0;
                const inc = row.incident_actions_count || 0;
                const badgeColor = total >= 10 ? "green" : total > 0 ? "blue" : "default";
                const badgeText = total >= 10 ? "Sôi nổi" : total > 0 ? "Hoạt động" : "Chờ";
                return (
                    <Tooltip
                        title={`Web: ${row.web_actions_count} · Atlas: ${row.atlas_asks_count} · Giao tiếp: ${comm} · Sự vụ: ${inc}`}
                    >
                        <Space size={6}>
                            <Text strong style={{ fontSize: 15 }}>{total}</Text>
                            <Tag color={badgeColor} style={{ marginInlineEnd: 0 }}>{badgeText}</Tag>
                        </Space>
                    </Tooltip>
                );
            },
        },
        {
            title: "Chi tiết kênh",
            key: "counts",
            sorter: (a, b) =>
                (a.web_actions_count + a.atlas_asks_count + (a.comm_actions_count || 0)) -
                (b.web_actions_count + b.atlas_asks_count + (b.comm_actions_count || 0)),
            render: (_, row) => {
                const comm = row.comm_actions_count || 0;
                const incRel = row.incidents_related_count || 0;
                const incOpen = row.incidents_open_count || 0;
                const unread = row.unread_messages_count || 0;
                const webFail = row.web_failed_count || 0;
                const atlasFail = row.atlas_failed_count || 0;
                if (!row.software_access_enabled) {
                    return (
                        <Space direction="vertical" size={2}>
                            <Space size={6} wrap>
                                <Text style={{ fontSize: 12 }}>
                                    Giao tiếp: <Text strong>{comm}</Text> · Sự vụ: <Text strong>{incRel}</Text>
                                    {incOpen > 0 ? ` (${incOpen} mở)` : ""}
                                </Text>
                            </Space>
                            <Space size={4} wrap>
                                <Tag style={{ marginInlineEnd: 0, fontSize: 11 }}>Chỉ giao tiếp</Tag>
                                {unread > 0 && (
                                    <Tag color="purple" style={{ marginInlineEnd: 0, fontSize: 11 }}>
                                        {unread} chưa đọc
                                    </Tag>
                                )}
                            </Space>
                        </Space>
                    );
                }
                return (
                    <Space direction="vertical" size={2}>
                        <Text style={{ fontSize: 12 }}>
                            Web: <Text strong>{row.web_actions_count}</Text>
                            {row.blocked_actions_count > 0 ? ` (chặn ${row.blocked_actions_count})` : ""}
                            {webFail > 0 ? ` (lỗi ${webFail})` : ""}
                            {" · "}Atlas: <Text strong>{row.atlas_asks_count}</Text>
                            {atlasFail > 0 ? ` (lỗi ${atlasFail})` : ""}
                        </Text>
                        <Text type="secondary" style={{ fontSize: 12 }}>
                            Giao tiếp: {comm} · Sự vụ: {incRel}
                            {incOpen > 0 ? ` (${incOpen} mở)` : ""}
                            {unread > 0 ? ` · ${unread} chưa đọc` : ""}
                        </Text>
                    </Space>
                );
            },
        },
        {
            title: "Tự học & Việc",
            key: "learning",
            sorter: (a, b) => getAgentLearningScore(a) - getAgentLearningScore(b),
            render: (_, row) => {
                const ep = row.episodes_count || 0;
                const todoDone = row.todos_completed || 0;
                const todoTot = row.todos_total || 0;
                const notes = row.notes_count || 0;
                return (
                    <Space direction="vertical" size={2}>
                        <Text style={{ fontSize: 12 }}>
                            Ký ức: <Text strong>{ep}</Text> · Ghi chú: <Text strong>{notes}</Text>
                        </Text>
                        <Text type="secondary" style={{ fontSize: 12 }}>
                            Todo: {todoDone}/{todoTot}
                        </Text>
                    </Space>
                );
            },
        },
        {
            title: "Khu vực & Màn hình",
            dataIndex: "current_url",
            key: "url",
            render: (url: string, row) => (
                <Space direction="vertical" size={2}>
                    <Tag color="geekblue" style={{ marginInlineEnd: 0, width: "fit-content" }}>
                        {row.current_zone}
                    </Tag>
                    <Space size={6}>
                        <Text ellipsis={{ tooltip: url }} style={{ maxWidth: 180, fontSize: 12 }}>
                            {url || (row.software_access_enabled ? "Chưa mở web" : "Chỉ giao tiếp")}
                        </Text>
                        {row.latest_screenshot && (
                            <Space size={4} wrap>
                                <Button
                                    size="small"
                                    icon={<PictureOutlined />}
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        openLightbox(row.latest_screenshot!, `${row.full_name} — ${url}`);
                                    }}
                                >
                                    Ảnh
                                </Button>
                                {(row.latest_screenshot_status === "LOADING_TIMEOUT" ||
                                    row.latest_screenshot_status === "LOADING_SPLASH_SUSPECTED") && (
                                    <Tag color="orange" style={{ margin: 0, fontSize: 11 }}>
                                        {row.latest_screenshot_status === "LOADING_TIMEOUT"
                                            ? "Chụp khi đang tải (Timeout)"
                                            : "Nghi ảnh đang tải"}
                                    </Tag>
                                )}
                            </Space>
                        )}
                    </Space>
                </Space>
            ),
        },
        {
            title: "Hoạt động gần nhất",
            key: "last_activity",
            render: (_, row) => {
                if (!row.last_action_summary && !row.last_action) {
                    return <Text type="secondary" style={{ fontSize: 12 }}>Chưa có hành động</Text>;
                }
                const lastTime = formatEventSimTime(row.last_action_sim_time);
                const fullSummary = row.last_action_summary || row.last_action || "";
                const streamColor = STREAM_TAG_COLORS[row.last_action_stream || ""] || "default";
                return (
                    <Space direction="vertical" size={2} style={{ maxWidth: 230 }}>
                        <Space size={4} wrap>
                            {row.last_action_stream && (
                                <Tag color={streamColor} style={{ marginInlineEnd: 0, fontSize: 11 }}>
                                    {row.last_action_stream}
                                </Tag>
                            )}
                            {lastTime && (
                                <Text type="secondary" style={{ fontSize: 11 }}>{lastTime}</Text>
                            )}
                        </Space>
                        <Text ellipsis={{ tooltip: fullSummary }} style={{ maxWidth: 220, fontSize: 12 }}>
                            {fullSummary}
                        </Text>
                    </Space>
                );
            },
        },
        {
            title: "Hành trình",
            key: "timeline",
            render: (_, row) => (
                <Button
                    size="small"
                    type="link"
                    icon={<HistoryOutlined />}
                    onClick={(e) => {
                        e.stopPropagation();
                        openPersonaTimeline(row.agent_id);
                    }}
                >
                    Xem hành trình
                </Button>
            ),
        },
    ];

    const modelColumns: ColumnsType<ModelRowItem> = [
        { title: "Model", dataIndex: "model", key: "model" },
        { title: "Calls", dataIndex: "calls", key: "calls", align: "right" },
        {
            title: "Input",
            dataIndex: "input",
            key: "input",
            align: "right",
            render: (v: number) => v.toLocaleString(),
        },
        {
            title: "Cached",
            dataIndex: "cached_input",
            key: "cached",
            align: "right",
            render: (v: number) => v.toLocaleString(),
        },
        {
            title: "Output",
            dataIndex: "output",
            key: "output",
            align: "right",
            render: (v: number) => v.toLocaleString(),
        },
        {
            title: "USD",
            dataIndex: "cost_usd",
            key: "usd",
            align: "right",
            render: (v: number) => `$${v.toFixed(5)}`,
        },
        {
            title: "VND",
            dataIndex: "cost_vnd",
            key: "vnd",
            align: "right",
            render: (v: number) => `${Math.round(v).toLocaleString()} đ`,
        },
    ];

    return (
        <div style={{ padding: isMobile ? 12 : 16, maxWidth: 1400, margin: "0 auto", overflowX: "clip" }}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between">
                        <Col xs={24} lg={14}>
                            <Space wrap>
                                <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/urban-sim")}>
                                    Điều phối
                                </Button>
                                <Title level={4} style={{ margin: 0 }}>
                                    Giám sát Run #{run.run_number}
                                </Title>
                                <Tag color={STATUS_TAG_COLORS[run.status] || "default"}>{run.status}</Tag>
                                {run.execution_phase === "PRE_INTENTION" && <Tag color="cyan">Đang khảo sát ý định đầu ca (Nói–Làm)</Tag>}
                                {run.execution_phase === "PRE_QUIZ" && <Tag color="purple">Đang làm Pre-Quiz</Tag>}
                                {run.execution_phase === "POST_DEBRIEF" && <Tag color="geekblue">Đang phỏng vấn cuối ca</Tag>}
                                {run.execution_phase === "POST_QUIZ" && <Tag color="purple">Đang làm Post-Quiz</Tag>}
                                <Tag>{run.pilot_mode ? "Pilot" : "Full"}</Tag>
                                <Tag>{run.router_type}</Tag>
                                {displayClock && (
                                    <Tag
                                        icon={isDaytime ? <SunOutlined /> : <MoonOutlined />}
                                        style={{
                                            background: clockTheme.pillBackground,
                                            color: clockTheme.pillText,
                                            border: clockTheme.pillBorder,
                                            fontWeight: 600,
                                        }}
                                    >
                                        {dayLabel} · {isRunningActive ? displayClock.fullWithSeconds : displayClock.full} · {dayNightLabel}
                                        {sim_clock?.time_band_label_vi ? ` · ${sim_clock.time_band_label_vi}` : ""}
                                    </Tag>
                                )}
                            </Space>
                            <div style={{ marginTop: 4 }}>
                                <Text type="secondary">{project.name} · ID: {run.id}</Text>
                            </div>
                        </Col>
                        <Col xs={24} lg={10} style={{ display: "flex", justifyContent: isMobile ? "flex-start" : "flex-end", minWidth: 0 }}>
                            <Space wrap style={{ width: "100%", justifyContent: isMobile ? "flex-start" : "flex-end" }}>
                                <Select
                                    aria-label="Lọc theo tác nhân"
                                    style={{ width: isMobile ? "100%" : 220, maxWidth: "100%", minWidth: 0 }}
                                    value={agentFilter}
                                    onChange={(val) => setAgentFilter(val)}
                                    options={[
                                        { value: "ALL", label: "Tất cả tác nhân" },
                                        ...agent_statuses.map((a) => ({
                                            value: a.agent_id,
                                            label: `#${a.agent_id} ${a.full_name}`,
                                        })),
                                    ]}
                                />
                                <Button
                                    icon={<HistoryOutlined />}
                                    disabled={agent_statuses.length === 0}
                                    onClick={() => {
                                        const targetAid =
                                            agentFilter !== "ALL" ? agentFilter : agent_statuses[0]?.agent_id;
                                        if (targetAid !== undefined) {
                                            openPersonaTimeline(targetAid);
                                        }
                                    }}
                                >
                                    Hành trình Persona
                                </Button>
                                <Button
                                    icon={<CommentOutlined />}
                                    disabled={agent_statuses.length === 0}
                                    onClick={async () => {
                                        if (!projectId || !runId) return;
                                        setWhisperModalOpen(true);
                                        if (agentFilter !== "ALL") {
                                            setWhisperAgents([agentFilter]);
                                        }
                                        try {
                                            const items = await urbanSimApi.listRunWhispers(projectId, runId);
                                            setWhisperHistory(items);
                                        } catch {
                                            setWhisperHistory([]);
                                        }
                                    }}
                                >
                                    Thì thầm (Whisper)
                                </Button>
                                {["CREATED", "STARTING", "RUNNING", "PAUSING", "PAUSED"].includes(run.status) && (
                                    <Button
                                        data-testid="run-inject-event-btn"
                                        danger
                                        icon={<ThunderboltOutlined />}
                                        onClick={() => void openInjectDrawer()}
                                    >
                                        Bơm sự kiện
                                    </Button>
                                )}
                                {["STARTING", "RUNNING"].includes(run.status) && (
                                    <Button
                                        data-testid="run-pause-btn"
                                        icon={<PauseOutlined />}
                                        loading={actionBusy}
                                        onClick={() => void handleControl("pause")}
                                    >
                                        Pause
                                    </Button>
                                )}
                                {["PAUSED", "FAILED", "COMPLETED_WITH_ERRORS"].includes(run.status) && (
                                    <Button
                                        data-testid="run-resume-btn"
                                        type="primary"
                                        icon={<CaretRightOutlined />}
                                        loading={actionBusy}
                                        onClick={() => void handleControl("resume")}
                                    >
                                        Resume
                                    </Button>
                                )}
                                <Button
                                    data-testid="monitor-open-replay-btn"
                                    type={activeTab === "replay" ? "primary" : "default"}
                                    icon={<VideoCameraOutlined />}
                                    disabled={run.step_count === 0}
                                    onClick={() => setActiveTab("replay")}
                                >
                                    {isMobile ? "Xem lại" : "Xem lại Video (Replay)"}
                                </Button>
                                <Button
                                    data-testid="monitor-open-showroom-btn"
                                    onClick={() => navigate(`/urban-sim/${projectId}/runs/${runId}/showroom`)}
                                >
                                    {isMobile ? "Showroom" : "Trình diễn Showroom (Kiosk)"}
                                </Button>
                                <Button
                                    data-testid="monitor-open-remote-btn"
                                    onClick={() => navigate(`/urban-sim/${projectId}/runs/${runId}/remote`)}
                                >
                                    {isMobile ? "Remote" : "Điều khiển iPad/Mobile"}
                                </Button>
                                <Button icon={<ReloadOutlined />} onClick={() => void fetchIncremental(true)}>
                                    Làm mới
                                </Button>
                            </Space>
                        </Col>
                    </Row>
                </Card>

                {run.pause_reason && run.status === "PAUSED" && (
                    <Alert
                        type="warning"
                        showIcon
                        message={`Run đang tạm dừng (${run.pause_reason})`}
                        description="Toàn bộ trạng thái Web storage_state, phiên kênh hỗ trợ và chỉ số token lũy kế đã lưu an toàn. Bấm Resume để chạy tiếp."
                    />
                )}
                {run.error_message && run.status === "FAILED" && (
                    <Alert type="error" showIcon message="Run gặp lỗi" description={run.error_message} />
                )}

                <Row gutter={[12, 12]}>
                    <Col xs={24} sm={12} md={8} lg={5}>
                        <Card
                            size="small"
                            style={{
                                background: clockTheme.cardBackground,
                                border: clockTheme.cardBorder,
                            }}
                        >
                            <Space style={{ width: "100%", justifyContent: "space-between" }} size={4}>
                                <Text style={{ color: clockTheme.secondaryText, fontWeight: 600, fontSize: 12 }}>
                                    <ClockCircleOutlined /> {dayLabel}
                                </Text>
                                {currentSimParsed && (
                                    <Space size={4}>
                                        {sim_clock?.tick_mode && sim_clock.tick_mode !== "fixed" && (
                                            <Tooltip title={sim_clock.fractal_signal_reason || `Nhịp hiện tại: ${sim_clock.tick_seconds}s`}>
                                                <Tag
                                                    color={
                                                        sim_clock.tick_mode === "event_crisis" || sim_clock.tick_mode === "fractal_hot"
                                                            ? "red"
                                                            : sim_clock.tick_mode === "fractal_drainage"
                                                              ? "orange"
                                                              : sim_clock.tick_mode === "night_sleep" || sim_clock.tick_mode === "fractal_quiet"
                                                                ? "purple"
                                                                : "cyan"
                                                    }
                                                    style={{ marginInlineEnd: 0, fontSize: 10 }}
                                                >
                                                    {sim_clock.tick_mode === "fractal_hot"
                                                        ? `Nóng ${sim_clock.tick_seconds}s`
                                                        : sim_clock.tick_mode === "fractal_drainage"
                                                          ? `Hạ cánh #${sim_clock.drainage_steps_executed ?? 1}`
                                                          : sim_clock.tick_mode === "fractal_quiet"
                                                            ? `Tĩnh ${sim_clock.tick_seconds}s`
                                                            : sim_clock.tick_mode === "fractal_normal"
                                                              ? `Fractal ${sim_clock.tick_seconds}s`
                                                              : sim_clock.tick_mode === "event_crisis"
                                                                ? "Sự kiện"
                                                                : sim_clock.tick_mode === "night_sleep"
                                                                  ? "Ngủ đêm"
                                                                  : "Ban ngày"}
                                                </Tag>
                                            </Tooltip>
                                        )}
                                        <Tag
                                            icon={isDaytime ? <SunOutlined /> : <MoonOutlined />}
                                            style={{
                                                marginInlineEnd: 0,
                                                fontSize: 11,
                                                fontWeight: 600,
                                                background: clockTheme.pillBackground,
                                                color: clockTheme.pillText,
                                                border: clockTheme.pillBorder,
                                            }}
                                        >
                                            {dayNightLabel}
                                        </Tag>
                                    </Space>
                                )}
                            </Space>
                            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginTop: 2, flexWrap: "wrap" }}>
                                <span
                                    data-testid="continuous-sim-clock"
                                    style={{
                                        fontSize: 20,
                                        fontWeight: 700,
                                        fontVariantNumeric: "tabular-nums",
                                        color: clockTheme.primaryText,
                                    }}
                                >
                                    {displayClock
                                        ? isRunningActive
                                            ? displayClock.timeWithSeconds
                                            : displayClock.time
                                        : `${run.step_count} / ${run.total_steps}`}
                                </span>
                                {displayClock && (
                                    <Text style={{ fontSize: 12, color: clockTheme.secondaryText }}>
                                        {displayClock.date}
                                    </Text>
                                )}
                            </div>
                            <Progress
                                size="small"
                                strokeColor={clockTheme.progressStroke}
                                railColor={clockTheme.progressTrail}
                                percent={
                                    run.total_steps > 0
                                        ? Math.min(100, Math.round(((run.step_count + subTickFrac) / run.total_steps) * 100))
                                        : 0
                                }
                                format={() => (
                                    <span style={{ color: clockTheme.primaryText, fontSize: 11, fontWeight: 600 }}>
                                        B{run.step_count}/{run.total_steps}
                                    </span>
                                )}
                            />
                            <Text style={{ fontSize: 11, display: "block", color: clockTheme.secondaryText }}>
                                {isRunningActive
                                    ? `Chạy liên tục · ${completedInTick}/${activeTotalInTick} tác nhân xong bước B${run.step_count}`
                                    : sim_clock?.time_band_label_vi || "Đã tạm dừng / Hoàn tất"}
                                {simWindowRange ? ` · ${simWindowRange}` : ""}
                                {tickLabel ? ` (${tickLabel})` : ""}
                            </Text>
                        </Card>
                    </Col>
                    <Col xs={12} sm={12} md={8} lg={4}>
                        <Card size="small">
                            <Text type="secondary">Tác nhân hoạt động</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>{run.active_agent_count}</div>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                {zones.length} Khu vực (Zero Bắc Kinh)
                            </Text>
                        </Card>
                    </Col>
                    <Col xs={12} sm={12} md={8} lg={5}>
                        <Card size="small">
                            <Text type="secondary">Sự vụ Cư dân ↔ BQL</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>
                                {incidents.length} <Text type="secondary" style={{ fontSize: 14 }}>({openIncidentsCount} mở)</Text>
                            </div>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Giao tiếp COMM: {stream_counts.COMM}
                            </Text>
                        </Card>
                    </Col>
                    <Col xs={12} sm={12} md={12} lg={5}>
                        <Card size="small">
                            <Text type="secondary">Thao tác Web / Kênh ngoài</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>
                                {stream_counts.WEB} Web · {stream_counts.ATLAS} Atlas · {stream_counts.CHANNEL || 0} Kênh
                            </div>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Playwright + Gateway & EvidenceAtlas
                            </Text>
                        </Card>
                    </Col>
                    <Col xs={24} sm={24} md={12} lg={5}>
                        <Card
                            size="small"
                            hoverable
                            onClick={() => setCostDrawerOpen(true)}
                            extra={<Button type="link" size="small" style={{ padding: 0 }}>Chi tiết</Button>}
                        >
                            <Text type="secondary"><DollarOutlined /> Chi phí Token</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>
                                ${cost.cost_usd.toFixed(4)}
                            </div>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                ~{cost.cost_vnd.toLocaleString()} đ · Cache {(cost.cache_hit_rate * 100).toFixed(1)}% ({budgetPct}% trần)
                            </Text>
                        </Card>
                    </Col>
                </Row>

                <Card size="small">
                    <Tabs
                        activeKey={activeTab}
                        onChange={setActiveTab}
                        items={[
                            {
                                key: "research_dashboards",
                                label: (
                                    <Space size={6}>
                                        <ExperimentOutlined />
                                        <span>Nghiên cứu &amp; Cảm xúc (Multi-Dashboard)</span>
                                    </Space>
                                ),
                                children: (
                                    <RunResearchDashboardsTab
                                        active={activeTab === "research_dashboards"}
                                        projectId={projectId}
                                        runId={runId}
                                        agents={agent_statuses}
                                        onInspectAgent={openPersonaTimeline}
                                    />
                                ),
                            },
                            {
                                key: "competency",
                                label: (
                                    <Space size={6}>
                                        <ExperimentOutlined />
                                        <span>Đánh giá Năng lực & Tri thức</span>
                                    </Space>
                                ),
                                children: (
                                    <CompetencyEvaluationTab
                                        active={activeTab === "competency"}
                                        projectId={projectId}
                                        runId={runId}
                                        agentFilter={agentFilter}
                                        agents={agent_statuses}
                                        onInspectAgent={openPersonaTimeline}
                                        onClearAgentFilter={() => setAgentFilter("ALL")}
                                    />
                                ),
                            },
                            {
                                key: "scientific_audit",
                                label: (
                                    <Space size={6}>
                                        <SafetyCertificateOutlined />
                                        <span>Kiểm toán Khoa học (8 Méo mó &amp; Nói–Làm)</span>
                                    </Space>
                                ),
                                children: (
                                    <RunScientificAuditTab
                                        active={activeTab === "scientific_audit"}
                                        projectId={projectId}
                                        runId={runId}
                                        agentFilter={agentFilter}
                                        onInspectAgent={openPersonaTimeline}
                                        onClearAgentFilter={() => setAgentFilter("ALL")}
                                    />
                                ),
                            },
                            {
                                key: "overview",
                                label: "Tổng quan & Khu vực",
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        <Row gutter={[12, 12]} align="stretch">
                                            <Col xs={24} lg={liveXRayOpen ? 15 : 24} style={{ minWidth: 0 }}>
                                                <div
                                                    data-testid="live-map-sticky-container"
                                                    style={{
                                                        width: "100%",
                                                        position:
                                                            isDesktopDocked && liveXRayOpen
                                                                ? "sticky"
                                                                : "relative",
                                                        top:
                                                            isDesktopDocked && liveXRayOpen ? 12 : undefined,
                                                        alignSelf: "flex-start",
                                                    }}
                                                >
                                                    {!liveXRayOpen && (
                                                        <div style={{ marginBottom: 8, textAlign: "right" }}>
                                                            <Button
                                                                size="small"
                                                                type="primary"
                                                                ghost
                                                                data-testid="live-open-xray-btn"
                                                                onClick={() => setLiveXRayOpen(true)}
                                                            >
                                                                🌐 Mở Kính X-Quang Xã hội
                                                            </Button>
                                                        </div>
                                                    )}
                                                    <UrbanZoneMap
                                                        projectId={projectId}
                                                        runId={runId}
                                                        hasZoneMapImage={project.has_zone_map_image}
                                                        hasDigitalMap={project.has_digital_map}
                                                        digitalMap={digital_map}
                                                        topologyZones={zones}
                                                        checkpoints={checkpoints || []}
                                                        agentStatuses={agent_statuses}
                                                        recentMovements={recent_movements || []}
                                                        worldEvents={world_events}
                                                        livePhysicalAssets={physical_assets ?? null}
                                                        wsStreamConnected={wsStreamConnected}
                                                        replayCommArcs={liveCommArcs}
                                                        speechBubbles={liveSpeechBubbles}
                                                        selectedAgentId={liveCanvasSelectedAgentId}
                                                        simClockHour={displayClock?.hour ?? null}
                                                        scientificTruth={scientific_truth ?? null}
                                                        visualSimEpochMs={
                                                            isRunningActive
                                                                ? (liveClockOverride?.visualEpochMs ?? currentSimParsed?.epochMs ?? null)
                                                                : (currentSimParsed?.epochMs ?? null)
                                                        }
                                                        onSelectAgent={(aid) => {
                                                            setLiveSelectedAgentId(aid);
                                                            setLiveXRayOpen(true);
                                                        }}
                                                        onQuickWhisperAgent={(ag) => void handleQuickWhisperAgent(ag)}
                                                        onOpenAgentTimeline={openPersonaTimeline}
                                                        onMapUpdated={() => void fetchIncremental(true)}
                                                    />
                                                </div>
                                            </Col>
                                            {liveXRayOpen && (
                                                <Col xs={24} lg={9} style={{ minWidth: 0 }}>
                                                    <DockedMindXRayPanel
                                                        projectId={projectId}
                                                        runId={runId}
                                                        mode="live"
                                                        selectedAgentId={liveSelectedAgentId}
                                                        agent={liveSelectedAgentObj}
                                                        allAgents={agent_statuses}
                                                        currentStepIndex={run.step_count}
                                                        currentClockLabel={displayClock?.time}
                                                        webAppEnabled={project.web_app_enabled}
                                                        webAppName={webAppName}
                                                        societyItems={liveSocietyItems}
                                                        standbySummary={runState?.standby_summary ?? null}
                                                        onSelectAgent={(aid) => setLiveSelectedAgentId(aid)}
                                                        onQuickWhisper={(ag) => void handleQuickWhisperAgent(ag)}
                                                        onOpenFullTimeline={openPersonaTimeline}
                                                        onOpenLightbox={openLightbox}
                                                        onClose={() => setLiveXRayOpen(false)}
                                                        scrollBodyMaxHeight={
                                                            isDesktopDocked
                                                                ? "clamp(340px, calc(100vh - 350px), 470px)"
                                                                : undefined
                                                        }
                                                    />
                                                </Col>
                                            )}
                                        </Row>
                                        <Card size="small" title={`Danh sách Sự vụ Cư dân ↔ BQL (${incidents.length})`}>
                                            <Table
                                                rowKey="incident_id"
                                                columns={incidentColumns}
                                                dataSource={incidents}
                                                pagination={{ pageSize: 8 }}
                                                scroll={{ x: "max-content" }}
                                                locale={{ emptyText: "Chưa phát sinh sự vụ nào" }}
                                            />
                                        </Card>
                                        <Card
                                            size="small"
                                            title={`Trạng thái ${agent_statuses.length} Tác nhân`}
                                            extra={
                                                <Space wrap size={8}>
                                                    {mostActiveAgent && (
                                                        <Tag
                                                            color="volcano"
                                                            icon={<FireOutlined />}
                                                            style={{ cursor: "pointer", marginInlineEnd: 0 }}
                                                            onClick={() => openPersonaTimeline(mostActiveAgent.agent_id)}
                                                        >
                                                            Tích cực nhất: #{mostActiveAgent.agent_id} {mostActiveAgent.full_name} (
                                                            {getAgentTotalActions(mostActiveAgent)} HĐ)
                                                        </Tag>
                                                    )}
                                                    <Segmented
                                                        size="small"
                                                        value={agentTableGroupFilter}
                                                        onChange={(val) =>
                                                            setAgentTableGroupFilter(
                                                                val as "ALL" | "BQL" | "RESIDENT" | "ACTIVE"
                                                            )
                                                        }
                                                        options={[
                                                            { label: "Tất cả", value: "ALL" },
                                                            { label: "BQL", value: "BQL" },
                                                            { label: "Cư dân", value: "RESIDENT" },
                                                            { label: "Có hoạt động", value: "ACTIVE" },
                                                        ]}
                                                    />
                                                    <Button
                                                        size="small"
                                                        icon={
                                                            agentSortMode === "ACTIVITY" ? (
                                                                <SortDescendingOutlined />
                                                            ) : (
                                                                <SortAscendingOutlined />
                                                            )
                                                        }
                                                        onClick={() =>
                                                            setAgentSortMode((prev) =>
                                                                prev === "ACTIVITY" ? "ID" : "ACTIVITY"
                                                            )
                                                        }
                                                    >
                                                        {agentSortMode === "ACTIVITY" ? "Tích cực nhất" : "Theo #ID"}
                                                    </Button>
                                                </Space>
                                            }
                                        >
                                            <Table
                                                rowKey="agent_id"
                                                columns={agentColumns}
                                                dataSource={displayedAgents}
                                                pagination={{ pageSize: 21 }}
                                                scroll={{ x: "max-content" }}
                                                onRow={(row) => ({
                                                    onClick: () => openPersonaTimeline(row.agent_id),
                                                    style: { cursor: "pointer" },
                                                })}
                                            />
                                        </Card>
                                    </Space>
                                ),
                            },
                            {
                                key: "replay",
                                label: (
                                    <Space size={6}>
                                        <VideoCameraOutlined />
                                        <span>Xem lại Video (Replay)</span>
                                    </Space>
                                ),
                                children: (
                                    <RunCinemaReplayPlayer
                                        active={activeTab === "replay"}
                                        projectId={projectId}
                                        runId={runId}
                                        runStatus={run.status}
                                        runStepCount={run.step_count}
                                        livePhysicalAssets={physical_assets ?? null}
                                        externalRefreshNonce={replayRefreshNonce}
                                        onOpenAgentTimeline={openPersonaTimeline}
                                        onOpenLightbox={openLightbox}
                                        onQuickWhisperAgent={(ag) => void handleQuickWhisperAgent(ag)}
                                    />
                                ),
                            },
                            {
                                key: "web",
                                label: (
                                    <Space size={6}>
                                        <GlobalOutlined />
                                        <span>Thao tác Web · {webAppName} ({webEvents.length})</span>
                                    </Space>
                                ),
                                children: webEvents.length === 0 ? (
                                    <Empty description="Chưa ghi nhận thao tác trình duyệt Playwright nào" />
                                ) : (
                                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                        {webEvents.map((ev) => {
                                            const shot = ev.screenshot_file;
                                            return (
                                                <Card key={ev.seq} size="small">
                                                    <Row gutter={[12, 8]} align="middle" justify="space-between">
                                                        <Col xs={24} md={shot ? 17 : 24}>
                                                            <Space wrap size={6}>
                                                                <Tag color={ev.ok ? "blue" : "red"}>#{ev.seq} {ev.action}</Tag>
                                                                {(ev.screenshot_status === "LOADING_TIMEOUT" ||
                                                                    ev.screenshot_status === "LOADING_SPLASH_SUSPECTED") && (
                                                                    <Tag color="orange">
                                                                        {ev.screenshot_status === "LOADING_TIMEOUT"
                                                                            ? "Trang đang tải (Timeout)"
                                                                            : `Nghi màn hình Loading${ev.screenshot_bytes ? ` (${Math.round(ev.screenshot_bytes / 1024)}KB)` : ""}`}
                                                                    </Tag>
                                                                )}
                                                                <Text
                                                                    strong
                                                                    style={ev.agent_id !== null ? { cursor: "pointer", color: "#1d4ed8" } : undefined}
                                                                    onClick={
                                                                        ev.agent_id !== null
                                                                            ? () => openPersonaTimeline(ev.agent_id!)
                                                                            : undefined
                                                                    }
                                                                >
                                                                    {ev.agent_name}
                                                                </Text>
                                                                <Text type="secondary" style={{ fontSize: 12 }}>({ev.role_title})</Text>
                                                                {ev.sim_time && (
                                                                    <Tooltip title={ev.sim_time}>
                                                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                                                            {formatEventSimTime(ev.sim_time)}
                                                                        </Text>
                                                                    </Tooltip>
                                                                )}
                                                            </Space>
                                                            <Paragraph style={{ margin: "6px 0 2px" }}>{ev.summary}</Paragraph>
                                                            {typeof ev.details?.url === "string" && ev.details.url && (
                                                                <Text type="secondary" style={{ fontSize: 12 }}>
                                                                    URL: {ev.details.url}
                                                                </Text>
                                                            )}
                                                        </Col>
                                                        {shot && (
                                                            <Col xs={24} md={7} style={{ textAlign: isMobile ? "left" : "right" }}>
                                                                <img
                                                                    src={getScreenshotUrl(projectId, runId, shot)}
                                                                    alt={ev.summary}
                                                                    loading="eager"
                                                                    style={{
                                                                        width: 160,
                                                                        height: 96,
                                                                        objectFit: "cover",
                                                                        backgroundColor: "#f1f5f9",
                                                                        borderRadius: 6,
                                                                        border: "1px solid #e5e7eb",
                                                                        cursor: "pointer",
                                                                    }}
                                                                    onClick={() => openLightbox(shot, `${ev.agent_name} — ${ev.summary}`)}
                                                                />
                                                            </Col>
                                                        )}
                                                    </Row>
                                                </Card>
                                            );
                                        })}
                                    </Space>
                                ),
                            },
                            {
                                key: "atlas",
                                label: (
                                    <Space size={6}>
                                        <ApiOutlined />
                                        <span>Kênh bên ngoài & CSKH ({atlasEvents.length + channelEvents.length})</span>
                                    </Space>
                                ),
                                children: (
                                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                        <Card size="small" style={{ background: "#f8fafc" }}>
                                            <Row gutter={[12, 8]} align="middle" justify="space-between">
                                                <Col xs={24} md={14}>
                                                    <Space wrap size={8}>
                                                        <Text strong>
                                                            Atlas QA: {stream_counts.ATLAS} · Kênh ngoài: {stream_counts.CHANNEL || 0}
                                                        </Text>
                                                        <Segmented
                                                            size="small"
                                                            value={externalStreamFilter}
                                                            onChange={(val) =>
                                                                setExternalStreamFilter(val as "ALL" | "CHANNEL" | "ATLAS")
                                                            }
                                                            options={[
                                                                { label: `Tất cả (${atlasEvents.length + channelEvents.length})`, value: "ALL" },
                                                                { label: `Kênh ngoài (${channelEvents.length})`, value: "CHANNEL" },
                                                                { label: `CSKH Atlas (${atlasEvents.length})`, value: "ATLAS" },
                                                            ]}
                                                        />
                                                        {agentFilter !== "ALL" && (
                                                            <Checkbox
                                                                checked={exportFilteredOnly}
                                                                onChange={(e) => setExportFilteredOnly(e.target.checked)}
                                                            >
                                                                Chỉ xuất tác nhân đang lọc
                                                            </Checkbox>
                                                        )}
                                                    </Space>
                                                </Col>
                                                <Col
                                                    xs={24}
                                                    md={10}
                                                    style={{
                                                        display: "flex",
                                                        justifyContent: isMobile ? "flex-start" : "flex-end",
                                                    }}
                                                >
                                                    <Space wrap>
                                                        <Button
                                                            icon={<FileMarkdownOutlined />}
                                                            loading={exportingFormat === "markdown"}
                                                            disabled={
                                                                (exportFilteredOnly && agentFilter !== "ALL"
                                                                    ? atlasEvents.length
                                                                    : stream_counts.ATLAS) === 0
                                                            }
                                                            onClick={() => void handleExportAtlasQa("markdown")}
                                                        >
                                                            Xuất Markdown (.md)
                                                        </Button>
                                                        <Button
                                                            icon={<FileTextOutlined />}
                                                            loading={exportingFormat === "json"}
                                                            disabled={
                                                                (exportFilteredOnly && agentFilter !== "ALL"
                                                                    ? atlasEvents.length
                                                                    : stream_counts.ATLAS) === 0
                                                            }
                                                            onClick={() => void handleExportAtlasQa("json")}
                                                        >
                                                            Xuất JSON (.json)
                                                        </Button>
                                                    </Space>
                                                </Col>
                                            </Row>
                                        </Card>

                                        {externalEvents.length === 0 ? (
                                            <Empty description="Chưa có lượt gọi Kênh bên ngoài hoặc EvidenceAtlas nào" />
                                        ) : (
                                            externalEvents.map((ev) => {
                                                if (ev.stream === "CHANNEL") {
                                                    const ckey = String(ev.details?.connector_key || "");
                                                    const opName = String(ev.details?.operation || "");
                                                    const trust = String(ev.details?.trust_level || "");
                                                    const asOf = String(ev.details?.as_of || "");
                                                    const voice = String(ev.details?.persona_voice || ev.details?.error || ev.summary || "");
                                                    return (
                                                        <Card key={ev.seq} size="small">
                                                            <Space wrap size={6}>
                                                                <Tag color={ev.ok ? "geekblue" : "red"}>
                                                                    #{ev.seq} {ev.action}
                                                                </Tag>
                                                                {ckey && <Tag>{ckey}{opName ? `.${opName}` : ""}</Tag>}
                                                                {trust && (
                                                                    <Tag color={trust === "TRUSTED_GUIDANCE" ? "green" : "orange"}>
                                                                        {trust}
                                                                    </Tag>
                                                                )}
                                                                {asOf && <Tag>as_of: {asOf}</Tag>}
                                                                <Text
                                                                    strong
                                                                    style={ev.agent_id !== null ? { cursor: "pointer", color: "#1d4ed8" } : undefined}
                                                                    onClick={
                                                                        ev.agent_id !== null
                                                                            ? () => openPersonaTimeline(ev.agent_id!)
                                                                            : undefined
                                                                    }
                                                                >
                                                                    {ev.agent_name}
                                                                </Text>
                                                            </Space>
                                                            <Paragraph style={{ margin: "6px 0 0" }}>{voice}</Paragraph>
                                                        </Card>
                                                    );
                                                }
                                                const q = formatAtlasText(String(ev.details?.question || ev.summary));
                                                const ans = String(ev.details?.answer || ev.details?.error || "");
                                                const routeHint = String(ev.details?.route_hint || "");
                                                const sessId = String(ev.details?.bot_session_id || "");
                                                const voted = feedbackSent[String(ev.seq)];
                                                return (
                                                    <Card key={ev.seq} size="small">
                                                        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                            <Space wrap size={6}>
                                                                <Tag color={ev.ok ? "cyan" : "red"}>#{ev.seq} {ev.ok ? "Atlas QA" : "Atlas Lỗi"}</Tag>
                                                                <Text
                                                                    strong
                                                                    style={ev.agent_id !== null ? { cursor: "pointer", color: "#1d4ed8" } : undefined}
                                                                    onClick={
                                                                        ev.agent_id !== null
                                                                            ? () => openPersonaTimeline(ev.agent_id!)
                                                                            : undefined
                                                                    }
                                                                >
                                                                    {ev.agent_name}
                                                                </Text>
                                                                {routeHint && <Tag>{routeHint}</Tag>}
                                                                {ev.sim_time && (
                                                                    <Tooltip title={ev.sim_time}>
                                                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                                                            {formatEventSimTime(ev.sim_time)}
                                                                        </Text>
                                                                    </Tooltip>
                                                                )}
                                                                {sessId && <Text type="secondary" style={{ fontSize: 11 }}>session: {sessId.slice(0, 12)}</Text>}
                                                            </Space>
                                                            {ev.ok && (
                                                                <Space size={4}>
                                                                    <Button
                                                                        size="small"
                                                                        type={voted === "LIKE" ? "primary" : "default"}
                                                                        icon={<LikeOutlined />}
                                                                        onClick={() => void handleVote(ev, "LIKE")}
                                                                    >
                                                                        Hữu ích
                                                                    </Button>
                                                                    <Button
                                                                        size="small"
                                                                        danger={voted === "DISLIKE"}
                                                                        icon={<DislikeOutlined />}
                                                                        onClick={() => void handleVote(ev, "DISLIKE")}
                                                                    >
                                                                        Chưa ổn
                                                                    </Button>
                                                                </Space>
                                                            )}
                                                        </Space>
                                                        <div style={{ marginTop: 8, background: "#f8fafc", padding: 8, borderRadius: 6 }}>
                                                            <Text strong>Câu hỏi BQL:</Text> <Text>{q}</Text>
                                                        </div>
                                                        {ans && (
                                                            <div
                                                                style={{
                                                                    marginTop: 6,
                                                                    background: ev.ok === false ? "#fef2f2" : "#f0fdf4",
                                                                    border: ev.ok === false ? "1px solid #fecaca" : "1px solid #bbf7d0",
                                                                    padding: "8px 10px",
                                                                    borderRadius: 6,
                                                                }}
                                                            >
                                                                <Text strong style={{ display: "block", marginBottom: 4 }}>
                                                                    {ev.ok === false ? "Lỗi phản hồi CSKH Atlas:" : "Trả lời CSKH Atlas:"}
                                                                </Text>
                                                                {ev.ok === false ? (
                                                                    <Text type="danger">{formatAtlasText(ans)}</Text>
                                                                ) : (
                                                                    <MarkdownWithMermaid content={ans} />
                                                                )}
                                                            </div>
                                                        )}
                                                    </Card>
                                                );
                                            })
                                        )}
                                    </Space>
                                ),
                            },
                            {
                                key: "comm",
                                label: (
                                    <Space size={6}>
                                        <CommentOutlined />
                                        <span>Giao tiếp Cư dân ↔ Lễ tân ({commEvents.length})</span>
                                    </Space>
                                ),
                                children: commEvents.length === 0 ? (
                                    <Empty description="Chưa ghi nhận hội thoại cư dân hay điều phối nội bộ nào" />
                                ) : (
                                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                        {commEvents.map((ev) => (
                                            <Card key={ev.seq} size="small">
                                                <Space wrap size={6}>
                                                    <Tag color={ev.stream === "INCIDENT" ? "volcano" : "purple"}>
                                                        #{ev.seq} {ev.action}
                                                    </Tag>
                                                    <Text
                                                        strong
                                                        style={ev.agent_id !== null ? { cursor: "pointer", color: "#1d4ed8" } : undefined}
                                                        onClick={
                                                            ev.agent_id !== null
                                                                ? () => openPersonaTimeline(ev.agent_id!)
                                                                : undefined
                                                        }
                                                    >
                                                        {ev.agent_name}
                                                    </Text>
                                                    {ev.sim_time && (
                                                        <Tooltip title={ev.sim_time}>
                                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                                {formatEventSimTime(ev.sim_time)}
                                                            </Text>
                                                        </Tooltip>
                                                    )}
                                                </Space>
                                                <Paragraph style={{ margin: "6px 0 0" }}>{ev.summary}</Paragraph>
                                            </Card>
                                        ))}
                                    </Space>
                                ),
                            },
                            {
                                key: "social",
                                label: (
                                    <Space size={6}>
                                        <TeamOutlined />
                                        <span>Mạng xã hội ({stream_counts.SOCIAL || socialEventsStream.length})</span>
                                    </Space>
                                ),
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        <Row gutter={[12, 12]}>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Tổng tin tức / Thông điệp</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700 }}>
                                                        {runState?.social_summary?.total_information_items ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Bài nhóm chat tòa</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700 }}>
                                                        {runState?.social_summary?.total_group_posts ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Tin nhắn trực tiếp</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700 }}>
                                                        {runState?.social_summary?.total_direct_social_messages ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Hộ gia đình (Sơ tán)</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700 }}>
                                                        {runState?.social_summary?.total_households ?? 0} ({runState?.social_summary?.evacuating_households ?? 0})
                                                    </div>
                                                </Card>
                                            </Col>
                                        </Row>
                                        <Row gutter={[12, 12]}>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Độ tin cậy TB (Trust)</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700, color: "#1d4ed8" }}>
                                                        {((runState?.social_summary?.avg_trust_score ?? 0) * 100).toFixed(0)}%
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Lời hứa vỡ</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700, color: (runState?.social_summary?.broken_promises_total ?? 0) > 0 ? "#cf1322" : undefined }}>
                                                        {runState?.social_summary?.broken_promises_total ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Biến tấu tin đồn</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700, color: "#d46b08" }}>
                                                        {runState?.social_summary?.rumor_drift_count ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                            <Col xs={12} sm={6}>
                                                <Card size="small">
                                                    <Text type="secondary">Tán gẫu đời thường</Text>
                                                    <div style={{ fontSize: 18, fontWeight: 700, color: "#389e0d" }}>
                                                        {runState?.social_summary?.mundane_chats_count ?? 0}
                                                    </div>
                                                </Card>
                                            </Col>
                                        </Row>
                                        {(runState?.social_summary?.trust_edges?.length ?? 0) > 0 && (
                                            <Card size="small" title="Tiến hóa Niềm tin & Ấm áp (Social Trust Graph · Wave H2)">
                                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                                    {(runState?.social_summary?.trust_edges ?? []).slice(0, 12).map((ed, idx) => (
                                                        <div key={`${ed.src_id}-${ed.dst_id}-${idx}`} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
                                                            <Space size={6} wrap>
                                                                <Text strong>{ed.src_name}</Text>
                                                                <Text type="secondary">→</Text>
                                                                <Text strong>{ed.dst_name}</Text>
                                                                <Tag style={{ marginInlineEnd: 0, fontSize: 10 }}>{ed.relation}</Tag>
                                                                <Tag color={ed.last_sentiment === "warm" ? "green" : ed.last_sentiment === "resentful" || ed.last_sentiment === "tense" ? "red" : "default"} style={{ marginInlineEnd: 0, fontSize: 10 }}>
                                                                    {ed.last_sentiment}
                                                                </Tag>
                                                                {ed.broken_promise_count > 0 && (
                                                                    <Tag color="red" style={{ marginInlineEnd: 0, fontSize: 10 }}>
                                                                        Vỡ hứa ×{ed.broken_promise_count}
                                                                    </Tag>
                                                                )}
                                                            </Space>
                                                            <Space size={8}>
                                                                <Text type="secondary">Tin cậy: <strong>{Math.round(ed.trust_score * 100)}%</strong></Text>
                                                                <Text type="secondary">Ấm áp: <strong>{ed.emotional_warmth >= 0 ? "+" : ""}{ed.emotional_warmth.toFixed(2)}</strong></Text>
                                                                <Text type="secondary">({ed.interaction_count} lượt)</Text>
                                                            </Space>
                                                        </div>
                                                    ))}
                                                </Space>
                                            </Card>
                                        )}
                                        {(runState?.social_summary?.rumor_traces?.length ?? 0) > 0 && (
                                            <Card size="small" title="Truy vết Biến tấu Tin đồn (Perspective Rumor Drift · Hop 0 → Hop 2+)">
                                                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                    {(runState?.social_summary?.rumor_traces ?? []).map((tr) => (
                                                        <Card key={tr.root_item_id} size="small" type="inner" title={`${tr.root_item_id} · ${tr.topic} (Drift tối đa ${(tr.max_drift_score * 100).toFixed(0)}%)`}>
                                                            <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                                                {tr.hops.map((hp) => (
                                                                    <div key={hp.item_id} style={{ fontSize: 12 }}>
                                                                        <Tag color={hp.hop_count >= 2 ? "orange" : "blue"} style={{ fontSize: 10 }}>Hop {hp.hop_count}</Tag>
                                                                        <Tag style={{ fontSize: 10 }}>{hp.channel}</Tag>
                                                                        <Tag style={{ fontSize: 10 }}>Tin: {Math.round(hp.credibility * 100)}%</Tag>
                                                                        {hp.drift_markers.map((mk) => (
                                                                            <Tag key={mk} color="volcano" style={{ fontSize: 10 }}>{mk}</Tag>
                                                                        ))}
                                                                        <Text style={{ marginLeft: 4 }}>{hp.content}</Text>
                                                                    </div>
                                                                ))}
                                                            </Space>
                                                        </Card>
                                                    ))}
                                                </Space>
                                            </Card>
                                        )}
                                        {socialEventsStream.length === 0 ? (
                                            <Empty description="Chưa ghi nhận lan truyền tin hay tương tác mạng xã hội nào trong Run này" />
                                        ) : (
                                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                {socialEventsStream.map((ev) => (
                                                    <Card key={ev.seq} size="small">
                                                        <Space wrap size={6}>
                                                            <Tag color="magenta">#{ev.seq} {ev.action}</Tag>
                                                            <Text
                                                                strong
                                                                style={ev.agent_id !== null ? { cursor: "pointer", color: "#1d4ed8" } : undefined}
                                                                onClick={
                                                                    ev.agent_id !== null
                                                                        ? () => openPersonaTimeline(ev.agent_id!)
                                                                        : undefined
                                                                }
                                                            >
                                                                {ev.agent_name}
                                                            </Text>
                                                            {ev.sim_time && (
                                                                <Text type="secondary" style={{ fontSize: 11 }}>
                                                                    {formatEventSimTime(ev.sim_time)}
                                                                </Text>
                                                            )}
                                                        </Space>
                                                        <Paragraph style={{ margin: "6px 0 0" }}>{ev.summary}</Paragraph>
                                                    </Card>
                                                ))}
                                            </Space>
                                        )}
                                    </Space>
                                ),
                            },
                            {
                                key: "world",
                                label: (
                                    <Space size={6}>
                                        <FireOutlined />
                                        <span>Sự kiện Thế giới ({stream_counts.WORLD || worldEventsStream.length})</span>
                                    </Space>
                                ),
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        {(world_events?.active_events?.length || 0) > 0 && (
                                            <Alert
                                                type="error"
                                                showIcon
                                                message={`Đang diễn ra ${world_events?.active_events?.length} sự kiện thế giới`}
                                                description={
                                                    <Space wrap>
                                                        {world_events?.active_events?.map((ev) => (
                                                            <Tag key={ev.event_id} color="red">
                                                                {ev.name} ({ev.current_phase || "active"}) · {(ev.target_zones || []).join(", ")}
                                                            </Tag>
                                                        ))}
                                                    </Space>
                                                }
                                            />
                                        )}
                                        {worldEventsStream.length === 0 ? (
                                            <Empty description="Chưa ghi nhận sự kiện thế giới hay cảnh báo PADM nào trong Run này" />
                                        ) : (
                                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                {worldEventsStream.map((ev) => (
                                                    <Card key={ev.seq} size="small">
                                                        <Space wrap size={6}>
                                                            <Tag color="red">#{ev.seq} {ev.action}</Tag>
                                                            <Text strong>{ev.agent_name}</Text>
                                                            {ev.sim_time && (
                                                                <Text type="secondary" style={{ fontSize: 11 }}>
                                                                    {formatEventSimTime(ev.sim_time)}
                                                                </Text>
                                                            )}
                                                        </Space>
                                                        <Paragraph style={{ margin: "6px 0 0" }}>{ev.summary}</Paragraph>
                                                    </Card>
                                                ))}
                                            </Space>
                                        )}
                                    </Space>
                                ),
                            },
                        ]}
                    />
                </Card>
            </Space>

            <Drawer
                title="Chi tiết Chi phí Token & Ngân sách (USD / VND)"
                placement="right"
                styles={{ wrapper: { width: isMobile ? "100%" : 780 } }}
                open={costDrawerOpen}
                onClose={() => setCostDrawerOpen(false)}
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Descriptions bordered size="small" column={isMobile ? 1 : 2}>
                        <Descriptions.Item label="Tổng chi phí (USD)">${cost.cost_usd.toFixed(5)}</Descriptions.Item>
                        <Descriptions.Item label="Quy đổi VND">{cost.cost_vnd.toLocaleString()} đ (tỷ giá {cost.usd_to_vnd.toLocaleString()})</Descriptions.Item>
                        <Descriptions.Item label="Tiết kiệm nhờ Prompt Cache">
                            ${cost.saved_by_cache_usd.toFixed(5)} (~{cost.saved_by_cache_vnd.toLocaleString()} đ)
                        </Descriptions.Item>
                        <Descriptions.Item label="Tỷ lệ Cache Hit">{(cost.cache_hit_rate * 100).toFixed(1)}%</Descriptions.Item>
                        <Descriptions.Item label="Tổng Calls">{cost.totals.calls.toLocaleString()}</Descriptions.Item>
                        <Descriptions.Item label="Scope">{cost.scope || "current_process"}</Descriptions.Item>
                    </Descriptions>

                    <Card size="small" title="Bảng phân bổ theo từng Model LLM">
                        <Table
                            size="small"
                            rowKey="model"
                            columns={modelColumns}
                            dataSource={modelRows}
                            pagination={false}
                            scroll={{ x: "max-content" }}
                            locale={{ emptyText: "Chưa có dữ liệu tiêu thụ Token trong LLM_STATS.json" }}
                        />
                    </Card>
                </Space>
            </Drawer>

            <Drawer
                title="Bơm Sự kiện Thế giới (Runtime Idempotent Inject)"
                placement={isMobile ? "bottom" : "right"}
                styles={{ wrapper: isMobile ? { height: "85vh" } : { width: 460 } }}
                open={injectDrawerOpen}
                onClose={() => setInjectDrawerOpen(false)}
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }} data-testid="inject-drawer">
                    <Alert
                        type="info"
                        showIcon
                        message={`Mốc hiện tại: Bước ${run.step_count}/${run.total_steps}${sim_clock?.current_sim_time ? ` (${formatEventSimTime(sim_clock.current_sim_time)})` : ""} → Áp tại Bước ${run.step_count + 1}`}
                        description="Hỗ trợ bơm giữa chừng khi RUNNING, PAUSING hoặc PAUSED. Mỗi lệnh có command_id duy nhất (PENDING → APPLIED@tick) để kiểm chứng diễn biến Trước ↔ Sau."
                    />
                    <div>
                        <Text strong>Tầng tiêm sự kiện vi mô (4 Tầng · AC-04):</Text>
                        <Segmented
                            block
                            size="small"
                            style={{ marginTop: 4 }}
                            value={injectTier}
                            onChange={(v) => setInjectTier(v as "zone" | "point_asset" | "agent_group" | "domino")}
                            options={[
                                { label: "1. Vùng", value: "zone" },
                                { label: "2. Tọa độ/Vật thể", value: "point_asset" },
                                { label: "3. Cá nhân", value: "agent_group" },
                                { label: "4. Domino", value: "domino" },
                            ]}
                        />
                    </div>
                    <div>
                        <Text strong>Chọn Mẫu sự kiện:</Text>
                        <Select
                            data-testid="inject-template-select"
                            style={{ width: "100%", marginTop: 4 }}
                            value={injectTemplateKey}
                            onChange={setInjectTemplateKey}
                            options={
                                eventTemplates.length > 0
                                    ? eventTemplates.map((t) => ({ value: t.template_key, label: `${t.name} (${t.template_key})` }))
                                    : [
                                          { value: "flood_basement_b1", label: "Ngập hầm B1 (flood_basement_b1)" },
                                          { value: "apartment_fire", label: "Cháy căn hộ (apartment_fire)" },
                                          { value: "gas_explosion", label: "Sự cố rò rỉ / Cháy nổ kỹ thuật (gas_explosion)" },
                                          { value: "power_water_outage", label: "Mất điện / nước (power_water_outage)" },
                                      ]
                            }
                        />
                    </div>
                    <div>
                        <Text strong>Khu vực ảnh hưởng:</Text>
                        <Select
                            data-testid="inject-zones-select"
                            mode="multiple"
                            style={{ width: "100%", marginTop: 4 }}
                            placeholder="Mặc định chọn Zone đầu tiên nếu bỏ trống"
                            value={injectZones}
                            onChange={setInjectZones}
                            options={zones.map((z) => ({ value: z.zone_key, label: `${z.name} (${z.zone_key})` }))}
                        />
                    </div>
                    {/* Pre-Injection Occupancy & Standby Readiness Card (WI-R3-04) */}
                    {(() => {
                        const targetSet = new Set(injectZones);
                        const activeInside = agent_statuses.filter(
                            (a) =>
                                a.lifecycle_status !== "DORMANT_STANDBY" &&
                                targetSet.has(a.current_zone)
                        );
                        const residentsInside = activeInside.filter((a) => a.group_type === "RESIDENT");
                        const bqlInside = activeInside.filter((a) => a.group_type === "BQL");
                        const hasResidentialTarget = zones.some(
                            (z) =>
                                targetSet.has(z.zone_key) &&
                                (z.zone_type === "TOWER" || z.zone_type === "RESIDENTIAL" || z.zone_key.startsWith("TOWER_"))
                        );
                        const selectedTpl = eventTemplates.find((t) => t.template_key === injectTemplateKey);
                        const standbySpecs = selectedTpl?.standby_roster || [];
                        const standbySummary = runState?.standby_summary;
                        return (
                            <Card
                                size="small"
                                data-testid="inject-occupancy-readiness-card"
                                title="🎯 Kiểm tra Sẵn sàng Hiện trường & Lực lượng 114/115"
                                style={{ background: "#f8fafc", borderColor: "#cbd5e1" }}
                            >
                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                    <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
                                        <span>
                                            Hiện có tại vùng tiêm:{" "}
                                            <Text strong style={{ color: residentsInside.length > 0 ? "#15803d" : "#b91c1c" }}>
                                                {residentsInside.length} Cư dân
                                            </Text>{" "}
                                            · <Text strong>{bqlInside.length} BQL</Text>
                                        </span>
                                        {standbySummary && (() => {
                                            const totalSb = standbySummary.total_standby_agents ?? standbySummary.total_standby ?? 0;
                                            return (
                                                <Tag color={totalSb > 0 ? "green" : "orange"} style={{ margin: 0 }}>
                                                    🚨 Dự phòng: {totalSb} nhân sự ({standbySummary.dormant_count} chờ lệnh)
                                                </Tag>
                                            );
                                        })()}
                                    </div>
                                    {hasResidentialTarget && residentsInside.length === 0 && (
                                        <Alert
                                            type="warning"
                                            showIcon
                                            message="Tòa căn hộ đích hiện có 0 cư dân bên trong!"
                                            description="Nếu tiêm lúc này, cư dân tòa này sẽ không ở tâm chấn. Khuyến nghị chạy chế độ Toàn cư dân (tắt Pilot Mode) hoặc chọn tòa đang có cư dân."
                                        />
                                    )}
                                    {standbySpecs.length > 0 && (
                                        <div style={{ fontSize: 11.5 }}>
                                            <Text strong style={{ display: "block", marginBottom: 4 }}>
                                                Đội dự phòng khai báo kèm mẫu sự kiện ({standbySpecs.length}):
                                            </Text>
                                            <Space wrap size={[4, 4]}>
                                                {standbySpecs.map((u) => (
                                                    <Tag key={u.unit_key} color="volcano" style={{ margin: 0 }}>
                                                        {u.category === "medical" ? "🚑" : "🚒"} {u.label}
                                                    </Tag>
                                                ))}
                                            </Space>
                                            {selectedTpl && projectId && (
                                                <div style={{ marginTop: 6 }}>
                                                    <Button
                                                        size="small"
                                                        loading={syncStandbyBusy}
                                                        data-testid="inject-sync-standby-btn"
                                                        onClick={async () => {
                                                            setSyncStandbyBusy(true);
                                                            try {
                                                                const res = await urbanSimApi.syncEventTemplateStandby(
                                                                    projectId,
                                                                    selectedTpl.id
                                                                );
                                                                message.success(
                                                                    `Đã đồng bộ lực lượng dự phòng (+${res.created_personas} nhân sự, +${res.created_vehicles} phương tiện).`
                                                                );
                                                            } catch (err) {
                                                                message.error(
                                                                    err instanceof Error ? err.message : "Đồng bộ thất bại"
                                                                );
                                                            } finally {
                                                                setSyncStandbyBusy(false);
                                                            }
                                                        }}
                                                    >
                                                        🔄 Đồng bộ lực lượng dự phòng vào dự án
                                                    </Button>
                                                </div>
                                            )}
                                        </div>
                                    )}
                                </Space>
                            </Card>
                        );
                    })()}
                    <div>
                        <Text strong>Chốt đóng cửa thêm (tùy chọn):</Text>
                        <Select
                            mode="multiple"
                            style={{ width: "100%", marginTop: 4 }}
                            value={injectCheckpoints}
                            onChange={setInjectCheckpoints}
                            options={(checkpoints || []).map((c) => ({
                                value: c.checkpoint_key,
                                label: `${c.name} (${c.checkpoint_key})`,
                            }))}
                        />
                    </div>
                    {injectTier === "point_asset" && (
                        <Card size="small" title="Tầng 2: Tọa độ (x, y, floor) & Vật thể đích">
                            <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                <Select
                                    allowClear
                                    style={{ width: "100%" }}
                                    placeholder="Chọn vật thể vật lý cần làm hỏng (tùy chọn)"
                                    value={injectAssetCode}
                                    onChange={(val) => {
                                        setInjectAssetCode(val);
                                        const liveA = val ? physical_assets?.assets?.[val] : undefined;
                                        if (liveA) {
                                            setInjectX(liveA.x_pct);
                                            setInjectY(liveA.y_pct);
                                            setInjectFloor(liveA.floor);
                                        }
                                    }}
                                    options={Object.values(physical_assets?.assets || {}).map((a) => ({
                                        value: a.asset_code,
                                        label: `${a.icon_emoji || "📦"} ${a.name} (${a.asset_code} · Tầng ${a.floor})`,
                                    }))}
                                />
                                <Row gutter={8}>
                                    <Col span={8}>
                                        <Text style={{ fontSize: 11 }}>X (%)</Text>
                                        <InputNumber min={0} max={100} value={injectX} onChange={(v) => setInjectX(Number(v ?? 50))} style={{ width: "100%" }} />
                                    </Col>
                                    <Col span={8}>
                                        <Text style={{ fontSize: 11 }}>Y (%)</Text>
                                        <InputNumber min={0} max={100} value={injectY} onChange={(v) => setInjectY(Number(v ?? 50))} style={{ width: "100%" }} />
                                    </Col>
                                    <Col span={8}>
                                        <Text style={{ fontSize: 11 }}>Tầng (floor)</Text>
                                        <InputNumber min={-3} max={40} value={injectFloor} onChange={(v) => setInjectFloor(Number(v ?? 0))} style={{ width: "100%" }} />
                                    </Col>
                                </Row>
                            </Space>
                        </Card>
                    )}
                    {injectTier === "agent_group" && (
                        <Card size="small" title="Tầng 3: Tiêm đích danh Cá nhân / Nhóm">
                            <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                <Select
                                    mode="multiple"
                                    style={{ width: "100%" }}
                                    placeholder="Chọn nhân vật chịu tác động trực tiếp"
                                    value={injectTargetAgents}
                                    onChange={setInjectTargetAgents}
                                    options={agent_statuses.map((a) => ({
                                        value: a.agent_id,
                                        label: `#${a.agent_id} ${a.full_name} (${a.role_title})`,
                                    }))}
                                />
                                <Input.TextArea
                                    rows={2}
                                    value={injectWhisperThought}
                                    onChange={(e) => setInjectWhisperThought(e.target.value)}
                                    placeholder="Suy nghĩ / tín hiệu trực tiếp tới đúng nhân vật đã chọn..."
                                />
                            </Space>
                        </Card>
                    )}
                    {injectTier === "domino" && (
                        <Card size="small" title="Tầng 4: Luật Chuỗi Domino Dây chuyền">
                            <Row gutter={8}>
                                <Col span={10}>
                                    <Text style={{ fontSize: 11 }}>Độ trễ (phút)</Text>
                                    <InputNumber min={1} max={180} value={injectDominoDelay} onChange={(v) => setInjectDominoDelay(Number(v ?? 15))} style={{ width: "100%" }} />
                                </Col>
                                <Col span={14}>
                                    <Text style={{ fontSize: 11 }}>Sự kiện kích hoạt kế tiếp</Text>
                                    <Input value={injectDominoSpawn} onChange={(e) => setInjectDominoSpawn(e.target.value)} />
                                </Col>
                            </Row>
                        </Card>
                    )}
                    <Card size="small" title="Bán kính Cảm nhận Đa giác quan (Zero-Telepathy · INV-P02)">
                        <Row gutter={8}>
                            <Col span={8}>
                                <Text style={{ fontSize: 11 }}>Nhìn (%)</Text>
                                <InputNumber min={2} max={100} value={injectSightRadius} onChange={(v) => setInjectSightRadius(Number(v ?? 18))} style={{ width: "100%" }} />
                            </Col>
                            <Col span={8}>
                                <Text style={{ fontSize: 11 }}>Nghe (%)</Text>
                                <InputNumber min={2} max={100} value={injectHearRadius} onChange={(v) => setInjectHearRadius(Number(v ?? 28))} style={{ width: "100%" }} />
                            </Col>
                            <Col span={8}>
                                <Text style={{ fontSize: 11, display: "block" }}>Loa/App</Text>
                                <Switch checked={injectDigitalBroadcast} onChange={setInjectDigitalBroadcast} checkedChildren="Bật" unCheckedChildren="Tắt" />
                            </Col>
                        </Row>
                    </Card>
                    <div>
                        <Text strong>Mức độ (Severity 0.1 → 1.0):</Text>
                        <InputNumber
                            min={0.1}
                            max={1.0}
                            step={0.05}
                            style={{ width: "100%", marginTop: 4 }}
                            value={injectSeverity}
                            onChange={(v) => setInjectSeverity(Number(v ?? 0.8))}
                        />
                    </div>
                    <div>
                        <Text strong>Ghi chú thời điểm / kịch bản (tùy chọn):</Text>
                        <Input
                            data-testid="inject-note-input"
                            style={{ marginTop: 4 }}
                            value={injectNote}
                            onChange={(e) => setInjectNote(e.target.value)}
                            placeholder="vd: Tiêm giữa chừng lúc 08:20 (Bước 3): Cháy nổ Tháp ZA"
                        />
                    </div>
                    <Button
                        data-testid="inject-drawer-submit-btn"
                        type="primary"
                        danger
                        icon={<ThunderboltOutlined />}
                        loading={injectBusy}
                        onClick={() => void handleInjectSubmit()}
                        block
                    >
                        Kích hoạt Sự kiện tại biên tick kế
                    </Button>

                    <Card size="small" title={`Lệnh đã gửi (${(world_events?.pending_commands?.length || 0) + (world_events?.applied_commands?.length || 0)})`}>
                        {[...(world_events?.pending_commands || []), ...(world_events?.applied_commands || [])].length === 0 ? (
                            <Text type="secondary">Chưa có lệnh inject nào.</Text>
                        ) : (
                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                {[...(world_events?.pending_commands || []), ...(world_events?.applied_commands || [])].map((cmd) => (
                                    <div key={cmd.command_id} style={{ fontSize: 12, borderBottom: "1px solid #f1f5f9", paddingBottom: 4 }}>
                                        <Tag color={cmd.status === "APPLIED" ? "green" : "orange"}>
                                            {cmd.status}
                                            {cmd.applied_tick ? `@B${cmd.applied_tick}` : ""}
                                            {cmd.applied_sim_time ? ` · ${formatEventSimTime(cmd.applied_sim_time)}` : ""}
                                        </Tag>
                                        <Text code>{cmd.template_key}</Text> → {(cmd.target_zones || []).join(", ") || "mặc định"}
                                        {cmd.note ? (
                                            <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>{cmd.note}</div>
                                        ) : null}
                                    </div>
                                ))}
                            </Space>
                        )}
                    </Card>
                </Space>
            </Drawer>

            <Modal
                open={whisperModalOpen}
                title="Thì thầm Ý nghĩ Nội tâm (WhisperStep · Gate G4 INV-H07)"
                onCancel={() => setWhisperModalOpen(false)}
                okText="Gieo suy nghĩ vào ký ức"
                confirmLoading={whisperBusy}
                onOk={async () => {
                    if (!projectId || !runId) return;
                    if (!whisperThought.trim()) {
                        message.warning("Vui lòng nhập nội dung suy nghĩ nội tâm.");
                        return;
                    }
                    setWhisperBusy(true);
                    try {
                        const res = await urbanSimApi.sendRunWhisper(projectId, runId, {
                            thought: whisperThought.trim(),
                            target_agent_ids: whisperAgents.length > 0 ? whisperAgents : null,
                            poignancy: whisperPoignancy,
                            branch_label: whisperBranch.trim() || null,
                        });
                        message.success(`Đã gieo Whisper tới ${res.records.length} nhân vật.`);
                        setWhisperThought("");
                        const latest = await urbanSimApi.listRunWhispers(projectId, runId);
                        setWhisperHistory(latest);
                        setReplayRefreshNonce((n) => n + 1);
                        void fetchIncremental(true);
                    } catch (err) {
                        message.error(err instanceof Error ? err.message : "Không thể gửi Whisper");
                    } finally {
                        setWhisperBusy(false);
                    }
                }}
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Alert
                        type="info"
                        showIcon
                        message="Gieo suy nghĩ nội tâm (Không ép lệnh cứng)"
                        description="Ý nghĩ được ghi vào memory/episodes.jsonl (source=whisper_intervention). Nhân vật vẫn tự quyết định hành động tiếp theo theo tính cách thật."
                    />
                    <div>
                        <Text strong>Nhân vật nhận suy nghĩ (bỏ trống = toàn bộ):</Text>
                        <Select
                            mode="multiple"
                            allowClear
                            style={{ width: "100%", marginTop: 4 }}
                            placeholder="Chọn 1 hoặc nhiều nhân vật"
                            value={whisperAgents}
                            onChange={(vals) => setWhisperAgents(vals)}
                            options={agent_statuses.map((a) => ({
                                value: a.agent_id,
                                label: `#${a.agent_id} ${a.full_name}`,
                            }))}
                        />
                    </div>
                    <div>
                        <Text strong>Nội dung suy nghĩ nội tâm (ngôi thứ nhất):</Text>
                        <Input.TextArea
                            rows={3}
                            style={{ marginTop: 4 }}
                            value={whisperThought}
                            onChange={(e) => setWhisperThought(e.target.value)}
                            placeholder="vd: Mình nhớ hôm qua nhiều người phàn nàn màn hình gửi đơn bị chậm, hay là mình kiểm tra lại hoặc gọi thẳng lễ tân?"
                        />
                    </div>
                    <Row gutter={12}>
                        <Col span={12}>
                            <Text strong>Độ nổi bật (Poignancy):</Text>
                            <InputNumber
                                min={0.1}
                                max={1.0}
                                step={0.05}
                                style={{ width: "100%", marginTop: 4 }}
                                value={whisperPoignancy}
                                onChange={(v) => setWhisperPoignancy(Number(v ?? 0.85))}
                            />
                        </Col>
                        <Col span={12}>
                            <Text strong>Nhãn nhánh phản thực tế:</Text>
                            <Input
                                style={{ marginTop: 4 }}
                                value={whisperBranch}
                                onChange={(e) => setWhisperBranch(e.target.value)}
                            />
                        </Col>
                    </Row>
                    {whisperHistory.length > 0 && (
                        <Card size="small" title={`Lịch sử Whisper đã gieo (${whisperHistory.length})`}>
                            <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                {whisperHistory.slice(0, 5).map((w) => (
                                    <div key={w.whisper_id} style={{ fontSize: 12, borderBottom: "1px solid #f1f5f9", paddingBottom: 4 }}>
                                        <Tag color="purple">Agent #{w.agent_id}</Tag>
                                        {w.branch_label && <Tag>{w.branch_label}</Tag>}
                                        <Text>{w.thought}</Text>
                                    </div>
                                ))}
                            </Space>
                        </Card>
                    )}
                </Space>
            </Modal>

            <PersonaTimelineDrawer
                open={timelineAgentId !== null}
                projectId={projectId}
                runId={runId}
                agentId={timelineAgentId}
                agents={agent_statuses}
                onClose={() => setTimelineAgentId(null)}
                onSelectAgent={(aid) => setTimelineAgentId(aid)}
                onOpenLightbox={openLightbox}
            />

            <Modal
                open={Boolean(lightboxSrc)}
                title={lightboxCaption || "Ảnh chụp màn hình Web App"}
                footer={null}
                centered
                destroyOnHidden
                zIndex={1200}
                getContainer={() => document.body}
                styles={{
                    mask: { backgroundColor: "rgba(15, 23, 42, 0.78)", backdropFilter: "blur(2px)" },
                    container: { backgroundColor: "#ffffff" },
                }}
                width={isMobile ? "96%" : 960}
                onCancel={() => setLightboxSrc(null)}
            >
                {lightboxSrc && (
                    <img
                        src={lightboxSrc}
                        alt={lightboxCaption}
                        style={{ width: "100%", maxHeight: "75vh", objectFit: "contain", borderRadius: 6 }}
                    />
                )}
            </Modal>
        </div>
    );
}
