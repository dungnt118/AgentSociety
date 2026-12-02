import {
    BarChartOutlined,
    CheckCircleOutlined,
    ClockCircleOutlined,
    CommentOutlined,
    ExportOutlined,
    EyeOutlined,
    RocketOutlined,
    SafetyCertificateOutlined,
    SearchOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Row,
    Segmented,
    Space,
    Spin,
    Table,
    Tag,
    Typography,
} from "antd";
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import {
    G3AblationRow,
    HumanityCharterScorecard,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text, Title, Paragraph } = Typography;

interface HumanityCharterScorecardPanelProps {
    projectId: string;
    refreshSignal?: number;
}

const GATE_LABELS: Array<{ key: string; title: string; subtitle: string }> = [
    { key: "G0", title: "G0 · Đường cơ sở", subtitle: "Khóa thước đo" },
    { key: "G1", title: "G1 · Bản sắc 3 lớp", subtitle: "Đa dạng & Bất đối xứng" },
    { key: "G2", title: "G2 · Trí nhớ 3 chiều", subtitle: "Học từ CSKH & Phản tư" },
    { key: "G3", title: "G3 · Thước đo Khoa học", subtitle: "8 Méo mó & Nói–Làm" },
    { key: "G4", title: "G4 · GPU Hành vi & Thật", subtitle: "Hiệu chỉnh người thật" },
];

function renderGateStatusTag(status: string) {
    switch (status) {
        case "PASSED":
            return (
                <Tag color="success" icon={<CheckCircleOutlined />}>
                    ĐẠT CỔNG
                </Tag>
            );
        case "NEEDS_TUNING":
            return (
                <Tag color="warning" icon={<WarningOutlined />}>
                    CẦN TINH CHỈNH
                </Tag>
            );
        case "PENDING":
            return (
                <Tag color="processing" icon={<ClockCircleOutlined />}>
                    CHỜ CHẠY KIỂM CHỨNG
                </Tag>
            );
        default:
            return <Tag color="default">CHẶNG TIẾP THEO</Tag>;
    }
}

