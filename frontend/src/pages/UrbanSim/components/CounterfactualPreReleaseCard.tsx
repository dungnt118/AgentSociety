import {
    CheckCircleOutlined,
    CloseCircleOutlined,
    ExclamationCircleOutlined,
    SwapOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Progress,
    Row,
    Select,
    Space,
    Table,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useState } from "react";
import {
    CounterfactualRunPairComparison,
    DashboardAbComparisonItem,
    OutputQualityRubricPayload,
    PreReleaseVerdictPayload,
    urbanSimApi,
    UrbanSimRun,
} from "../../../services/urbanSimApi";

const { Text } = Typography;

const VERDICT_META: Record<string, { type: "success" | "warning" | "error"; color: string; label: string }> = {
    GO: { type: "success", color: "green", label: "GO · KHUYẾN NGHỊ PHÁT HÀNH" },
    CAUTION: { type: "warning", color: "orange", label: "CAUTION · CẦN THẬN TRỌNG" },
    NO_GO: { type: "error", color: "red", label: "NO-GO · CHƯA NÊN PHÁT HÀNH" },
};

const RUBRIC_COLOR: Record<string, string> = {
    PASS: "green",
    WARN: "orange",
    FAIL: "red",
};

export const PreReleaseVerdictAndRubricBlock: React.FC<{
    verdict?: PreReleaseVerdictPayload | null;
    rubric?: OutputQualityRubricPayload | null;
    dashboardComparisons?: DashboardAbComparisonItem[];
}> = ({ verdict, rubric, dashboardComparisons }) => {
    if (!verdict && !rubric && (!dashboardComparisons || dashboardComparisons.length === 0)) {
        return null;
    }
    const vMeta = VERDICT_META[verdict?.verdict || "CAUTION"] || VERDICT_META.CAUTION;

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            {verdict && (
                <Alert
                    type={vMeta.type}
                    showIcon
                    message={
                        <Space wrap>
                            <Tag color={vMeta.color}>{vMeta.label}</Tag>
                            <Text strong>{verdict.headline_vi}</Text>
                        </Space>
                    }
                    description={
                        (verdict.reasons_vi || []).length > 0 ? (
                            <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: 12 }}>
                                {verdict.reasons_vi.map((r, i) => (
                                    <li key={i}>{r}</li>
                                ))}
                            </ul>
                        ) : undefined
                    }
                />
            )}

            {rubric && (
                <Card
                    size="small"
                    style={{ background: "#fafafa" }}
                    title={
                        <Space wrap>
                            <span>Thang điểm Chất lượng Đầu ra (Output Quality Rubric)</span>
                            <Tag color={rubric.score_0_100 >= 75 ? "green" : rubric.score_0_100 >= 55 ? "orange" : "red"}>
                                {rubric.score_0_100}/100 (Hạng {rubric.grade})
                            </Tag>
                        </Space>
                    }
                >
                    <Row gutter={[16, 8]} align="middle">
                        <Col xs={24} md={6}>
                            <Progress
                                type="dashboard"
                                size={92}
                                percent={rubric.score_0_100}
                                format={(p) => `${p}/100`}
                            />
                        </Col>
                        <Col xs={24} md={18}>
                            <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                {(rubric.checks || []).map((ck) => (
                                    <div key={ck.key} style={{ fontSize: 12 }}>
                                        {ck.status === "PASS" ? (
                                            <CheckCircleOutlined style={{ color: "#52c41a", marginRight: 6 }} />
                                        ) : ck.status === "FAIL" ? (
                                            <CloseCircleOutlined style={{ color: "#ff4d4f", marginRight: 6 }} />
                                        ) : (
                                            <ExclamationCircleOutlined style={{ color: "#faad14", marginRight: 6 }} />
                                        )}
                                        <Tag color={RUBRIC_COLOR[ck.status] || "default"} style={{ fontSize: 10 }}>
                                            {ck.status}
                                        </Tag>
                                        <Text strong>{ck.label_vi}: </Text>
                                        <Text type="secondary">{ck.detail_vi}</Text>
                                    </div>
                                ))}
                            </Space>
                        </Col>
                    </Row>
                </Card>
            )}

            {dashboardComparisons && dashboardComparisons.length > 0 && (
                <Card size="small" title="Đối chiếu Multi-Dashboard H3.5 (Control A ↔ Counterfactual B)">
                    <Table<DashboardAbComparisonItem>
                        size="small"
                        pagination={false}
                        rowKey="dashboard_id"
                        scroll={{ x: 740 }}
                        dataSource={dashboardComparisons}
                        columns={[
                            {
                                title: "Bộ Research Dashboard",
                                key: "name",
                                render: (_, c) => <Text strong style={{ fontSize: 12 }}>{c.dashboard_name}</Text>,
                            },
                            {
                                title: "Hài lòng A → B",
                                key: "happy",
                                render: (_, c) => (
                                    <Space size={4}>
                                        <span>{c.control_happy_ci95?.mean ?? "—"}% → {c.treatment_happy_ci95?.mean ?? "—"}%</span>
                                        {c.delta_happy_pct !== null && (
                                            <Tag color={c.delta_happy_pct > 0 ? "green" : c.delta_happy_pct < 0 ? "red" : "default"}>
                                                {c.delta_happy_pct > 0 ? "+" : ""}
                                                {c.delta_happy_pct}%
                                            </Tag>
                                        )}
                                    </Space>
                                ),
                            },
                            {
                                title: "Bực bội A → B",
                                key: "frust",
                                render: (_, c) => (
                                    <Space size={4}>
                                        <span>{c.control_frustration_ci95?.mean ?? "—"}% → {c.treatment_frustration_ci95?.mean ?? "—"}%</span>
                                        {c.delta_frustration_pct !== null && (
                                            <Tag color={c.delta_frustration_pct < 0 ? "green" : c.delta_frustration_pct > 0 ? "red" : "default"}>
                                                {c.delta_frustration_pct > 0 ? "+" : ""}
                                                {c.delta_frustration_pct}%
                                            </Tag>
                                        )}
                                    </Space>
                                ),
                            },
                            {
                                title: "Tiêu cực (A → B)",
                                key: "neg",
                                width: 130,
                                render: (_, c) => `${c.control_negative_mean ?? "—"} → ${c.treatment_negative_mean ?? "—"}`,
                            },
                            {
                                title: "Cohen's d / p-val",
                                key: "stat",
                                width: 140,
                                render: (_, c) =>
                                    c.cohens_d_frustration !== null ? (
                                        <Text style={{ fontSize: 11 }}>
                                            d={c.cohens_d_frustration} · p={c.p_value_frustration ?? "—"}
                                        </Text>
                                    ) : (
                                        <Text type="secondary" style={{ fontSize: 11 }}>n=1 (pairwise)</Text>
                                    ),
                            },
                        ]}
                    />

                    {dashboardComparisons.some((d) => (d.quote_diffs || []).length > 0) && (
                        <div style={{ marginTop: 12 }}>
                            <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                Đối chiếu Trích dẫn Thẳng thắn của Cùng Nhân vật (Control A ↔ Counterfactual B):
                            </Text>
                            <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                {dashboardComparisons
                                    .flatMap((d) => (d.quote_diffs || []).slice(0, 2).map((q) => ({ ...q, dname: d.dashboard_name })))
                                    .slice(0, 4)
                                    .map((q, idx) => (
                                        <Card key={`${q.agent_id}-${idx}`} size="small" style={{ background: "#fff" }}>
                                            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                                                #{q.agent_id} {q.full_name}{" "}
                                                <Tag style={{ fontSize: 10 }}>{q.dname}</Tag>
                                            </div>
                                            <Row gutter={[12, 6]}>
                                                <Col xs={24} md={12}>
                                                    <Tag color="default">Control A: Hài lòng {q.control_happy_pct ?? "—"}% / Bực {q.control_frustration_pct ?? "—"}%</Tag>
                                                    <div style={{ fontSize: 12, color: "#475569", marginTop: 4 }}>
                                                        “{q.control_quote || "—"}”
                                                    </div>
                                                </Col>
                                                <Col xs={24} md={12}>
                                                    <Tag color="blue">Counterfactual B: Hài lòng {q.treatment_happy_pct ?? "—"}% / Bực {q.treatment_frustration_pct ?? "—"}%</Tag>
                                                    <div style={{ fontSize: 12, color: "#0f172a", marginTop: 4 }}>
                                                        “{q.treatment_quote || "—"}”
                                                    </div>
                                                </Col>
                                            </Row>
                                        </Card>
                                    ))}
                            </Space>
                        </div>
                    )}
                </Card>
            )}
        </Space>
    );
};

