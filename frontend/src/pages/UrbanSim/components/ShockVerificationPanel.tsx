import {
    CheckCircleOutlined,
    CloseCircleOutlined,
    ExperimentOutlined,
    PlayCircleOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    InputNumber,
    Row,
    Select,
    Space,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useState } from "react";
import {
    ShockVerificationReport,
    urbanSimApi,
    UrbanSimRun,
} from "../../../services/urbanSimApi";

const { Text } = Typography;

interface ShockVerificationPanelProps {
    projectId: string;
    runs: UrbanSimRun[];
}

const GATE_TAG_COLOR: Record<string, string> = {
    PASS: "green",
    FAIL: "red",
    INCONCLUSIVE: "orange",
    NOT_RUN: "default",
};

export const ShockVerificationPanel: React.FC<ShockVerificationPanelProps> = ({
    projectId,
    runs,
}) => {
    const [selectedRunId, setSelectedRunId] = useState<string | undefined>(runs[0]?.id);
    const [baselineRunId, setBaselineRunId] = useState<string | undefined>(undefined);
    const [injectStep, setInjectStep] = useState<number>(1);
    const [kBootstrap, setKBootstrap] = useState<number>(10);
    const [loading, setLoading] = useState(false);
    const [errorText, setErrorText] = useState<string | null>(null);
    const [report, setReport] = useState<ShockVerificationReport | null>(null);

    const effRunId = selectedRunId || runs[0]?.id;

    const handleRunVerify = async () => {
        if (!effRunId) {
            message.warning("Cần ít nhất 1 phiên chạy (Run) để kiểm chứng 5 cổng.");
            return;
        }
        setLoading(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.verifyRunShock(projectId, effRunId, {
                baseline_run_id: baselineRunId || null,
                inject_step: injectStep,
                k_bootstrap: kBootstrap,
            });
            setReport(res.report);
            message.success(`Hoàn tất kiểm chứng 5 cổng: ${res.report.overall_status}`);
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Chạy kiểm chứng 5 cổng thất bại.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setLoading(false);
        }
    };

    const g3 = report?.gates.find((g) => g.gate === "G3_PHYSICAL_GROUNDING_CASCADE");
    const cascade = (g3?.causal_cascade as {
        nodes?: Array<{ id: string; kind: string; label: string; seq: number }>;
        edges?: Array<{ source: string; target: string; relation: string }>;
    } | null) || null;

    return (
        <Card
            size="small"
            title={
                <Space wrap size={8}>
                    <ExperimentOutlined />
                    <span>Bộ Kiểm chứng 5 Cổng Hành vi sau Tiêm Sự kiện (Pha 2 · shock_verification)</span>
                    <Tag color="orange" style={{ margin: 0 }}>
                        UNVERIFIED_EXPLORATORY (INV-H05)
                    </Tag>
                </Space>
            }
        >
            <Space direction="vertical" style={{ width: "100%" }} size={12}>
                <Alert
                    type="warning"
                    showIcon
                    icon={<WarningOutlined />}
                    message="Chế độ Chỉ đọc (readonly=True · 0-byte mutation) — Nhãn UNVERIFIED_EXPLORATORY"
                    description="Kiểm chứng 5 cổng khoa học: (1) Chống thần giao cách cảm Zero-Telepathy, (2) Đa dạng hành vi & p-value, (3) Ràng buộc vật lý + Đồ thị nhân-quả + span llm_role, (4) Đối chứng A/B khớp Seed trước tiêm, (5) Bootstrap đa Seed K>=10."
                />

                {runs.length === 0 ? (
                    <Empty description="Dự án chưa có phiên chạy nào. Hãy chạy mô phỏng trước để kiểm chứng 5 cổng." />
                ) : (
                    <Row gutter={[8, 8]} align="bottom">
                        <Col xs={24} md={7}>
                            <Text strong style={{ fontSize: 12 }}>Phiên chạy sau tiêm (Shock Run):</Text>
                            <Select
                                style={{ width: "100%", marginTop: 4 }}
                                value={effRunId}
                                onChange={setSelectedRunId}
                                options={runs.map((r) => ({
                                    value: r.id,
                                    label: `Run #${r.run_number} (${r.status} · ${r.step_count} bước)`,
                                }))}
                            />
                        </Col>
                        <Col xs={24} md={7}>
                            <Text strong style={{ fontSize: 12 }}>Run đối chứng cùng Seed (Cổng 4 A/B):</Text>
                            <Select
                                allowClear
                                style={{ width: "100%", marginTop: 4 }}
                                placeholder="Không bắt buộc"
                                value={baselineRunId}
                                onChange={setBaselineRunId}
                                options={runs
                                    .filter((r) => r.id !== effRunId)
                                    .map((r) => ({
                                        value: r.id,
                                        label: `Run #${r.run_number} (seed=${r.run_seed ?? "-"})`,
                                    }))}
                            />
                        </Col>
                        <Col xs={12} md={3}>
                            <Text strong style={{ fontSize: 12 }}>Bước tiêm:</Text>
                            <InputNumber
                                min={0}
                                max={500}
                                value={injectStep}
                                onChange={(v) => setInjectStep(Number(v ?? 1))}
                                style={{ width: "100%", marginTop: 4 }}
                            />
                        </Col>
                        <Col xs={12} md={3}>
                            <Text strong style={{ fontSize: 12 }}>Bootstrap K:</Text>
                            <InputNumber
                                min={10}
                                max={200}
                                value={kBootstrap}
                                onChange={(v) => setKBootstrap(Number(v ?? 10))}
                                style={{ width: "100%", marginTop: 4 }}
                            />
                        </Col>
                        <Col xs={24} md={4}>
                            <Button
                                type="primary"
                                icon={<PlayCircleOutlined />}
                                loading={loading}
                                onClick={() => void handleRunVerify()}
                                block
                            >
                                Kiểm chứng 5 Cổng
                            </Button>
                        </Col>
                    </Row>
                )}

                {errorText && <Alert type="error" showIcon message="Lỗi kiểm chứng" description={errorText} />}

                {report && (
                    <>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                            <Space size={8}>
                                <Text strong>Kết quả tổng hợp:</Text>
                                <Tag
                                    color={report.overall_status === "PASS" ? "green" : "orange"}
                                    icon={report.overall_status === "PASS" ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
                                >
                                    {report.overall_status}
                                </Tag>
                                <Tag>{report.calibration_label}</Tag>
                            </Space>
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                Run: {report.run_id} · Readonly Verified: {report.readonly_verified ? "YES" : "NO"}
                            </Text>
                        </div>

                        <Row gutter={[10, 10]}>
                            {report.gates.map((g) => (
                                <Col xs={24} md={12} lg={8} key={g.gate}>
                                    <Card
                                        size="small"
                                        style={{
                                            height: "100%",
                                            borderLeft: `4px solid ${
                                                g.status === "PASS" ? "#22c55e" : g.status === "FAIL" ? "#ef4444" : "#f59e0b"
                                            }`,
                                        }}
                                    >
                                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 6 }}>
                                                <Text strong style={{ fontSize: 13 }}>{g.title_vi}</Text>
                                                <Tag color={GATE_TAG_COLOR[g.status] || "default"} style={{ margin: 0 }}>
                                                    {g.status}
                                                </Tag>
                                            </div>
                                            <Text style={{ fontSize: 12, color: "#334155" }}>{g.summary_vi}</Text>
                                        </Space>
                                    </Card>
                                </Col>
                            ))}
                        </Row>

                        {cascade && (cascade.nodes?.length || 0) > 0 && (
                            <Card size="small" title={`Đồ thị Lan truyền Nhân-Quả (${cascade.nodes?.length || 0} nút · ${cascade.edges?.length || 0} cạnh)`}>
                                <Space wrap size={6}>
                                    {(cascade.nodes || []).slice(0, 16).map((n) => (
                                        <Tag
                                            key={n.id}
                                            color={n.kind === "shock" ? "red" : n.kind === "asset" ? "blue" : "green"}
                                        >
                                            #{n.seq} [{n.kind}] {n.label}
                                        </Tag>
                                    ))}
                                </Space>
                            </Card>
                        )}
                    </>
                )}
            </Space>
        </Card>
    );
};
