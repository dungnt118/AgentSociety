import {
    ArrowLeftOutlined,
    BarChartOutlined,
    ExperimentOutlined,
    FireOutlined,
    PlayCircleOutlined,
    PlusOutlined,
    ReloadOutlined,
    StopOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Form,
    Input,
    InputNumber,
    Modal,
    Row,
    Select,
    Space,
    Switch,
    Table,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
    BatchStatisticalReport,
    urbanSimApi,
    UrbanSimExperimentBatch,
    UrbanSimProjectSummary,
} from "../../services/urbanSimApi";

const { Title, Text } = Typography;

const REPRO_TAG_COLOR: Record<string, string> = {
    REPRODUCIBLE_STRICT: "green",
    STATISTICAL: "blue",
    NON_REPRODUCIBLE: "red",
};

const ExperimentLabPage: React.FC = () => {
    const { projectId } = useParams<{ projectId: string }>();
    const navigate = useNavigate();

    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [batches, setBatches] = useState<UrbanSimExperimentBatch[]>([]);
    const [selectedBatchId, setSelectedBatchId] = useState<string | null>(null);
    const [report, setReport] = useState<BatchStatisticalReport | null>(null);
    const [loading, setLoading] = useState(false);

    const [createOpen, setCreateOpen] = useState(false);
    const [form] = Form.useForm();

    const loadBatches = useCallback(async () => {
        if (!projectId) return;
        setLoading(true);
        try {
            const [proj, list] = await Promise.all([
                urbanSimApi.getProject(projectId),
                urbanSimApi.listExperimentBatches(projectId),
            ]);
            setProject(proj);
            setBatches(list);
            if (!selectedBatchId && list.length > 0) {
                setSelectedBatchId(list[0].id);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tải được danh sách Batch");
        } finally {
            setLoading(false);
        }
    }, [projectId, selectedBatchId]);

    const loadReport = useCallback(
        async (batchId: string) => {
            if (!projectId) return;
            try {
                const rep = await urbanSimApi.getExperimentBatchReport(projectId, batchId);
                setReport(rep);
            } catch {
                setReport(null);
            }
        },
        [projectId]
    );

    useEffect(() => {
        const t = window.setTimeout(() => {
            void loadBatches();
        }, 0);
        return () => window.clearTimeout(t);
    }, [loadBatches]);

    useEffect(() => {
        if (!selectedBatchId) return;
        const t = window.setTimeout(() => {
            void loadReport(selectedBatchId);
        }, 0);
        return () => window.clearTimeout(t);
    }, [selectedBatchId, loadReport]);

    const handleCreateBatch = async () => {
        if (!projectId) return;
        try {
            const vals = await form.validateFields();
            const seeds = String(vals.seeds_text || "42,43,44,45,46")
                .split(",")
                .map((s) => Number(s.trim()))
                .filter((n) => Number.isFinite(n));
            if (seeds.length === 0) {
                message.error("Cần ít nhất 1 seed hợp lệ.");
                return;
            }
            const variants = [
                {
                    variant_key: "baseline",
                    label: "A · Đối chứng (Không bật Skill khẩn cấp)",
                    enable_emergency_skills: false,
                    disable_portal_env: Boolean(vals.disable_portal_env),
                    connector_cache_mode_override: vals.connector_cache_mode || null,
                },
                ...(vals.include_ab
                    ? [
                          {
                              variant_key: "treatment_emergency_skill",
                              label: "B · Can thiệp (Bật Skill Khẩn cấp PADM)",
                              enable_emergency_skills: true,
                              disable_portal_env: Boolean(vals.disable_portal_env),
                              connector_cache_mode_override: vals.connector_cache_mode || null,
                          },
                      ]
                    : []),
            ];

            const res = await urbanSimApi.createExperimentBatch(projectId, {
                name: vals.name,
                description: vals.description || "",
                max_parallel_k: Number(vals.max_parallel_k || 2),
                seeds,
                variants,
                reproducibility_mode: vals.reproducibility_mode || "STATISTICAL",
                disable_portal_env: Boolean(vals.disable_portal_env),
            });
            message.success(`Đã tạo Batch (${String(res.admission?.reason || "")})`);
            setCreateOpen(false);
            setSelectedBatchId(res.batch.id);
            await loadBatches();
            await loadReport(res.batch.id);
        } catch (err) {
            if (err && typeof err === "object" && "errorFields" in err) return;
            message.error(err instanceof Error ? err.message : "Không thể tạo Batch");
        }
    };

    const selectedBatch = batches.find((b) => b.id === selectedBatchId) || null;

    return (
        <div style={{ padding: "16px 20px", maxWidth: 1380, margin: "0 auto", overflowX: "hidden" }}>
            <Space
                wrap
                style={{
                    width: "100%",
                    justifyContent: "space-between",
                    marginBottom: 16,
                    gap: 12,
                }}
            >
                <Space wrap>
                    <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/urban-sim")}>
                        Điều phối
                    </Button>
                    <div>
                        <Title level={4} style={{ margin: 0 }}>
                            <ExperimentOutlined style={{ color: "#722ed1", marginRight: 8 }} />
                            Phòng thí nghiệm (Multi-Seed Batch & A/B CI 95%) · {project?.name || "..."}
                        </Title>
                        <Text type="secondary" style={{ fontSize: 13 }}>
                            Admission Control song song an toàn, đối chiếu A/B có khoảng tin cậy 95% & kiểm tra tái lập chuẩn tắc.
                        </Text>
                    </div>
                </Space>
                <Space wrap>
                    <Button icon={<FireOutlined />} onClick={() => navigate(`/urban-sim/${projectId}/events`)}>
                        Event Studio
                    </Button>
                    <Button icon={<ReloadOutlined />} onClick={() => void loadBatches()} loading={loading}>
                        Làm mới
                    </Button>
                    <Button
                        type="primary"
                        icon={<PlusOutlined />}
                        onClick={() => {
                            form.setFieldsValue({
                                name: "So sánh A/B Ứng phó Khẩn cấp (5 seeds)",
                                description: "",
                                seeds_text: "42, 43, 44, 45, 46",
                                max_parallel_k: 2,
                                include_ab: true,
                                disable_portal_env: true,
                                connector_cache_mode: "replay",
                                reproducibility_mode: "STATISTICAL",
                            });
                            setCreateOpen(true);
                        }}
                    >
                        Tạo Batch Thí nghiệm
                    </Button>
                </Space>
            </Space>

            <Alert
                type="warning"
                showIcon
                icon={<WarningOutlined />}
                style={{ marginBottom: 16 }}
                message={report?.calibration_disclaimer || "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật"}
                description="Mọi chỉ số CI 95% và Cohen's d phục vụ so sánh chính sách nội bộ giữa các biến thể kịch bản (INV-V3-08), không thay thế dự báo định lượng ngoài đời thực khi chưa hiệu chỉnh dữ liệu thực địa."
            />

            <Row gutter={[16, 16]}>
                <Col xs={24} lg={9}>
                    <Card size="small" title={`Danh sách Batch (${batches.length})`} loading={loading}>
                        {batches.length === 0 ? (
                            <Empty description="Chưa có Batch thí nghiệm nào." />
                        ) : (
                            <Space direction="vertical" style={{ width: "100%" }} size={10}>
                                {batches.map((b) => (
                                    <Card
                                        key={b.id}
                                        size="small"
                                        hoverable
                                        onClick={() => setSelectedBatchId(b.id)}
                                        style={{
                                            borderColor: b.id === selectedBatchId ? "#722ed1" : undefined,
                                            background: b.id === selectedBatchId ? "#f9f0ff" : undefined,
                                        }}
                                    >
                                        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                            <Text strong>{b.name}</Text>
                                            <Tag color={b.status === "COMPLETED" ? "green" : b.status === "RUNNING" ? "processing" : "default"}>
                                                {b.status}
                                            </Tag>
                                        </Space>
                                        <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>
                                            Seeds: [{b.seeds.join(", ")}] · Song song thực tế: <b>K={b.effective_parallel_k}</b>/{b.max_parallel_k}
                                        </div>
                                        <div style={{ fontSize: 11, color: "#475569", marginTop: 4 }}>
                                            Admission: {b.admission_reason}
                                        </div>
                                        <Space wrap style={{ marginTop: 8 }}>
                                            {b.status === "CREATED" && (
                                                <Button
                                                    size="small"
                                                    type="primary"
                                                    icon={<PlayCircleOutlined />}
                                                    onClick={async (e) => {
                                                        e.stopPropagation();
                                                        if (!projectId) return;
                                                        await urbanSimApi.startExperimentBatch(projectId, b.id);
                                                        message.success("Đã khởi chạy Batch.");
                                                        await loadBatches();
                                                    }}
                                                >
                                                    Chạy Batch
                                                </Button>
                                            )}
                                            {b.status === "RUNNING" && (
                                                <Button
                                                    size="small"
                                                    danger
                                                    icon={<StopOutlined />}
                                                    onClick={async (e) => {
                                                        e.stopPropagation();
                                                        if (!projectId) return;
                                                        await urbanSimApi.cancelExperimentBatch(projectId, b.id);
                                                        message.info("Đã yêu cầu dừng Batch.");
                                                        await loadBatches();
                                                    }}
                                                >
                                                    Dừng Batch
                                                </Button>
                                            )}
                                        </Space>
                                    </Card>
                                ))}
                            </Space>
                        )}
                    </Card>
                </Col>

                <Col xs={24} lg={15}>
                    <Card
                        size="small"
                        title={
                            <Space>
                                <BarChartOutlined />
                                <span>Báo cáo Thống kê CI 95% & Tái lập {selectedBatch ? `· ${selectedBatch.name}` : ""}</span>
                            </Space>
                        }
                    >
                        {!report ? (
                            <Empty description="Chọn một Batch để xem tổng hợp thống kê & tái lập." />
                        ) : (
                            <Space direction="vertical" style={{ width: "100%" }} size={16}>
                                <Space wrap>
                                    <Tag color="blue">Mode: {report.reproducibility_mode}</Tag>
                                    <Tag color="green">REPRODUCIBLE_STRICT: {report.reproducibility_summary.REPRODUCIBLE_STRICT || 0}</Tag>
                                    <Tag color="geekblue">STATISTICAL: {report.reproducibility_summary.STATISTICAL || 0}</Tag>
                                    <Tag color={(report.reproducibility_summary.NON_REPRODUCIBLE || 0) > 0 ? "red" : "default"}>
                                        NON_REPRODUCIBLE: {report.reproducibility_summary.NON_REPRODUCIBLE || 0}
                                    </Tag>
                                </Space>

                                <Table
                                    size="small"
                                    rowKey="variant_key"
                                    dataSource={report.variants}
                                    scroll={{ x: 640 }}
                                    pagination={false}
                                    columns={[
                                        {
                                            title: "Biến thể",
                                            key: "var",
                                            render: (_, v) => (
                                                <div>
                                                    <div style={{ fontWeight: 600 }}>{v.label}</div>
                                                    <Tag color={v.enable_emergency_skills ? "purple" : "default"}>
                                                        Emergency Skill: {v.enable_emergency_skills ? "BẬT" : "TẮT"}
                                                    </Tag>
                                                </div>
                                            ),
                                        },
                                        {
                                            title: "Số Run",
                                            key: "n",
                                            render: (_, v) => `${v.completed_count}/${v.runs_count}`,
                                        },
                                        {
                                            title: "TG sơ tán (tick, CI 95%)",
                                            key: "evac",
                                            render: (_, v) => {
                                                const m = v.metrics.evacuation_time_ticks;
                                                return m && m.mean !== null
                                                    ? `${m.mean} [${m.ci95_low}, ${m.ci95_high}]`
                                                    : "—";
                                            },
                                        },
                                        {
                                            title: "Tỷ lệ nhận cue PADM",
                                            key: "cue",
                                            render: (_, v) => {
                                                const m = v.metrics.cue_receipt_rate;
                                                return m && m.mean !== null
                                                    ? `${Math.round(m.mean * 100)}%`
                                                    : "—";
                                            },
                                        },
                                        {
                                            title: "Stress TB đỉnh (CI 95%)",
                                            key: "stress",
                                            render: (_, v) => {
                                                const m = v.metrics.mean_peak_stress;
                                                return m && m.mean !== null
                                                    ? `${m.mean} [${m.ci95_low}, ${m.ci95_high}]`
                                                    : "—";
                                            },
                                        },
                                    ]}
                                />

                                {report.comparisons.length > 0 && (
                                    <Card size="small" title="Đối chiếu A/B (Treatment vs Baseline)">
                                        {report.comparisons.map((cmp, idx) => (
                                            <Space direction="vertical" key={idx} style={{ width: "100%" }}>
                                                <Text strong>
                                                    {cmp.treatment_variant} vs {cmp.baseline_variant}
                                                </Text>
                                                <Space wrap size={[8, 8]}>
                                                    {Object.entries(cmp.metrics).map(([mKey, val]) => (
                                                        <Tag key={mKey} color={val.delta_mean < 0 ? "green" : "blue"}>
                                                            {mKey}: Δ={val.delta_mean} · d={val.cohens_d}
                                                        </Tag>
                                                    ))}
                                                </Space>
                                            </Space>
                                        ))}
                                    </Card>
                                )}

                                <Table
                                    size="small"
                                    rowKey="run_id"
                                    dataSource={report.runs}
                                    scroll={{ x: 640 }}
                                    pagination={{ pageSize: 10 }}
                                    columns={[
                                        { title: "Run ID", dataIndex: "run_id", key: "rid" },
                                        { title: "Variant", dataIndex: "variant_key", key: "vk" },
                                        { title: "Seed", dataIndex: "run_seed", key: "sd" },
                                        {
                                            title: "Tái lập",
                                            dataIndex: "reproducibility_label",
                                            key: "rep",
                                            render: (lbl: string) => <Tag color={REPRO_TAG_COLOR[lbl] || "default"}>{lbl}</Tag>,
                                        },
                                        {
                                            title: "Canonical Hash",
                                            dataIndex: "canonical_events_hash",
                                            key: "hash",
                                            render: (h: string) => <Text code style={{ fontSize: 11 }}>{String(h || "").slice(0, 14)}</Text>,
                                        },
                                    ]}
                                />
                            </Space>
                        )}
                    </Card>
                </Col>
            </Row>

            <Modal
                open={createOpen}
                title="Tạo Batch Thí nghiệm (Multi-Seed / A-B)"
                onCancel={() => setCreateOpen(false)}
                onOk={handleCreateBatch}
                okText="Tạo Batch"
            >
                <Form form={form} layout="vertical">
                    <Form.Item name="name" label="Tên Batch thí nghiệm" rules={[{ required: true }]}>
                        <Input />
                    </Form.Item>
                    <Form.Item name="seeds_text" label="Danh sách Seeds (khuyến nghị >=5 seed, cách nhau dấu phẩy)">
                        <Input placeholder="42, 43, 44, 45, 46" />
                    </Form.Item>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="max_parallel_k" label="Số luồng song song K (Admission Control)">
                                <InputNumber min={1} max={4} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="reproducibility_mode" label="Chế độ tái lập">
                                <Select
                                    options={[
                                        { value: "STATISTICAL", label: "STATISTICAL (Multi-seed CI 95%)" },
                                        { value: "REPLAY_STRICT", label: "REPLAY_STRICT (Khớp tape chặt)" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Form.Item name="connector_cache_mode" label="Chế độ cache Connector cho Batch">
                        <Select
                            options={[
                                { value: "replay", label: "replay (An toàn song song)" },
                                { value: "frozen", label: "frozen (An toàn song song)" },
                                { value: "live", label: "live (Admission tự ép tuần tự K=1)" },
                            ]}
                        />
                    </Form.Item>
                    <Form.Item name="disable_portal_env" label="Tắt môi trường Ứng dụng Web để cách ly khi chạy song song" valuePropName="checked">
                        <Switch />
                    </Form.Item>
                    <Form.Item name="include_ab" label="Bật đối chiếu A/B (Bật/Tắt Skill Khẩn cấp)" valuePropName="checked">
                        <Switch />
                    </Form.Item>
                </Form>
            </Modal>
        </div>
    );
};

export default ExperimentLabPage;
