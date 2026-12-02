import {
    AimOutlined,
    BulbOutlined,
    CloseOutlined,
    CommentOutlined,
    DesktopOutlined,
    EnvironmentOutlined,
    HistoryOutlined,
    ThunderboltOutlined,
    UserOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Empty,
    Progress,
    Select,
    Space,
    Spin,
    Tabs,
    Tag,
    Typography,
} from "antd";
import React, { useEffect, useRef, useState } from "react";
import { fetchCustom, WITH_AUTH } from "../../../components/fetch";
import {
    AgentStatusRow,
    getScreenshotUrl,
    PlaybackEventCue,
} from "../../../services/urbanSimApi";
import { resolveAgentIconFE } from "../utils/playbackEngine";
import { PersonaInterviewTab } from "./PersonaInterviewTab";

const { Text, Paragraph } = Typography;

export interface DockedMindXRayPanelProps {
    projectId: string;
    runId: string;
    agent: AgentStatusRow | null;
    allAgents: AgentStatusRow[];
    mode: "live" | "replay";
    currentStepIndex?: number | null;
    currentClockLabel?: string;
    pipCue?: PlaybackEventCue | null;
    pipImgUrl?: string | null;
    webAppEnabled?: boolean;
    webAppName?: string;
    onSelectAgent: (agentId: number) => void;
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

export const DockedMindXRayPanel: React.FC<DockedMindXRayPanelProps> = ({
    projectId,
    runId,
    agent,
    allAgents,
    mode,
    currentStepIndex,
    currentClockLabel,
    pipCue,
    pipImgUrl,
    webAppEnabled = true,
    webAppName = "Ứng dụng Web",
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
    const currentAgentId = agent?.agent_id ?? null;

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

    if (!agent) {
        return (
            <Card
                size="small"
                data-testid="docked-mind-xray-panel"
                title="🧠 Kính X-Quang Nội tâm"
            >
                <Empty description="Bấm vào một nhân vật trên bản đồ để soi nội tâm, ký ức & màn hình QLTN." />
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
            styles={{ body: { padding: "8px 12px" } }}
            title={
                <Space size={6} wrap>
                    <span>{iconEmoji}</span>
                    <span>Kính X-Quang Nội tâm</span>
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
                            {followAgentId === agent.agent_id ? "Đang theo chân" : "Theo chân"}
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
            <Space direction="vertical" size={8} style={{ width: "100%" }}>
                {/* Agent Switcher & CPU/GPU Pill */}
                <Space wrap style={{ width: "100%", justifyContent: "space-between" }} size={6}>
                    <Select
                        size="small"
                        data-testid="xray-agent-select"
                        style={{ width: 210, maxWidth: "100%" }}
                        value={agent.agent_id}
                        onChange={(val) => onSelectAgent(Number(val))}
                        options={allAgents.map((a) => ({
                            value: a.agent_id,
                            label: `#${a.agent_id} ${a.full_name}`,
                        }))}
                    />
                    <Space size={4} wrap>
                        <Tag color={agent.group_type === "BQL" ? "blue" : "purple"} style={{ marginInlineEnd: 0 }}>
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
                </Space>

                <Tabs
                    size="small"
                    tabBarStyle={{ marginBottom: 8 }}
                    activeKey={activeTab}
                    onChange={setActiveTab}
                    items={[
                        {
                            key: "mind",
                            label: (
                                <Space size={4}>
                                    <BulbOutlined />
                                    <span>Tâm trí &amp; Ký ức</span>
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
