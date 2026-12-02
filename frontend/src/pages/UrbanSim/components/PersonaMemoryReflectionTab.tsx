import {
    ApiOutlined,
    BulbOutlined,
    CommentOutlined,
    ExperimentOutlined,
    FileTextOutlined,
    LinkOutlined,
    PictureOutlined,
    SearchOutlined,
    ThunderboltOutlined,
    UnorderedListOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Collapse,
    Empty,
    Input,
    Progress,
    Row,
    Space,
    Switch,
    Tabs,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useMemo, useState } from "react";
import { MarkdownWithMermaid } from "../../../components/MarkdownWithMermaid";
import {
    MemoryRecallScoredItem,
    MemoryRecallTestResponse,
    PersonaMemoryEpisode,
    PersonaTimelineResponse,
    ReflectionNodeItem,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;

const TODO_STATUS_COLORS: Record<string, string> = {
    completed: "success",
    done: "success",
    active: "processing",
    in_progress: "processing",
    blocked: "error",
    pending: "default",
    deferred: "warning",
};

interface PersonaMemoryReflectionTabProps {
    projectId: string;
    runId: string;
    agentId: number;
    timeline: PersonaTimelineResponse;
    onJumpToStep: (stepIndex: number) => void;
}

function renderRecallBars(item: MemoryRecallScoredItem) {
    const recPct = Math.round((item.recency_score || 0) * 100);
    const relPct = Math.round((item.relevance_score || 0) * 100);
    const impPct = Math.round((item.importance_score || 0) * 100);
    return (
        <Row gutter={[8, 4]} style={{ marginTop: 6 }}>
            <Col xs={24} sm={8}>
                <Text type="secondary" style={{ fontSize: 11 }}>
                    Gần đây ({recPct}%)
                </Text>
                <Progress percent={recPct} size="small" showInfo={false} strokeColor="#0ea5e9" />
            </Col>
            <Col xs={24} sm={8}>
                <Text type="secondary" style={{ fontSize: 11 }}>
                    Liên quan ý nghĩa ({relPct}%)
                </Text>
                <Progress percent={relPct} size="small" showInfo={false} strokeColor="#7c3aed" />
            </Col>
            <Col xs={24} sm={8}>
                <Text type="secondary" style={{ fontSize: 11 }}>
                    Độ quan trọng ({impPct}%)
                </Text>
                <Progress percent={impPct} size="small" showInfo={false} strokeColor="#ea580c" />
            </Col>
        </Row>
    );
}

export const PersonaMemoryReflectionTab: React.FC<PersonaMemoryReflectionTabProps> = ({
    projectId,
    runId,
    agentId,
    timeline,
    onJumpToStep,
}) => {
    const [recallQuery, setRecallQuery] = useState("");
    const [compareG0, setCompareG0] = useState(true);
    const [recallLoading, setRecallLoading] = useState(false);
    const [recallResult, setRecallResult] = useState<MemoryRecallTestResponse | null>(null);

    const reflections = useMemo(() => timeline.reflections || [], [timeline.reflections]);
    const attentionEvents = useMemo(
        () => timeline.attention_events || [],
        [timeline.attention_events]
    );

    const episodesById = useMemo(() => {
        const map = new Map<string, PersonaMemoryEpisode>();
        for (const ep of timeline.episodes || []) {
            if (ep.id) map.set(ep.id, ep);
        }
        for (const st of timeline.steps || []) {
            for (const ep of st.episodes || []) {
                if (ep.id && !map.has(ep.id)) map.set(ep.id, ep);
            }
        }
        return map;
    }, [timeline.episodes, timeline.steps]);

    const reflectionsById = useMemo(() => {
        const map = new Map<string, ReflectionNodeItem>();
        for (const rn of reflections) {
            map.set(rn.id, rn);
        }
        return map;
    }, [reflections]);

    const groupedReflections = useMemo(() => {
        const toolLessons = reflections.filter((r) => r.kind === "post_tool_lesson");
        const chatMemos = reflections.filter(
            (r) => r.kind === "post_chat_memo" || r.kind === "post_chat_planning"
        );
        const deepInsights = reflections.filter((r) => r.kind === "focal_insight");
        return { toolLessons, chatMemos, deepInsights };
    }, [reflections]);

    const handleTestRecall = async (overrideQuery?: string) => {
        const q = (overrideQuery ?? recallQuery).trim();
        if (!q) {
            message.warning("Vui lòng nhập một câu hỏi hoặc tình huống tiếng Việt để thử trí nhớ.");
            return;
        }
        if (overrideQuery !== undefined) {
            setRecallQuery(overrideQuery);
        }
        setRecallLoading(true);
        try {
            const res = await urbanSimApi.testAgentMemoryRecall(projectId, runId, agentId, {
                query: q,
                mode: compareG0 ? "compare_both" : "hybrid_3d",
                limit: 5,
            });
            setRecallResult(res);
        } catch (err) {
            message.error(
                err instanceof Error ? err.message : "Không thể kiểm tra trí nhớ nhân vật"
            );
        } finally {
            setRecallLoading(false);
        }
    };

    const renderReflectionList = (items: ReflectionNodeItem[], emptyLabel: string) => {
        if (items.length === 0) {
            return <Empty description={emptyLabel} image={Empty.PRESENTED_IMAGE_SIMPLE} />;
        }
        return (
            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                {items.map((node) => {
                    const primaryStep =
                        node.evidence_steps && node.evidence_steps.length > 0
                            ? node.evidence_steps[0]
                            : node.step_index;
                    return (
                        <Card
                            key={node.id}
                            size="small"
                            style={{
                                background: node.superseded_by ? "#fff7ed" : "#ffffff",
                                borderColor: node.superseded_by ? "#fdba74" : "#e2e8f0",
                            }}
                        >
                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                <Space wrap size={6} style={{ width: "100%", justifyContent: "space-between" }}>
                                    <Space wrap size={4}>
                                        <Tag color={node.depth >= 2 ? "purple" : "blue"}>
                                            Tầng {node.depth}
                                        </Tag>
                                        {node.target_entity && (
                                            <Tag color="geekblue">{node.target_entity}</Tag>
                                        )}
                                        {node.reinforcement_count > 1 && (
                                            <Tag color="green">
                                                Củng cố ×{node.reinforcement_count}
                                            </Tag>
                                        )}
                                        {node.superseded_by && (
                                            <Tag color="orange">
                                                Đã đổi quan điểm → {node.superseded_by}
                                            </Tag>
                                        )}
                                    </Space>
                                    {primaryStep > 0 && (
                                        <Button
                                            size="small"
                                            type="link"
                                            icon={<LinkOutlined />}
                                            onClick={() => onJumpToStep(primaryStep)}
                                        >
                                            Xem bước #{primaryStep}
                                        </Button>
                                    )}
                                </Space>

                                <Paragraph style={{ marginBottom: 0, fontSize: 13 }}>
                                    {node.text}
                                </Paragraph>

                                {(node.evidence_refs || []).length > 0 && (
                                    <Collapse
                                        size="small"
                                        ghost
                                        items={[
                                            {
                                                key: `${node.id}-ev`,
                                                label: (
                                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                                        Xem bằng chứng gốc ({node.evidence_refs.length} nguồn · 100% có thật)
                                                    </Text>
                                                ),
                                                children: (
                                                    <Space
                                                        direction="vertical"
                                                        size={4}
                                                        style={{ width: "100%" }}
                                                    >
                                                        {node.evidence_refs.map((refId) => {
                                                            const ep = episodesById.get(refId);
                                                            const parentRef = reflectionsById.get(refId);
                                                            const stepNum =
                                                                ep?.step_index ||
                                                                parentRef?.step_index ||
                                                                0;
                                                            const bodyTxt =
                                                                ep?.text ||
                                                                parentRef?.text ||
                                                                `(Nguồn ${refId})`;
                                                            return (
                                                                <div
                                                                    key={refId}
                                                                    style={{
                                                                        padding: "6px 8px",
                                                                        borderRadius: 6,
                                                                        background: "#f8fafc",
                                                                        border: "1px solid #e2e8f0",
                                                                        fontSize: 12,
                                                                    }}
                                                                >
                                                                    <Space wrap size={6}>
                                                                        <Tag>{refId}</Tag>
                                                                        {stepNum > 0 && (
                                                                            <Button
                                                                                type="link"
                                                                                size="small"
                                                                                style={{ padding: 0, height: "auto" }}
                                                                                onClick={() =>
                                                                                    onJumpToStep(stepNum)
                                                                                }
                                                                            >
                                                                                Nhảy tới bước #{stepNum}
                                                                            </Button>
                                                                        )}
                                                                    </Space>
                                                                    <div style={{ marginTop: 2 }}>{bodyTxt}</div>
                                                                </div>
                                                            );
                                                        })}
                                                    </Space>
                                                ),
                                            },
                                        ]}
                                    />
                                )}
                            </Space>
                        </Card>
                    );
                })}
            </Space>
        );
    };

    const recallModeLabel =
        recallResult?.retrieval_mode === "hybrid_3d_embedding"
            ? "Trí nhớ 3 chiều (Embedding ngữ nghĩa)"
            : "Dự phòng đối chiếu từ vựng (BM25)";

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Card
                size="small"
                style={{ borderColor: "#c4b5fd", background: "#faf5ff" }}
                title={
                    <Space size={6}>
                        <SearchOutlined style={{ color: "#7c3aed" }} />
                        <span>Hỏi thử Trí nhớ của nhân vật (Live Memory Recall Tester)</span>
                    </Space>
                }
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                        Gõ một câu tiếng Việt diễn đạt tự nhiên (cố tình khác từ khóa nhật ký) để kiểm chứng
                        trí nhớ 3 chiều gợi nhớ đúng ký ức & bài học hôm trước.
                    </Text>
                    <Space.Compact style={{ width: "100%" }}>
                        <Input
                            value={recallQuery}
                            onChange={(e) => setRecallQuery(e.target.value)}
                            onPressEnter={() => void handleTestRecall()}
                            placeholder="Ví dụ: hôm qua CSKH chỉ mở màn hình nào để tạo phiếu phản ánh?"
                        />
                        <Button
                            type="primary"
                            loading={recallLoading}
                            icon={<SearchOutlined />}
                            onClick={() => void handleTestRecall()}
                        >
                            Hỏi trí nhớ
                        </Button>
                    </Space.Compact>
                    <Space wrap style={{ justifyContent: "space-between", width: "100%" }}>
                        <Space size={6}>
                            <Switch
                                size="small"
                                checked={compareG0}
                                onChange={(v) => setCompareG0(v)}
                            />
                            <Text style={{ fontSize: 12 }}>
                                So sánh trực tiếp với kiểu tìm chữ cũ (G0)
                            </Text>
                        </Space>
                        <Space wrap size={4}>
                            <Button
                                size="small"
                                onClick={() =>
                                    void handleTestRecall(
                                        "cách mở màn hình tiếp nhận khiếu nại trên phần mềm theo chỉ dẫn hôm qua"
                                    )
                                }
                            >
                                Thử câu hỏi đồng nghĩa
                            </Button>
                            {recallResult && <Tag color="purple">{recallModeLabel}</Tag>}
                        </Space>
                    </Space>

                    {recallResult && (
                        <Row gutter={[10, 10]} style={{ marginTop: 4 }}>
                            <Col xs={24} md={compareG0 ? 14 : 24}>
                                <Card
                                    size="small"
                                    title={`Sau G2 · Trí nhớ 3 chiều (${recallResult.hybrid_3d_results.length} kết quả)`}
                                    style={{ height: "100%", background: "#ffffff" }}
                                >
                                    {recallResult.hybrid_3d_results.length === 0 ? (
                                        <Empty
                                            description="Chưa có ký ức phù hợp"
                                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                                        />
                                    ) : (
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {recallResult.hybrid_3d_results.map((it, idx) => (
                                                <Card
                                                    key={`${it.item_id}-${idx}`}
                                                    size="small"
                                                    style={{ background: "#f8fafc" }}
                                                >
                                                    <Space
                                                        wrap
                                                        style={{
                                                            width: "100%",
                                                            justifyContent: "space-between",
                                                        }}
                                                    >
                                                        <Space wrap size={4}>
                                                            <Tag color="purple">#{idx + 1}</Tag>
                                                            <Tag
                                                                color={
                                                                    it.source_kind === "reflection"
                                                                        ? "magenta"
                                                                        : "blue"
                                                                }
                                                            >
                                                                {it.source_kind === "reflection"
                                                                    ? `Bài học Tầng ${it.depth || 1}`
                                                                    : "Ký ức sự kiện"}
                                                            </Tag>
                                                            <Tag color="green">
                                                                Tổng điểm {Math.round(it.final_score * 100)}%
                                                            </Tag>
                                                        </Space>
                                                        {it.step_index > 0 && (
                                                            <Button
                                                                size="small"
                                                                type="link"
                                                                onClick={() => onJumpToStep(it.step_index)}
                                                            >
                                                                Bước #{it.step_index}
                                                            </Button>
                                                        )}
                                                    </Space>
                                                    <div style={{ fontSize: 12, marginTop: 4 }}>{it.text}</div>
                                                    {renderRecallBars(it)}
                                                </Card>
                                            ))}
                                        </Space>
                                    )}
                                </Card>
                            </Col>

                            {compareG0 && (
                                <Col xs={24} md={10}>
                                    <Card
                                        size="small"
                                        title={`Trước G0 · Tìm chữ cũ (${recallResult.substring_results.length} kết quả)`}
                                        style={{ height: "100%", background: "#fffaf0" }}
                                    >
                                        {recallResult.substring_results.length === 0 ? (
                                            <Empty
                                                description="0 kết quả khớp — cách tìm chữ cũ không hiểu câu đồng nghĩa"
                                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                            />
                                        ) : (
                                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                                {recallResult.substring_results.map((it, idx) => (
                                                    <Card key={`sub-${it.item_id}-${idx}`} size="small">
                                                        <Tag>#{idx + 1}</Tag>
                                                        <Text style={{ fontSize: 12 }}>{it.text}</Text>
                                                    </Card>
                                                ))}
                                            </Space>
                                        )}
                                    </Card>
                                </Col>
                            )}
                        </Row>
                    )}
                </Space>
            </Card>

            <Card
                size="small"
                title={
                    <Space size={6}>
                        <BulbOutlined style={{ color: "#722ed1" }} />
                        <span>Cây Suy Ngẫm & Bài Học Rút Ra ({reflections.length})</span>
                    </Space>
                }
            >
                <Tabs
                    size="small"
                    items={[
                        {
                            key: "tool_lessons",
                            label: (
                                <Space size={4}>
                                    <ApiOutlined />
                                    <span>Phần mềm & CSKH ({groupedReflections.toolLessons.length})</span>
                                </Space>
                            ),
                            children: renderReflectionList(
                                groupedReflections.toolLessons,
                                "Nhân vật chưa đúc kết bài học phần mềm/CSKH nào."
                            ),
                        },
                        {
                            key: "chat_memos",
                            label: (
                                <Space size={4}>
                                    <CommentOutlined />
                                    <span>Giao tiếp xã hội ({groupedReflections.chatMemos.length})</span>
                                </Space>
                            ),
                            children: renderReflectionList(
                                groupedReflections.chatMemos,
                                "Chưa có ghi nhận đúc kết sau trao đổi đồng nghiệp/cư dân."
                            ),
                        },
                        {
                            key: "deep_insights",
                            label: (
                                <Space size={4}>
                                    <ExperimentOutlined />
                                    <span>Đúc kết Sâu ({groupedReflections.deepInsights.length})</span>
                                </Space>
                            ),
                            children: renderReflectionList(
                                groupedReflections.deepInsights,
                                "Chưa có đúc kết tổng hợp bậc cao trong phiên chạy này."
                            ),
                        },
                    ]}
                />
            </Card>

            {attentionEvents.length > 0 && (
                <Card
                    size="small"
                    title={
                        <Space size={6}>
                            <ThunderboltOutlined style={{ color: "#ea580c" }} />
                            <span>Nhật ký Thu hẹp Chú ý khi Căng thẳng ({attentionEvents.length})</span>
                        </Space>
                    }
                >
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        {attentionEvents.map((ae, idx) => (
                            <Alert
                                key={`ae-${ae.step}-${idx}`}
                                type="warning"
                                showIcon
                                message={
                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                        <span>
                                            Bước #{ae.step} · Căng thẳng {Math.round(ae.stress * 100)}% · Mệt mỏi{" "}
                                            {Math.round(ae.fatigue * 100)}%
                                        </span>
                                        {ae.step > 0 && (
                                            <Button
                                                size="small"
                                                type="link"
                                                onClick={() => onJumpToStep(ae.step)}
                                            >
                                                Xem bước #{ae.step}
                                            </Button>
                                        )}
                                    </Space>
                                }
                                description={`${ae.reason_vi} (Đã lược ${ae.dropped_low_priority_count} chi tiết phụ nền.)`}
                            />
                        ))}
                    </Space>
                </Card>
            )}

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
                                {td.blocking_reason && (
                                    <div style={{ marginTop: 4, color: "#cf1322", fontSize: 12, fontWeight: 500 }}>
                                        Lý do bị chặn: {td.blocking_reason}
                                    </div>
                                )}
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
    );
};
