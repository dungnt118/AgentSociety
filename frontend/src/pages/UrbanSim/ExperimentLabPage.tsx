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
import { useNavigate, useParams, useSearchParams } from "react-router";
import {
    BatchStatisticalReport,
    ResearchDashboardConfig,
    urbanSimApi,
    UrbanSimExperimentBatch,
    UrbanSimProjectSummary,
    UrbanSimRun,
} from "../../services/urbanSimApi";
import {
    CounterfactualPreReleaseCard,
    PreReleaseVerdictAndRubricBlock,
} from "./components/CounterfactualPreReleaseCard";
import { EmpiricalCalibrationGateCard } from "./components/EmpiricalCalibrationGateCard";
import { HumanityCharterScorecardPanel } from "./components/HumanityCharterScorecardPanel";
import { ShockVerificationPanel } from "./components/ShockVerificationPanel";

const { Title, Text } = Typography;

const REPRO_TAG_COLOR: Record<string, string> = {
    REPRODUCIBLE_STRICT: "green",
    STATISTICAL: "blue",
    NON_REPRODUCIBLE: "red",
};

const ExperimentLabPage: React.FC = () => {
    const { projectId } = useParams<{ projectId: string }>();
    const navigate = useNavigate();
    const [searchParams, setSearchParams] = useSearchParams();
    const initialBatchId = searchParams.get("batchId");

    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [batches, setBatches] = useState<UrbanSimExperimentBatch[]>([]);
    const [projectRuns, setProjectRuns] = useState<UrbanSimRun[]>([]);
    const [dashboards, setDashboards] = useState<ResearchDashboardConfig[]>([]);
    const [userSelectedBatchId, setUserSelectedBatchId] = useState<string | null>(null);
    const selectedBatchId = initialBatchId ?? userSelectedBatchId;
    const [report, setReport] = useState<BatchStatisticalReport | null>(null);
    const [loading, setLoading] = useState(false);

    const [createOpen, setCreateOpen] = useState(false);
    const [form] = Form.useForm();

    const loadBatches = useCallback(async () => {
        if (!projectId) return;
        setLoading(true);
        try {
            const [proj, list, dashRes, runList] = await Promise.all([
                urbanSimApi.getProject(projectId),
                urbanSimApi.listExperimentBatches(projectId),
                urbanSimApi.listResearchDashboards(projectId).catch(() => ({ dashboards: [], total_active_personas: 0 })),
                urbanSimApi.listRuns(projectId).catch(() => []),
            ]);
            setProject(proj);
            setBatches(list);
            setProjectRuns(runList);
            setDashboards(dashRes.dashboards || []);
            if (!userSelectedBatchId && !initialBatchId && list.length > 0) {
                setUserSelectedBatchId(list[0].id);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tải được danh sách Batch");
        } finally {
            setLoading(false);
        }
    }, [projectId, userSelectedBatchId, initialBatchId]);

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
            const variantBHumanityOverrides: Record<string, unknown> = {};
            if (vals.b_population_prior_preset) {
                variantBHumanityOverrides.population_prior_preset = vals.b_population_prior_preset;
            }
            if (typeof vals.b_emotional_contagion_scale === "number") {
                variantBHumanityOverrides.emotional_contagion_scale = vals.b_emotional_contagion_scale;
            }
            if (typeof vals.b_rumor_drift_intensity === "number") {
                variantBHumanityOverrides.rumor_drift_intensity = vals.b_rumor_drift_intensity;
            }
            if (typeof vals.b_work_friction_stress_scale === "number") {
                variantBHumanityOverrides.work_friction_stress_scale = vals.b_work_friction_stress_scale;
            }
            if (vals.b_enable_reflection === false) {
                variantBHumanityOverrides.enable_reflection = false;
            }
            if (vals.b_enable_epistemic_map === false) {
                variantBHumanityOverrides.enable_epistemic_map = false;
            }

            const cfWhisperThought = String(vals.b_whisper_thought || "").trim() || null;
            const cfPolicyNotice = String(vals.b_policy_notice || "").trim() || null;
            const cfDashIds: string[] = Array.isArray(vals.auto_run_dashboard_ids) ? vals.auto_run_dashboard_ids : [];
            const cfWhisperTargetMode = String(vals.b_whisper_target_mode || "all");
            const cfWhisperSelector =
                cfWhisperTargetMode === "software_access"
                    ? { mode: "software_access", software_access_only: true }
                    : cfWhisperTargetMode === "BQL"
                      ? { mode: "group_type", group_types: ["BQL"] }
                      : cfWhisperTargetMode === "RESIDENT"
                        ? { mode: "group_type", group_types: ["RESIDENT"] }
                        : null;

            const includeVariantB =
                Boolean(vals.include_ab) ||
                Object.keys(variantBHumanityOverrides).length > 0 ||
                Boolean(cfWhisperThought) ||
                Boolean(cfPolicyNotice);
            const variants = [
                {
                    variant_key: "baseline",
                    label: "A · Đối chứng (Control — Hiện trạng)",
                    enable_emergency_skills: false,
                    disable_portal_env: Boolean(vals.disable_portal_env),
                    connector_cache_mode_override: vals.connector_cache_mode || null,
                    humanity_overrides: {},
                    auto_run_dashboard_ids: cfDashIds,
                },
                ...(includeVariantB
                    ? [
                          {
                              variant_key: cfWhisperThought || cfPolicyNotice ? "counterfactual_b" : "treatment_humanity_ab",
                              label:
                                  cfWhisperThought || cfPolicyNotice
                                      ? "B · Phản thực tế (Counterfactual Whisper / Chính sách)"
                                      : vals.include_ab
                                        ? "B · Can thiệp (Skill Khẩn cấp & Tham số Nhân tính)"
                                        : "B · Can thiệp (Ghi đè Tham số Nhân tính Tầng 3)",
                              enable_emergency_skills: Boolean(vals.include_ab),
                              disable_portal_env: Boolean(vals.disable_portal_env),
                              connector_cache_mode_override: vals.connector_cache_mode || null,
                              humanity_overrides: variantBHumanityOverrides,
                              whisper_thought: cfWhisperThought,
                              whisper_target_selector: cfWhisperSelector,
                              whisper_poignancy: 0.85,
                              policy_notice: cfPolicyNotice,
                              auto_run_dashboard_ids: cfDashIds,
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
            setUserSelectedBatchId(res.batch.id);
            setSearchParams(
                (prev) => {
                    const next = new URLSearchParams(prev);
                    next.set("batchId", res.batch.id);
                    return next;
                },
                { replace: true }
            );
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

            {projectId && <HumanityCharterScorecardPanel projectId={projectId} />}
            {projectId && <EmpiricalCalibrationGateCard projectId={projectId} />}
            {projectId && <CounterfactualPreReleaseCard projectId={projectId} />}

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
                                        onClick={() => {
                                            setUserSelectedBatchId(b.id);
                                            setSearchParams(
                                                (prev) => {
                                                    const next = new URLSearchParams(prev);
                                                    next.set("batchId", b.id);
                                                    return next;
                                                },
                                                { replace: true }
                                            );
                                        }}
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

                                {report.reliability && (
                                    <Card
                                        size="small"
                                        style={{
                                            borderColor: report.reliability.single_run_warning ? "#ffa39e" : "#b7eb8f",
                                            background: report.reliability.single_run_warning ? "#fff1f0" : "#f6ffed",
                                        }}
                                        title={
                                            <Space wrap>
                                                <span>Độ Tin Cậy, TVD &amp; Bản Đồ Hội Tụ / Phân Kỳ (G3)</span>
                                                <Tag
                                                    color={
                                                        report.reliability.classification === "DIVERGENT"
                                                            ? "error"
                                                            : report.reliability.classification === "CONVERGENT"
                                                              ? "success"
                                                              : "default"
                                                    }
                                                >
                                                    {report.reliability.classification === "DIVERGENT"
                                                        ? "PHÂN KỲ (NHIỀU NHÁNH TƯƠNG LAI)"
                                                        : report.reliability.classification === "CONVERGENT"
                                                          ? "HỘI TỤ (TIN CẬY CI 95%)"
                                                          : report.reliability.classification}
                                                </Tag>
                                                {typeof report.reliability.tvd === "number" && (
                                                    <Tag
                                                        color={
                                                            report.reliability.tvd_band === "STRONG"
                                                                ? "green"
                                                                : report.reliability.tvd_band === "MODERATE"
                                                                  ? "orange"
                                                                  : "red"
                                                        }
                                                    >
                                                        TVD = {report.reliability.tvd.toFixed(3)} ({report.reliability.tvd_band})
                                                    </Tag>
                                                )}
                                            </Space>
                                        }
                                    >
                                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                            {report.reliability.single_run_warning && (
                                                <Alert
                                                    type="error"
                                                    showIcon
                                                    message="Cảnh báo Phân kỳ: Không dựa vào 1 phiên chạy đơn lẻ!"
                                                    description={report.reliability.summary_vi}
                                                />
                                            )}
                                            {!report.reliability.single_run_warning && (
                                                <Text style={{ fontSize: 12 }}>{report.reliability.summary_vi}</Text>
                                            )}
                                            <Space wrap size={8}>
                                                <Tag color="blue">
                                                    Độ phân tán liên-run: {report.reliability.inter_run_dispersion.toFixed(3)}
                                                </Tag>
                                                <Tag color="purple">
                                                    Silhouette: {report.reliability.silhouette_score.toFixed(3)}
                                                </Tag>
                                                {report.distortion_summary && (
                                                    <Tag color={report.distortion_summary.total_critical_flags > 0 ? "red" : "green"}>
                                                        Điểm Méo Mó TB: {report.distortion_summary.mean_distortion_score}/100 ({report.distortion_summary.total_critical_flags} cờ Đỏ)
                                                    </Tag>
                                                )}
                                                {report.say_do_summary && (
                                                    <Tag color="geekblue">
                                                        Say–Do cặp: {report.say_do_summary.total_pairs}
                                                        {typeof report.say_do_summary.mean_adherence_rate === "number"
                                                            ? ` · Nhất quán ${Math.round(report.say_do_summary.mean_adherence_rate * 100)}%`
                                                            : ""}
                                                    </Tag>
                                                )}
                                                <Tag color="orange">
                                                    {report.reliability.normalized_agreement?.normalized_agreement !== null &&
                                                    report.reliability.normalized_agreement?.normalized_agreement !== undefined
                                                        ? `So trần người thật: ${(report.reliability.normalized_agreement.normalized_agreement * 100).toFixed(1)}%`
                                                        : "Trần người thật: Chưa gắn (G4)"}
                                                </Tag>
                                            </Space>
                                            {(report.reliability.scenario_distribution_map || []).length > 0 && (
                                                <Table
                                                    size="small"
                                                    pagination={false}
                                                    rowKey="cluster_id"
                                                    dataSource={report.reliability.scenario_distribution_map}
                                                    columns={[
                                                        {
                                                            title: "Nhánh tương lai",
                                                            dataIndex: "label_vi",
                                                            key: "lbl",
                                                        },
                                                        {
                                                            title: "Xác suất",
                                                            dataIndex: "probability",
                                                            key: "prob",
                                                            width: 110,
                                                            render: (p: number) => <Tag color="blue">{(p * 100).toFixed(1)}%</Tag>,
                                                        },
                                                        {
                                                            title: "Số lượt",
                                                            dataIndex: "run_count",
                                                            key: "cnt",
                                                            width: 90,
                                                        },
                                                    ]}
                                                />
                                            )}
                                        </Space>
                                    </Card>
                                )}

                                <PreReleaseVerdictAndRubricBlock
                                    verdict={report.pre_release_verdict}
                                    rubric={report.output_quality_rubric}
                                    dashboardComparisons={report.dashboard_ab_comparisons}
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
                    <Card size="small" title="Wave H4 — Can thiệp Phản thực tế cho Biến thể B (Counterfactual & Multi-Dashboard)" style={{ marginTop: 8 }}>
                        <Form.Item name="b_whisper_thought" label="Thì thầm nội tâm đầu ca (WhisperStep cho Nhánh B)">
                            <Input.TextArea
                                rows={2}
                                placeholder="VD: Tôi nghe tin bản cập nhật QLTN mới đã bỏ lỗi OTP và tải danh sách căn hộ tức thì..."
                            />
                        </Form.Item>
                        <Row gutter={[12, 8]}>
                            <Col xs={24} sm={12}>
                                <Form.Item name="b_whisper_target_mode" label="Đối tượng nhận Whisper" initialValue="software_access">
                                    <Select
                                        options={[
                                            { value: "all", label: "Toàn bộ nhân vật" },
                                            { value: "software_access", label: "Chỉ nhóm BQL dùng phần mềm" },
                                            { value: "BQL", label: "Toàn bộ nhóm BQL" },
                                            { value: "RESIDENT", label: "Toàn bộ nhóm Cư dân" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="auto_run_dashboard_ids" label="Bộ Research Dashboard tự chấm A vs B">
                                    <Select
                                        mode="multiple"
                                        allowClear
                                        placeholder="Mặc định chạy tất cả bộ đang bật"
                                        options={dashboards.map((d) => ({
                                            value: d.id,
                                            label: `${d.name} (${d.matched_count} người)`,
                                        }))}
                                    />
                                </Form.Item>
                            </Col>
                        </Row>
                        <Form.Item name="b_policy_notice" label="Thông báo thay đổi chính sách / giao diện giả định (Nhánh B)">
                            <Input.TextArea
                                rows={2}
                                placeholder="VD: Từ sáng nay quy trình duyệt phiếu sự vụ rút gọn còn 1 bước và CSKH phản hồi trực tiếp..."
                            />
                        </Form.Item>
                    </Card>
                    <Card size="small" title="Tầng 3 — Ghi đè Tham số Nhân tính cho Biến thể B (tùy chọn)" style={{ marginTop: 8 }}>
                        <Row gutter={[12, 8]}>
                            <Col xs={24} sm={12}>
                                <Form.Item name="b_population_prior_preset" label="Phân phối dân số (Variant B)">
                                    <Select
                                        allowClear
                                        placeholder="Giữ theo Dự án"
                                        options={[
                                            { value: "balanced_human", label: "Balanced Human" },
                                            { value: "high_trust_cooperative", label: "High Trust Cooperative" },
                                            { value: "pragmatic_cautious", label: "Pragmatic Cautious" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="b_emotional_contagion_scale" label="Hệ số lây lan cảm xúc (0..2.5)">
                                    <InputNumber min={0} max={2.5} step={0.1} style={{ width: "100%" }} placeholder="1.0" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="b_rumor_drift_intensity" label="Cường độ tam sao thất bản (0..2.0)">
                                    <InputNumber min={0} max={2.0} step={0.1} style={{ width: "100%" }} placeholder="1.0" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="b_work_friction_stress_scale" label="Hệ số stress ma sát việc (0..2.5)">
                                    <InputNumber min={0} max={2.5} step={0.1} style={{ width: "100%" }} placeholder="1.0" />
                                </Form.Item>
                            </Col>
                            <Col xs={12}>
                                <Form.Item name="b_enable_reflection" label="Bật Phản tư L2" valuePropName="checked" initialValue={true}>
                                    <Switch />
                                </Form.Item>
                            </Col>
                            <Col xs={12}>
                                <Form.Item name="b_enable_epistemic_map" label="Bật Bản đồ Tri thức" valuePropName="checked" initialValue={true}>
                                    <Switch />
                                </Form.Item>
                            </Col>
                        </Row>
                    </Card>
                </Form>
            </Modal>

            {projectId && (
                <div style={{ marginTop: 16 }}>
                    <ShockVerificationPanel projectId={projectId} runs={projectRuns} />
                </div>
            )}
        </div>
    );
};

export default ExperimentLabPage;
