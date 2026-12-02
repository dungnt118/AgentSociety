import {
    DeleteOutlined,
    DownloadOutlined,
    EditOutlined,
    ExperimentOutlined,
    FireOutlined,
    PlayCircleOutlined,
    PlusOutlined,
    SafetyCertificateOutlined,
    SmileOutlined,
    TeamOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Input,
    Popconfirm,
    Progress,
    Row,
    Segmented,
    Select,
    Space,
    Spin,
    Statistic,
    Table,
    Tag,
    Typography,
    message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
    AgentStatusRow,
    ResearchCategoryBreakdownItem,
    ResearchDashboardConfig,
    RunResearchDashboardEntry,
    urbanSimApi,
} from "../../../services/urbanSimApi";
import {
    LightweightPersonaOption,
    ResearchDashboardEditorModal,
} from "./ResearchDashboardEditorModal";

const { Text, Paragraph } = Typography;

interface RunResearchDashboardsTabProps {
    projectId: string;
    runId: string;
    active: boolean;
    agents: AgentStatusRow[];
    onInspectAgent: (agentId: number) => void;
}

const SENTIMENT_META: Record<string, { color: string; label: string }> = {
    positive: { color: "success", label: "Tích cực / Hài lòng" },
    mixed: { color: "warning", label: "Trung tính / Phân vân" },
    negative: { color: "error", label: "Bực bội / Không đạt" },
};

