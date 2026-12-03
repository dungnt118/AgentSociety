import {
    AimOutlined,
    ArrowLeftOutlined,
    BulbOutlined,
    CloseOutlined,
    CommentOutlined,
    DesktopOutlined,
    EnvironmentOutlined,
    GlobalOutlined,
    HistoryOutlined,
    SearchOutlined,
    ThunderboltOutlined,
    UserOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Badge,
    Button,
    Card,
    Empty,
    Input,
    Progress,
    Segmented,
    Select,
    Space,
    Spin,
    Tabs,
    Tag,
    Typography,
} from "antd";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchCustom, WITH_AUTH } from "../../../components/fetch";
import {
    AgentStatusRow,
    getScreenshotUrl,
    PlaybackEventCue,
    StandbySummaryInfo,
} from "../../../services/urbanSimApi";
import { resolveAgentIconFE } from "../utils/playbackEngine";
import { PersonaInterviewTab } from "./PersonaInterviewTab";

const { Text, Paragraph } = Typography;

export interface SocietyXRayItem {
    id: string;
    seq?: number;
    t_ms?: number;
    clock_label: string;
    step_index?: number | null;
    agent_id: number | null;
    agent_name: string;
    group_type?: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY" | "SYSTEM" | string;
    avatar_icon?: string;
    stream: string;
    action: string;
    summary: string;
    zone_key?: string | null;
    ok?: boolean;
    is_alert?: boolean;
    is_standby_dispatch?: boolean;
}

export interface DockedMindXRayPanelProps {
    projectId: string;
    runId: string;
    selectedAgentId?: number | "ALL" | null;
    agent: AgentStatusRow | null;
    allAgents: AgentStatusRow[];
    mode: "live" | "replay";
    currentStepIndex?: number | null;
    currentClockLabel?: string;
    pipCue?: PlaybackEventCue | null;
    pipImgUrl?: string | null;
    webAppEnabled?: boolean;
    webAppName?: string;
    societyItems?: SocietyXRayItem[];
    visibleCueEndIdx?: number;
    standbySummary?: StandbySummaryInfo | null;
    onSelectAgent: (agentId: number | "ALL") => void;
    followAgentId?: number | null;
    onToggleFollowAgent?: (agentId: number | null) => void;
    onQuickWhisper?: (agent: AgentStatusRow) => void;
    onOpenFullTimeline: (agentId: number) => void;
    onOpenLightbox?: (filename: string, caption: string) => void;
    onClose?: () => void;
    scrollBodyMaxHeight?: number | string;
}

const THOUGHT_SOURCE_META: Record<string, { label: string; color: string; bg: string; border: string }> = {
    gpu_stance: {
        label: "GPU Hành vi (Tự nhủ)",
        color: "#7c3aed",
        bg: "#faf5ff",
        border: "#d8b4fe",
    },
    whisper: {
        label: "Lời thì thầm (Whisper)",
        color: "#0891b2",
        bg: "#ecfeff",
        border: "#67e8f9",
    },
    reflection: {
        label: "Phản tư bậc cao",
        color: "#9333ea",
        bg: "#fdf4ff",
        border: "#e9d5ff",
    },
    react: {
        label: "Suy nghĩ ReAct",
        color: "#1d4ed8",
        bg: "#eff6ff",
        border: "#bfdbfe",
    },
    episode: {
        label: "Ký ức bước hiện tại",
        color: "#475569",
        bg: "#f8fafc",
        border: "#cbd5e1",
    },
};

const IMPULSE_LABELS_VI: Record<string, { label: string; color: string }> = {
    act_direct: { label: "Hành động trực tiếp", color: "blue" },
    hesitate_and_verify: { label: "Thử thận trọng", color: "geekblue" },
    ask_colleague: { label: "Hỏi đồng nghiệp", color: "cyan" },
    ask_support: { label: "Hỏi CSKH", color: "purple" },
    defer_later: { label: "Tạm hoãn", color: "orange" },
    abandon_task: { label: "Tạm dừng / Bỏ dở", color: "red" },
    refuse_request: { label: "Từ chối / Phản biện", color: "volcano" },
    socialize_mundane: { label: "Trò chuyện đời thường", color: "green" },
};

const EMOTION_LABELS_VI: Record<string, string> = {
    calm: "Bình tĩnh",
    focused: "Tập trung",
    hesitant: "Ngập ngừng",
    annoyed: "Sốt ruột",
    overwhelmed: "Quá tải",
    skeptical: "Hoài nghi",
    empathetic: "Đồng cảm",
};

function renderMiniStressSparkline(
    pts: Array<{ step: number; stress: number; mood: number }>
): React.ReactNode {
    if (!pts || pts.length < 2) return null;
    const w = 220;
    const h = 28;
    const pad = 2;
    const n = pts.length;
    const toPoints = (getter: (p: { stress: number; mood: number }) => number) =>
        pts
            .map((p, idx) => {
                const x = pad + (idx / Math.max(1, n - 1)) * (w - pad * 2);
                const val = Math.max(0, Math.min(1, Number(getter(p) ?? 0)));
                const y = h - pad - val * (h - pad * 2);
                return `${x.toFixed(1)},${y.toFixed(1)}`;
            })
            .join(" ");
    return (
        <div style={{ marginTop: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "#64748b", marginBottom: 2 }}>
                <span>Diễn biến Stress (đỏ) ↔ Tâm trạng (xanh)</span>
                <span>{n} bước</span>
            </div>
            <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ display: "block", background: "#ffffff", borderRadius: 4, border: "1px solid #e2e8f0" }}>
                <polyline fill="none" stroke="#10b981" strokeWidth="1.5" strokeDasharray="3,2" points={toPoints((p) => p.mood)} />
                <polyline fill="none" stroke="#ef4444" strokeWidth="1.8" points={toPoints((p) => p.stress)} />
            </svg>
        </div>
    );
}

function extractShotName(url: string | null | undefined): string | null {
    if (!url) return null;
    const clean = url.split("?")[0];
    const parts = clean.split("/").filter(Boolean);
    const last = parts[parts.length - 1];
    return last ? decodeURIComponent(last) : null;
}

