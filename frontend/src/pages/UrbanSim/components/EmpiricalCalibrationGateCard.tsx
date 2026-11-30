import {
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
    urbanSimApi,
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
    const [selectedPackId, setSelectedPackId] = useState<string>("open_social_pressure_survey_gt");
    const [simValuesText, setSimValuesText] = useState(
        "0.16, 0.24, 0.30, 0.36, 0.43, 0.49, 0.55, 0.62, 0.68, 0.74, 0.40, 0.52"
    );
    const [customOpen, setCustomOpen] = useState(false);
    const [busy, setBusy] = useState(false);
    const [customForm] = Form.useForm();

    const loadPacks = useCallback(async () => {
        try {
            const res = await urbanSimApi.listEmpiricalPacks(projectId);
            setPacks(res.packs || []);
            setHistory(res.history || []);
        } catch {
            // Non-blocking
        }
    }, [projectId]);

    useEffect(() => {
        let active = true;
        urbanSimApi
            .listEmpiricalPacks(projectId)
            .then((res) => {
                if (!active) return;
                setPacks(res.packs || []);
                setHistory(res.history || []);
            })
            .catch(() => {
                // Non-blocking
            });
        return () => {
            active = false;
        };
    }, [projectId]);

    const parseSimValues = (): number[] =>
        simValuesText
            .split(",")
            .map((s) => Number(s.trim()))
            .filter((n) => Number.isFinite(n));

    const handleEvaluateStandard = async () => {
        const vals = parseSimValues();
        if (vals.length < 2) {
            message.warning("Cần ít nhất 2 giá trị phân phối mô phỏng để đối chiếu.");
            return;
        }
        setBusy(true);
        try {
            const res = await urbanSimApi.evaluateEmpiricalCalibration(projectId, {
                pack_id: selectedPackId,
                sim_values: vals,
            });
            message.success(
                res.result.promoted
                    ? `Đạt chứng nhận CALIBRATED_EMPIRICAL (TVD=${res.result.holdout_tvd.toFixed(3)})`
                    : `Bị từ chối thăng hạng — giữ nguyên UNVERIFIED_EXPLORATORY`
            );
            await loadPacks();
            onEvaluated?.();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lỗi kiểm định thực nghiệm");
        } finally {
            setBusy(false);
        }
    };

    const handleEvaluateCustom = async () => {
        try {
            const vals = await customForm.validateFields();
            const refArr = String(vals.ref_values || "")
                .split(",")
                .map((s) => Number(s.trim()))
                .filter((n) => Number.isFinite(n));
            if (refArr.length < 4) {
                message.error("Phân phối người thật tham chiếu cần ít nhất 4 số.");
                return;
            }
            const customPack = {
                pack_id: vals.pack_id || "company_anonymized_gt",
                title_vi: vals.title_vi || "Tập đối chứng người thật doanh nghiệp (ẩn danh)",
                source: vals.source || "Internal Anonymized Ground Truth",
                domain_type: vals.domain_type || "survey",
                human_test_retest_ceiling: 0.85,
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
                sim_values: parseSimValues(),
            });
            setCustomOpen(false);
            message.info(
                res.result.promoted
                    ? `Đã cấp chứng nhận CALIBRATED_EMPIRICAL (SHA=${res.result.attestation_sha256.slice(0, 10)})`
                    : `Từ chối cấp nhãn thật: ${(res.result.denial_reasons_vi || []).join("; ")}`
            );
            await loadPacks();
            onEvaluated?.();
        } catch (err) {
            if (err && typeof err === "object" && "errorFields" in err) return;
            message.error(err instanceof Error ? err.message : "Không thể kiểm định gói tùy chỉnh");
        } finally {
            setBusy(false);
        }
    };

    return (
        <Card
            size="small"
            style={{ marginBottom: 16, borderColor: "#91caff", background: "#f8fbff" }}
            title={
                <Space wrap>
                    <SafetyCertificateOutlined style={{ color: "#1677ff" }} />
                    <span>Cổng Chứng Nhận Hiệu Chỉnh Người Thật (UNVERIFIED → CALIBRATED_EMPIRICAL · Gate G4)</span>
                </Space>
            }
            extra={
                <Button
                    size="small"
                    icon={<UploadOutlined />}
                    onClick={() => {
                        customForm.setFieldsValue({
                            pack_id: "company_real_log_pack",
                            title_vi: "Nhật ký người dùng thực địa (Ẩn danh)",
                            source: "Internal Ground Truth",
                            domain_type: "survey",
                            consent_id: "",
                            anonymization_verified: false,
                            pii_scrubbed: false,
                            ref_values: "0.18, 0.25, 0.34, 0.42, 0.51, 0.59, 0.67, 0.75",
                        });
                        setCustomOpen(true);
                    }}
                >
                    Nạp gói Thực địa & Thử Consent Audit
                </Button>
            }
        >
            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                <Row gutter={[12, 8]} align="bottom">
                    <Col xs={24} md={10}>
                        <Text strong style={{ fontSize: 12 }}>Tập đối chứng Holdout chuẩn công khai:</Text>
                        <Select
                            style={{ width: "100%", marginTop: 4 }}
                            value={selectedPackId}
                            onChange={(v) => setSelectedPackId(v)}
                            options={packs.map((p) => ({
                                value: p.pack_id,
                                label: `${p.title_vi} (${p.domain_type} · Ceiling ${(p.human_test_retest_ceiling * 100).toFixed(0)}%)`,
                            }))}
                        />
                    </Col>
                    <Col xs={24} md={10}>
                        <Text strong style={{ fontSize: 12 }}>Chuỗi phân phối mô phỏng cần kiểm định:</Text>
                        <Input
                            style={{ marginTop: 4 }}
                            value={simValuesText}
                            onChange={(e) => setSimValuesText(e.target.value)}
                        />
                    </Col>
                    <Col xs={24} md={4}>
                        <Button
                            type="primary"
                            block
                            loading={busy}
                            onClick={() => void handleEvaluateStandard()}
                        >
                            Kiểm định Cổng Thật
                        </Button>
                    </Col>
                </Row>

                {history.length > 0 && (
                    <Table<EmpiricalCalibrationResultItem>
                        size="small"
                        rowKey={(r, idx) => `${r.attestation_sha256}-${idx}`}
                        pagination={{ pageSize: 5 }}
                        scroll={{ x: 760 }}
                        dataSource={history}
                        columns={[
                            {
                                title: "Gói đối chứng",
                                key: "pack",
                                render: (_, r) => (
                                    <div>
                                        <Text strong style={{ fontSize: 12 }}>{r.pack_title_vi}</Text>
                                        <div style={{ fontSize: 11, color: "#64748b" }}>
                                            {r.domain_type} · Consent={r.consent_audit_passed ? "HỢP LỆ" : "THIẾU/KHÔNG ĐẠT"}
                                        </div>
                                    </div>
                                ),
                            },
                            {
                                title: "Holdout TVD",
                                key: "tvd",
                                width: 120,
                                render: (_, r) => (
                                    <Tag color={r.holdout_tvd < 0.20 ? "green" : "volcano"}>
                                        {r.holdout_tvd.toFixed(3)} ({r.tvd_band})
                                    </Tag>
                                ),
                            },
                            {
                                title: "Khớp Trần",
                                key: "ceil",
                                width: 110,
                                render: (_, r) => `${(r.normalized_accuracy_vs_ceiling * 100).toFixed(1)}%`,
                            },
                            {
                                title: "Kết quả Cổng",
                                key: "lbl",
                                width: 210,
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
                    message="Kỷ luật INV-H05: Thiếu mã đồng thuận hoặc chưa xác minh ẩn danh sẽ BỊ TỪ CHỐI ngay lập tức."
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