export const RunResearchDashboardsTab: React.FC<RunResearchDashboardsTabProps> = ({
    projectId,
    runId,
    active,
    agents,
    onInspectAgent,
}) => {
    const [loading, setLoading] = useState(false);
    const [entries, setEntries] = useState<RunResearchDashboardEntry[]>([]);
    const [personas, setPersonas] = useState<LightweightPersonaOption[]>([]);
    const [selectedDashId, setSelectedDashId] = useState<string>("");
    const [runningId, setRunningId] = useState<string | null>(null);
    const [editorOpen, setEditorOpen] = useState(false);
    const [editingDashboard, setEditingDashboard] = useState<ResearchDashboardConfig | null>(null);
    const [sentimentFilter, setSentimentFilter] = useState<"all" | "negative" | "mixed" | "positive">("all");
    const [searchText, setSearchText] = useState("");

    const loadAll = useCallback(async () => {
        setLoading(true);
        try {
            const [resDash, resPersonas] = await Promise.all([
                urbanSimApi.getRunResearchDashboards(projectId, runId),
                urbanSimApi.listPersonas(projectId).catch(() => []),
            ]);
            const list = resDash.dashboards || [];
            setEntries(list);
            if (Array.isArray(resPersonas) && resPersonas.length > 0) {
                setPersonas(
                    resPersonas.map((p) => ({
                        agent_id: p.agent_id,
                        full_name: p.full_name,
                        role_code: p.role_code,
                        role_title: p.role_title,
                        department: p.department,
                        group_type: p.group_type,
                        software_access_enabled: p.software_access_enabled,
                    }))
                );
            } else {
                setPersonas(
                    agents.map((a) => ({
                        agent_id: a.agent_id,
                        full_name: a.full_name,
                        role_code: a.role_code,
                        role_title: a.role_title,
                        department: a.department,
                        group_type: a.group_type,
                    }))
                );
            }
            setSelectedDashId((prev) => {
                if (prev && list.some((it) => it.dashboard.id === prev)) return prev;
                return list[0]?.dashboard.id || "";
            });
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể tải danh sách Bộ Dashboard nghiên cứu");
        } finally {
            setLoading(false);
        }
    }, [projectId, runId, agents]);

    useEffect(() => {
        if (!active) return;
        const timer = window.setTimeout(() => {
            void loadAll();
        }, 0);
        return () => window.clearTimeout(timer);
    }, [active, loadAll]);

    const currentEntry = useMemo(
        () => entries.find((e) => e.dashboard.id === selectedDashId) || entries[0] || null,
        [entries, selectedDashId]
    );

    const handleRunDashboard = async (dashboardId: string) => {
        setRunningId(dashboardId);
        try {
            await urbanSimApi.runResearchDashboard(projectId, runId, dashboardId);
            message.success("Đã chạy phỏng vấn chuẩn hóa (Chỉ đọc 0-Byte) & cập nhật thống kê!");
            await loadAll();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể chạy Bộ Dashboard này");
        } finally {
            setRunningId(null);
        }
    };

    const handleDeleteDashboard = async (dashboardId: string) => {
        try {
            await urbanSimApi.deleteResearchDashboard(projectId, dashboardId);
            message.success("Đã xóa Bộ Dashboard");
            await loadAll();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể xóa Bộ Dashboard");
        }
    };

    const categoriesToShow: ResearchCategoryBreakdownItem[] = useMemo(() => {
        if (!currentEntry) return [];
        if (currentEntry.result?.category_breakdown?.length) {
            return currentEntry.result.category_breakdown;
        }
        return currentEntry.live_activity_sentiments?.categories || [];
    }, [currentEntry]);

    const filteredMatrix = useMemo(() => {
        const rows = currentEntry?.result?.persona_matrix || [];
        const q = searchText.trim().toLowerCase();
        return rows.filter((r) => {
            if (sentimentFilter !== "all" && r.overall_sentiment !== sentimentFilter) return false;
            if (
                q &&
                !String(r.full_name || "").toLowerCase().includes(q) &&
                !String(r.role_title || "").toLowerCase().includes(q) &&
                !String(r.headline_quote || "").toLowerCase().includes(q)
            ) {
                return false;
            }
            return true;
        });
    }, [currentEntry, sentimentFilter, searchText]);

    const matrixColumns: ColumnsType<NonNullable<RunResearchDashboardEntry["result"]>["persona_matrix"][number]> = useMemo(() => {
        const qCols: ColumnsType<NonNullable<RunResearchDashboardEntry["result"]>["persona_matrix"][number]> =
            (currentEntry?.dashboard.questions || []).map((q) => ({
                title: q.label,
                key: `q-${q.id}`,
                width: 210,
                render: (_val, row) => {
                    const ans = row.answers.find((a) => a.question_id === q.id);
                    if (!ans) return <Text type="secondary">—</Text>;
                    const meta = SENTIMENT_META[ans.sentiment_label] || SENTIMENT_META.mixed;
                    return (
                        <Space direction="vertical" size={2}>
                            <Space wrap size={4}>
                                {ans.score !== null && (
                                    <Tag color={meta.color}>
                                        {ans.score}/{q.scale_max}
                                    </Tag>
                                )}
                                <Text style={{ fontSize: 11 }}>
                                    Hài lòng {ans.happy_pct}% · Bực {ans.frustration_pct}%
                                </Text>
                            </Space>
                            <Text style={{ fontSize: 12 }}>{ans.candid_thought}</Text>
                        </Space>
                    );
                },
            }));

        return [
            {
                title: "Nhân vật",
                key: "persona",
                width: 220,
                fixed: "left",
                render: (_v, row) => (
                    <Space direction="vertical" size={2}>
                        <Button
                            type="link"
                            size="small"
                            style={{ padding: 0, fontWeight: 600, textAlign: "left" }}
                            onClick={() => onInspectAgent(row.agent_id)}
                        >
                            #{row.agent_id} {row.full_name}
                        </Button>
                        <Text type="secondary" style={{ fontSize: 11 }}>
                            {row.role_title} ({row.department})
                        </Text>
                        {row.zero_mutation_verified && (
                            <Tag color="green" style={{ width: "fit-content", fontSize: 10 }}>
                                0-Byte Verified
                            </Tag>
                        )}
                    </Space>
                ),
            },
            {
                title: "Cảm xúc Tổng",
                key: "sentiment",
                width: 170,
                render: (_v, row) => {
                    const meta = SENTIMENT_META[row.overall_sentiment] || SENTIMENT_META.mixed;
                    return (
                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                            <Tag color={meta.color}>{meta.label}</Tag>
                            <Text style={{ fontSize: 12 }}>
                                Hài lòng <strong>{row.overall_happy_pct}%</strong> · Bực bội{" "}
                                <strong style={{ color: row.overall_frustration_pct >= 50 ? "#cf1322" : undefined }}>
                                    {row.overall_frustration_pct}%
                                </strong>
                            </Text>
                        </Space>
                    );
                },
            },
            {
                title: "Phát biểu thẳng thắn nhất",
                dataIndex: "headline_quote",
                key: "headline_quote",
                width: 280,
                render: (val: string) => <Paragraph style={{ marginBottom: 0, fontSize: 12 }}>{val}</Paragraph>,
            },
            ...qCols,
        ];
    }, [currentEntry, onInspectAgent]);

    if (loading && entries.length === 0) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
            </div>
        );
    }

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Card size="small" style={{ background: "#f8fafc" }}>
                <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                    <Space wrap size={8}>
                        <ExperimentOutlined style={{ color: "#1d4ed8" }} />
                        <Text strong>Chọn Bộ Dashboard Nghiên cứu:</Text>
                        <Select
                            style={{ minWidth: 340 }}
                            value={currentEntry?.dashboard.id}
                            onChange={setSelectedDashId}
                            placeholder="Chọn 1 Bộ Dashboard..."
                            options={entries.map((e) => ({
                                value: e.dashboard.id,
                                label: `${e.dashboard.name} (${e.dashboard.matched_count ?? 0} đối tượng${e.result ? " · Đã có KQ" : ""})`,
                            }))}
                        />
                        <Button
                            type="primary"
                            ghost
                            icon={<PlusOutlined />}
                            onClick={() => {
                                setEditingDashboard(null);
                                setEditorOpen(true);
                            }}
                        >
                            Tạo Bộ Dashboard mới
                        </Button>
                    </Space>

                    {currentEntry && (
                        <Space wrap size={6}>
                            <Button
                                type="primary"
                                icon={<PlayCircleOutlined />}
                                loading={runningId === currentEntry.dashboard.id}
                                disabled={(currentEntry.dashboard.matched_count ?? 0) === 0}
                                onClick={() => void handleRunDashboard(currentEntry.dashboard.id)}
                            >
                                {currentEntry.result ? "Chạy lại / Làm mới (0-Byte)" : "Chạy Dashboard ngay (0-Byte)"}
                            </Button>
                            <Button
                                icon={<EditOutlined />}
                                onClick={() => {
                                    setEditingDashboard(currentEntry.dashboard);
                                    setEditorOpen(true);
                                }}
                            >
                                Sửa đối tượng & câu hỏi
                            </Button>
                            {currentEntry.result && (
                                <>
                                    <Button
                                        icon={<DownloadOutlined />}
                                        href={urbanSimApi.getResearchDashboardExportUrl(
                                            projectId,
                                            runId,
                                            currentEntry.dashboard.id,
                                            "csv"
                                        )}
                                    >
                                        Xuất CSV
                                    </Button>
                                    <Button
                                        href={urbanSimApi.getResearchDashboardExportUrl(
                                            projectId,
                                            runId,
                                            currentEntry.dashboard.id,
                                            "json"
                                        )}
                                    >
                                        JSON
                                    </Button>
                                </>
                            )}
                            <Popconfirm
                                title="Xóa Bộ Dashboard này?"
                                onConfirm={() => void handleDeleteDashboard(currentEntry.dashboard.id)}
                            >
                                <Button danger icon={<DeleteOutlined />} />
                            </Popconfirm>
                        </Space>
                    )}
                </Space>
            </Card>

            {!currentEntry ? (
                <Empty description="Dự án chưa có Bộ Dashboard nghiên cứu nào. Hãy bấm 'Tạo Bộ Dashboard mới'." />
            ) : (
                <>
                    <Alert
                        type={(currentEntry.dashboard.matched_count ?? 0) > 0 ? "info" : "warning"}
                        showIcon
                        icon={<TeamOutlined />}
                        message={
                            <Space wrap size={8}>
                                <span>
                                    <strong>Tập đối tượng của Dashboard này:</strong>{" "}
                                    {currentEntry.result?.cohort_meta.target_summary_vi ||
                                        `Khớp ${currentEntry.dashboard.matched_count ?? 0} đối tượng (${(currentEntry.dashboard.matched_preview_names || []).join(", ")})`}
                                </span>
                                {currentEntry.result?.cohort_meta.zero_mutation_verified_all && (
                                    <Tag color="green" icon={<SafetyCertificateOutlined />}>
                                        0-Byte SHA-256 Verified ({currentEntry.result.cohort_meta.responded_n}/{currentEntry.result.cohort_meta.matched_n})
                                    </Tag>
                                )}
                            </Space>
                        }
                        description={
                            currentEntry.dashboard.research_topic
                                ? `Chủ đề: ${currentEntry.dashboard.research_topic} · Sắc thái: ${
                                      currentEntry.dashboard.tone_mode === "candid_unfiltered"
                                          ? "Thẳng thắn đời thực"
                                          : "Trung tính chuyên nghiệp"
                                  }`
                                : undefined
                        }
                    />

                    {currentEntry.result && (
                        <Row gutter={[12, 12]}>
                            <Col xs={12} md={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Số đối tượng phản hồi"
                                        value={`${currentEntry.result.cohort_meta.responded_n}/${currentEntry.result.cohort_meta.matched_n}`}
                                    />
                                </Card>
                            </Col>
                            <Col xs={12} md={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Hài lòng TB tập chọn"
                                        value={currentEntry.result.overall_kpis.happy_pct_mean ?? 0}
                                        suffix="%"
                                        valueStyle={{
                                            color:
                                                (currentEntry.result.overall_kpis.happy_pct_mean ?? 0) >= 60
                                                    ? "#237804"
                                                    : "#d48806",
                                        }}
                                    />
                                </Card>
                            </Col>
                            <Col xs={12} md={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Bực bội / Ức chế TB"
                                        value={currentEntry.result.overall_kpis.frustration_pct_mean ?? 0}
                                        suffix="%"
                                        valueStyle={{
                                            color:
                                                (currentEntry.result.overall_kpis.frustration_pct_mean ?? 0) >= 50
                                                    ? "#cf1322"
                                                    : "#237804",
                                        }}
                                    />
                                </Card>
                            </Col>
                            <Col xs={12} md={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Nhân vật mang tâm trạng tiêu cực"
                                        value={currentEntry.result.overall_kpis.negative_personas_count}
                                        suffix={`/ ${currentEntry.result.cohort_meta.responded_n}`}
                                        valueStyle={{ color: "#cf1322" }}
                                    />
                                </Card>
                            </Col>
                        </Row>
                    )}

                    {/* Khối 1: Phân loại cảm xúc theo Loại Hoạt động */}
                    <Card
                        size="small"
                        title={`1. Phân loại Cảm xúc theo Loại Hoạt động (${categoriesToShow.length} nhóm hoạt động)`}
                    >
                        {categoriesToShow.length === 0 ? (
                            <Empty description="Chưa có dữ liệu cảm xúc theo hoạt động cho tập đối tượng này." />
                        ) : (
                            <Row gutter={[12, 12]}>
                                {categoriesToShow.map((cat) => (
                                    <Col xs={24} md={12} key={cat.category_key}>
                                        <Card size="small" style={{ height: "100%", background: "#fafafa" }}>
                                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                                <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                    <Text strong>{cat.category_label}</Text>
                                                    <Space size={4}>
                                                        <Tag color="green">Hài lòng {cat.happy_pct_mean}%</Tag>
                                                        <Tag color={cat.frustration_pct_mean >= 45 ? "red" : "orange"}>
                                                            Bực bội {cat.frustration_pct_mean}%
                                                        </Tag>
                                                    </Space>
                                                </Space>
                                                <Progress
                                                    percent={Math.round(cat.happy_pct_mean)}
                                                    size="small"
                                                    strokeColor={cat.happy_pct_mean >= 60 ? "#52c41a" : "#faad14"}
                                                    trailColor="#ffccc7"
                                                />
                                                <Text type="secondary" style={{ fontSize: 11 }}>
                                                    Tích cực {cat.positive_pct}% · Tiêu cực {cat.negative_pct}% · Mẫu:{" "}
                                                    {cat.responses_count ?? 0} câu trả lời / {cat.live_pulses_count ?? cat.pulses_count ?? 0} nhịp tâm lý
                                                </Text>
                                                {cat.top_negative_quote?.quote && (
                                                    <Alert
                                                        type="error"
                                                        message={
                                                            <Text style={{ fontSize: 12 }}>
                                                                <strong>Ức chế tiêu biểu:</strong>{" "}
                                                                {cat.top_negative_quote.full_name
                                                                    ? `${cat.top_negative_quote.full_name}: `
                                                                    : ""}
                                                                “{cat.top_negative_quote.quote}”
                                                            </Text>
                                                        }
                                                    />
                                                )}
                                                {cat.top_positive_quote?.quote && (
                                                    <Alert
                                                        type="success"
                                                        message={
                                                            <Text style={{ fontSize: 12 }}>
                                                                <strong>Điểm sáng:</strong>{" "}
                                                                {cat.top_positive_quote.full_name
                                                                    ? `${cat.top_positive_quote.full_name}: `
                                                                    : ""}
                                                                “{cat.top_positive_quote.quote}”
                                                            </Text>
                                                        }
                                                    />
                                                )}
                                            </Space>
                                        </Card>
                                    </Col>
                                ))}
                            </Row>
                        )}
                    </Card>

                    {!currentEntry.result ? (
                        <Alert
                            type="info"
                            showIcon
                            message="Bộ Dashboard này chưa chạy phỏng vấn chuẩn hóa trên Run hiện tại"
                            description="Phía trên đã hiển thị phân loại cảm xúc tự động theo hoạt động từ nhật ký chạy. Hãy bấm nút 'Chạy Dashboard ngay (0-Byte)' để tổng hợp điểm câu hỏi chuẩn hóa, phát biểu thẳng thắn và bảng so sánh đối tượng."
                        />
                    ) : (
                        <>
                            {/* Khối 2: Tổng hợp câu hỏi */}
                            <Card size="small" title="2. Tổng hợp Thống kê theo Từng Câu hỏi Chuẩn hóa">
                                <Row gutter={[12, 12]}>
                                    {currentEntry.result.question_summaries.map((qs) => (
                                        <Col xs={24} md={12} key={qs.question_id}>
                                            <Card size="small">
                                                <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                        <Text strong>{qs.label}</Text>
                                                        <Tag>{qs.category_label}</Tag>
                                                    </Space>
                                                    <Space wrap size={12}>
                                                        {qs.score_mean !== null && (
                                                            <Text style={{ fontSize: 16, fontWeight: 700 }}>
                                                                TB: {qs.score_mean}/{qs.scale_max}
                                                            </Text>
                                                        )}
                                                        <Tag color="green">Hài lòng TB: {qs.happy_pct_mean ?? 0}%</Tag>
                                                        <Tag color="red">Bực bội TB: {qs.frustration_pct_mean ?? 0}%</Tag>
                                                    </Space>
                                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                                        Phân bố: {qs.positive_pct}% tích cực · {qs.mixed_pct}% trung tính ·{" "}
                                                        {qs.negative_pct}% tiêu cực (n={qs.respondents_n})
                                                    </Text>
                                                </Space>
                                            </Card>
                                        </Col>
                                    ))}
                                </Row>
                            </Card>

                            {/* Khối 3: Trích dẫn đối lập */}
                            <Row gutter={[12, 12]}>
                                <Col xs={24} md={12}>
                                    <Card
                                        size="small"
                                        title={
                                            <Space size={6}>
                                                <FireOutlined style={{ color: "#cf1322" }} />
                                                <span>Tiếng nói Bức xúc / Nghi ngại Nhất</span>
                                            </Space>
                                        }
                                    >
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {currentEntry.result.notable_quotes.most_frustrated.map((item) => (
                                                <Card key={`fr-${item.agent_id}`} size="small" style={{ background: "#fff1f0" }}>
                                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                        <Button
                                                            type="link"
                                                            size="small"
                                                            style={{ padding: 0, fontWeight: 600 }}
                                                            onClick={() => onInspectAgent(item.agent_id)}
                                                        >
                                                            #{item.agent_id} {item.full_name}
                                                        </Button>
                                                        <Tag color="red">Bực bội {item.frustration_pct}%</Tag>
                                                    </Space>
                                                    <div style={{ fontSize: 12, marginTop: 4 }}>“{item.quote}”</div>
                                                </Card>
                                            ))}
                                        </Space>
                                    </Card>
                                </Col>
                                <Col xs={24} md={12}>
                                    <Card
                                        size="small"
                                        title={
                                            <Space size={6}>
                                                <SmileOutlined style={{ color: "#389e0d" }} />
                                                <span>Tiếng nói Hài lòng / Tích cực Nhất</span>
                                            </Space>
                                        }
                                    >
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {currentEntry.result.notable_quotes.most_satisfied.map((item) => (
                                                <Card key={`sat-${item.agent_id}`} size="small" style={{ background: "#f6ffed" }}>
                                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                        <Button
                                                            type="link"
                                                            size="small"
                                                            style={{ padding: 0, fontWeight: 600 }}
                                                            onClick={() => onInspectAgent(item.agent_id)}
                                                        >
                                                            #{item.agent_id} {item.full_name}
                                                        </Button>
                                                        <Tag color="green">Hài lòng {item.happy_pct}%</Tag>
                                                    </Space>
                                                    <div style={{ fontSize: 12, marginTop: 4 }}>“{item.quote}”</div>
                                                </Card>
                                            ))}
                                        </Space>
                                    </Card>
                                </Col>
                            </Row>

                            {/* Khối 4: Ma trận so sánh toàn tập đối tượng */}
                            <Card
                                size="small"
                                title={`4. Bảng So sánh Từng Đối tượng Theo Cùng Tiêu chuẩn (${filteredMatrix.length})`}
                                extra={
                                    <Space wrap size={8}>
                                        <Segmented
                                            size="small"
                                            value={sentimentFilter}
                                            onChange={(v) =>
                                                setSentimentFilter(v as "all" | "negative" | "mixed" | "positive")
                                            }
                                            options={[
                                                { label: "Tất cả", value: "all" },
                                                { label: "Bực bội", value: "negative" },
                                                { label: "Trung tính", value: "mixed" },
                                                { label: "Hài lòng", value: "positive" },
                                            ]}
                                        />
                                        <Input.Search
                                            size="small"
                                            allowClear
                                            placeholder="Tìm tên, trích dẫn..."
                                            style={{ width: 200 }}
                                            value={searchText}
                                            onChange={(e) => setSearchText(e.target.value)}
                                        />
                                    </Space>
                                }
                            >
                                <Table
                                    rowKey="agent_id"
                                    size="small"
                                    columns={matrixColumns}
                                    dataSource={filteredMatrix}
                                    pagination={{ pageSize: 15 }}
                                    scroll={{ x: "max-content" }}
                                />
                            </Card>
                        </>
                    )}
                </>
            )}

            <ResearchDashboardEditorModal
                open={editorOpen}
                projectId={projectId}
                initialDashboard={editingDashboard}
                personas={personas}
                onClose={() => setEditorOpen(false)}
                onSaved={(saved) => {
                    setSelectedDashId(saved.id);
                    void loadAll();
                }}
            />
        </Space>
    );
};