export const HumanityCharterScorecardPanel: React.FC<HumanityCharterScorecardPanelProps> = ({
    projectId,
    refreshSignal = 0,
}) => {
    const navigate = useNavigate();
    const [loading, setLoading] = useState(true);
    const [scorecard, setScorecard] = useState<HumanityCharterScorecard | null>(null);
    const [errorMsg, setErrorMsg] = useState<string | null>(null);
    const [activeGateView, setActiveGateView] = useState<"G1" | "G2" | "G3" | "G4" | null>(null);

    useEffect(() => {
        let active = true;
        async function fetchScorecard() {
            setLoading(true);
            setErrorMsg(null);
            try {
                const res = await urbanSimApi.getHumanityCharterScorecard(projectId);
                if (active) setScorecard(res);
            } catch (err) {
                if (active) {
                    setErrorMsg(
                        err instanceof Error ? err.message : "Không tải được Bảng điểm Hiến pháp"
                    );
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void fetchScorecard();
        return () => {
            active = false;
        };
    }, [projectId, refreshSignal]);

    const g3Status = scorecard?.gates?.G3?.status;
    const g4Status = scorecard?.gates?.G4?.status;
    const resolvedGateView: "G1" | "G2" | "G3" | "G4" =
        activeGateView ??
        (g4Status === "PASSED" || g4Status === "NEEDS_TUNING"
            ? "G4"
            : g3Status === "PASSED" || g3Status === "NEEDS_TUNING"
              ? "G3"
              : scorecard?.gates?.G2?.status === "PASSED"
                ? "G2"
                : "G1");
    const activeComparisons =
        resolvedGateView === "G4"
            ? scorecard?.g4_comparisons || []
            : resolvedGateView === "G3"
              ? scorecard?.g3_comparisons || []
              : resolvedGateView === "G2"
                ? scorecard?.g2_comparisons || []
                : scorecard?.comparisons || [];
    const targetDemoRunId =
        resolvedGateView === "G4" && scorecard?.g4_demo_run_id
            ? scorecard.g4_demo_run_id
            : resolvedGateView === "G3" && scorecard?.g3_demo_run_id
              ? scorecard.g3_demo_run_id
              : resolvedGateView === "G2" && scorecard?.g2_demo_run_id
                ? scorecard.g2_demo_run_id
                : scorecard?.demo_run_id || null;
    const targetDemoRunNum =
        resolvedGateView === "G4" && scorecard?.g4_demo_run_id
            ? scorecard.g4_demo_run_number
            : resolvedGateView === "G3" && scorecard?.g3_demo_run_id
              ? scorecard.g3_demo_run_number
              : resolvedGateView === "G2" && scorecard?.g2_demo_run_id
                ? scorecard.g2_demo_run_number
                : scorecard?.demo_run_number;

    return (
        <Card
            size="small"
            style={{
                marginBottom: 16,
                borderColor: "#d3adf7",
                background: "linear-gradient(180deg, #faf5ff 0%, #ffffff 100%)",
            }}
            title={
                <Space wrap>
                    <RocketOutlined style={{ color: "#722ed1" }} />
                    <span>
                        Bảng Điểm Hiến Pháp Tính Con Người ({scorecard?.charter_version || "V1.1"} ·{" "}
                        {resolvedGateView === "G4"
                            ? "G4 · CPU/GPU & Đối chứng Thật"
                            : resolvedGateView === "G3"
                              ? "Kiểm toán & Cắt bỏ G3"
                              : resolvedGateView === "G2"
                                ? "Đối chiếu G1 ↔ G2"
                                : "Đối chiếu G0 ↔ G1"}
                        )
                    </span>
                    <Tag color={scorecard?.calibration_label === "CALIBRATED_EMPIRICAL" ? "green" : "orange"}>
                        {scorecard?.calibration_label === "CALIBRATED_EMPIRICAL"
                            ? "ĐÃ HIỆU CHỈNH NGƯỜI THẬT"
                            : "KHÁM PHÁ — CHƯA HIỆU CHỈNH NGƯỜI THẬT"}
                    </Tag>
                </Space>
            }
            extra={
                <Space wrap size={8}>
                    <Segmented
                        size="small"
                        value={resolvedGateView}
                        onChange={(v) => setActiveGateView(v as "G1" | "G2" | "G3" | "G4")}
                        options={[
                            { label: "Đối chiếu G0 ↔ G1", value: "G1" },
                            { label: "Đối chiếu G1 ↔ G2", value: "G2" },
                            { label: "Kiểm toán & Cắt bỏ G3", value: "G3" },
                            { label: "G4 · CPU/GPU & Đối chứng Thật", value: "G4" },
                        ]}
                    />
                    {targetDemoRunId ? (
                        <Button
                            type="primary"
                            size="small"
                            icon={<EyeOutlined />}
                            onClick={() =>
                                navigate(
                                    resolvedGateView === "G3" || resolvedGateView === "G4"
                                        ? `/urban-sim/${projectId}/runs/${targetDemoRunId}?tab=scientific_audit`
                                        : `/urban-sim/${projectId}/runs/${targetDemoRunId}`
                                )
                            }
                        >
                            {resolvedGateView === "G4"
                                ? "Mở phiên Dual-Model G4"
                                : resolvedGateView === "G3"
                                  ? "Mở phiên Nói–Làm G3"
                                  : `Mở phiên chạy ${resolvedGateView}`}
                            {targetDemoRunNum ? ` (#${targetDemoRunNum})` : ""}
                        </Button>
                    ) : null}
                    {resolvedGateView === "G3" && scorecard?.g3_demo_batch_id ? (
                        <Button
                            size="small"
                            icon={<BarChartOutlined />}
                            onClick={() =>
                                navigate(
                                    `/urban-sim/${projectId}/experiments?batchId=${encodeURIComponent(
                                        scorecard.g3_demo_batch_id || ""
                                    )}`
                                )
                            }
                        >
                            Mở Batch Hội tụ/Phân kỳ
                        </Button>
                    ) : null}
                    {resolvedGateView === "G3" && (g3Status === "PASSED" || g3Status === "NEEDS_TUNING") ? (
                        <Button
                            size="small"
                            icon={<ExportOutlined />}
                            onClick={() =>
                                window.open(
                                    urbanSimApi.getG3ReportHtmlUrl(projectId),
                                    "_blank",
                                    "noopener,noreferrer"
                                )
                            }
                        >
                            Xem báo cáo G3 (HTML)
                        </Button>
                    ) : null}
                    {resolvedGateView === "G4" && (g4Status === "PASSED" || g4Status === "NEEDS_TUNING") ? (
                        <Button
                            size="small"
                            icon={<ExportOutlined />}
                            onClick={() =>
                                window.open(
                                    urbanSimApi.getG4ReportHtmlUrl(projectId),
                                    "_blank",
                                    "noopener,noreferrer"
                                )
                            }
                        >
                            Xem Chứng thư Hiến pháp G4 (HTML)
                        </Button>
                    ) : null}
                </Space>
            }
        >
            {loading ? (
                <div style={{ padding: 24, textAlign: "center" }}>
                    <Spin />
                </div>
            ) : errorMsg ? (
                <Alert type="warning" showIcon message={errorMsg} />
            ) : !scorecard ? (
                <Empty description="Chưa có dữ liệu bảng điểm Hiến pháp." />
            ) : (
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Row gutter={[8, 8]}>
                        {GATE_LABELS.map((g) => {
                            const gInfo = scorecard.gates[g.key] || { status: "UPCOMING" };
                            return (
                                <Col xs={24} sm={12} md={8} lg={4} xl={4} key={g.key} style={{ flex: "1 1 18%" }}>
                                    <Card
                                        size="small"
                                        styles={{ body: { padding: "10px 12px" } }}
                                        style={{
                                            height: "100%",
                                            borderColor:
                                                gInfo.status === "PASSED"
                                                    ? "#b7eb8f"
                                                    : gInfo.status === "PENDING"
                                                      ? "#91caff"
                                                      : "#e2e8f0",
                                            background: "#ffffff",
                                        }}
                                    >
                                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                            <Text strong style={{ fontSize: 13 }}>
                                                {g.title}
                                            </Text>
                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                {g.subtitle}
                                            </Text>
                                            <div>{renderGateStatusTag(gInfo.status)}</div>
                                            {typeof gInfo.spent_usd === "number" && gInfo.spent_usd > 0 && (
                                                <Text type="secondary" style={{ fontSize: 11 }}>
                                                    Chi phí thực tế: ${gInfo.spent_usd.toFixed(2)}
                                                    {gInfo.max_budget_usd ? ` / $${gInfo.max_budget_usd.toFixed(2)}` : ""}
                                                </Text>
                                            )}
                                        </Space>
                                    </Card>
                                </Col>
                            );
                        })}
                    </Row>

                    <Row gutter={[12, 12]}>
                        {activeComparisons.map((cmp) => (
                            <Col xs={24} md={12} key={cmp.key}>
                                <Card
                                    size="small"
                                    style={{ height: "100%", background: "#ffffff" }}
                                    title={
                                        <Space style={{ width: "100%", justifyContent: "space-between" }}>
                                            <Text strong>{cmp.title}</Text>
                                            {cmp.passed === true ? (
                                                <Tag color="success">ĐẠT</Tag>
                                            ) : cmp.passed === false ? (
                                                <Tag color="error">CHƯA ĐẠT</Tag>
                                            ) : (
                                                <Tag color="default">CHỜ KIỂM CHỨNG</Tag>
                                            )}
                                        </Space>
                                    }
                                >
                                    <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                        <div
                                            style={{
                                                padding: "6px 10px",
                                                borderRadius: 6,
                                                background: "#f8fafc",
                                                border: "1px solid #e2e8f0",
                                            }}
                                        >
                                            <Text type="secondary" style={{ fontSize: 11, display: "block" }}>
                                                {resolvedGateView === "G4"
                                                    ? "TRƯỚC G4 (SINGLE-MODEL G3):"
                                                    : resolvedGateView === "G3"
                                                      ? "TRƯỚC G3:"
                                                      : resolvedGateView === "G2"
                                                        ? "TRƯỚC (G0/G1):"
                                                        : "TRƯỚC (Mốc G0):"}
                                            </Text>
                                            <Text style={{ fontSize: 12 }}>{cmp.before_label}</Text>
                                        </div>
                                        <div
                                            style={{
                                                padding: "6px 10px",
                                                borderRadius: 6,
                                                background: cmp.passed === true ? "#f6ffed" : "#fffbe6",
                                                border: `1px solid ${cmp.passed === true ? "#b7eb8f" : "#ffe58f"}`,
                                            }}
                                        >
                                            <Text type="secondary" style={{ fontSize: 11, display: "block" }}>
                                                {resolvedGateView === "G4"
                                                    ? "SAU (G4 DUAL-MODEL & THẬT):"
                                                    : resolvedGateView === "G3"
                                                      ? "SAU (Giai đoạn 3):"
                                                      : resolvedGateView === "G2"
                                                        ? "SAU (Giai đoạn 2):"
                                                        : "SAU (Giai đoạn 1):"}
                                            </Text>
                                            <Text strong style={{ fontSize: 12 }}>
                                                {cmp.after_label}
                                            </Text>
                                        </div>
                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                            {cmp.target_label_vi}
                                        </Text>
                                        <Paragraph style={{ fontSize: 12, marginBottom: 0 }}>
                                            {cmp.summary_vi}
                                        </Paragraph>
                                    </Space>
                                </Card>
                            </Col>
                        ))}
                    </Row>

                    {resolvedGateView === "G4" && (scorecard.g4_holdout_domains || []).length > 0 && (
                        <Card
                            size="small"
                            style={{ background: "#ffffff" }}
                            title={
                                <Space>
                                    <SafetyCertificateOutlined style={{ color: "#722ed1" }} />
                                    <span>Đối chứng Single-Model (G3) ↔ Dual-Model (G4) trên Tập Holdout & Whisper 0-Byte</span>
                                </Space>
                            }
                        >
                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                <Table<Record<string, unknown>>
                                    size="small"
                                    rowKey={(r) => String(r.domain_key || r.pack_id || Math.random())}
                                    pagination={false}
                                    scroll={{ x: 760 }}
                                    dataSource={scorecard.g4_holdout_domains || []}
                                    columns={[
                                        {
                                            title: "Miền / Bộ Kiểm Định",
                                            key: "title",
                                            render: (_, r) => (
                                                <div>
                                                    <Text strong style={{ fontSize: 12 }}>
                                                        {String(r.title_vi || r.domain_key || "")}
                                                    </Text>
                                                    <div style={{ fontSize: 11, color: "#64748b" }}>
                                                        {String(r.domain_type || "")} · Trần người thật:{" "}
                                                        {Number(r.human_ceiling ?? 0.85) * 100}%
                                                    </div>
                                                </div>
                                            ),
                                        },
                                        {
                                            title: "Single-Model (G3)",
                                            key: "g3",
                                            width: 150,
                                            render: (_, r) => (
                                                <Tag color="orange">
                                                    TVD={Number(r.g3_holdout_tvd ?? 0).toFixed(3)}
                                                </Tag>
                                            ),
                                        },
                                        {
                                            title: "Dual-Model (G4)",
                                            key: "g4",
                                            width: 150,
                                            render: (_, r) => (
                                                <Tag color={r.promoted ? "green" : "blue"}>
                                                    TVD={Number(r.g4_holdout_tvd ?? 0).toFixed(3)}
                                                </Tag>
                                            ),
                                        },
                                        {
                                            title: "Khớp Trần Con Người",
                                            key: "ceil",
                                            width: 145,
                                            render: (_, r) => (
                                                <Text strong style={{ fontSize: 12 }}>
                                                    {(Number(r.normalized_accuracy_vs_ceiling ?? 0) * 100).toFixed(1)}%
                                                </Text>
                                            ),
                                        },
                                        {
                                            title: "Nhãn Cổng Thực Nghiệm",
                                            key: "lbl",
                                            width: 190,
                                            render: (_, r) =>
                                                r.promoted ? (
                                                    <Tag color="success">CALIBRATED_EMPIRICAL</Tag>
                                                ) : (
                                                    <Tag color="warning">UNVERIFIED_EXPLORATORY</Tag>
                                                ),
                                        },
                                    ]}
                                />
                                {(scorecard.g4_amendments || []).length > 0 && (
                                    <Alert
                                        type="warning"
                                        showIcon
                                        message="Ghi nhận Tu chính án Hiến pháp Minh bạch (Constitutional Amendment Log)"
                                        description={(scorecard.g4_amendments || [])
                                            .map((a) => `${String(a.id || "")}: ${String(a.reason_vi || "")}`)
                                            .join(" · ")}
                                    />
                                )}
                            </Space>
                        </Card>
                    )}

                    {resolvedGateView === "G3" && ((scorecard.h3_ablation_rows || scorecard.g3_ablation_rows || []).length > 0) && (
                        <Card
                            size="small"
                            style={{ background: "#ffffff" }}
                            title={
                                <Space>
                                    <SafetyCertificateOutlined style={{ color: "#722ed1" }} />
                                    <span>Bảng Cắt Bỏ Khoa Học 2 Tầng (Manipulation Check ↔ Downstream Outcome · INV-H04)</span>
                                </Space>
                            }
                        >
                            <Table<G3AblationRow>
                                size="small"
                                rowKey="variant_key"
                                pagination={false}
                                scroll={{ x: 880 }}
                                dataSource={
                                    (scorecard.h3_ablation_rows && scorecard.h3_ablation_rows.length > 0)
                                        ? scorecard.h3_ablation_rows
                                        : (scorecard.g3_ablation_rows || [])
                                }
                                columns={[
                                    {
                                        title: "Trụ cột G1/G2",
                                        key: "pillar",
                                        render: (_, r) => (
                                            <div>
                                                <Text strong style={{ fontSize: 12 }}>
                                                    {r.pillar_name_vi}
                                                </Text>
                                                <div style={{ fontSize: 11, color: "#64748b" }}>
                                                    {r.downstream_label_vi || r.metric_label_vi || r.primary_metric}
                                                </div>
                                            </div>
                                        ),
                                    },
                                    {
                                        title: "Kiểm chứng Công tắc (Manipulation Check)",
                                        key: "manip",
                                        width: 210,
                                        render: (_, r) => {
                                            if (!r.manipulation_check) {
                                                return <Text type="secondary" style={{ fontSize: 11 }}>Bản G3 1 tầng</Text>;
                                            }
                                            const mPassed = Boolean(
                                                r.manipulation_check_passed ??
                                                    r.manipulation_check.passed ??
                                                    r.manipulation_check.statistically_significant
                                            );
                                            const mPval = Number(
                                                r.manipulation_check.primary_p_value ??
                                                    r.manipulation_check.p_value ??
                                                    1.0
                                            );
                                            return (
                                                <div>
                                                    <Tag color={mPassed ? "blue" : "default"}>
                                                        {r.manipulation_check.full_mean.toFixed(2)} → {r.manipulation_check.ablated_mean.toFixed(2)} (p={mPval.toFixed(3)})
                                                    </Tag>
                                                    <div style={{ fontSize: 11, color: "#64748b" }}>
                                                        {r.manipulation_check_label_vi ||
                                                            r.manipulation_check.metric_name ||
                                                            r.manipulation_check.metric ||
                                                            ""}
                                                    </div>
                                                </div>
                                            );
                                        },
                                    },
                                    {
                                        title: "Đầy đủ (Full) ↔ Tháo rời",
                                        key: "full_abl",
                                        width: 190,
                                        render: (_, r) => (
                                            <Space size={4} wrap>
                                                <Tag color="green">{r.full_label || r.full_mean.toFixed(3)}</Tag>
                                                <Tag color="orange">{r.ablated_label || r.ablated_mean.toFixed(3)}</Tag>
                                            </Space>
                                        ),
                                    },
                                    {
                                        title: "Tác động Hành vi Đầu ra",
                                        key: "eff",
                                        width: 165,
                                        render: (_, r) => (
                                            <div>
                                                <Text style={{ fontSize: 12 }}>
                                                    d={r.cohens_d.toFixed(2)} · δ={r.cliffs_delta.toFixed(2)}
                                                </Text>
                                                <div style={{ fontSize: 11, color: "#64748b" }}>
                                                    p={r.primary_p_value.toFixed(4)}
                                                </div>
                                            </div>
                                        ),
                                    },
                                    {
                                        title: "Kết luận (Không tráo)",
                                        key: "verdict",
                                        width: 190,
                                        render: (_, r) =>
                                            r.inv_h04_verdict === "PASS_SIGNIFICANT" ? (
                                                <Tag color="success">Đóng góp thật (p &lt; 0,05)</Tag>
                                            ) : r.tautology_guard_enforced ? (
                                                <Tag color="warning">Công tắc OK · Đầu ra chưa p&lt;0,05</Tag>
                                            ) : (
                                                <Tag color="warning">{r.inv_h04_verdict}</Tag>
                                            ),
                                    },
                                ]}
                            />
                        </Card>
                    )}

                    {resolvedGateView === "G3" && (scorecard.h3_behavioral_domains || []).length > 0 && (
                        <Card
                            size="small"
                            style={{ background: "#ffffff" }}
                            title={
                                <Space>
                                    <SafetyCertificateOutlined style={{ color: "#16a34a" }} />
                                    <span>Wave H3 — Giải trừ Thiên lệch Lý trí Tuyệt đối (4 Miền Holdout)</span>
                                </Space>
                            }
                        >
                            <Table<Record<string, unknown>>
                                size="small"
                                rowKey={(r) => String(r.domain_id || r.domain_name_vi || Math.random())}
                                pagination={false}
                                scroll={{ x: 760 }}
                                dataSource={scorecard.h3_behavioral_domains || []}
                                columns={[
                                    {
                                        title: "Miền kiểm chứng (Holdout)",
                                        key: "dom",
                                        render: (_, r) => (
                                            <div>
                                                <Text strong style={{ fontSize: 12 }}>{String(r.domain_name_vi || r.domain_id || "")}</Text>
                                                <div style={{ fontSize: 11, color: "#64748b" }}>{String(r.description_vi || "")}</div>
                                            </div>
                                        ),
                                    },
                                    {
                                        title: "Mức máy móc / Nash (%)",
                                        key: "nash",
                                        width: 170,
                                        render: (_, r) => {
                                            const nash = typeof r.nash_selfish_rate_pct === "number" ? r.nash_selfish_rate_pct : null;
                                            return nash !== null ? (
                                                <Tag color={nash <= 35 ? "green" : "orange"}>{nash.toFixed(1)}%</Tag>
                                            ) : (
                                                <Text type="secondary">-</Text>
                                            );
                                        },
                                    },
                                    {
                                        title: "Tỷ lệ Hợp tác / Từ chối / Công bằng",
                                        key: "main",
                                        width: 190,
                                        render: (_, r) => <Tag color="blue">{String(r.headline_metric_vi || "")}</Tag>,
                                    },
                                    {
                                        title: "Trạng thái Wave H3",
                                        key: "pass",
                                        width: 140,
                                        render: (_, r) =>
                                            r.passed ? (
                                                <Tag color="success">ĐẠT CHUẨN H3</Tag>
                                            ) : (
                                                <Tag color="warning">CẦN TINH CHỈNH</Tag>
                                            ),
                                    },
                                ]}
                            />
                        </Card>
                    )}

                    {resolvedGateView === "G2" && (scorecard.g2_query_examples || []).length > 0 && (
                        <Card
                            size="small"
                            style={{ background: "#ffffff" }}
                            title={
                                <Space>
                                    <SearchOutlined style={{ color: "#722ed1" }} />
                                    <span>Ví dụ Hỏi Thử Ký Ức Đồng Nghĩa (Trước G0 ↔ Sau G2)</span>
                                </Space>
                            }
                        >
                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                {(scorecard.g2_query_examples || []).map((ex) => (
                                    <Card key={ex.query_id} size="small" style={{ background: "#f8fafc" }}>
                                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                            <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                <Text strong style={{ fontSize: 12 }}>
                                                    Câu hỏi diễn đạt tự nhiên: “{ex.query_text}”
                                                </Text>
                                                <Space size={4}>
                                                    <Tag color={ex.g0_hit ? "success" : "error"}>
                                                        G0 Tìm chữ cũ: {ex.g0_hit ? "TRÚNG" : "TRƯỢT (0%)"}
                                                    </Tag>
                                                    <Tag color={ex.g2_hit ? "success" : "warning"}>
                                                        G2 Trí nhớ 3D:{" "}
                                                        {ex.g2_hit
                                                            ? `TRÚNG (#${ex.g2_rank || 1})`
                                                            : "CHƯA TRÚNG"}
                                                    </Tag>
                                                </Space>
                                            </Space>
                                            <Text type="secondary" style={{ fontSize: 12 }}>
                                                Ký ức đúng tìm được: “{ex.expected_memory_text}”
                                            </Text>
                                        </Space>
                                    </Card>
                                ))}
                            </Space>
                        </Card>
                    )}

                    {resolvedGateView === "G1" && (scorecard.voice_samples || []).length > 0 && (
                        <Card
                            size="small"
                            style={{ background: "#ffffff" }}
                            title={
                                <Space>
                                    <CommentOutlined style={{ color: "#722ed1" }} />
                                    <span>Đọc thử giọng nói thật giữa các nhân vật (Trước G0 ↔ Sau G1)</span>
                                </Space>
                            }
                        >
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                {scorecard.voice_samples.map((vs, idx) => (
                                    <div key={idx}>
                                        <Title level={5} style={{ fontSize: 13, margin: "0 0 8px 0" }}>
                                            Tình huống: {vs.scenario_title}
                                        </Title>
                                        {vs.g0_excerpt && (
                                            <Alert
                                                type="info"
                                                showIcon
                                                style={{ marginBottom: 8 }}
                                                message="Mẫu G0 trước đây (khuôn mẫu lặp lại)"
                                                description={vs.g0_excerpt}
                                            />
                                        )}
                                        <Row gutter={[10, 10]}>
                                            {vs.samples.map((sp) => (
                                                <Col xs={24} md={8} key={sp.agent_id}>
                                                    <Card
                                                        size="small"
                                                        style={{ height: "100%", background: "#f8fafc" }}
                                                    >
                                                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                                            <Space wrap size={4}>
                                                                <Text strong style={{ fontSize: 12 }}>
                                                                    {sp.full_name}
                                                                </Text>
                                                                {sp.archetype_label && (
                                                                    <Tag color="purple" style={{ fontSize: 10 }}>
                                                                        {sp.archetype_label}
                                                                    </Tag>
                                                                )}
                                                            </Space>
                                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                                {sp.role_label}
                                                            </Text>
                                                            <Paragraph
                                                                style={{
                                                                    fontSize: 12,
                                                                    marginBottom: 0,
                                                                    fontStyle: "italic",
                                                                    color: "#1e293b",
                                                                }}
                                                            >
                                                                “{sp.response_text}”
                                                            </Paragraph>
                                                        </Space>
                                                    </Card>
                                                </Col>
                                            ))}
                                        </Row>
                                    </div>
                                ))}
                            </Space>
                        </Card>
                    )}
                </Space>
            )}
        </Card>
    );
};