export const CounterfactualPreReleaseCard: React.FC<{ projectId: string }> = ({ projectId }) => {
    const [runs, setRuns] = useState<UrbanSimRun[]>([]);
    const [controlRunId, setControlRunId] = useState<string | undefined>(undefined);
    const [treatmentRunId, setTreatmentRunId] = useState<string | undefined>(undefined);
    const [comparison, setComparison] = useState<CounterfactualRunPairComparison | null>(null);
    const [loading, setLoading] = useState(false);

    const loadRuns = useCallback(async () => {
        try {
            const list = await urbanSimApi.listRuns(projectId);
            const done = (list || []).filter(
                (r) => r.status === "COMPLETED" || r.status === "COMPLETED_WITH_ERRORS"
            );
            setRuns(done);
            if (done.length >= 2) {
                setTreatmentRunId((prev) => prev || done[0].id);
                setControlRunId((prev) => prev || done[1].id);
            }
        } catch {
            // Non-blocking
        }
    }, [projectId]);

    useEffect(() => {
        const t = window.setTimeout(() => {
            void loadRuns();
        }, 0);
        return () => window.clearTimeout(t);
    }, [loadRuns]);

    const handleCompare = async () => {
        if (!controlRunId || !treatmentRunId) {
            message.warning("Vui lòng chọn cả 2 phiên chạy để đối chiếu.");
            return;
        }
        setLoading(true);
        try {
            const res = await urbanSimApi.compareRunsCounterfactual(projectId, controlRunId, treatmentRunId);
            setComparison(res.comparison);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể đối chiếu 2 phiên chạy");
        } finally {
            setLoading(false);
        }
    };

    return (
        <Card
            size="small"
            style={{ marginBottom: 16, borderColor: "#d3adf7", background: "#fcfaff" }}
            title={
                <Space wrap>
                    <SwapOutlined style={{ color: "#722ed1" }} />
                    <span>Đối chiếu Phản thực tế Nhanh (Quick Control A ↔ Counterfactual B · Multi-Dashboard Verdict)</span>
                </Space>
            }
        >
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Row gutter={[12, 8]} align="bottom">
                    <Col xs={24} md={9}>
                        <Text strong style={{ fontSize: 12 }}>Nhánh A — Đối chứng (Control Run):</Text>
                        <Select
                            style={{ width: "100%", marginTop: 4 }}
                            value={controlRunId}
                            onChange={setControlRunId}
                            options={runs.map((r) => ({
                                value: r.id,
                                label: `Run #${r.run_number} (${r.id.slice(-6)}) · ${r.variant_key || "standalone"} · ${r.status}`,
                            }))}
                        />
                    </Col>
                    <Col xs={24} md={9}>
                        <Text strong style={{ fontSize: 12 }}>Nhánh B — Can thiệp / Phiên mới (Counterfactual Run):</Text>
                        <Select
                            style={{ width: "100%", marginTop: 4 }}
                            value={treatmentRunId}
                            onChange={setTreatmentRunId}
                            options={runs.map((r) => ({
                                value: r.id,
                                label: `Run #${r.run_number} (${r.id.slice(-6)}) · ${r.variant_key || "standalone"} · ${r.status}`,
                            }))}
                        />
                    </Col>
                    <Col xs={24} md={6}>
                        <Button
                            type="primary"
                            block
                            icon={<SwapOutlined />}
                            loading={loading}
                            onClick={() => void handleCompare()}
                        >
                            Đối chiếu &amp; Chấm Verdict
                        </Button>
                    </Col>
                </Row>

                {comparison && (
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        <Space wrap>
                            <Tag color="blue">Δ Stress: {comparison.operational_deltas.delta_stress >= 0 ? "+" : ""}{comparison.operational_deltas.delta_stress}</Tag>
                            <Tag color="volcano">Δ Lỗi Web: {comparison.operational_deltas.delta_web_errors >= 0 ? "+" : ""}{comparison.operational_deltas.delta_web_errors}</Tag>
                            <Tag color="purple">Δ Phiếu CSKH: {comparison.operational_deltas.delta_support_tickets >= 0 ? "+" : ""}{comparison.operational_deltas.delta_support_tickets}</Tag>
                            <Tag color="cyan">Δ Whisper: {comparison.operational_deltas.delta_whispers >= 0 ? "+" : ""}{comparison.operational_deltas.delta_whispers}</Tag>
                            {comparison.operational_deltas.delta_distortion_score !== null && (
                                <Tag color={comparison.operational_deltas.delta_distortion_score <= 0 ? "green" : "red"}>
                                    Δ Điểm Méo Mó: {comparison.operational_deltas.delta_distortion_score >= 0 ? "+" : ""}
                                    {comparison.operational_deltas.delta_distortion_score}
                                </Tag>
                            )}
                        </Space>
                        <PreReleaseVerdictAndRubricBlock
                            verdict={comparison.pre_release_verdict}
                            rubric={comparison.output_quality_rubric}
                            dashboardComparisons={comparison.dashboard_ab_comparisons}
                        />
                    </Space>
                )}
            </Space>
        </Card>
    );
};
