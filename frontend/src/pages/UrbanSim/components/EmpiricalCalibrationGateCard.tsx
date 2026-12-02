import {
    BarChartOutlined,
    CalculatorOutlined,
    CheckCircleOutlined,
    CloseCircleOutlined,
    SafetyCertificateOutlined,
    UploadOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Form,
    Input,
    Modal,
    Radio,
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
import {
    EmpiricalCalibrationResultItem,
    EmpiricalPackSummary,
    ResearchDashboardConfig,
    TestRetestCeilingResult,
    urbanSimApi,
    UrbanSimRun,
} from "../../../services/urbanSimApi";

const { Text } = Typography;

export interface EmpiricalCalibrationGateCardProps {
    projectId: string;
    onEvaluated?: () => void;
}

export const EmpiricalCalibrationGateCard: React.FC<EmpiricalCalibrationGateCardProps> = ({
    projectId,
    onEvaluated,
}) => {
    const [packs, setPacks] = useState<EmpiricalPackSummary[]>([]);
    const [history, setHistory] = useState<EmpiricalCalibrationResultItem[]>([]);
    const [runs, setRuns] = useState<UrbanSimRun[]>([]);
    const [dashboards, setDashboards] = useState<ResearchDashboardConfig[]>([]);

    const [sourceMode, setSourceMode] = useState<"run_research_dashboard" | "run_scientific_features" | "manual">(
        "run_research_dashboard"
    );
    const [selectedPackId, setSelectedPackId] = useState<string>("ux_usability_friction_gt");
    const [selectedRunId, setSelectedRunId] = useState<string | undefined>(undefined);
    const [selectedDashboardId, setSelectedDashboardId] = useState<string | undefined>(undefined);
    const [metricKey, setMetricKey] = useState<string>("overall_frustration_pct");
    const [simValuesText, setSimValuesText] = useState(
        "0.16, 0.24, 0.30, 0.36, 0.43, 0.49, 0.55, 0.62, 0.68, 0.74, 0.40, 0.52"
    );

    const [customOpen, setCustomOpen] = useState(false);
    const [retestOpen, setRetestOpen] = useState(false);
    const [wave1Text, setWave1Text] = useState("0.22, 0.48, 0.55, 0.70, 0.62, 0.35, 0.44, 0.80, 0.28, 0.60, 0.50, 0.38");
    const [wave2Text, setWave2Text] = useState("0.26, 0.42, 0.61, 0.66, 0.58, 0.41, 0.49, 0.74, 0.32, 0.55, 0.46, 0.44");
    const [retestResult, setRetestResult] = useState<TestRetestCeilingResult | null>(null);
    const [customCeiling, setCustomCeiling] = useState<number>(0.85);

    const [busy, setBusy] = useState(false);
    const [customForm] = Form.useForm();

    const loadAll = useCallback(async () => {
        try {
            const [packRes, runList, dashRes] = await Promise.all([
                urbanSimApi.listEmpiricalPacks(projectId),
                urbanSimApi.listRuns(projectId),
                urbanSimApi.listResearchDashboards(projectId),
            ]);
            setPacks(packRes.packs || []);
            setHistory(packRes.history || []);
            const completedRuns = (runList || []).filter(
                (r) => r.status === "COMPLETED" || r.status === "COMPLETED_WITH_ERRORS"
            );
            setRuns(completedRuns);
            setDashboards(dashRes.dashboards || []);
            if (!selectedRunId && completedRuns.length > 0) {
                setSelectedRunId(completedRuns[0].id);
            }
            if (!selectedDashboardId && (dashRes.dashboards || []).length > 0) {
                setSelectedDashboardId(dashRes.dashboards[0].id);
            }
        } catch {
            // Non-blocking
        }
    }, [projectId, selectedRunId, selectedDashboardId]);

    useEffect(() => {
        const t = window.setTimeout(() => {
            void loadAll();
        }, 0);
        return () => window.clearTimeout(t);
    }, [loadAll]);

    const parseNums = (txt: string): number[] =>
        txt
            .split(",")
            .map((s) => Number(s.trim()))
            .filter((n) => Number.isFinite(n));

    const handleEvaluateStandard = async () => {
        if (sourceMode === "manual" && parseNums(simValuesText).length < 2) {
            message.warning("Cần ít nhất 2 giá trị phân phối mô phỏng để đối chiếu.");
            return;
        }
        if (sourceMode !== "manual" && !selectedRunId) {
            message.warning("Vui lòng chọn 1 phiên chạy đã hoàn tất.");
            return;
        }
        setBusy(true);
        try {
            const res = await urbanSimApi.evaluateEmpiricalCalibration(projectId, {
                pack_id: selectedPackId,
                source_mode: sourceMode,
                run_id: sourceMode !== "manual" ? selectedRunId : null,
                dashboard_id: sourceMode === "run_research_dashboard" ? selectedDashboardId : null,
                metric_key: metricKey,
                sim_values: sourceMode === "manual" ? parseNums(simValuesText) : null,
            });
            message.info(
                res.result.promoted
                    ? `Đạt chứng nhận CALIBRATED_EMPIRICAL (TVD=${res.result.holdout_tvd.toFixed(3)})`
                    : `Giữ nhãn UNVERIFIED_EXPLORATORY — xem Rubric 4 tiêu chí để biết điểm lệch.`
            );
            await loadAll();
            onEvaluated?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lỗi kiểm định thực nghiệm");
        } finally {
            setBusy(false);
        }
    };

    const handleComputeRetest = async () => {
        const w1 = parseNums(wave1Text);
        const w2 = parseNums(wave2Text);
        if (w1.length < 3 || w2.length < 3) {
            message.error("Cần tối thiểu 3 cặp số Wave 1 & Wave 2.");
            return;
        }
        setBusy(true);
        try {
            const res = await urbanSimApi.computeTestRetestCeiling(projectId, {
                wave1: w1,
                wave2: w2,
                scale_min: 0.0,
                scale_max: 1.0,
            });
            setRetestResult(res.result);
            setCustomCeiling(res.result.test_retest_ceiling);
            message.success(`Đã tính Trần Test–Retest: ${(res.result.test_retest_ceiling * 100).toFixed(1)}%`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể tính Test–Retest Ceiling");
        } finally {
            setBusy(false);
        }
    };

    const handleEvaluateCustom = async () => {
        try {
            const vals = await customForm.validateFields();
            const refArr = parseNums(String(vals.ref_values || ""));
            if (refArr.length < 4) {
                message.error("Phân phối người thật tham chiếu cần ít nhất 4 số.");
                return;
            }
            const customPack = {
                pack_id: vals.pack_id || "company_anonymized_gt",
                title_vi: vals.title_vi || "Tập đối chứng người thật doanh nghiệp (ẩn danh)",
                source: vals.source || "Internal Anonymized Ground Truth",
                domain_type: vals.domain_type || "survey",
                human_test_retest_ceiling: customCeiling,
                holdout_reference_distribution: refArr,
                consent_audit: {
                    consent_id: String(vals.consent_id || "").trim(),
                    anonymization_verified: Boolean(vals.anonymization_verified),
                    pii_scrubbed: Boolean(vals.pii_scrubbed),
                },
            };
            setBusy(true);
            const res = await urbanSimApi.evaluateEmpiricalCalibration(projectId, {
                custom_pack: customPack,
                source_mode: sourceMode,
                run_id: sourceMode !== "manual" ? selectedRunId : null,
                dashboard_id: sourceMode === "run_research_dashboard" ? selectedDashboardId : null,
                metric_key: metricKey,
                sim_values: sourceMode === "manual" ? parseNums(simValuesText) : null,
            });
            setCustomOpen(false);
            message.info(
                res.result.promoted
                    ? `Đã cấp chứng nhận CALIBRATED_EMPIRICAL (SHA=${res.result.attestation_sha256.slice(0, 10)})`
                    : `Từ chối cấp nhãn thật: ${(res.result.denial_reasons_vi || []).join("; ")}`
            );
            await loadAll();
            onEvaluated?.();
        } catch (err) {
            if (err && typeof err === "object" && "errorFields" in err) return;
            message.error(err instanceof Error ? err.message : "Không thể kiểm định gói tùy chỉnh");
        } finally {
            setBusy(false);
        }
    };

    const latestResult = history[0] || null;

    return (
        <Card
            size="small"
            style={{ marginBottom: 16, borderColor: "#91caff", background: "#f8fbff" }}
            title={
                <Space wrap>
                    <SafetyCertificateOutlined style={{ color: "#1677ff" }} />
                    <span>Cổng Chứng Nhận Hiệu Chỉnh Người Thật (UNVERIFIED → CALIBRATED_EMPIRICAL · Wave H4)</span>
                </Space>
            }
            extra={
                <Space wrap>
                    <Button size="small" icon={<CalculatorOutlined />} onClick={() => setRetestOpen(true)}>
                        Tính Trần Test–Retest
                    </Button>
                    <Button
                        size="small"
                        icon={<UploadOutlined />}
                        onClick={() => {
                            customForm.setFieldsValue({
                                pack_id: "company_real_log_pack",
                                title_vi: "Nhật ký người dùng thực địa (Ẩn danh)",
                                source: "Internal Ground Truth",
                                domain_type: "usability",
                                consent_id: "",
                                anonymization_verified: false,
                                pii_scrubbed: false,
                                ref_values: "0.18, 0.25, 0.34, 0.42, 0.51, 0.59, 0.67, 0.75",
                            });
                            setCustomOpen(true);
                        }}
                    >
                        Nạp gói Thực địa &amp; Thử Consent Audit
                    </Button>
                </Space>
            }
        >
            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                <div>
                    <Text strong style={{ fontSize: 12, marginRight: 10 }}>Nguồn phân phối mô phỏng:</Text>
                    <Radio.Group
                        size="small"
                        value={sourceMode}
                        onChange={(e) => setSourceMode(e.target.value)}
                    >
                        <Radio.Button value="run_research_dashboard">Rút từ Run + Research Dashboard (Khuyên dùng)</Radio.Button>
                        <Radio.Button value="run_scientific_features">Rút từ Trạng thái Stress/Mood Run</Radio.Button>
                        <Radio.Button value="manual">Nhập mảng thủ công</Radio.Button>
                    </Radio.Group>
                </div>

                <Row gutter={[10, 8]} align="bottom">
                    <Col xs={24} md={7}>
                        <Text strong style={{ fontSize: 12 }}>Tập đối chứng Holdout người thật:</Text>
                        <Select
                            style={{ width: "100%", marginTop: 4 }}
                            value={selectedPackId}
                            onChange={(v) => setSelectedPackId(v)}
                            options={packs.map((p) => ({
                                value: p.pack_id,
                                label: `${p.title_vi} (Ceiling ${(p.human_test_retest_ceiling * 100).toFixed(0)}%)`,
                            }))}
                        />
                    </Col>

                    {sourceMode !== "manual" ? (
                        <>
                            <Col xs={24} md={5}>
                                <Text strong style={{ fontSize: 12 }}>Chọn Run đã hoàn tất:</Text>
                                <Select
                                    style={{ width: "100%", marginTop: 4 }}
                                    value={selectedRunId}
                                    onChange={setSelectedRunId}
                                    options={runs.map((r) => ({
                                        value: r.id,
                                        label: `Run #${r.run_number} (${r.id.slice(-6)})`,
                                    }))}
                                />
                            </Col>
                            {sourceMode === "run_research_dashboard" && (
                                <Col xs={24} md={5}>
                                    <Text strong style={{ fontSize: 12 }}>Chọn Bộ Dashboard H3.5:</Text>
                                    <Select
                                        style={{ width: "100%", marginTop: 4 }}
                                        value={selectedDashboardId}
                                        onChange={setSelectedDashboardId}
                                        options={dashboards.map((d) => ({
                                            value: d.id,
                                            label: `${d.name} (${d.matched_count} người)`,
                                        }))}
                                    />
                                </Col>
                            )}
                            <Col xs={24} md={sourceMode === "run_research_dashboard" ? 3 : 8}>
                                <Text strong style={{ fontSize: 12 }}>Chỉ số đo:</Text>
                                <Select
                                    style={{ width: "100%", marginTop: 4 }}
                                    value={metricKey}
                                    onChange={setMetricKey}
                                    options={
                                        sourceMode === "run_research_dashboard"
                                            ? [
                                                  { value: "overall_frustration_pct", label: "% Bực bội (0..1)" },
                                                  { value: "overall_happy_pct", label: "% Hài lòng (0..1)" },
                                                  { value: "question_score_mean", label: "Điểm câu hỏi (0..1)" },
                                              ]
                                            : [
                                                  { value: "stress", label: "Stress (0..1)" },
                                                  { value: "mood", label: "Mood (0..1)" },
                                              ]
                                    }
                                />
                            </Col>
                        </>
                    ) : (
                        <Col xs={24} md={13}>
                            <Text strong style={{ fontSize: 12 }}>Chuỗi phân phối mô phỏng (cách nhau dấu phẩy):</Text>
                            <Input
                                style={{ marginTop: 4 }}
                                value={simValuesText}
                                onChange={(e) => setSimValuesText(e.target.value)}
                            />
                        </Col>
                    )}

                    <Col xs={24} md={4}>
                        <Button type="primary" block loading={busy} onClick={() => void handleEvaluateStandard()}>
                            Kiểm định Cổng Thật
                        </Button>
                    </Col>
                </Row>

                {latestResult && (latestResult.distribution_comparison?.bin_labels?.length || latestResult.quality_rubric?.length) ? (
                    <Card
                        size="small"
                        style={{ background: "#fff", borderColor: latestResult.promoted ? "#b7eb8f" : "#ffd591" }}
                        title={
                            <Space wrap>
                                <BarChartOutlined style={{ color: "#1677ff" }} />
                                <span>Kiểm chứng Đầu ra Mới nhất: {latestResult.pack_title_vi}</span>
                                {latestResult.source_meta?.source_label_vi && (
                                    <Tag color="geekblue">{latestResult.source_meta.source_label_vi}</Tag>
                                )}
                                <Tag color={latestResult.promoted ? "success" : "error"}>
                                    {latestResult.promoted ? "CALIBRATED_EMPIRICAL" : "UNVERIFIED_EXPLORATORY"}
                                </Tag>
                            </Space>
                        }
                    >
                        <Row gutter={[16, 12]}>
                            <Col xs={24} md={12}>
                                <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                    Rubric Kiểm định 4 Tiêu chí Cứng (INV-H05 / INV-H07):
                                </Text>
                                <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                    {(latestResult.quality_rubric || []).map((item) => (
                                        <div key={item.key} style={{ fontSize: 12 }}>
                                            {item.passed ? (
                                                <CheckCircleOutlined style={{ color: "#52c41a", marginRight: 6 }} />
                                            ) : (
                                                <CloseCircleOutlined style={{ color: "#ff4d4f", marginRight: 6 }} />
                                            )}
                                            <Text strong>{item.label_vi}: </Text>
                                            <Text type="secondary">{item.detail_vi}</Text>
                                        </div>
                                    ))}
                                </Space>
                            </Col>

                            {latestResult.distribution_comparison?.bin_labels && (
                                <Col xs={24} md={12}>
                                    <Space style={{ justifyContent: "space-between", width: "100%", marginBottom: 4 }}>
                                        <Text strong style={{ fontSize: 12 }}>
                                            Đối sánh Phân phối 8 Khoảng (Xanh = Mô phỏng · Tím = Người Thật):
                                        </Text>
                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                            KS p={latestResult.distribution_comparison.ks_pvalue}
                                        </Text>
                                    </Space>
                                    <div style={{ display: "flex", alignItems: "flex-end", gap: 6, height: 84, paddingTop: 8 }}>
                                        {latestResult.distribution_comparison.bin_labels.map((lbl, idx) => {
                                            const simD = latestResult.distribution_comparison?.sim_density[idx] || 0;
                                            const refD = latestResult.distribution_comparison?.ref_density[idx] || 0;
                                            const maxD = Math.max(
                                                0.1,
                                                ...(latestResult.distribution_comparison?.sim_density || [0.1]),
                                                ...(latestResult.distribution_comparison?.ref_density || [0.1])
                                            );
                                            return (
                                                <div
                                                    key={lbl}
                                                    style={{
                                                        flex: 1,
                                                        display: "flex",
                                                        flexDirection: "column",
                                                        alignItems: "center",
                                                        height: "100%",
                                                        justifyContent: "flex-end",
                                                    }}
                                                    title={`Khoảng ${lbl}: Mô phỏng ${(simD * 100).toFixed(0)}% vs Người thật ${(refD * 100).toFixed(0)}%`}
                                                >
                                                    <div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 64, width: "100%" }}>
                                                        <div
                                                            style={{
                                                                flex: 1,
                                                                height: `${Math.max(4, Math.round((simD / maxD) * 60))}px`,
                                                                background: "#1677ff",
                                                                borderRadius: "2px 2px 0 0",
                                                            }}
                                                        />
                                                        <div
                                                            style={{
                                                                flex: 1,
                                                                height: `${Math.max(4, Math.round((refD / maxD) * 60))}px`,
                                                                background: "#722ed1",
                                                                borderRadius: "2px 2px 0 0",
                                                            }}
                                                        />
                                                    </div>
                                                    <div style={{ fontSize: 9, color: "#64748b", marginTop: 2 }}>B{idx + 1}</div>
                                                </div>
                                            );
                                        })}
                                    </div>
                                    <div style={{ fontSize: 11, color: "#475569", marginTop: 4 }}>
                                        Mô phỏng: μ={latestResult.distribution_comparison.sim_mean} ± {latestResult.distribution_comparison.sim_std} (n={latestResult.distribution_comparison.sim_n}) · Người thật: μ={latestResult.distribution_comparison.ref_mean} ± {latestResult.distribution_comparison.ref_std} (n={latestResult.distribution_comparison.ref_n})
                                    </div>
                                </Col>
                            )}
                        </Row>
                    </Card>
                ) : null}

                {history.length > 0 && (
                    <Table<EmpiricalCalibrationResultItem>
                        size="small"
                        rowKey={(r, idx) => `${r.attestation_sha256}-${idx}`}
                        pagination={{ pageSize: 4 }}
                        scroll={{ x: 760 }}
                        dataSource={history}
                        columns={[
                            {
                                title: "Gói đối chứng & Nguồn dữ liệu",
                                key: "pack",
                                render: (_, r) => (
                                    <div>
                                        <Text strong style={{ fontSize: 12 }}>{r.pack_title_vi}</Text>
                                        <div style={{ fontSize: 11, color: "#64748b" }}>
                                            {r.source_meta?.source_label_vi || `${r.domain_type} · Run ${r.run_id}`}
                                        </div>
                                    </div>
                                ),
                            },
                            {
                                title: "Holdout TVD",
                                key: "tvd",
                                width: 125,
                                render: (_, r) => (
                                    <Tag color={r.holdout_tvd < 0.2 ? "green" : "volcano"}>
                                        {r.holdout_tvd.toFixed(3)} ({r.tvd_band})
                                    </Tag>
                                ),
                            },
                            {
                                title: "Khớp Trần",
                                key: "ceil",
                                width: 100,
                                render: (_, r) => `${(r.normalized_accuracy_vs_ceiling * 100).toFixed(1)}%`,
                            },
                            {
                                title: "Kết quả Cổng",
                                key: "lbl",
                                width: 205,
                                render: (_, r) =>
                                    r.promoted ? (
                                        <Tag color="success" icon={<CheckCircleOutlined />}>
                                            CALIBRATED_EMPIRICAL
                                        </Tag>
                                    ) : (
                                        <Tag color="error" icon={<CloseCircleOutlined />}>
                                            BỊ TỪ CHỐI · EXPLORATORY
                                        </Tag>
                                    ),
                            },
                            {
                                title: "Chữ ký & Ghi chú",
                                key: "note",
                                render: (_, r) => (
                                    <div style={{ fontSize: 11 }}>
                                        <div>{r.notes_vi}</div>
                                        <code>SHA256:{r.attestation_sha256.slice(0, 14)}</code>
                                    </div>
                                ),
                            },
                        ]}
                    />
                )}
            </Space>

            <Modal
                open={retestOpen}
                title="Máy tính Trần Tự Nhất Quán Con Người (Human Test–Retest Ceiling)"
                onCancel={() => setRetestOpen(false)}
                footer={[
                    <Button key="close" onClick={() => setRetestOpen(false)}>Đóng</Button>,
                    <Button key="calc" type="primary" loading={busy} onClick={() => void handleComputeRetest()}>
                        Tính Trần Tự Nhất Quán
                    </Button>,
                ]}
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <Alert
                        type="info"
                        showIcon
                        message="Con người thật hỏi lại sau 2 tuần thường chỉ nhất quán ~80–85% với chính mình."
                        description="Nhập kết quả khảo sát cùng tập người thật ở Vòng 1 (Wave 1) và Vòng 2 (Wave 2) để tính trần tự nhiên trước khi chấm điểm mô phỏng."
                    />
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Wave 1 (thang 0..1, cách nhau dấu phẩy):</Text>
                        <Input.TextArea rows={2} value={wave1Text} onChange={(e) => setWave1Text(e.target.value)} />
                    </div>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Wave 2 (cùng người sau 1–2 tuần):</Text>
                        <Input.TextArea rows={2} value={wave2Text} onChange={(e) => setWave2Text(e.target.value)} />
                    </div>
                    {retestResult && (
                        <Card size="small" style={{ background: "#f6ffed", borderColor: "#b7eb8f" }}>
                            <Space wrap style={{ marginBottom: 6 }}>
                                <Tag color="green">Trần Test–Retest: {(retestResult.test_retest_ceiling * 100).toFixed(1)}%</Tag>
                                <Tag color="blue">CI 95%: {(retestResult.ci95_low * 100).toFixed(1)}%–{(retestResult.ci95_high * 100).toFixed(1)}%</Tag>
                                <Tag color="purple">Pearson r = {retestResult.pearson_r}</Tag>
                            </Space>
                            <div style={{ fontSize: 12 }}>{retestResult.summary_vi}</div>
                        </Card>
                    )}
                </Space>
            </Modal>

            <Modal
                open={customOpen}
                title="Kiểm định Gói Người Thật Tự Nạp (Consent Audit + Blind Holdout)"
                onCancel={() => setCustomOpen(false)}
                onOk={handleEvaluateCustom}
                confirmLoading={busy}
                okText="Chạy Cổng Kiểm Định"
            >
                <Alert
                    type="warning"
                    showIcon
                    style={{ marginBottom: 12 }}
                    message={`Kỷ luật INV-H05: Thiếu mã đồng thuận hoặc chưa xác minh ẩn danh sẽ BỊ TỪ CHỐI ngay lập tức. (Trần đang dùng: ${(customCeiling * 100).toFixed(1)}%)`}
                />
                <Form form={customForm} layout="vertical">
                    <Form.Item name="title_vi" label="Tên tập dữ liệu thực địa" rules={[{ required: true }]}>
                        <Input />
                    </Form.Item>
                    <Row gutter={12}>
                        <Col span={12}>
                            <Form.Item name="domain_type" label="Loại miền">
                                <Select
                                    options={[
                                        { value: "survey", label: "survey (TVD < 0.20)" },
                                        { value: "usability", label: "usability (TVD < 0.20)" },
                                        { value: "mobility", label: "mobility (TVD < 0.20)" },
                                        { value: "economic_game", label: "economic_game (TVD < 0.25)" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col span={12}>
                            <Form.Item name="consent_id" label="Mã hồ sơ đồng thuận (consent_id)">
                                <Input placeholder="Để trống để thử test từ chối" />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Row gutter={12}>
                        <Col span={12}>
                            <Form.Item name="anonymization_verified" label="Đã xác minh ẩn danh" valuePropName="checked">
                                <Switch />
                            </Form.Item>
                        </Col>
                        <Col span={12}>
                            <Form.Item name="pii_scrubbed" label="Đã loại bỏ PII" valuePropName="checked">
                                <Switch />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Form.Item name="ref_values" label="Phân phối tham chiếu người thật (Holdout)" rules={[{ required: true }]}>
                        <Input.TextArea rows={2} />
                    </Form.Item>
                </Form>
            </Modal>
        </Card>
    );
};
