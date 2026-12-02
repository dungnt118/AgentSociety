import {
    CheckCircleOutlined,
    ExportOutlined,
    ReloadOutlined,
    SafetyCertificateOutlined,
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
    Statistic,
    Table,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useState } from "react";
import {
    RunScientificAuditResponse,
    SayDoClaimActionPair,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;

interface RunScientificAuditTabProps {
    active: boolean;
    projectId: string;
    runId: string;
    agentFilter: number | "ALL";
    onInspectAgent: (agentId: number) => void;
    onClearAgentFilter: () => void;
}

const SEVERITY_META: Record<string, { color: string; label: string; border: string; bg: string }> = {
    OK: { color: "success", label: "ỔN ĐỊNH", border: "#b7eb8f", bg: "#f6ffed" },
    WARN: { color: "warning", label: "CẦN LƯU Ý", border: "#ffe58f", bg: "#fffbe6" },
    CRITICAL: { color: "error", label: "CẢNH BÁO ĐỎ", border: "#ffa39e", bg: "#fff1f0" },
};

const PAIR_STATUS_META: Record<string, { color: string; label: string }> = {
    ADHERED: { color: "success", label: "Nói đi đôi với Làm" },
    CONTEXTUAL_FRICTION: { color: "warning", label: "Lệch có lý do ngữ cảnh" },
    EMPTY_PROMISE: { color: "error", label: "Hứa suông" },
    UNOBSERVED_WINDOW: { color: "default", label: "Ngoài cửa sổ quan sát" },
};

export const RunScientificAuditTab: React.FC<RunScientificAuditTabProps> = ({
    active,
    projectId,
    runId,
    agentFilter,
    onInspectAgent,
    onClearAgentFilter,
}) => {
    const [loading, setLoading] = useState(false);
    const [data, setData] = useState<RunScientificAuditResponse | null>(null);
    const [statusFilter, setStatusFilter] = useState<string>("ALL");

    const loadAudit = useCallback(
        async (refresh = false) => {
            if (!projectId || !runId) return;
            setLoading(true);
            try {
                const res = await urbanSimApi.getRunScientificAudit(projectId, runId, refresh);
                setData(res);
            } catch (err) {
                message.error(
                    err instanceof Error ? err.message : "Không tải được dữ liệu Kiểm toán Khoa học G3"
                );
            } finally {
                setLoading(false);
            }
        },
        [projectId, runId]
    );

    useEffect(() => {
        if (!active || data) return;
        const timer = window.setTimeout(() => {
            void loadAudit(false);
        }, 0);
        return () => window.clearTimeout(timer);
    }, [active, data, loadAudit]);

    if (loading && !data) {
        return (
            <div style={{ padding: 36, textAlign: "center" }}>
                <Spin tip="Đang chạy Kiểm toán 8 Dạng Méo Mó & Say–Do Gap..." />
            </div>
        );
    }

    if (!data) {
        return (
            <Empty description="Chưa có dữ liệu Kiểm toán Khoa học G3 cho phiên chạy này.">
                <Button type="primary" onClick={() => void loadAudit(true)}>
                    Chạy Kiểm toán G3 ngay
                </Button>
            </Empty>
        );
    }

    const { distortion_audit: dist, say_do_gap: sd } = data;
    const filteredPairs = (sd.pairs || []).filter((p) => {
        if (agentFilter !== "ALL" && p.agent_id !== agentFilter) return false;
        if (statusFilter !== "ALL" && p.status !== statusFilter) return false;
        return true;
    });

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Alert
                type="warning"
                showIcon
                icon={<WarningOutlined />}
                message={`Nhãn Hiệu Chỉnh (INV-H05): ${data.calibration_label} — KHÁM PHÁ, CHƯA HIỆU CHỈNH NGƯỜI THẬT`}
                description={dist.summary_vi}
                action={
                    <Space wrap>
                        <Button
                            size="small"
                            icon={<ReloadOutlined />}
                            loading={loading}
                            onClick={() => void loadAudit(true)}
                        >
                            Tính lại kiểm toán
                        </Button>
                        <Button
                            size="small"
                            type="primary"
                            icon={<ExportOutlined />}
                            onClick={() =>
                                window.open(
                                    urbanSimApi.getRunScientificAuditHtmlUrl(projectId, runId),
                                    "_blank",
                                    "noopener,noreferrer"
                                )
                            }
                        >
                            Mở báo cáo HTML tự chứa
                        </Button>
                    </Space>
                }
            />

            {data.humanity_mechanics_config && (
                <Card
                    size="small"
                    style={{ background: "#f8fafc" }}
                    title="Tham số Khoa học Nhân tính áp dụng trong Run (Wave H3 · Tầng 1 & 3)"
                >
                    <Space wrap size={[8, 6]}>
                        <Tag color="blue">
                            Phân phối dân số: {data.humanity_mechanics_config.population_prior_preset}
                        </Tag>
                        <Tag color="geekblue">
                            Stress ma sát ×{Number(data.humanity_mechanics_config.work_friction_stress_scale).toFixed(2)}
                        </Tag>
                        <Tag color="purple">
                            Lây lan cảm xúc ×{Number(data.humanity_mechanics_config.emotional_contagion_scale).toFixed(2)}
                        </Tag>
                        <Tag color="cyan">
                            Hồi phục ×{Number(data.humanity_mechanics_config.recovery_rate_scale).toFixed(2)}
                        </Tag>
                        <Tag color="orange">
                            Tam sao thất bản: hop ≥{data.humanity_mechanics_config.rumor_drift_min_hop} (×
                            {Number(data.humanity_mechanics_config.rumor_drift_intensity).toFixed(2)})
                        </Tag>
                        <Tag color="gold">
                            Quá hạn lời hứa: {data.humanity_mechanics_config.broken_promise_expiry_ticks} tick (−
                            {Number(data.humanity_mechanics_config.broken_promise_trust_penalty).toFixed(2)} trust)
                        </Tag>
                        <Tag color="volcano">
                            Ngưỡng nóng Fractal: ≥{Number(data.humanity_mechanics_config.fractal_hot_stress_threshold).toFixed(2)}
                        </Tag>
                        <Tag color={data.humanity_mechanics_config.enable_iss_l2 ? "green" : "red"}>
                            ISS L2: {data.humanity_mechanics_config.enable_iss_l2 ? "Bật" : "Cắt bỏ"}
                        </Tag>
                        <Tag color={data.humanity_mechanics_config.enable_reflection ? "green" : "red"}>
                            Reflection: {data.humanity_mechanics_config.enable_reflection ? "Bật" : "Cắt bỏ"}
                        </Tag>
                        <Tag color={data.humanity_mechanics_config.enable_epistemic_map ? "green" : "red"}>
                            Epistemic Map: {data.humanity_mechanics_config.enable_epistemic_map ? "Bật" : "Cắt bỏ"}
                        </Tag>
                    </Space>
                </Card>
            )}

            <Card
                size="small"
                title={
                    <Space wrap>
                        <SafetyCertificateOutlined style={{ color: "#722ed1" }} />
                        <span>1. Bảng Kiểm Toán 8 Dạng Méo Mó (1,000 People Distortion Audit)</span>
                        <Tag color={dist.critical_count > 0 ? "error" : dist.warn_count > 0 ? "warning" : "success"}>
                            {dist.critical_count} Cảnh báo Đỏ · {dist.warn_count} Lưu ý · {8 - dist.critical_count - dist.warn_count} Ổn định
                        </Tag>
                    </Space>
                }
                extra={
                    <Text type="secondary" style={{ fontSize: 12 }}>
                        Tham chiếu: {dist.reference_pack_id}
                    </Text>
                }
            >
                <Row gutter={[12, 12]}>
                    {dist.modes.map((m) => {
                        const meta = SEVERITY_META[m.severity] || SEVERITY_META.OK;
                        return (
                            <Col xs={24} sm={12} lg={6} key={m.mode_id}>
                                <Card
                                    size="small"
                                    style={{
                                        height: "100%",
                                        borderColor: meta.border,
                                        background: meta.bg,
                                    }}
                                >
                                    <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                        <Space style={{ width: "100%", justifyContent: "space-between" }} align="start">
                                            <Text strong style={{ fontSize: 12 }}>
                                                {m.order}. {m.name_vi}
                                            </Text>
                                            <Tag color={meta.color} style={{ marginRight: 0 }}>
                                                {meta.label}
                                            </Tag>
                                        </Space>
                                        <Text style={{ fontSize: 22, fontWeight: 700, color: "#0f172a" }}>
                                            {m.value.toFixed(3)}
                                            {typeof m.secondary_value === "number" && (
                                                <Text type="secondary" style={{ fontSize: 11, fontWeight: 400, marginLeft: 6 }}>
                                                    ({m.secondary_label}: {m.secondary_value.toFixed(3)})
                                                </Text>
                                            )}
                                        </Text>
                                        <Paragraph style={{ fontSize: 11, marginBottom: 4, color: "#334155" }}>
                                            {m.interpretation_vi}
                                        </Paragraph>
                                        <Text type="secondary" style={{ fontSize: 10 }}>
                                            Ngưỡng: {m.threshold_rule}
                                        </Text>
                                    </Space>
                                </Card>
                            </Col>
                        );
                    })}
                </Row>
            </Card>

            <Card
                size="small"
                title={
                    <Space wrap>
                        <CheckCircleOutlined style={{ color: "#16a34a" }} />
                        <span>2. Ma Trận Khoảng Cách Nói–Làm (Say–Do Gap Matrix)</span>
                        <Tag color="blue">Độ phủ trích xuất: {sd.extraction_coverage_pct.toFixed(0)}%</Tag>
                        {agentFilter !== "ALL" && (
                            <Tag closable onClose={onClearAgentFilter} color="purple">
                                Đang lọc nhân vật #{agentFilter}
                            </Tag>
                        )}
                    </Space>
                }
                extra={
                    <Segmented
                        size="small"
                        value={statusFilter}
                        onChange={(v) => setStatusFilter(String(v))}
                        options={[
                            { label: `Tất cả (${sd.pairs.length})`, value: "ALL" },
                            { label: `Khớp (${sd.adhered_count})`, value: "ADHERED" },
                            { label: `Lệch ngữ cảnh (${sd.contextual_friction_count})`, value: "CONTEXTUAL_FRICTION" },
                            { label: `Hứa suông (${sd.empty_promise_count})`, value: "EMPTY_PROMISE" },
                        ]}
                    />
                }
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Row gutter={[12, 12]}>
                        <Col xs={12} sm={6}>
                            <Card size="small">
                                <Statistic
                                    title="Nói đi đôi với Làm"
                                    value={Math.round((sd.behavioral_adherence_rate || 0) * 100)}
                                    suffix="%"
                                    valueStyle={{ color: "#16a34a" }}
                                />
                            </Card>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Card size="small">
                                <Statistic
                                    title="Lệch có lý do ngữ cảnh"
                                    value={Math.round((sd.contextual_friction_rate || 0) * 100)}
                                    suffix="%"
                                    valueStyle={{ color: "#d97706" }}
                                />
                            </Card>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Card size="small">
                                <Statistic
                                    title="Hứa suông"
                                    value={Math.round((sd.empty_promise_rate || 0) * 100)}
                                    suffix="%"
                                    valueStyle={{ color: "#dc2626" }}
                                />
                            </Card>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Card size="small">
                                <Statistic
                                    title="Tổng cặp Nói ↔ Làm"
                                    value={sd.observable_pairs_count}
                                    suffix={`/ ${sd.total_pairs_evaluated}`}
                                />
                            </Card>
                        </Col>
                    </Row>

                    <Text type="secondary" style={{ fontSize: 12 }}>
                        {sd.summary_vi}
                    </Text>

                    <Table<SayDoClaimActionPair>
                        size="small"
                        rowKey="pair_id"
                        dataSource={filteredPairs}
                        scroll={{ x: 820 }}
                        pagination={{ pageSize: 8 }}
                        columns={[
                            {
                                title: "Nhân vật",
                                key: "agent",
                                width: 180,
                                render: (_, r) => (
                                    <Space direction="vertical" size={2}>
                                        <Button
                                            type="link"
                                            size="small"
                                            style={{ padding: 0, height: "auto", fontWeight: 600 }}
                                            onClick={() => onInspectAgent(r.agent_id)}
                                        >
                                            #{r.agent_id} {r.agent_name}
                                        </Button>
                                        <Tag style={{ fontSize: 10 }}>{r.domain}</Tag>
                                    </Space>
                                ),
                            },
                            {
                                title: "Điều nhân vật NÓI (Stated)",
                                key: "stated",
                                render: (_, r) => (
                                    <div>
                                        <Tag color="geekblue" style={{ fontSize: 10 }}>
                                            {r.claim_source} · Bước #{r.stated_step}
                                        </Tag>
                                        <div style={{ fontSize: 12, marginTop: 4 }}>{r.stated_text}</div>
                                    </div>
                                ),
                            },
                            {
                                title: "Hành động thực LÀM (Revealed)",
                                key: "revealed",
                                render: (_, r) => (
                                    <div>
                                        {r.revealed_source && (
                                            <Tag color="cyan" style={{ fontSize: 10 }}>
                                                {r.revealed_source} · Bước #{r.revealed_step}
                                            </Tag>
                                        )}
                                        <div style={{ fontSize: 12, marginTop: 4 }}>{r.revealed_summary}</div>
                                    </div>
                                ),
                            },
                            {
                                title: "Phân loại & Bằng chứng",
                                key: "status",
                                width: 220,
                                render: (_, r) => {
                                    const meta = PAIR_STATUS_META[r.status] || PAIR_STATUS_META.UNOBSERVED_WINDOW;
                                    return (
                                        <Space direction="vertical" size={4}>
                                            <Tag color={meta.color}>{meta.label}</Tag>
                                            <Space wrap size={4}>
                                                {r.resolved_in_drainage && (
                                                    <Tag color="cyan" style={{ fontSize: 11 }}>
                                                        Xử lý trong Drainage
                                                    </Tag>
                                                )}
                                                {r.subjective_impulse && (
                                                    <Tag color="purple" style={{ fontSize: 11 }}>
                                                        Xung lực: {r.subjective_impulse}
                                                        {r.subjective_emotion ? ` (${r.subjective_emotion})` : ""}
                                                    </Tag>
                                                )}
                                                {r.contradiction_triggered && (
                                                    <Tag color="volcano" style={{ fontSize: 11 }}>
                                                        Kích hoạt mâu thuẫn nội tâm
                                                    </Tag>
                                                )}
                                            </Space>
                                            {(r.friction_reasons || []).map((fr, idx) => (
                                                <Text key={idx} type="secondary" style={{ fontSize: 11 }}>
                                                    • {fr}
                                                </Text>
                                            ))}
                                            <Button
                                                size="small"
                                                onClick={() => onInspectAgent(r.agent_id)}
                                            >
                                                Mở dòng thời gian
                                            </Button>
                                        </Space>
                                    );
                                },
                            },
                        ]}
                    />
                </Space>
            </Card>

            {data.dual_model_routing && (
                <Card
                    size="small"
                    title={
                        <Space>
                            <CheckCircleOutlined style={{ color: data.dual_model_routing.dual_model_active ? "#722ed1" : "#64748b" }} />
                            <span>3. Tách tuyến CPU ↔ GPU Hành vi &amp; Can thiệp Thì thầm (Gate G4)</span>
                            <Tag color={data.dual_model_routing.dual_model_active ? "purple" : "default"}>
                                {data.dual_model_routing.dual_model_active ? "DUAL-MODEL BẬT" : "SINGLE-MODEL"}
                            </Tag>
                        </Space>
                    }
                >
                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                        <Row gutter={[12, 12]}>
                            <Col xs={12} sm={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Nhịp CPU (default)"
                                        value={data.dual_model_routing.default_spans}
                                        valueStyle={{ color: "#2563eb" }}
                                    />
                                    <div style={{ marginTop: 4 }}>
                                        {Object.entries(data.dual_model_routing.models_by_role?.default || {}).map(([m, cnt]) => (
                                            <Tag key={m} color="blue" style={{ fontSize: 11, marginTop: 2 }}>
                                                {m}: {cnt}
                                            </Tag>
                                        ))}
                                    </div>
                                </Card>
                            </Col>
                            <Col xs={12} sm={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Nhịp GPU Hành vi (behavior)"
                                        value={data.dual_model_routing.behavior_spans}
                                        valueStyle={{ color: "#722ed1" }}
                                    />
                                    <div style={{ marginTop: 4 }}>
                                        {Object.entries(data.dual_model_routing.models_by_role?.behavior || {}).map(([m, cnt]) => (
                                            <Tag key={m} color="purple" style={{ fontSize: 11, marginTop: 2 }}>
                                                {m}: {cnt}
                                            </Tag>
                                        ))}
                                    </div>
                                </Card>
                            </Col>
                            <Col xs={12} sm={6}>
                                <Card size="small">
                                    <Statistic
                                        title="CPU ReAct trên tuyến default"
                                        value={data.dual_model_routing.cpu_react_default_pct}
                                        suffix="%"
                                        valueStyle={{
                                            color: data.dual_model_routing.cpu_react_default_pct >= 100 ? "#16a34a" : "#d97706",
                                        }}
                                    />
                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                        {data.dual_model_routing.react_spans_on_default}/{data.dual_model_routing.react_spans_total} ReAct spans
                                    </Text>
                                </Card>
                            </Col>
                            <Col xs={12} sm={6}>
                                <Card size="small">
                                    <Statistic
                                        title="Thì thầm Phản thực (Whisper)"
                                        value={data.whispers_summary?.count ?? 0}
                                        suffix="lượt"
                                        valueStyle={{ color: "#0891b2" }}
                                    />
                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                        Can thiệp ký ức không ép lệnh
                                    </Text>
                                </Card>
                            </Col>
                        </Row>

                        {(data.whispers_summary?.items?.length || 0) > 0 && (
                            <div style={{ background: "#faf5ff", border: "1px solid #e9d5ff", borderRadius: 6, padding: "8px 12px" }}>
                                <Text strong style={{ fontSize: 12, color: "#6b21a8" }}>
                                    Nhật ký suy nghĩ Whisper đã gieo trong phiên:
                                </Text>
                                <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 6 }}>
                                    {(data.whispers_summary?.items || []).map((w) => (
                                        <div key={w.whisper_id} style={{ fontSize: 12, borderBottom: "1px dashed #e9d5ff", paddingBottom: 4 }}>
                                            <Space size={4} wrap>
                                                <Tag color="purple">Agent #{w.agent_id}</Tag>
                                                <Tag color="cyan">Bước #{w.step_count}</Tag>
                                                {w.branch_label && <Tag>{w.branch_label}</Tag>}
                                                <Text type="secondary" style={{ fontSize: 11 }}>
                                                    poignancy={w.poignancy}
                                                </Text>
                                            </Space>
                                            <div style={{ marginTop: 2 }}>{w.thought}</div>
                                        </div>
                                    ))}
                                </div>
                            </div>
                        )}
                    </Space>
                </Card>
            )}
        </Space>
    );
};