const STREAM_BADGE_META: Record<string, { label: string; color: string }> = {
    WORLD: { label: "Sự cố", color: "red" },
    INCIDENT: { label: "Sự cố", color: "volcano" },
    MIND: { label: "Nội tâm", color: "purple" },
    HUMAN: { label: "Trạng thái", color: "magenta" },
    COMM: { label: "Giao tiếp", color: "blue" },
    SOCIAL: { label: "Xã hội", color: "cyan" },
    MOVE: { label: "Di chuyển", color: "geekblue" },
    WEB: { label: "Phần mềm", color: "gold" },
    ATLAS: { label: "CSKH", color: "lime" },
    ASSET: { label: "Xe/Tài sản", color: "orange" },
    SYSTEM: { label: "Hệ thống", color: "default" },
};

function matchesStreamFilter(item: SocietyXRayItem, filter: string): boolean {
    if (filter === "ALL") return true;
    const st = String(item.stream || "").toUpperCase();
    const act = String(item.action || "").toLowerCase();
    if (filter === "ALERT") {
        return (
            Boolean(item.is_alert) ||
            Boolean(item.is_standby_dispatch) ||
            st === "WORLD" ||
            st === "INCIDENT" ||
            act.includes("emergency") ||
            act.includes("evacuate") ||
            act.includes("inject") ||
            act.includes("fire") ||
            act.includes("hazard")
        );
    }
    if (filter === "MIND") {
        return st === "MIND" || st === "HUMAN" || act.includes("thought") || act.includes("reflect") || act.includes("whisper");
    }
    if (filter === "COMM") {
        return st === "COMM" || st === "SOCIAL" || st === "CHANNEL" || act.includes("message") || act.includes("chat") || act.includes("call");
    }
    if (filter === "MOVE") {
        return st === "MOVE" || st === "ASSET" || act.includes("move") || act.includes("dispatch");
    }
    return true;
}

interface SocietyHistoryStreamProps {
    allAgents: AgentStatusRow[];
    societyItems: SocietyXRayItem[];
    visibleCueEndIdx?: number;
    standbySummary?: StandbySummaryInfo | null;
    onSelectAgent: (agentId: number | "ALL") => void;
    scrollBodyMaxHeight?: number | string;
}

