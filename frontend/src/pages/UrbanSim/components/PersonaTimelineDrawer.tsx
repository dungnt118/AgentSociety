import {
    ApiOutlined,
    BulbOutlined,
    CheckCircleOutlined,
    CloseCircleOutlined,
    CodeOutlined,
    CommentOutlined,
    FileTextOutlined,
    GlobalOutlined,
    HistoryOutlined,
    HourglassOutlined,
    PictureOutlined,
    ReloadOutlined,
    UnorderedListOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Collapse,
    Drawer,
    Empty,
    Grid,
    Row,
    Segmented,
    Select,
    Space,
    Spin,
    Tabs,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useEffect, useMemo, useState } from "react";
import { formatAtlasText } from "../../../components/markdownHelpers";
import { MarkdownWithMermaid } from "../../../components/MarkdownWithMermaid";
import {
    AgentStatusRow,
    getScreenshotUrl,
    PersonaCausalAction,
    PersonaSupportThread,
    PersonaTimelineEvent,
    PersonaTimelineResponse,
    PersonaTimelineStep,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;

type StepFilterMode = "all" | "active" | "web" | "atlas" | "comm";
type TimelineViewMode = "causal" | "grouped";
type DrawerTabKey = "timeline" | "support_threads" | "memory";

function getVerificationStatusMeta(
    status: string,
    webAppName: string
): { color: string; label: string } {
    switch (status) {
        case "VERIFIED_OK":
            return { color: "success", label: `Đã kiểm chứng chạy được trên ${webAppName}` };
        case "VERIFIED_FAILED":
            return { color: "error", label: `Đã thử lại ${webAppName} nhưng thất bại` };
        case "NOT_ATTEMPTED":
            return { color: "warning", label: `Chưa thử thao tác lại trên ${webAppName}` };
        case "BLOCKED_BY_CSKH_ERROR":
            return { color: "red", label: "Tắc từ phía CSKH (lỗi/HTTP 5xx)" };
        case "AWAITING_REPLY":
            return { color: "processing", label: "Đang chờ CSKH phản hồi" };
        default:
            return { color: "default", label: status };
    }
}

const EPISODE_TAG_COLORS: Record<string, string> = {
    observation: "blue",
    routine: "geekblue",
    goal: "gold",
    commitment: "purple",
    resolution: "green",
    preference: "cyan",
    identity: "volcano",
    conflict: "red",
    relationship: "magenta",
    decision: "cyan",
    reflection: "magenta",
};

const TODO_STATUS_COLORS: Record<string, string> = {
    completed: "success",
    done: "success",
    in_progress: "processing",
    pending: "default",
    deferred: "warning",
};

function formatClockOnly(simTime: string | null): string {
    if (!simTime) return "—";
    const m = String(simTime).match(/T(\d{2}:\d{2})/);
    if (m) return m[1];
    return String(simTime);
}

export interface PersonaTimelineDrawerProps {
    open: boolean;
    projectId: string;
    runId: string;
    agentId: number | null;
    agents: AgentStatusRow[];
    onClose: () => void;
    onSelectAgent: (agentId: number) => void;
    onOpenLightbox: (filename: string, caption: string) => void;
}

export const PersonaTimelineDrawer: React.FC<PersonaTimelineDrawerProps> = ({
    open,
    projectId,
    runId,
    agentId,
    agents,
    onClose,
    onSelectAgent,
    onOpenLightbox,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;

    const [loadedState, setLoadedState] = useState<{
        key: string;
        data: PersonaTimelineResponse | null;
    }>({ key: "", data: null });
    const [filterMode, setFilterMode] = useState<StepFilterMode>("all");
    const [viewMode, setViewMode] = useState<TimelineViewMode>("causal");
    const [activeTab, setActiveTab] = useState<DrawerTabKey>("timeline");
    const [reloadNonce, setReloadNonce] = useState(0);

    const requestKey =
        open && agentId !== null ? `${projectId}|${runId}|${agentId}|${reloadNonce}` : "";
    const loading = Boolean(requestKey) && loadedState.key !== requestKey;
    const timeline =
        open && agentId !== null && loadedState.data?.agent.agent_id === agentId
            ? loadedState.data
            : null;
    const webAppName = timeline?.web_app_name || "Ứng dụng Web";

    useEffect(() => {
        if (!requestKey || agentId === null) return;
        let cancelled = false;
        async function fetchIt(targetAid: number, key: string) {
            try {
                const res = await urbanSimApi.getAgentTimeline(projectId, runId, targetAid);
                if (!cancelled) {
                    setLoadedState({ key, data: res });
                }
            } catch (err) {
                if (!cancelled) {
                    setLoadedState((prev) => ({ key, data: prev.data }));
                    message.error(
                        err instanceof Error ? err.message : "Không tải được dòng lịch sử Persona"
                    );
                }
            }
        }
        void fetchIt(agentId, requestKey);
        return () => {
            cancelled = true;
        };
    }, [requestKey, projectId, runId, agentId]);

    const currentAgentMeta = useMemo(
        () => agents.find((a) => a.agent_id === agentId) || null,
        [agents, agentId]
    );

    const filteredSteps = useMemo(() => {
        const steps = timeline?.steps || [];
        if (filterMode === "all") return steps;
        if (filterMode === "web") return steps.filter((s) => s.web_events.length > 0);
        if (filterMode === "atlas") {
            return steps.filter(
                (s) =>
                    s.atlas_events.length > 0 ||
                    (s.post_step_events || []).length > 0 ||
                    (s.causal_turns || []).some((ct) =>
                        ct.actions.some((a) => Boolean(a.ticket_ref?.ticket_id || a.ticket_ref?.status))
                    )
            );
        }
        if (filterMode === "comm") {
            return steps.filter((s) => s.comm_events.length > 0 || s.related_incidents.length > 0);
        }
        return steps.filter(
            (s) =>
                s.thoughts.length > 0 ||
                s.web_events.length > 0 ||
                s.atlas_events.length > 0 ||
                s.comm_events.length > 0 ||
                s.workspace_actions.length > 0 ||
                s.episodes.length > 0
        );
    }, [timeline, filterMode]);

    const jumpToStep = (stepIndex: number | null | undefined) => {
        if (!stepIndex) return;
        if (activeTab !== "timeline") {
            setActiveTab("timeline");
        }
        if (filterMode !== "all" && !filteredSteps.some((s) => s.step_index === stepIndex)) {
            setFilterMode("all");
        }
        window.setTimeout(() => {
            const el = document.getElementById(`persona-step-${stepIndex}`);
            el?.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 75);
    };

    const renderWebEventCard = (ev: PersonaTimelineEvent, clock: string, agentDisplayName: string) => {
        const isLoadingShot =
            ev.screenshot_status === "LOADING_TIMEOUT" ||
            ev.screenshot_status === "LOADING_SPLASH_SUSPECTED";
        return (
            <Card key={ev.seq} size="small" style={{ background: "#f8fafc" }}>
                <Row gutter={[12, 8]} align="middle" justify="space-between">
                    <Col xs={24} md={ev.screenshot_file ? 17 : 24}>
                        <Space wrap size={6}>
                            <Tag color={ev.ok ? "blue" : "red"}>#{ev.seq}</Tag>
                            {isLoadingShot && (
                                <Tag color="orange">
                                    {ev.screenshot_status === "LOADING_TIMEOUT"
                                        ? "Trang đang tải (Timeout)"
                                        : `Nghi màn hình Loading${ev.screenshot_bytes ? ` (${Math.round(ev.screenshot_bytes / 1024)}KB)` : ""}`}
                                </Tag>
                            )}
                            <Text strong>{ev.summary}</Text>
                        </Space>
                        {typeof ev.details?.url === "string" && ev.details.url && (
                            <div style={{ marginTop: 4 }}>
                                <Text type="secondary" style={{ fontSize: 12 }}>
                                    Màn hình: {ev.details.url}
                                </Text>
                            </div>
                        )}
                        {isLoadingShot && (
                            <div style={{ marginTop: 4 }}>
                                <Text type="warning" style={{ fontSize: 11 }}>
                                    Ảnh chụp lúc giao diện đang ở màn hình tải ứng dụng — không chứa dữ liệu nghiệp vụ đầy đủ.
                                </Text>
                            </div>
                        )}
                    </Col>
                    {ev.screenshot_file && (
                        <Col xs={24} md={7} style={{ textAlign: isMobile ? "left" : "right" }}>
                            <img
                                src={getScreenshotUrl(projectId, runId, ev.screenshot_file)}
                                alt={ev.summary}
                                loading="eager"
                                style={{
                                    width: 144,
                                    height: 86,
                                    objectFit: "cover",
                                    backgroundColor: "#f1f5f9",
                                    borderRadius: 6,
                                    border: isLoadingShot ? "2px solid #f59e0b" : "1px solid #cbd5e1",
                                    cursor: "pointer",
                                }}
                                onClick={() =>
                                    onOpenLightbox(
                                        ev.screenshot_file!,
                                        `${agentDisplayName} (${clock}) — ${ev.summary}`
                                    )
                                }
                            />
                        </Col>
                    )}
                </Row>
            </Card>
        );
    };

    const renderAtlasEventCard = (ev: PersonaTimelineEvent, stepIndex: number, isPostStepBlock = false) => {
        const q = formatAtlasText(String(ev.details?.question || ev.summary));
        const ans = String(ev.details?.answer || ev.details?.error || "");
        const ticketId = typeof ev.details?.ticket_id === "string" ? ev.details.ticket_id : "";
        const askedStep = ev.asked_step;
        const readStep = ev.read_in_step;

        return (
            <Card
                key={`${isPostStepBlock ? "post" : "inline"}-${ev.seq}`}
                size="small"
                style={
                    isPostStepBlock
                        ? { background: "#ffffff", border: "1px solid #99f6e4" }
                        : undefined
                }
            >
                <Space wrap size={6} style={{ marginBottom: 6 }}>
                    <Tag color={ev.ok ? "cyan" : "red"}>#{ev.seq}</Tag>
                    {ticketId && <Tag color="geekblue">{ticketId}</Tag>}
                    {askedStep && askedStep !== stepIndex && (
                        <Button
                            size="small"
                            type="link"
                            style={{ padding: 0, height: "auto", fontSize: 12 }}
                            onClick={() => jumpToStep(askedStep)}
                        >
                            ← Hỏi từ Bước {askedStep} ({formatClockOnly(ev.asked_sim_time || null)})
                        </Button>
                    )}
                    {readStep && readStep !== stepIndex && (
                        <Button
                            size="small"
                            type="link"
                            style={{ padding: 0, height: "auto", fontSize: 12 }}
                            onClick={() => jumpToStep(readStep)}
                        >
                            Nhân vật đọc ở Bước {readStep} →
                        </Button>
                    )}
                </Space>
                <div style={{ marginBottom: 6 }}>
                    <Text strong>Câu hỏi: </Text>
                    <Text>{q}</Text>
                </div>
                {ans && (
                    <div
                        style={{
                            background: ev.ok === false ? "#fef2f2" : "#f0fdf4",
                            border: ev.ok === false ? "1px solid #fecaca" : "1px solid #bbf7d0",
                            padding: "8px 10px",
                            borderRadius: 6,
                        }}
                    >
                        {ev.ok === false ? (
                            <Text type="danger">{formatAtlasText(ans)}</Text>
                        ) : (
                            <MarkdownWithMermaid content={ans} />
                        )}
                    </div>
                )}
            </Card>
        );
    };

    const renderCommEventRow = (ev: PersonaTimelineEvent) => (
        <div
            key={ev.seq}
            style={{
                background: "#faf5ff",
                border: "1px solid #e9d5ff",
                borderRadius: 6,
                padding: "6px 10px",
            }}
        >
            <Space wrap size={6}>
                <Tag color="purple">#{ev.seq}</Tag>
                <Text>{ev.summary}</Text>
            </Space>
        </div>
    );

    const renderOutcomeIcon = (status: PersonaCausalAction["outcome_status"]) => {
        if (status === "ok") return <CheckCircleOutlined style={{ color: "#16a34a" }} />;
        if (status === "pending") return <HourglassOutlined style={{ color: "#d97706" }} />;
        if (status === "warn") return <WarningOutlined style={{ color: "#d97706" }} />;
        return <CloseCircleOutlined style={{ color: "#dc2626" }} />;
    };

    const renderSupportThreadCard = (th: PersonaSupportThread) => {
        const verMeta = getVerificationStatusMeta(th.qltn_verification_status, webAppName);
        return (
            <Card
                key={th.ticket_id}
                size="small"
                style={{ borderLeft: "4px solid #0d9488", background: "#ffffff" }}
            >
                <Space wrap style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }}>
                    <Space wrap size={6}>
                        <Tag color="geekblue" style={{ fontWeight: 700 }}>{th.ticket_id}</Tag>
                        <Tag color={verMeta.color}>{verMeta.label}</Tag>
                        {th.bot_session_id && (
                            <Tag style={{ fontSize: 11 }}>Session: {th.bot_session_id}</Tag>
                        )}
                    </Space>
                    <Space wrap size={4}>
                        {th.asked_step && (
                            <Button size="small" onClick={() => jumpToStep(th.asked_step)}>
                                Tới Bước {th.asked_step}
                            </Button>
                        )}
                        {th.reply_step && th.reply_step !== th.asked_step && (
                            <Button size="small" onClick={() => jumpToStep(th.reply_step)}>
                                Tới phản hồi (B{th.reply_step})
                            </Button>
                        )}
                    </Space>
                </Space>

                {/* Chuỗi 6 mốc khép kín */}
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
                    <Tag color="blue" style={{ cursor: th.asked_step ? "pointer" : "default" }} onClick={() => jumpToStep(th.asked_step)}>
                        1. Hỏi CSKH: {th.asked_step ? `B${th.asked_step} (${formatClockOnly(th.asked_sim_time)})` : "—"}
                    </Tag>
                    <Tag color={th.pending_blocked_steps.length > 0 ? "orange" : "default"}>
                        2. Chờ / Chặn trùng:{" "}
                        {th.pending_blocked_steps.length > 0
                            ? `ALREADY_PENDING (${th.pending_blocked_steps.map((s) => `B${s}`).join(", ")})`
                            : "Không kẹt"}
                    </Tag>
                    <Tag
                        color={th.reply_ok === true ? "green" : th.reply_ok === false ? "red" : "processing"}
                        style={{ cursor: th.reply_step ? "pointer" : "default" }}
                        onClick={() => jumpToStep(th.reply_step)}
                    >
                        3. CSKH Phản hồi:{" "}
                        {th.reply_ok === true
                            ? `B${th.reply_step} (#${th.reply_seq})${th.reply_arrived_after_step ? " · đến sau bước" : ""}`
                            : th.reply_ok === false
                            ? `Lỗi ở B${th.reply_step} (#${th.reply_seq})`
                            : "Đang chờ"}
                    </Tag>
                    <Tag color={th.saved_to_notes ? "green" : "default"}>
                        4. Ghi sổ tay: {th.saved_to_notes ? "Đã lưu notes/" : "Chưa lưu"}
                    </Tag>
                    <Tag
                        color={
                            th.qltn_verification_status === "VERIFIED_OK"
                                ? "green"
                                : th.qltn_verification_status === "VERIFIED_FAILED"
                                ? "red"
                                : th.qltn_verification_status === "NOT_ATTEMPTED"
                                ? "orange"
                                : "default"
                        }
                        style={{ cursor: th.verification_step ? "pointer" : "default" }}
                        onClick={() => jumpToStep(th.verification_step)}
                    >
                        5. Kiểm chứng {webAppName}:{" "}
                        {th.verification_step ? `B${th.verification_step} · ${verMeta.label}` : verMeta.label}
                    </Tag>
                    <Tag color={th.feedback_rated ? "green" : "default"}>
                        6. Đánh giá LIKE/DISLIKE: {th.feedback_rated ? "Đã đánh giá" : "Chưa đánh giá"}
                    </Tag>
                </div>

                {th.question && (
                    <div style={{ marginBottom: 6 }}>
                        <Text strong>Câu hỏi: </Text>
                        <Text>{formatAtlasText(th.question)}</Text>
                    </div>
                )}

                {th.answer_preview && (
                    <div
                        style={{
                            background: "#f0fdf4",
                            border: "1px solid #bbf7d0",
                            padding: "8px 10px",
                            borderRadius: 6,
                            marginBottom: th.verification_events.length > 0 ? 8 : 0,
                        }}
                    >
                        <MarkdownWithMermaid content={th.answer_preview} />
                    </div>
                )}

                {th.error && (
                    <div
                        style={{
                            background: "#fef2f2",
                            border: "1px solid #fecaca",
                            padding: "6px 10px",
                            borderRadius: 6,
                            marginBottom: th.verification_events.length > 0 ? 8 : 0,
                        }}
                    >
                        <Text type="danger">{formatAtlasText(th.error)}</Text>
                    </div>
                )}

                {th.verification_events.length > 0 && (
                    <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "6px 10px" }}>
                        <Text strong style={{ fontSize: 12, display: "block", marginBottom: 4 }}>
                            Thao tác kiểm chứng sau khi nhận phản hồi:
                        </Text>
                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                            {th.verification_events.map((ve, vIdx) => (
                                <Space key={`${th.ticket_id}-v-${vIdx}`} wrap size={6}>
                                    <Tag color={ve.ok ? "green" : "red"} style={{ fontSize: 11 }}>
                                        B{ve.step_index} · #{ve.seq}
                                    </Tag>
                                    <Text style={{ fontSize: 12 }}>{ve.summary}</Text>
                                </Space>
                            ))}
                        </Space>
                    </div>
                )}
            </Card>
        );
    };

    const renderStepCard = (step: PersonaTimelineStep) => {
        const clock = formatClockOnly(step.sim_time);
        const hasTechnical = step.technical_turns.some((t) => t.actions.length > 0);
        const agentDisplayName = timeline?.agent.full_name || currentAgentMeta?.full_name || `#${agentId}`;
        const causalTurns = step.causal_turns || [];
        const postStepEvents = step.post_step_events || [];
        const useCausal = viewMode === "causal" && causalTurns.length > 0;

        return (
            <Card
                key={step.step_index}
                id={`persona-step-${step.step_index}`}
                size="small"
                style={{
                    borderLeft: "4px solid #2563eb",
                    background: "#ffffff",
                }}
            >
                {/* 1. Mốc thời gian giả lập & Bối cảnh */}
                <Space wrap style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }}>
                    <Space wrap size={6}>
                        <Tag color="blue" style={{ fontWeight: 700, fontSize: 13 }}>
                            {clock} · Bước {step.step_index}
                        </Tag>
                        {step.zone && <Tag color="geekblue">{step.zone}</Tag>}
                        {step.time_band && <Tag>{step.time_band}</Tag>}
                        {typeof step.unread_messages === "number" && step.unread_messages > 0 && (
                            <Tag color="purple">{step.unread_messages} tin chưa đọc</Tag>
                        )}
                    </Space>
                    <Space wrap size={4}>
                        {step.episodes.length > 0 && <Tag color="cyan">{step.episodes.length} ký ức</Tag>}
                        {step.web_events.length > 0 && <Tag color="processing">{step.web_events.length} Web</Tag>}
                        {step.atlas_events.length > 0 && <Tag color="green">{step.atlas_events.length} CSKH</Tag>}
                        {step.related_incidents.length > 0 && (
                            <Tag color="volcano">{step.related_incidents.length} sự vụ</Tag>
                        )}
                    </Space>
                </Space>

                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    {useCausal ? (
                        <>
                            {/* CHẾ ĐỘ MẠCH NHÂN–QUẢ THEO TỪNG LƯỢT (MẶC ĐỊNH) */}
                            {causalTurns.map((ct) => (
                                <div
                                    key={`causal-${step.step_index}-${ct.turn}`}
                                    style={{
                                        borderLeft: "3px solid #7c3aed",
                                        background: "#faf9ff",
                                        borderRadius: 6,
                                        padding: "8px 10px",
                                    }}
                                >
                                    {ct.thought && (
                                        <div style={{ marginBottom: ct.actions.length > 0 ? 8 : 0 }}>
                                            <Space wrap size={6} align="start">
                                                <Tag color="purple" style={{ fontSize: 11, fontWeight: 600 }}>
                                                    Lượt {ct.turn} · Tiếng lòng
                                                </Tag>
                                                <Text style={{ color: "#1e1b4b" }}>{ct.thought}</Text>
                                            </Space>
                                        </div>
                                    )}
                                    {ct.actions.length > 0 && (
                                        <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                            {ct.actions.map((act, aIdx) => {
                                                const tref = act.ticket_ref;
                                                const webEvs = act.linked_events.filter((e) => e.stream === "WEB");
                                                const atlasEvs = act.linked_events.filter((e) => e.stream === "ATLAS");
                                                const commEvs = act.linked_events.filter(
                                                    (e) => e.stream === "COMM" || e.stream === "INCIDENT"
                                                );
                                                return (
                                                    <div
                                                        key={`ca-${step.step_index}-${ct.turn}-${aIdx}`}
                                                        style={{
                                                            background: "#ffffff",
                                                            border: "1px solid #e2e8f0",
                                                            borderRadius: 6,
                                                            padding: "6px 10px",
                                                        }}
                                                    >
                                                        <Space wrap size={6}>
                                                            {renderOutcomeIcon(act.outcome_status)}
                                                            <Text strong style={{ fontSize: 13 }}>{act.label_vi}</Text>
                                                            {tref?.ticket_id && (
                                                                <Tag color={act.outcome_status === "pending" ? "orange" : "cyan"}>
                                                                    {tref.ticket_id}
                                                                </Tag>
                                                            )}
                                                            {tref?.asked_step && tref.asked_step !== step.step_index && (
                                                                <Button
                                                                    size="small"
                                                                    type="link"
                                                                    style={{ padding: 0, height: "auto", fontSize: 12 }}
                                                                    onClick={() => jumpToStep(tref.asked_step)}
                                                                >
                                                                    ← Hỏi từ Bước {tref.asked_step}
                                                                </Button>
                                                            )}
                                                            {tref?.reply_step && tref.reply_step !== step.step_index && (
                                                                <Button
                                                                    size="small"
                                                                    type="link"
                                                                    style={{ padding: 0, height: "auto", fontSize: 12 }}
                                                                    onClick={() => jumpToStep(tref.reply_step)}
                                                                >
                                                                    Xem phản hồi ở Bước {tref.reply_step} →
                                                                </Button>
                                                            )}
                                                        </Space>
                                                        {act.outcome_summary_vi && (
                                                            <div
                                                                style={{
                                                                    marginTop: 4,
                                                                    fontSize: 12,
                                                                    color:
                                                                        act.outcome_status === "error"
                                                                            ? "#b91c1c"
                                                                            : act.outcome_status === "pending"
                                                                            ? "#b45309"
                                                                            : "#334155",
                                                                }}
                                                            >
                                                                {act.outcome_summary_vi}
                                                            </div>
                                                        )}
                                                        {(webEvs.length > 0 || atlasEvs.length > 0 || commEvs.length > 0) && (
                                                            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
                                                                {webEvs.map((ev) => renderWebEventCard(ev, clock, agentDisplayName))}
                                                                {atlasEvs.map((ev) => renderAtlasEventCard(ev, step.step_index, false))}
                                                                {commEvs.map((ev) => renderCommEventRow(ev))}
                                                            </div>
                                                        )}
                                                    </div>
                                                );
                                            })}
                                        </Space>
                                    )}
                                </div>
                            ))}

                            {/* Sự vụ liên quan (nếu có) */}
                            {step.related_incidents.length > 0 && (
                                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                                    <Text strong style={{ color: "#7e22ce" }}>
                                        <CommentOutlined /> Sự vụ liên quan trong bước
                                    </Text>
                                    {step.related_incidents.map((inc) => (
                                        <div
                                            key={inc.incident_id}
                                            style={{
                                                background: "#fff7ed",
                                                border: "1px solid #fed7aa",
                                                borderRadius: 6,
                                                padding: "6px 10px",
                                            }}
                                        >
                                            <Space wrap size={6}>
                                                <Tag color={inc.status === "RESOLVED" ? "green" : "volcano"}>
                                                    {inc.incident_id} · {inc.status}
                                                </Tag>
                                                <Text strong>{inc.title}</Text>
                                            </Space>
                                            <div style={{ fontSize: 12, color: "#64748b", marginTop: 2 }}>
                                                Người báo: {inc.reporter_name} · Khu vực: {inc.zone_key}
                                                {inc.resolution_note ? ` · Ghi chú: ${inc.resolution_note}` : ""}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            )}

                            {/* Phản hồi nền đến SAU khi Bước N kết thúc (tránh lẫn vào tư duy của chính bước này) */}
                            {postStepEvents.length > 0 && (
                                <div
                                    style={{
                                        background: "#f0fdfa",
                                        borderLeft: "3px solid #0d9488",
                                        borderRadius: 6,
                                        padding: "8px 10px",
                                        display: "flex",
                                        flexDirection: "column",
                                        gap: 6,
                                    }}
                                >
                                    <Text strong style={{ color: "#0f766e" }}>
                                        <ApiOutlined /> Phản hồi nền đến{" "}
                                        {postStepEvents[0]?.arrived_after_step_finished !== false
                                            ? `SAU khi kết thúc Bước ${step.step_index}`
                                            : `trong khung giờ Bước ${step.step_index}`}
                                    </Text>
                                    {postStepEvents.map((ev) => renderAtlasEventCard(ev, step.step_index, true))}
                                </div>
                            )}
                        </>
                    ) : (
                        <>
                            {/* CHẾ ĐỘ GOM NHÓM THEO KÊNH (CHẶNG 1 / CHẶNG 2) */}
                            {step.turn_thoughts && step.turn_thoughts.length > 0 ? (
                                <div
                                    style={{
                                        background: "#f5f3ff",
                                        borderLeft: "3px solid #7c3aed",
                                        padding: "8px 12px",
                                        borderRadius: 6,
                                    }}
                                >
                                    <Text strong style={{ color: "#5b21b6", display: "block", marginBottom: 4 }}>
                                        <BulbOutlined /> Chặng 1 · Tự thoại & Ý định khởi phát (Trước hành động)
                                    </Text>
                                    {step.turn_thoughts.map((tt, idx) => (
                                        <div
                                            key={`tt-${step.step_index}-${tt.turn}-${idx}`}
                                            style={{
                                                marginBottom: idx === step.turn_thoughts!.length - 1 ? 0 : 6,
                                                color: "#1e1b4b",
                                            }}
                                        >
                                            <Tag color="purple" style={{ fontSize: 11 }}>Lượt {tt.turn}</Tag>
                                            <Text style={{ color: "#1e1b4b" }}>{tt.thought}</Text>
                                            {tt.action_labels.length > 0 && (
                                                <Text type="secondary" style={{ fontSize: 11, marginLeft: 6 }}>
                                                    → {tt.action_labels.join(" · ")}
                                                </Text>
                                            )}
                                        </div>
                                    ))}
                                </div>
                            ) : step.thoughts.length > 0 ? (
                                <div
                                    style={{
                                        background: "#f5f3ff",
                                        borderLeft: "3px solid #7c3aed",
                                        padding: "8px 12px",
                                        borderRadius: 6,
                                    }}
                                >
                                    <Text strong style={{ color: "#5b21b6", display: "block", marginBottom: 4 }}>
                                        <BulbOutlined /> Chặng 1 · Tự thoại & Ý định khởi phát (Trước hành động)
                                    </Text>
                                    {step.thoughts.map((th, idx) => (
                                        <Paragraph
                                            key={`th-${step.step_index}-${idx}`}
                                            style={{ margin: idx === step.thoughts.length - 1 ? 0 : "0 0 6px", color: "#1e1b4b" }}
                                        >
                                            {th}
                                        </Paragraph>
                                    ))}
                                </div>
                            ) : (
                                <div
                                    style={{
                                        background: "#f8fafc",
                                        borderLeft: "3px solid #cbd5e1",
                                        padding: "6px 10px",
                                        borderRadius: 6,
                                    }}
                                >
                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                        <BulbOutlined /> Chặng 1 · Tự thoại trước hành động: Chưa ghi nhận tự thoại pre-action ở bước này.
                                    </Text>
                                </div>
                            )}

                            {step.workspace_actions.length > 0 && (
                                <Space wrap size={6}>
                                    {step.workspace_actions.map((wa, idx) => (
                                        <Tag key={`ws-${step.step_index}-${idx}`} icon={<FileTextOutlined />} color="default">
                                            {wa.summary_vi}
                                        </Tag>
                                    ))}
                                </Space>
                            )}

                            {step.web_events.length > 0 && (
                                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                                    <Text strong style={{ color: "#1d4ed8" }}>
                                        <GlobalOutlined /> Chặng 2 · Thao tác trên {webAppName}
                                    </Text>
                                    {step.web_events.map((ev) => renderWebEventCard(ev, clock, agentDisplayName))}
                                </div>
                            )}

                            {step.atlas_events.length > 0 && (
                                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                                    <Text strong style={{ color: "#0f766e" }}>
                                        <ApiOutlined /> Trao đổi Đội ngũ Hỗ trợ / CSKH
                                    </Text>
                                    {step.atlas_events.map((ev) => renderAtlasEventCard(ev, step.step_index, false))}
                                </div>
                            )}

                            {(step.comm_events.length > 0 || step.related_incidents.length > 0) && (
                                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                                    <Text strong style={{ color: "#7e22ce" }}>
                                        <CommentOutlined /> Giao tiếp & Sự vụ liên quan
                                    </Text>
                                    {step.related_incidents.map((inc) => (
                                        <div
                                            key={inc.incident_id}
                                            style={{
                                                background: "#fff7ed",
                                                border: "1px solid #fed7aa",
                                                borderRadius: 6,
                                                padding: "6px 10px",
                                            }}
                                        >
                                            <Space wrap size={6}>
                                                <Tag color={inc.status === "RESOLVED" ? "green" : "volcano"}>
                                                    {inc.incident_id} · {inc.status}
                                                </Tag>
                                                <Text strong>{inc.title}</Text>
                                            </Space>
                                            <div style={{ fontSize: 12, color: "#64748b", marginTop: 2 }}>
                                                Người báo: {inc.reporter_name} · Khu vực: {inc.zone_key}
                                                {inc.resolution_note ? ` · Ghi chú: ${inc.resolution_note}` : ""}
                                            </div>
                                        </div>
                                    ))}
                                    {step.comm_events.map((ev) => renderCommEventRow(ev))}
                                </div>
                            )}
                        </>
                    )}

                    {/* Chặng 3: Tổng kết & Ghi nhớ Hậu bước (Post-step episodes.jsonl từ finish) */}
                    {((step.step_summary && !step.step_summary_matches_first_episode) || step.episodes.length > 0) && (
                        <div
                            style={{
                                background: "#f8fafc",
                                border: "1px solid #e2e8f0",
                                borderRadius: 6,
                                padding: "8px 10px",
                            }}
                        >
                            <Text strong style={{ display: "block", marginBottom: 6, color: "#0f172a" }}>
                                Chặng 3 · Tổng kết & Ghi nhớ Hậu bước (Post-step)
                            </Text>
                            {step.step_summary && !step.step_summary_matches_first_episode && (
                                <div style={{ marginBottom: step.episodes.length > 0 ? 6 : 0, color: "#334155" }}>
                                    <Text strong>Tóm tắt bước: </Text>
                                    <Text>{step.step_summary}</Text>
                                </div>
                            )}
                            {step.episodes.length > 0 && (
                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                    {step.episodes.map((ep) => (
                                        <div key={ep.id || `${step.step_index}-${ep.text.slice(0, 20)}`} style={{ lineHeight: 1.5 }}>
                                            <Tag color={EPISODE_TAG_COLORS[ep.type] || "default"} style={{ marginRight: 6 }}>
                                                {ep.type_label || ep.type}
                                            </Tag>
                                            <Text>{ep.text}</Text>
                                        </div>
                                    ))}
                                </Space>
                            )}
                        </div>
                    )}

                    {/* 4. Chi tiết thao tác kỹ thuật / Tool Call — MẶC ĐỊNH ĐÓNG GỌN kiểu ChatGPT/Claude/Antigravity */}
                    {hasTechnical && (
                        <Collapse
                            ghost
                            size="small"
                            items={[
                                {
                                    key: `tech-${step.step_index}`,
                                    label: (
                                        <Text type="secondary" style={{ fontSize: 12 }}>
                                            <CodeOutlined /> Chi tiết thao tác kỹ thuật ({step.technical_turn_count} lượt suy luận · {step.technical_tool_count} lệnh công cụ)
                                        </Text>
                                    ),
                                    children: (
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {step.technical_turns
                                                .filter((t) => t.actions.length > 0)
                                                .map((turnItem) => (
                                                    <div
                                                        key={`t-${step.step_index}-${turnItem.turn}`}
                                                        style={{
                                                            background: "#f8fafc",
                                                            border: "1px solid #e2e8f0",
                                                            borderRadius: 6,
                                                            padding: "8px 10px",
                                                        }}
                                                    >
                                                        <Text strong style={{ fontSize: 12, display: "block", marginBottom: 4 }}>
                                                            {turnItem.turn === 0
                                                                ? "Quan sát tự động đầu khung giờ"
                                                                : `Lượt suy luận #${turnItem.turn}`}
                                                        </Text>
                                                        {turnItem.thought && (
                                                            <Paragraph
                                                                style={{ fontSize: 12, color: "#475569", margin: "0 0 6px" }}
                                                            >
                                                                {turnItem.thought}
                                                            </Paragraph>
                                                        )}
                                                        <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                                            {turnItem.actions.map((act, aIdx) => (
                                                                <div
                                                                    key={`a-${step.step_index}-${turnItem.turn}-${aIdx}`}
                                                                    style={{
                                                                        background: "#ffffff",
                                                                        border: "1px solid #e2e8f0",
                                                                        borderRadius: 4,
                                                                        padding: "6px 8px",
                                                                        fontSize: 12,
                                                                    }}
                                                                >
                                                                    <Space wrap size={6}>
                                                                        {act.ok ? (
                                                                            <CheckCircleOutlined style={{ color: "#16a34a" }} />
                                                                        ) : (
                                                                            <CloseCircleOutlined style={{ color: "#dc2626" }} />
                                                                        )}
                                                                        <Text strong>{act.label_vi}</Text>
                                                                        <Tag style={{ fontSize: 11 }}>{act.action}</Tag>
                                                                    </Space>
                                                                    {act.args !== undefined && act.args !== null && (
                                                                        <pre
                                                                            style={{
                                                                                margin: "4px 0 0",
                                                                                padding: "4px 6px",
                                                                                background: "#f1f5f9",
                                                                                borderRadius: 4,
                                                                                fontSize: 11,
                                                                                overflowX: "auto",
                                                                                whiteSpace: "pre-wrap",
                                                                                wordBreak: "break-word",
                                                                            }}
                                                                        >
                                                                            {typeof act.args === "string"
                                                                                ? act.args
                                                                                : JSON.stringify(act.args, null, 2)}
                                                                        </pre>
                                                                    )}
                                                                    {act.observation_preview && (
                                                                        <div
                                                                            style={{
                                                                                marginTop: 4,
                                                                                color: "#475569",
                                                                                whiteSpace: "pre-wrap",
                                                                                wordBreak: "break-word",
                                                                            }}
                                                                        >
                                                                            Kết quả: {act.observation_preview}
                                                                        </div>
                                                                    )}
                                                                </div>
                                                            ))}
                                                        </Space>
                                                    </div>
                                                ))}
                                        </Space>
                                    ),
                                },
                            ]}
                        />
                    )}
                </Space>
            </Card>
        );
    };

    const headerAgent = timeline?.agent || currentAgentMeta;

    return (
        <Drawer
            placement="right"
            destroyOnHidden
            open={open}
            onClose={onClose}
            styles={{ wrapper: { width: isMobile ? "100%" : "min(960px, 92vw)" } }}
            title={
                <Space wrap size={8} style={{ width: "100%", justifyContent: "space-between" }}>
                    <Space wrap size={8}>
                        <HistoryOutlined />
                        <span>
                            {headerAgent
                                ? `Hành trình & Tư duy: #${headerAgent.agent_id} ${headerAgent.full_name}`
                                : "Hành trình & Tư duy Persona"}
                        </span>
                        {headerAgent && (
                            <Tag color={headerAgent.group_type === "BQL" ? "blue" : "purple"}>
                                {headerAgent.group_type}
                            </Tag>
                        )}
                    </Space>
                    <Space wrap size={6}>
                        <Select
                            aria-label="Chọn nhân vật xem hành trình"
                            style={{ width: isMobile ? 200 : 250 }}
                            size="small"
                            value={agentId ?? undefined}
                            onChange={(val) => onSelectAgent(val)}
                            options={agents.map((a) => ({
                                value: a.agent_id,
                                label: `#${a.agent_id} ${a.full_name}`,
                            }))}
                        />
                        <Button
                            size="small"
                            icon={<ReloadOutlined />}
                            loading={loading}
                            onClick={() => setReloadNonce((n) => n + 1)}
                        >
                            Làm mới
                        </Button>
                    </Space>
                </Space>
            }
        >
            {loading && !timeline ? (
                <div style={{ padding: 48, textAlign: "center" }}>
                    <Spin size="large" />
                    <div style={{ marginTop: 12 }}>
                        <Text type="secondary">Đang hợp nhất ký ức, tư duy và thao tác của nhân vật...</Text>
                    </div>
                </div>
            ) : !timeline ? (
                <Empty description="Chọn một nhân vật để xem dòng lịch sử hoạt động" />
            ) : (
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    {/* Khối KPI mini */}
                    <Row gutter={[8, 8]}>
                        <Col xs={12} sm={8} md={4}>
                            <Card size="small">
                                <Text type="secondary" style={{ fontSize: 12 }}>Khung giờ</Text>
                                <div style={{ fontSize: 18, fontWeight: 700 }}>{timeline.summary.total_steps}</div>
                            </Card>
                        </Col>
                        <Col xs={12} sm={8} md={5}>
                            <Card size="small">
                                <Text type="secondary" style={{ fontSize: 12 }}>Ký ức / Nhận thức</Text>
                                <div style={{ fontSize: 18, fontWeight: 700 }}>{timeline.summary.episodes_count}</div>
                            </Card>
                        </Col>
                        <Col xs={12} sm={8} md={5}>
                            <Card size="small">
                                <Text type="secondary" style={{ fontSize: 12 }}>Thao tác Web · {webAppName}</Text>
                                <div style={{ fontSize: 18, fontWeight: 700 }}>{timeline.summary.web_events_count}</div>
                                {(timeline.summary.loading_screenshots_count ?? 0) > 0 && (
                                    <Text type="warning" style={{ fontSize: 11 }}>
                                        {timeline.summary.loading_screenshots_count} ảnh chụp lúc đang tải
                                    </Text>
                                )}
                            </Card>
                        </Col>
                        <Col xs={12} sm={12} md={5}>
                            <Card size="small">
                                <Text type="secondary" style={{ fontSize: 12 }}>Hỏi CSKH</Text>
                                <div style={{ fontSize: 18, fontWeight: 700 }}>{timeline.summary.atlas_events_count}</div>
                            </Card>
                        </Col>
                        <Col xs={24} sm={12} md={5}>
                            <Card size="small">
                                <Text type="secondary" style={{ fontSize: 12 }}>Sự vụ liên quan</Text>
                                <div style={{ fontSize: 18, fontWeight: 700 }}>
                                    {timeline.summary.related_incidents_count}
                                </div>
                            </Card>
                        </Col>
                    </Row>

                    <Tabs
                        activeKey={activeTab}
                        onChange={(k) => setActiveTab(k as DrawerTabKey)}
                        items={[
                            {
                                key: "timeline",
                                label: `Dòng thời gian theo giờ giả lập (${timeline.steps.length})`,
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        {isMobile ? (
                                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                <Select
                                                    style={{ width: "100%" }}
                                                    value={filterMode}
                                                    onChange={(val) => setFilterMode(val as StepFilterMode)}
                                                    options={[
                                                        { label: "Lọc: Tất cả bước", value: "all" },
                                                        { label: "Lọc: Có hoạt động", value: "active" },
                                                        { label: `Lọc: Có Web (${webAppName})`, value: "web" },
                                                        { label: "Lọc: Có hỏi CSKH", value: "atlas" },
                                                        { label: "Lọc: Sự vụ / Giao tiếp", value: "comm" },
                                                    ]}
                                                />
                                                <Select
                                                    style={{ width: "100%" }}
                                                    value={viewMode}
                                                    onChange={(val) => setViewMode(val as TimelineViewMode)}
                                                    options={[
                                                        { label: "Xem: Mạch nhân–quả theo lượt", value: "causal" },
                                                        { label: "Xem: Gom nhóm theo kênh", value: "grouped" },
                                                    ]}
                                                />
                                            </Space>
                                        ) : (
                                            <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                <Segmented
                                                    value={filterMode}
                                                    onChange={(val) => setFilterMode(val as StepFilterMode)}
                                                    options={[
                                                        { label: "Tất cả", value: "all" },
                                                        { label: "Có hoạt động", value: "active" },
                                                        { label: `Có Web (${webAppName})`, value: "web" },
                                                        { label: "Có hỏi CSKH", value: "atlas" },
                                                        { label: "Sự vụ / Giao tiếp", value: "comm" },
                                                    ]}
                                                />
                                                <Segmented
                                                    value={viewMode}
                                                    onChange={(val) => setViewMode(val as TimelineViewMode)}
                                                    options={[
                                                        { label: "Mạch nhân–quả theo lượt", value: "causal" },
                                                        { label: "Gom nhóm theo kênh", value: "grouped" },
                                                    ]}
                                                />
                                            </Space>
                                        )}

                                        {filteredSteps.length > 0 && (
                                            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                                                {filteredSteps.map((s) => (
                                                    <Button
                                                        key={`jump-${s.step_index}`}
                                                        size="small"
                                                        onClick={() => jumpToStep(s.step_index)}
                                                    >
                                                        {formatClockOnly(s.sim_time)} (B{s.step_index})
                                                    </Button>
                                                ))}
                                            </div>
                                        )}

                                        {filteredSteps.length === 0 ? (
                                            <Empty description="Không có khung giờ nào khớp bộ lọc đã chọn" />
                                        ) : (
                                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                {filteredSteps.map((st) => renderStepCard(st))}
                                            </Space>
                                        )}
                                    </Space>
                                ),
                            },
                            {
                                key: "support_threads",
                                label: `Hội thoại CSKH & Kiểm chứng ${webAppName} (${(timeline.support_threads || []).length})`,
                                children:
                                    (timeline.support_threads || []).length === 0 ? (
                                        <Empty description="Nhân vật chưa có luồng hỏi đáp CSKH nào trong phiên này" />
                                    ) : (
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {(timeline.support_threads || []).map((th) => renderSupportThreadCard(th))}
                                        </Space>
                                    ),
                            },
                            {
                                key: "memory",
                                label: `Trí nhớ, Việc cần làm & Sổ tay (${timeline.summary.todos_count + timeline.summary.notes_count})`,
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        {timeline.all_related_incidents.length > 0 && (
                                            <Card
                                                size="small"
                                                title={
                                                    <Space size={6}>
                                                        <WarningOutlined style={{ color: "#ea580c" }} />
                                                        <span>Tổng hợp Sự vụ liên quan ({timeline.all_related_incidents.length})</span>
                                                    </Space>
                                                }
                                            >
                                                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                    {timeline.all_related_incidents.map((inc) => (
                                                        <Alert
                                                            key={inc.incident_id}
                                                            type={inc.status === "RESOLVED" ? "success" : "warning"}
                                                            showIcon
                                                            message={`${inc.incident_id} [${inc.status}] — ${inc.title}`}
                                                            description={`Người báo: ${inc.reporter_name} · Khu vực: ${inc.zone_key}${inc.resolution_note ? ` · Xử lý: ${inc.resolution_note}` : ""}`}
                                                        />
                                                    ))}
                                                </Space>
                                            </Card>
                                        )}

                                        <Card
                                            size="small"
                                            title={
                                                <Space size={6}>
                                                    <UnorderedListOutlined />
                                                    <span>Danh sách việc nhân vật đang theo dõi (TODO.json · {timeline.todos.length})</span>
                                                </Space>
                                            }
                                        >
                                            {timeline.todos.length === 0 ? (
                                                <Empty description="Chưa có việc nào trong TODO.json" />
                                            ) : (
                                                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                    {timeline.todos.map((td) => (
                                                        <Card key={td.id} size="small" style={{ background: "#f8fafc" }}>
                                                            <Space wrap size={6}>
                                                                <Tag color={TODO_STATUS_COLORS[td.status] || "default"}>
                                                                    {td.status}
                                                                </Tag>
                                                                <Text strong>{td.title}</Text>
                                                                {td.priority !== undefined && (
                                                                    <Tag>Ưu tiên: {td.priority}</Tag>
                                                                )}
                                                            </Space>
                                                            {td.notes && (
                                                                <div style={{ marginTop: 4, color: "#475569", fontSize: 12 }}>
                                                                    {td.notes}
                                                                </div>
                                                            )}
                                                        </Card>
                                                    ))}
                                                </Space>
                                            )}
                                        </Card>

                                        <Card
                                            size="small"
                                            title={
                                                <Space size={6}>
                                                    <FileTextOutlined />
                                                    <span>Sổ tay tự học của nhân vật (notes/* · {timeline.notes.length})</span>
                                                </Space>
                                            }
                                        >
                                            {timeline.notes.length === 0 ? (
                                                <Empty description="Nhân vật chưa tạo file ghi chú nào trong notes/" />
                                            ) : (
                                                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                    {timeline.notes.map((nf) => (
                                                        <Card
                                                            key={nf.path}
                                                            size="small"
                                                            title={nf.path}
                                                            extra={
                                                                <Text type="secondary" style={{ fontSize: 12 }}>
                                                                    {nf.size_bytes.toLocaleString()} bytes
                                                                </Text>
                                                            }
                                                        >
                                                            <MarkdownWithMermaid content={nf.content} />
                                                        </Card>
                                                    ))}
                                                </Space>
                                            )}
                                        </Card>

                                        <Card
                                            size="small"
                                            title={
                                                <Space size={6}>
                                                    <PictureOutlined />
                                                    <span>Trí nhớ dài hạn (MEMORY.md)</span>
                                                </Space>
                                            }
                                        >
                                            {timeline.memory_md ? (
                                                <MarkdownWithMermaid content={timeline.memory_md} />
                                            ) : (
                                                <Empty description="Chưa có dữ liệu MEMORY.md" />
                                            )}
                                        </Card>
                                    </Space>
                                ),
                            },
                        ]}
                    />
                </Space>
            )}
        </Drawer>
    );
};
