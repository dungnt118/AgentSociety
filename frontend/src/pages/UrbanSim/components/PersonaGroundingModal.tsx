import {
    CheckCircleOutlined,
    FileTextOutlined,
    SafetyCertificateOutlined,
    ThunderboltOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Input,
    InputNumber,
    Modal,
    Radio,
    Select,
    Space,
    Switch,
    Tabs,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useEffect, useState } from "react";
import {
    GroundingEnrichResponse,
    GroundingSampleInterview,
    urbanSimApi,
    UrbanSimPersona,
} from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;
const { TextArea } = Input;

interface PersonaGroundingModalProps {
    open: boolean;
    projectId: string;
    personas: UrbanSimPersona[];
    onClose: () => void;
    onCompleted: () => Promise<void>;
}

export const PersonaGroundingModal: React.FC<PersonaGroundingModalProps> = ({
    open,
    projectId,
    personas,
    onClose,
    onCompleted,
}) => {
    const [tabKey, setTabKey] = useState<"batch" | "interview">("batch");
    const [batchMode, setBatchMode] = useState<"exploratory_enriched" | "survey_anchored">("exploratory_enriched");
    const [seed, setSeed] = useState<number>(42);
    const [overwriteExisting, setOverwriteExisting] = useState<boolean>(false);
    const [running, setRunning] = useState(false);

    const [samples, setSamples] = useState<GroundingSampleInterview[]>([]);
    const [targetPersonaId, setTargetPersonaId] = useState<string | undefined>(undefined);
    const [consentId, setConsentId] = useState<string>("CONSENT-DEMO-2026");
    const [rawInterview, setRawInterview] = useState<string>("");
    const [previewRes, setPreviewRes] = useState<GroundingEnrichResponse | null>(null);

    useEffect(() => {
        if (!open || !projectId) return;
        let active = true;
        urbanSimApi
            .getGroundingSamples(projectId)
            .then((items) => {
                if (active) setSamples(items);
            })
            .catch(() => {});
        return () => {
            active = false;
        };
    }, [open, projectId]);

    const effectiveTargetPersonaId = targetPersonaId || personas[0]?.id;

    const handleRunBatch = async () => {
        setRunning(true);
        try {
            const res = await urbanSimApi.groundingEnrichPersonas(projectId, {
                mode: batchMode,
                seed,
                overwrite_existing: overwriteExisting,
            });
            message.success(
                `Đã làm giàu Bản sắc 3 lớp cho ${res.updated_count || 0} nhân vật (giữ nguyên ${res.skipped_count || 0} hồ sơ đã có).`
            );
            await onCompleted();
            onClose();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Làm giàu nhân cách thất bại");
        } finally {
            setRunning(false);
        }
    };

    const handleInterviewDistill = async (applyImmediately: boolean) => {
        if (!consentId.trim()) {
            message.error("Bắt buộc nhập Mã đồng thuận (consent_id) trước khi nạp phỏng vấn.");
            return;
        }
        if (rawInterview.trim().length < 20) {
            message.error("Nội dung phỏng vấn cần tối thiểu 20 ký tự.");
            return;
        }
        setRunning(true);
        try {
            const res = await urbanSimApi.groundingEnrichPersonas(projectId, {
                mode: "interview_import",
                persona_id: effectiveTargetPersonaId,
                raw_interview_text: rawInterview,
                consent_id: consentId.trim(),
                apply_immediately: applyImmediately,
            });
            setPreviewRes(res);
            if (applyImmediately) {
                message.success("Đã ẩn danh thông tin nhạy cảm & lưu Bản sắc 3 lớp vào nhân vật.");
                await onCompleted();
            } else {
                message.success("Đã ẩn danh & trích xuất xong bản xem trước 3 lớp.");
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể xử lý bản ghi phỏng vấn");
        } finally {
            setRunning(false);
        }
    };

    return (
        <Modal
            title="Làm giàu Nhân cách 3 Lớp & Nạp Hồ sơ Phỏng vấn"
            open={open}
            onCancel={onClose}
            footer={null}
            width={680}
        >
            <Tabs
                activeKey={tabKey}
                onChange={(k) => setTabKey(k as "batch" | "interview")}
                items={[
                    {
                        key: "batch",
                        label: (
                            <Space size={4}>
                                <ThunderboltOutlined />
                                <span>Làm giàu hàng loạt theo Seed</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="warning"
                                    showIcon
                                    message="Minh bạch chuẩn khoa học: Khám phá — Chưa hiệu chỉnh người thật"
                                    description="Hệ thống tự động tạo lớp tính cách gốc (L0), tiểu sử đời sống + mâu thuẫn nội tại + ngưỡng ma sát (L1), tâm thế ngày đầu (L2) và phân tầng Người Mới / Kỳ Cựu, đồng thời gắn nhãn UNVERIFIED_EXPLORATORY."
                                />
                                <div>
                                    <Text strong style={{ display: "block", marginBottom: 6 }}>
                                        Phương pháp dựng dữ liệu:
                                    </Text>
                                    <Radio.Group
                                        value={batchMode}
                                        onChange={(e) => setBatchMode(e.target.value)}
                                    >
                                        <Space direction="vertical">
                                            <Radio value="exploratory_enriched">
                                                <b>Làm giàu khám phá</b> — Đa dạng hóa theo vai trò, độ tuổi & đặc trưng MulberryLane
                                            </Radio>
                                            <Radio value="survey_anchored">
                                                <b>Neo theo phân phối khảo sát</b> — Neo nhân vật theo nhóm đặc trưng khảo sát đô thị
                                            </Radio>
                                        </Space>
                                    </Radio.Group>
                                </div>
                                <div>
                                    <Text strong style={{ display: "block", marginBottom: 4 }}>Seed tái lập:</Text>
                                    <InputNumber
                                        min={0}
                                        max={2147483647}
                                        value={seed}
                                        onChange={(v) => setSeed(typeof v === "number" ? v : 42)}
                                        style={{ width: 200 }}
                                    />
                                </div>
                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                                    <div>
                                        <Text strong>Ghi đè các hồ sơ đã có Bản sắc 3 lớp</Text>
                                        <div>
                                            <Text type="secondary" style={{ fontSize: 12 }}>
                                                Tắt tùy chọn này để giữ nguyên những nhân vật bạn đã chỉnh tay.
                                            </Text>
                                        </div>
                                    </div>
                                    <Switch checked={overwriteExisting} onChange={setOverwriteExisting} />
                                </div>
                                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                                    <Button onClick={onClose}>Đóng</Button>
                                    <Button type="primary" loading={running} onClick={() => void handleRunBatch()}>
                                        Thực hiện Làm giàu
                                    </Button>
                                </div>
                            </Space>
                        ),
                    },
                    {
                        key: "interview",
                        label: (
                            <Space size={4}>
                                <FileTextOutlined />
                                <span>Nạp Phỏng vấn thật (Ẩn danh)</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="info"
                                    showIcon
                                    icon={<SafetyCertificateOutlined />}
                                    message="Bảo vệ riêng tư bắt buộc (Điều khoản INV-H07)"
                                    description="Mọi bản ghi phỏng vấn bắt buộc có Mã đồng thuận và sẽ được hệ thống tự động che SĐT, Email, số CCCD trước khi trích xuất Bản sắc 3 lớp."
                                />
                                {samples.length > 0 && (
                                    <div>
                                        <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                            Chưa có bản phỏng vấn thật? Bấm để điền nhanh 1 mẫu minh họa:
                                        </Text>
                                        <Space wrap>
                                            {samples.map((sp) => (
                                                <Button
                                                    key={sp.id}
                                                    size="small"
                                                    onClick={() => {
                                                        setRawInterview(sp.raw_text);
                                                        setPreviewRes(null);
                                                    }}
                                                >
                                                    {sp.title}
                                                </Button>
                                            ))}
                                        </Space>
                                    </div>
                                )}
                                <div>
                                    <Text strong style={{ fontSize: 12 }}>Áp dụng cho nhân vật:</Text>
                                    <Select
                                        style={{ width: "100%", marginTop: 4 }}
                                        value={effectiveTargetPersonaId}
                                        onChange={setTargetPersonaId}
                                        options={personas.map((p) => ({
                                            value: p.id,
                                            label: `#${p.agent_id} ${p.full_name} (${p.role_title})`,
                                        }))}
                                    />
                                </div>
                                <div>
                                    <Text strong style={{ fontSize: 12 }}>Mã đồng thuận người tham gia (consent_id *):</Text>
                                    <Input
                                        style={{ marginTop: 4 }}
                                        value={consentId}
                                        onChange={(e) => setConsentId(e.target.value)}
                                        placeholder="vd: CONSENT-2026-001"
                                    />
                                </div>
                                <div>
                                    <Text strong style={{ fontSize: 12 }}>Nội dung phỏng vấn / chia sẻ đời sống:</Text>
                                    <TextArea
                                        rows={4}
                                        style={{ marginTop: 4 }}
                                        value={rawInterview}
                                        onChange={(e) => setRawInterview(e.target.value)}
                                        placeholder="Dán lời kể của cư dân hoặc nhân sự về thói quen, nỗi bận tâm, mức độ ngại công nghệ..."
                                    />
                                </div>
                                <Space wrap>
                                    <Button loading={running} onClick={() => void handleInterviewDistill(false)}>
                                        Xem trước sau Ẩn danh & Chưng cất
                                    </Button>
                                    <Button
                                        type="primary"
                                        loading={running}
                                        onClick={() => void handleInterviewDistill(true)}
                                    >
                                        Áp dụng Lưu vào Persona
                                    </Button>
                                </Space>
                                {previewRes?.audit && (
                                    <Card
                                        size="small"
                                        style={{ background: "#f6ffed", borderColor: "#b7eb8f" }}
                                        title={
                                            <Space>
                                                <CheckCircleOutlined style={{ color: "#52c41a" }} />
                                                <span>Kết quả Ẩn danh & Chưng cất 3 lớp</span>
                                            </Space>
                                        }
                                    >
                                        <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                            <Space wrap>
                                                <Tag color="green">
                                                    Đã che SĐT: {previewRes.audit.redaction_counts?.phone || 0}
                                                </Tag>
                                                <Tag color="green">
                                                    Đã che Email: {previewRes.audit.redaction_counts?.email || 0}
                                                </Tag>
                                                <Tag color="green">
                                                    Đã che CCCD: {previewRes.audit.redaction_counts?.id_number || 0}
                                                </Tag>
                                                <Tag color="orange">{previewRes.calibration_label}</Tag>
                                            </Space>
                                            <Paragraph style={{ fontSize: 12, marginBottom: 4 }}>
                                                <b>Văn bản đã ẩn danh:</b> {previewRes.audit.redacted_preview}
                                            </Paragraph>
                                            {previewRes.identity_spec && (
                                                <Paragraph style={{ fontSize: 12, marginBottom: 0 }}>
                                                    <b>L0 Đặc tính rút ra:</b>{" "}
                                                    {previewRes.identity_spec.l0.core_traits.join(" · ")}
                                                    <br />
                                                    <b>L2 Tâm thế khởi đầu:</b> {previewRes.identity_spec.l2.currently}
                                                </Paragraph>
                                            )}
                                        </Space>
                                    </Card>
                                )}
                            </Space>
                        ),
                    },
                ]}
            />
        </Modal>
    );
};