const SocietyHistoryStream = React.memo<SocietyHistoryStreamProps>(
    ({
        allAgents,
        societyItems,
        visibleCueEndIdx,
        standbySummary,
        onSelectAgent,
        scrollBodyMaxHeight,
    }) => {
        const [groupFilter, setGroupFilter] = useState<string>("ALL");
        const [streamFilter, setStreamFilter] = useState<string>("ALL");
        const [searchQuery, setSearchQuery] = useState<string>("");
        const [windowLimit, setWindowLimit] = useState<number>(120);
        const [autoFollow, setAutoFollow] = useState<boolean>(true);
        const [pendingNewCount, setPendingNewCount] = useState<number>(0);

        const listRef = useRef<HTMLDivElement | null>(null);
        const prevVisibleLenRef = useRef<number>(0);

        const effectiveEnd =
            typeof visibleCueEndIdx === "number"
                ? Math.max(0, Math.min(societyItems.length, visibleCueEndIdx))
                : societyItems.length;

        const visiblePool = useMemo(() => {
            if (effectiveEnd >= societyItems.length) return societyItems;
            return societyItems.slice(0, effectiveEnd);
        }, [societyItems, effectiveEnd]);

        const filteredItems = useMemo(() => {
            const q = searchQuery.trim().toLowerCase();
            return visiblePool.filter((it) => {
                if (groupFilter !== "ALL") {
                    const g = String(it.group_type || "").toUpperCase();
                    if (groupFilter === "EMERGENCY_STANDBY") {
                        if (g !== "EMERGENCY_STANDBY" && !it.is_standby_dispatch) return false;
                    } else if (g !== groupFilter) {
                        return false;
                    }
                }
                if (!matchesStreamFilter(it, streamFilter)) return false;
                if (q) {
                    const hay = `${it.agent_name} ${it.summary} ${it.zone_key || ""} ${it.action}`.toLowerCase();
                    if (!hay.includes(q)) return false;
                }
                return true;
            });
        }, [visiblePool, groupFilter, streamFilter, searchQuery]);

        const totalFiltered = filteredItems.length;
        const windowedItems = useMemo(() => {
            if (totalFiltered <= windowLimit) return filteredItems;
            return filteredItems.slice(totalFiltered - windowLimit);
        }, [filteredItems, totalFiltered, windowLimit]);

        const pulseStats = useMemo(() => {
            const nonDormant = allAgents.filter((a) => a.lifecycle_status !== "DORMANT_STANDBY");
            const activeResidents = nonDormant.filter((a) => a.group_type === "RESIDENT").length;
            const activeBql = nonDormant.filter((a) => a.group_type === "BQL").length;
            const activeStandby = nonDormant.filter(
                (a) =>
                    a.group_type === "EMERGENCY_STANDBY" ||
                    a.activation_mode === "standby_reserve"
            ).length;
            const dormantStandby = allAgents.filter((a) => a.lifecycle_status === "DORMANT_STANDBY").length;
            let stressSum = 0;
            let stressCount = 0;
            for (const a of nonDormant) {
                const s = a.human_state?.stress;
                if (typeof s === "number" && Number.isFinite(s)) {
                    stressSum += s;
                    stressCount += 1;
                }
            }
            const avgStressPct = stressCount > 0 ? Math.round((stressSum / stressCount) * 100) : 0;
            return {
                activeTotal: nonDormant.length,
                activeResidents,
                activeBql,
                activeStandby:
                    standbySummary
                        ? (standbySummary.dispatched_count || 0) + (standbySummary.on_scene_count || 0)
                        : activeStandby,
                dormantStandby: standbySummary ? standbySummary.dormant_count || 0 : dormantStandby,
                avgStressPct,
            };
        }, [allAgents, standbySummary]);

        useEffect(() => {
            const delta = totalFiltered - prevVisibleLenRef.current;
            prevVisibleLenRef.current = totalFiltered;
            if (delta > 0) {
                if (autoFollow && listRef.current) {
                    listRef.current.scrollTop = listRef.current.scrollHeight;
                    setPendingNewCount(0);
                } else {
                    setPendingNewCount((prev) => prev + delta);
                }
            } else if (delta < 0) {
                setPendingNewCount(0);
            }
        }, [totalFiltered, autoFollow]);

        const handleScroll = useCallback(() => {
            const el = listRef.current;
            if (!el) return;
            const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
            if (distFromBottom > 48) {
                if (autoFollow) setAutoFollow(false);
            } else {
                if (!autoFollow) setAutoFollow(true);
                if (pendingNewCount > 0) setPendingNewCount(0);
            }
        }, [autoFollow, pendingNewCount]);

        const jumpToLatest = useCallback(() => {
            setAutoFollow(true);
            setPendingNewCount(0);
            if (listRef.current) {
                listRef.current.scrollTop = listRef.current.scrollHeight;
            }
        }, []);

        const feedMaxHeight =
            typeof scrollBodyMaxHeight === "number"
                ? Math.max(220, scrollBodyMaxHeight - 132)
                : scrollBodyMaxHeight
                  ? `calc(${scrollBodyMaxHeight} - 132px)`
                  : 420;

        return (
            <div
                data-testid="xray-society-stream"
                style={{ display: "flex", flexDirection: "column", gap: 8, width: "100%", minWidth: 0 }}
            >
                {/* Society Pulse KPI Strip */}
                <div
                    style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
                        gap: 6,
                        padding: "6px 8px",
                        borderRadius: 8,
                        background: "#f8fafc",
                        border: "1px solid #e2e8f0",
                    }}
                >
                    <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 10.5, color: "#64748b" }}>Đang hoạt động</div>
                        <div style={{ fontSize: 13, fontWeight: 700, color: "#0f172a" }}>
                            {pulseStats.activeTotal}{" "}
                            <span style={{ fontSize: 10.5, fontWeight: 500, color: "#475569" }}>
                                ({pulseStats.activeResidents} CD · {pulseStats.activeBql} BQL)
                            </span>
                        </div>
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 10.5, color: "#64748b" }}>Căng thẳng TB</div>
                        <div
                            style={{
                                fontSize: 13,
                                fontWeight: 700,
                                color: pulseStats.avgStressPct >= 60 ? "#dc2626" : "#ea580c",
                            }}
                        >
                            {pulseStats.avgStressPct}%
                        </div>
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 10.5, color: "#64748b" }}>Lực lượng 114/115</div>
                        <div style={{ fontSize: 12, fontWeight: 700, color: pulseStats.activeStandby > 0 ? "#dc2626" : "#475569" }}>
                            {pulseStats.activeStandby > 0
                                ? `🚨 ${pulseStats.activeStandby} xuất kích`
                                : `⏳ ${pulseStats.dormantStandby} dự phòng`}
                        </div>
                    </div>
                </div>

                {/* Group + Stream Filters & Search */}
                <Space direction="vertical" size={6} style={{ width: "100%", minWidth: 0 }}>
                    <Segmented
                        size="small"
                        block
                        data-testid="xray-society-group-filter"
                        value={groupFilter}
                        onChange={(v) => setGroupFilter(String(v))}
                        options={[
                            { label: "Tất cả", value: "ALL" },
                            { label: "BQL", value: "BQL" },
                            { label: "Cư dân", value: "RESIDENT" },
                            { label: "🚨 114/115", value: "EMERGENCY_STANDBY" },
                        ]}
                    />
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                        <Select
                            size="small"
                            style={{ flex: "1 1 120px", minWidth: 0 }}
                            value={streamFilter}
                            onChange={setStreamFilter}
                            options={[
                                { value: "ALL", label: "Mọi diễn biến" },
                                { value: "ALERT", label: "🚨 Sự cố & Khẩn cấp" },
                                { value: "MIND", label: "💭 Nội tâm & Phản tư" },
                                { value: "COMM", label: "💬 Giao tiếp & Hội thoại" },
                                { value: "MOVE", label: "🚶 Di chuyển & Xe" },
                            ]}
                        />
                        <Input
                            size="small"
                            allowClear
                            prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
                            placeholder="Lọc tên / tòa / sự việc..."
                            style={{ flex: "1.2 1 130px", minWidth: 0 }}
                            value={searchQuery}
                            onChange={(e) => setSearchQuery(e.target.value)}
                        />
                    </div>
                </Space>

                {/* Continuous Chronological History Feed */}
                <div style={{ position: "relative", width: "100%", minWidth: 0 }}>
                    <div
                        ref={listRef}
                        onScroll={handleScroll}
                        data-testid="xray-society-feed-list"
                        style={{
                            maxHeight: feedMaxHeight,
                            overflowY: "auto",
                            overflowX: "hidden",
                            overscrollBehavior: "contain",
                            display: "flex",
                            flexDirection: "column",
                            gap: 6,
                            paddingRight: 2,
                        }}
                    >
                        {totalFiltered > windowedItems.length && (
                            <Button
                                size="small"
                                block
                                type="dashed"
                                onClick={() => setWindowLimit((w) => w + 100)}
                            >
                                ↑ Tải thêm 100 diễn biến cũ hơn (còn {totalFiltered - windowedItems.length})
                            </Button>
                        )}
                        {windowedItems.length === 0 ? (
                            <Empty
                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                description="Chưa có diễn biến nào khớp bộ lọc tại mốc hiện tại."
                                style={{ margin: "16px 0" }}
                            />
                        ) : (
                            windowedItems.map((it) => {
                                const badge = STREAM_BADGE_META[String(it.stream || "SYSTEM").toUpperCase()] || {
                                    label: it.stream || "Diễn biến",
                                    color: "default",
                                };
                                const isUrgent = Boolean(it.is_alert || it.is_standby_dispatch);
                                const isStandby =
                                    it.group_type === "EMERGENCY_STANDBY" || Boolean(it.is_standby_dispatch);
                                return (
                                    <div
                                        key={it.id}
                                        data-testid="xray-society-feed-item"
                                        style={{
                                            padding: "7px 9px",
                                            borderRadius: 8,
                                            background: isStandby
                                                ? "#fef2f2"
                                                : isUrgent
                                                  ? "#fff7ed"
                                                  : "#ffffff",
                                            border: isStandby
                                                ? "1px solid #fca5a5"
                                                : isUrgent
                                                  ? "1px solid #fdba74"
                                                  : "1px solid #e2e8f0",
                                            minWidth: 0,
                                            wordBreak: "break-word",
                                        }}
                                    >
                                        <div
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                justifyContent: "space-between",
                                                gap: 4,
                                                flexWrap: "wrap",
                                                marginBottom: 3,
                                            }}
                                        >
                                            <Space size={4} wrap style={{ minWidth: 0 }}>
                                                <Text type="secondary" style={{ fontSize: 10.5, fontFamily: "monospace" }}>
                                                    {it.clock_label}
                                                </Text>
                                                <Tag
                                                    color={badge.color}
                                                    style={{ marginInlineEnd: 0, fontSize: 10, lineHeight: "16px", paddingInline: 5 }}
                                                >
                                                    {badge.label}
                                                </Tag>
                                                {it.zone_key && (
                                                    <Tag
                                                        style={{ marginInlineEnd: 0, fontSize: 10, lineHeight: "16px", paddingInline: 5 }}
                                                    >
                                                        {it.zone_key}
                                                    </Tag>
                                                )}
                                            </Space>
                                            {it.agent_id !== null && it.agent_id !== undefined && (
                                                <Button
                                                    size="small"
                                                    type="link"
                                                    data-testid={`xray-drilldown-agent-${it.agent_id}`}
                                                    style={{ padding: 0, height: "auto", fontSize: 11 }}
                                                    onClick={() => onSelectAgent(it.agent_id as number)}
                                                >
                                                    Soi 1 người →
                                                </Button>
                                            )}
                                        </div>
                                        <div style={{ fontSize: 12, lineHeight: 1.4, color: "#0f172a" }}>
                                            {it.agent_id !== null && it.agent_id !== undefined ? (
                                                <a
                                                    onClick={(e) => {
                                                        e.preventDefault();
                                                        onSelectAgent(it.agent_id as number);
                                                    }}
                                                    style={{ fontWeight: 600, marginRight: 5, color: isStandby ? "#b91c1c" : "#1d4ed8" }}
                                                >
                                                    {it.avatar_icon ? `${it.avatar_icon} ` : ""}
                                                    #{it.agent_id} {it.agent_name}
                                                </a>
                                            ) : (
                                                <Text strong style={{ marginRight: 5, color: "#b91c1c" }}>
                                                    {it.avatar_icon ? `${it.avatar_icon} ` : "🌐 "}
                                                    {it.agent_name}
                                                </Text>
                                            )}
                                            <span>{it.summary}</span>
                                        </div>
                                    </div>
                                );
                            })
                        )}
                    </div>

                    {!autoFollow && pendingNewCount > 0 && (
                        <Button
                            size="small"
                            type="primary"
                            data-testid="xray-society-jump-latest-btn"
                            onClick={jumpToLatest}
                            style={{
                                position: "sticky",
                                bottom: 6,
                                marginTop: 6,
                                width: "100%",
                                boxShadow: "0 4px 12px rgba(37, 99, 235, 0.28)",
                            }}
                        >
                            ↓ {pendingNewCount} diễn biến mới — Cuộn xuống mới nhất
                        </Button>
                    )}
                </div>
            </div>
        );
    }
);

SocietyHistoryStream.displayName = "SocietyHistoryStream";

export const DockedMindXRayPanel: React.FC<DockedMindXRayPanelProps> = ({
    projectId,
    runId,
    selectedAgentId,
    agent,
    allAgents,
    mode,
    currentStepIndex,
    currentClockLabel,
    pipCue,
    pipImgUrl,
    webAppEnabled = true,
    webAppName = "Ứng dụng Web",
    societyItems = [],
    visibleCueEndIdx,
    standbySummary = null,
    onSelectAgent,
    followAgentId = null,
    onToggleFollowAgent,
    onQuickWhisper,
    onOpenFullTimeline,
    onOpenLightbox,
    onClose,
    scrollBodyMaxHeight,
}) => {
    const [activeTab, setActiveTab] = useState<string>("mind");
    const [liveShotBlob, setLiveShotBlob] = useState<{ src: string; objUrl: string } | null>(null);
    const scrollBodyRef = useRef<HTMLDivElement | null>(null);
    const isAllMode = selectedAgentId === "ALL" || (!agent && selectedAgentId !== 0);
    const currentAgentId = isAllMode ? null : (agent?.agent_id ?? null);

    useEffect(() => {
        if (scrollBodyRef.current) {
            scrollBodyRef.current.scrollTop = 0;
        }
    }, [currentAgentId, activeTab]);

    const wrapScrollableTab = (tabKey: string, content: React.ReactNode) => (
        <div
            ref={activeTab === tabKey ? scrollBodyRef : undefined}
            data-testid={activeTab === tabKey ? "xray-tab-scroll-body" : undefined}
            style={
                scrollBodyMaxHeight !== undefined
                    ? {
                          maxHeight: scrollBodyMaxHeight,
                          overflowY: "auto",
                          overscrollBehavior: "contain",
                          paddingRight: 4,
                      }
                    : undefined
            }
        >
            {content}
        </div>
    );

    const liveShotSrc =
        mode === "live" && agent?.latest_screenshot
            ? getScreenshotUrl(projectId, runId, agent.latest_screenshot)
            : null;

    useEffect(() => {
        if (!WITH_AUTH || !liveShotSrc) {
            return;
        }
        let cancelled = false;
        const ctrl = new AbortController();
        fetchCustom(liveShotSrc, { signal: ctrl.signal })
            .then(async (res) => {
                if (!res.ok) return null;
                return await res.blob();
            })
            .then((blob) => {
                if (cancelled || !blob || blob.size <= 0) return;
                const url = URL.createObjectURL(blob);
                setLiveShotBlob((prev) => {
                    if (prev?.objUrl) URL.revokeObjectURL(prev.objUrl);
                    return { src: liveShotSrc, objUrl: url };
                });
            })
            .catch(() => {
                // ignore aborted/failed image load
            });
        return () => {
            cancelled = true;
            ctrl.abort();
        };
    }, [liveShotSrc]);

    useEffect(() => {
        return () => {
            if (liveShotBlob?.objUrl) {
                URL.revokeObjectURL(liveShotBlob.objUrl);
            }
        };
    }, [liveShotBlob]);

    const selectOptions = useMemo(() => {
        const activeList = allAgents.filter((a) => a.lifecycle_status !== "DORMANT_STANDBY");
        const dormantList = allAgents.filter((a) => a.lifecycle_status === "DORMANT_STANDBY");
        const opts: Array<{ value: number | "ALL"; label: string }> = [
            {
                value: "ALL",
                label: `🌐 Toàn bộ Xã hội (${activeList.length} Persona hoạt động)`,
            },
            ...activeList.map((a) => ({
                value: a.agent_id,
                label: `${resolveAgentIconFE(a)} #${a.agent_id} ${a.full_name}`,
            })),
        ];
        if (dormantList.length > 0) {
            for (const d of dormantList) {
                opts.push({
                    value: d.agent_id,
                    label: `⏳ [Dự phòng] #${d.agent_id} ${d.full_name}`,
                });
            }
        }
        return opts;
    }, [allAgents]);

    if (isAllMode || !agent) {
        return (
            <Card
                size="small"
                data-testid="docked-mind-xray-panel"
                style={{ width: "100%", minWidth: 0, overflowX: "hidden" }}
                styles={{
                    header: { padding: "6px 10px" },
                    body: { padding: "8px 10px", minWidth: 0, overflowX: "hidden" },
                }}
                title={
                    <Space size={6} wrap style={{ minWidth: 0 }}>
                        <Badge status="processing" />
                        <GlobalOutlined style={{ color: "#2563eb" }} />
                        <span>Kính X-Quang Xã hội</span>
                        {currentStepIndex ? (
                            <Tag color="blue" style={{ marginInlineEnd: 0, fontSize: 11 }}>
                                B{currentStepIndex}
                                {currentClockLabel ? ` · ${currentClockLabel}` : ""}
                            </Tag>
                        ) : null}
                    </Space>
                }
                extra={
                    onClose ? (
                        <Button
                            size="small"
                            type="text"
                            aria-label="Đóng Kính X-Quang"
                            icon={<CloseOutlined />}
                            onClick={onClose}
                        />
                    ) : null
                }
            >
                <Space direction="vertical" size={8} style={{ width: "100%", minWidth: 0 }}>
                    <Select
                        size="small"
                        data-testid="xray-agent-select"
                        style={{ width: "100%", minWidth: 0 }}
                        value="ALL"
                        onChange={(val) =>
                            onSelectAgent(val === "ALL" ? "ALL" : Number(val))
                        }
                        options={selectOptions}
                    />
                    <SocietyHistoryStream
                        allAgents={allAgents}
                        societyItems={societyItems}
                        visibleCueEndIdx={visibleCueEndIdx}
                        standbySummary={standbySummary}
                        onSelectAgent={onSelectAgent}
                        scrollBodyMaxHeight={scrollBodyMaxHeight}
                    />
                </Space>
            </Card>
        );
    }

    const hs = agent.human_state;
    const iconEmoji = resolveAgentIconFE(agent);
    const thoughtMeta = THOUGHT_SOURCE_META[agent.thought_source || "episode"] || THOUGHT_SOURCE_META.episode;
    const isGpu = agent.behavioral_lane === "dedicated_gpu" || agent.active_llm_role === "behavior";
    const isCalibratedFallback = !isGpu && agent.behavioral_lane === "calibrated_fallback";
    const laneTagLabel = isGpu
        ? "GPU Hành vi"
        : isCalibratedFallback
          ? "Hiệu chuẩn Dự phòng"
          : "CPU Công cụ";
    const laneTagColor = isGpu ? "purple" : isCalibratedFallback ? "magenta" : "geekblue";
    const impulseMeta = agent.chosen_impulse
        ? IMPULSE_LABELS_VI[agent.chosen_impulse] || { label: agent.chosen_impulse, color: "default" }
        : null;
    const emotionLabel = agent.emotion_tag
        ? EMOTION_LABELS_VI[agent.emotion_tag] || agent.emotion_tag
        : null;
    const resolvedShotUrl =
        mode === "replay"
            ? pipImgUrl
            : !WITH_AUTH
              ? liveShotSrc
              : liveShotBlob?.src === liveShotSrc
                ? liveShotBlob.objUrl
                : null;
    const replayShotName = extractShotName(pipCue?.screenshot_url);

    return (
        <Card
            size="small"
            data-testid="docked-mind-xray-panel"
            style={{ width: "100%", minWidth: 0, overflowX: "hidden" }}
            styles={{
                header: { padding: "6px 10px" },
                body: { padding: "8px 10px", minWidth: 0, overflowX: "hidden" },
            }}
            title={
                <Space size={6} wrap style={{ minWidth: 0 }}>
                    <span>{iconEmoji}</span>
                    <span>Kính X-Quang</span>
                    {currentStepIndex ? (
                        <Tag color="blue" style={{ marginInlineEnd: 0, fontSize: 11 }}>
                            B{currentStepIndex}
                            {currentClockLabel ? ` · ${currentClockLabel}` : ""}
                        </Tag>
                    ) : null}
                </Space>
            }
            extra={
                <Space size={4} wrap>
                    <Button
                        size="small"
                        type="default"
                        data-testid="xray-back-to-all-btn"
                        icon={<ArrowLeftOutlined />}
                        onClick={() => onSelectAgent("ALL")}
                    >
                        Toàn xã hội
                    </Button>
                    {onClose && (
                        <Button
                            size="small"
                            type="text"
                            aria-label="Đóng Kính X-Quang"
                            icon={<CloseOutlined />}
                            onClick={onClose}
                        />
                    )}
                </Space>
            }
        >
            <Space direction="vertical" size={8} style={{ width: "100%", minWidth: 0 }}>
                {/* Row 1: Agent Switcher (full width, never clips horizontally) */}
                <Select<number | "ALL">
                    size="small"
                    data-testid="xray-agent-select"
                    style={{ width: "100%", minWidth: 0 }}
                    value={agent.agent_id}
                    onChange={(val) => onSelectAgent(val === "ALL" ? "ALL" : Number(val))}
                    options={selectOptions}
                />

                {/* Row 2: Quick Actions & Role/Lane Tags (wrapped cleanly) */}
                <div style={{ display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center", justifyContent: "space-between", minWidth: 0 }}>
                    <Space size={4} wrap>
                        <Tag
                            color={
                                agent.group_type === "EMERGENCY_STANDBY"
                                    ? "red"
                                    : agent.group_type === "BQL"
                                      ? "blue"
                                      : "purple"
                            }
                            style={{ marginInlineEnd: 0 }}
                        >
                            {agent.role_title || agent.group_type}
                        </Tag>
                        {(agent.active_llm_role || agent.behavioral_lane) && (
                            <Tag
                                color={laneTagColor}
                                style={{ marginInlineEnd: 0, fontSize: 11 }}
                            >
                                {laneTagLabel}
                                {agent.active_llm_model ? ` · ${agent.active_llm_model}` : ""}
                            </Tag>
                        )}
                    </Space>
                    <Space size={4} wrap>
                        {onToggleFollowAgent && (
                            <Button
                                size="small"
                                type={followAgentId === agent.agent_id ? "primary" : "default"}
                                data-testid="xray-follow-toggle-btn"
                                icon={<AimOutlined />}
                                onClick={() =>
                                    onToggleFollowAgent(
                                        followAgentId === agent.agent_id ? null : agent.agent_id
                                    )
                                }
                            >
                                {followAgentId === agent.agent_id ? "Đang theo" : "Theo chân"}
                            </Button>
                        )}
                        {onQuickWhisper && (
                            <Button
                                size="small"
                                type="primary"
                                ghost
                                data-testid="xray-quick-whisper-btn"
                                onClick={() => onQuickWhisper(agent)}
                            >
                                🤫 Thì thầm
                            </Button>
                        )}
                        <Button
                            size="small"
                            type="link"
                            icon={<HistoryOutlined />}
                            style={{ paddingInline: 4 }}
                            onClick={() => onOpenFullTimeline(agent.agent_id)}
                        >
                            Hồ sơ
                        </Button>
                    </Space>
                </div>

                <Tabs
                    size="small"
                    tabBarGutter={12}
                    tabBarStyle={{ marginBottom: 8 }}
                    activeKey={activeTab}
                    onChange={setActiveTab}
                    items={[
                        {
                            key: "mind",
                            label: (
                                <Space size={4}>
                                    <BulbOutlined />
                                    <span>Tâm trí</span>
                                </Space>
                            ),
                            children: wrapScrollableTab(
                                "mind",
                                <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                    {/* Location + Psych-Physiology mini bars */}
                                    <div
                                        style={{
                                            padding: "6px 8px",
                                            borderRadius: 6,
                                            background: "#f8fafc",
                                            border: "1px solid #e2e8f0",
                                        }}
                                    >
                                        <Space wrap size={6} style={{ marginBottom: hs ? 4 : 0 }}>
                                            <Tag icon={<EnvironmentOutlined />} color="geekblue" style={{ marginInlineEnd: 0 }}>
                                                {agent.current_checkpoint_name || agent.current_zone}
                                            </Tag>
                                            {agent.current_activity && (
                                                <Text type="secondary" style={{ fontSize: 12 }}>
                                                    {agent.current_activity}
                                                </Text>
                                            )}
                                        </Space>
                                        {hs && (
                                            <>
                                                <div
                                                    style={{
                                                        display: "grid",
                                                        gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
                                                        gap: 8,
                                                    }}
                                                >
                                                    <div>
                                                        <Text style={{ fontSize: 11 }}>
                                                            Sức khỏe {Math.round(hs.health * 100)}%
                                                        </Text>
                                                        <Progress
                                                            percent={Math.round(hs.health * 100)}
                                                            showInfo={false}
                                                            size="small"
                                                            strokeColor="#10b981"
                                                        />
                                                    </div>
                                                    <div>
                                                        <Text style={{ fontSize: 11 }}>
                                                            Năng lượng {Math.round(hs.energy * 100)}%
                                                        </Text>
                                                        <Progress
                                                            percent={Math.round(hs.energy * 100)}
                                                            showInfo={false}
                                                            size="small"
                                                            strokeColor="#3b82f6"
                                                        />
                                                    </div>
                                                    <div>
                                                        <Text style={{ fontSize: 11 }}>
                                                            Stress {Math.round(hs.stress * 100)}%
                                                        </Text>
                                                        <Progress
                                                            percent={Math.round(hs.stress * 100)}
                                                            showInfo={false}
                                                            size="small"
                                                            strokeColor={hs.stress >= 0.7 ? "#ef4444" : "#f97316"}
                                                        />
                                                    </div>
                                                </div>
                                                {hs.last_friction_reason && (
                                                    <div style={{ marginTop: 4, fontSize: 11, color: "#c2410c" }}>
                                                        Ma sát gần nhất: {hs.last_friction_reason}
                                                    </div>
                                                )}
                                                {hs.stress_history && hs.stress_history.length >= 2 && renderMiniStressSparkline(hs.stress_history)}
                                            </>
                                        )}
                                    </div>

                                    {/* Current Step Inner Thought / GPU Behavioral Stance */}
                                    {(agent.inner_thought || impulseMeta) && (
                                        <div
                                            data-testid="xray-inner-thought"
                                            style={{
                                                padding: "8px 10px",
                                                borderRadius: 8,
                                                background: thoughtMeta.bg,
                                                border: `1px solid ${thoughtMeta.border}`,
                                            }}
                                        >
                                            <Space size={4} wrap style={{ marginBottom: 4 }}>
                                                <Tag
                                                    style={{
                                                        marginInlineEnd: 0,
                                                        fontSize: 10,
                                                        color: thoughtMeta.color,
                                                        borderColor: thoughtMeta.border,
                                                    }}
                                                >
                                                    {thoughtMeta.label}
                                                </Tag>
                                                {impulseMeta && (
                                                    <Tag color={impulseMeta.color} style={{ marginInlineEnd: 0, fontSize: 10.5 }}>
                                                        Xung lực: {impulseMeta.label}
                                                    </Tag>
                                                )}
                                                {emotionLabel && (
                                                    <Tag style={{ marginInlineEnd: 0, fontSize: 10.5 }}>
                                                        {emotionLabel}
                                                    </Tag>
                                                )}
                                                {agent.patience_remaining !== null && agent.patience_remaining !== undefined && (
                                                    <Tag style={{ marginInlineEnd: 0, fontSize: 10.5 }}>
                                                        Kiên nhẫn {Math.round(agent.patience_remaining * 100)}%
                                                    </Tag>
                                                )}
                                            </Space>
                                            {agent.inner_thought && (
                                                <Paragraph style={{ margin: 0, fontSize: 12.5, lineHeight: 1.45 }}>
                                                    “{agent.inner_thought}”
                                                </Paragraph>
                                            )}
                                            {agent.contradiction_triggered && (
                                                <div
                                                    style={{
                                                        marginTop: 6,
                                                        padding: "4px 8px",
                                                        borderRadius: 6,
                                                        background: "#fef3c7",
                                                        border: "1px solid #fde68a",
                                                        fontSize: 11,
                                                        color: "#92400e",
                                                    }}
                                                >
                                                    ⚡ Chạm mâu thuẫn nội tại: {agent.contradiction_triggered}
                                                </div>
                                            )}
                                        </div>
                                    )}

                                    {/* Active G1-G4 Flashes at this step */}
                                    {agent.whisper_flash && (
                                        <Alert
                                            type="info"
                                            showIcon
                                            message={
                                                <Space size={4} wrap>
                                                    <Text strong style={{ fontSize: 12 }}>🩵 Đã nhận Lời thì thầm (Whisper)</Text>
                                                    {agent.whisper_flash.branch_label && (
                                                        <Tag color="cyan" style={{ fontSize: 10 }}>
                                                            {agent.whisper_flash.branch_label}
                                                        </Tag>
                                                    )}
                                                </Space>
                                            }
                                            description={<Text style={{ fontSize: 12 }}>{agent.whisper_flash.thought}</Text>}
                                        />
                                    )}

                                    {agent.reflection_flash && (
                                        <div
                                            style={{
                                                padding: "6px 10px",
                                                borderRadius: 6,
                                                background: "#fdf4ff",
                                                border: "1px solid #e9d5ff",
                                            }}
                                        >
                                            <Space size={4} wrap style={{ marginBottom: 2 }}>
                                                <BulbOutlined style={{ color: "#9333ea" }} />
                                                <Text strong style={{ fontSize: 12, color: "#6b21a8" }}>
                                                    Phản tư (Depth {agent.reflection_flash.depth || 1})
                                                </Text>
                                                {(agent.reflection_flash.evidence_refs || []).map((r) => (
                                                    <Tag key={r} color="purple" style={{ fontSize: 10, marginInlineEnd: 0 }}>
                                                        {r}
                                                    </Tag>
                                                ))}
                                            </Space>
                                            <div style={{ fontSize: 12, color: "#3b0764" }}>
                                                {agent.reflection_flash.text}
                                            </div>
                                        </div>
                                    )}

                                    {agent.say_do_flag && (
                                        <Alert
                                            type="warning"
                                            showIcon
                                            icon={<ThunderboltOutlined />}
                                            message={`⚡ Điểm lệch Nói–Làm (${agent.say_do_flag.status})`}
                                            description={
                                                <div style={{ fontSize: 11.5 }}>
                                                    <div><Text strong>Đã nói:</Text> {agent.say_do_flag.stated_text}</div>
                                                    <div><Text strong>Thực tế:</Text> {agent.say_do_flag.revealed_summary}</div>
                                                </div>
                                            }
                                        />
                                    )}

                                    {(agent.attention_narrowed || agent.routine_disrupted) && (
                                        <Alert
                                            type="warning"
                                            showIcon
                                            icon={<WarningOutlined />}
                                            message={
                                                agent.attention_narrowed && agent.routine_disrupted
                                                    ? "🎯 Co hẹp chú ý & Gián đoạn lịch trình"
                                                    : agent.attention_narrowed
                                                      ? "🎯 Co hẹp chú ý (Bounded Attention)"
                                                      : "Gián đoạn lịch trình"
                                            }
                                            description={
                                                <Text style={{ fontSize: 11.5 }}>
                                                    {agent.routine_disruption_reason ||
                                                        "Áp lực công việc/cảm xúc cao khiến nhân vật thu hẹp chú ý vào việc khẩn."}
                                                </Text>
                                            }
                                        />
                                    )}

                                    {/* ISS L0-L2 Identity Snapshot */}
                                    {(agent.identity_l0_traits?.length || agent.l2_currently || agent.l2_concerns?.length) && (
                                        <div
                                            style={{
                                                padding: "6px 8px",
                                                borderRadius: 6,
                                                background: "#ffffff",
                                                border: "1px solid #e2e8f0",
                                            }}
                                        >
                                            <Text strong style={{ fontSize: 11.5, display: "block", marginBottom: 4 }}>
                                                <UserOutlined /> Bản sắc ISS (L0–L2)
                                            </Text>
                                            {agent.identity_l0_traits && agent.identity_l0_traits.length > 0 && (
                                                <Space wrap size={[4, 4]} style={{ marginBottom: 4 }}>
                                                    {agent.identity_l0_traits.map((tr) => (
                                                        <Tag key={tr} color="blue" style={{ fontSize: 10.5, marginInlineEnd: 0 }}>
                                                            {tr}
                                                        </Tag>
                                                    ))}
                                                </Space>
                                            )}
                                            {agent.l2_currently && (
                                                <div style={{ fontSize: 11.5, color: "#334155" }}>
                                                    <Text strong>L2 hiện tại:</Text> {agent.l2_currently}
                                                </div>
                                            )}
                                            {agent.l2_concerns && agent.l2_concerns.length > 0 && (
                                                <div style={{ fontSize: 11, color: "#b45309", marginTop: 2 }}>
                                                    Bận tâm: {agent.l2_concerns.join(" · ")}
                                                </div>
                                            )}
                                        </div>
                                    )}

                                    {/* Memory Retrieval Spark */}
                                    <div data-testid="xray-memory-spark">
                                        <Text strong style={{ fontSize: 11.5, display: "block", marginBottom: 4 }}>
                                            ✨ Tia Kích hoạt Ký ức ({agent.recalled_memories?.length || 0})
                                        </Text>
                                        {!agent.recalled_memories || agent.recalled_memories.length === 0 ? (
                                            <Text type="secondary" style={{ fontSize: 11.5 }}>
                                                Chưa ghi nhận ký ức truy hồi ở bước này.
                                            </Text>
                                        ) : (
                                            <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                                {agent.recalled_memories.slice(0, 4).map((m, i) => (
                                                    <div
                                                        key={`${m.id || i}`}
                                                        style={{
                                                            padding: "4px 8px",
                                                            borderRadius: 6,
                                                            background:
                                                                m.source === "whisper_intervention" ? "#ecfeff" : "#f8fafc",
                                                            border: "1px solid #e2e8f0",
                                                            fontSize: 11.5,
                                                        }}
                                                    >
                                                        <Space size={4} wrap>
                                                            {m.id && (
                                                                <Tag style={{ fontSize: 10, marginInlineEnd: 0 }}>{m.id}</Tag>
                                                            )}
                                                            <Tag color="geekblue" style={{ fontSize: 10, marginInlineEnd: 0 }}>
                                                                {m.type}
                                                            </Tag>
                                                            {typeof m.importance === "number" && (
                                                                <Text type="secondary" style={{ fontSize: 10 }}>
                                                                    imp={m.importance.toFixed(2)}
                                                                </Text>
                                                            )}
                                                        </Space>
                                                        <div style={{ color: "#1e293b", marginTop: 2 }}>{m.text}</div>
                                                    </div>
                                                ))}
                                            </Space>
                                        )}
                                    </div>
                                </Space>
                            ),
                        },
                        {
                            key: "pip",
                            label: (
                                <Space size={4}>
                                    <DesktopOutlined />
                                    <span>Màn hình {webAppName}</span>
                                </Space>
                            ),
                            children: wrapScrollableTab(
                                "pip",
                                !webAppEnabled ? (
                                    <Empty description="Run này tắt môi trường Web App." />
                                ) : mode === "replay" ? (
                                    !pipCue ? (
                                        <Empty
                                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                                            description="Chưa có ảnh chụp màn hình Web App trước mốc thời gian này."
                                        />
                                    ) : (
                                        <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                            <Space wrap size={4}>
                                                <Tag color={pipCue.ok ? "blue" : "red"} style={{ marginInlineEnd: 0 }}>
                                                    #{pipCue.seq} {pipCue.action}
                                                </Tag>
                                                <Text strong style={{ fontSize: 12 }}>{pipCue.agent_name}</Text>
                                            </Space>
                                            {pipCue.url && (
                                                <Text
                                                    type="secondary"
                                                    ellipsis
                                                    style={{
                                                        display: "block",
                                                        fontSize: 11,
                                                        background: "#f8fafc",
                                                        padding: "2px 6px",
                                                        borderRadius: 4,
                                                        border: "1px solid #e2e8f0",
                                                    }}
                                                >
                                                    {pipCue.url}
                                                </Text>
                                            )}
                                            {resolvedShotUrl ? (
                                                <img
                                                    data-testid="replay-pip-image"
                                                    src={resolvedShotUrl}
                                                    alt={pipCue.summary}
                                                    onClick={() => {
                                                        if (replayShotName && onOpenLightbox) {
                                                            onOpenLightbox(replayShotName, `${pipCue.agent_name} — ${pipCue.summary}`);
                                                        }
                                                    }}
                                                    style={{
                                                        width: "100%",
                                                        maxHeight: 220,
                                                        objectFit: "contain",
                                                        backgroundColor: "#0f172a",
                                                        borderRadius: 6,
                                                        border: "1px solid #cbd5e1",
                                                        cursor: replayShotName ? "pointer" : "default",
                                                    }}
                                                />
                                            ) : (
                                                <div style={{ padding: 20, textAlign: "center", background: "#f8fafc", borderRadius: 6 }}>
                                                    <Spin size="small" />
                                                </div>
                                            )}
                                            <Paragraph style={{ margin: 0, fontSize: 12 }}>{pipCue.summary}</Paragraph>
                                        </Space>
                                    )
                                ) : (
                                    <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                        <Text type="secondary" style={{ fontSize: 12 }}>
                                            URL hiện tại: <Text code>{agent.current_url || "Chưa mở Web"}</Text>
                                        </Text>
                                        {agent.latest_screenshot && resolvedShotUrl ? (
                                            <img
                                                src={resolvedShotUrl}
                                                alt={agent.full_name}
                                                onClick={() =>
                                                    onOpenLightbox?.(
                                                        agent.latest_screenshot!,
                                                        `${agent.full_name} — ${agent.current_url}`
                                                    )
                                                }
                                                style={{
                                                    width: "100%",
                                                    maxHeight: 220,
                                                    objectFit: "contain",
                                                    backgroundColor: "#0f172a",
                                                    borderRadius: 6,
                                                    border: "1px solid #cbd5e1",
                                                    cursor: "pointer",
                                                }}
                                            />
                                        ) : (
                                            <Empty
                                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                                description={
                                                    agent.software_access_enabled
                                                        ? "Nhân sự này chưa chụp ảnh màn hình Web."
                                                        : "Tác nhân cư dân không thao tác trên phần mềm nội bộ."
                                                }
                                            />
                                        )}
                                    </Space>
                                )
                            ),
                        },
                        {
                            key: "interview",
                            label: (
                                <Space size={4}>
                                    <CommentOutlined />
                                    <span>Phỏng vấn 0-Byte</span>
                                </Space>
                            ),
                            children: wrapScrollableTab(
                                "interview",
                                <PersonaInterviewTab
                                    projectId={projectId}
                                    runId={runId}
                                    agentId={agent.agent_id}
                                />
                            ),
                        },
                    ]}
                />
            </Space>
        </Card>
    );
};
