import {
    CheckCircleOutlined,
    FileExcelOutlined,
    PictureOutlined,
    RobotOutlined,
    UploadOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Drawer,
    Input,
    Space,
    Tag,
    Typography,
    Upload,
    message,
} from "antd";
import React, { useState } from "react";
import {
    AiMultimodalDraftResponse,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text } = Typography;
const { TextArea } = Input;

interface AiMultimodalCoSetupDrawerProps {
    open: boolean;
    projectId: string;
    blueprintVersion: number;
    onClose: () => void;
    onApplied: (newVersion: number, snapshotId: string) => void;
}

const ENTITY_LABEL_VI: Record<string, string> = {
    zones: "Khu vực",
    checkpoints: "Chốt/Pin",
    personas: "Nhân sự & Cư dân",
    placed_assets: "Vật thể vật lý",
    vehicles: "Phương tiện",
    event_templates: "Mẫu sự kiện",
    event_schedules: "Lịch sự kiện",
};

const SAMPLE_CSV = `kind,name,role_code,zone_key,asset_code,x_pct,y_pct,floor
zone,Khu Trạm Bơm PCCC,,PUMP_PCCC,,78,24,0
asset,Máy Bơm PCCC Dự phòng,,PUMP_PCCC,AST-PUMP-PCCC-01,79,25,0
vehicle,Xe Điện Kỹ Thuật 02,,PUMP_PCCC,VEH-TECH-02,77,26,0
persona,Lê Minh Bảo Trì,ENG_STAFF,PUMP_PCCC,,,,
event,Sự cố Áp lực Trạm Bơm PCCC,,PUMP_PCCC,,,,`;

const SAMPLE_PROMPT =
    "Bổ sung Khu vực Trạm Bơm PCCC ở góc Đông Bắc kèm máy bơm dự phòng, xe điện kỹ thuật và kịch bản diễn tập tụt áp PCCC. Liên hệ nội bộ 0912345678 hoặc email pccc@urban-demo.vn.";

export const AiMultimodalCoSetupDrawer: React.FC<AiMultimodalCoSetupDrawerProps> = ({
    open,
    projectId,
    blueprintVersion,
    onClose,
    onApplied,
}) => {
    const [prompt, setPrompt] = useState("");
    const [csvText, setCsvText] = useState("");
    const [csvFilename, setCsvFilename] = useState<string | null>(null);
    const [imageBase64, setImageBase64] = useState<string | null>(null);
    const [imageFilename, setImageFilename] = useState<string | null>(null);
    const [scopes, setScopes] = useState<string[]>(["zones", "assets", "personas", "events"]);
    const [generating, setGenerating] = useState(false);
    const [applying, setApplying] = useState(false);
    const [errorText, setErrorText] = useState<string | null>(null);
    const [draftRes, setDraftRes] = useState<AiMultimodalDraftResponse | null>(null);

    const handleImageUpload = (file: File) => {
        const lower = file.name.toLowerCase();
        if (!/\.(png|jpg|jpeg|webp)$/.test(lower)) {
            const msg = `Tệp '${file.name}' không được hỗ trợ trong v1 (DEC-05: chỉ nhận Ảnh PNG/JPG/WEBP + Văn bản + CSV, không nhận PDF/CAD/Audio).`;
            setErrorText(msg);
            message.error(msg);
            return false;
        }
        const reader = new FileReader();
        reader.onload = () => {
            setImageBase64(String(reader.result || ""));
            setImageFilename(file.name);
            setErrorText(null);
            message.success(`Đã nạp ảnh mặt bằng: ${file.name}`);
        };
        reader.readAsDataURL(file);
        return false;
    };

    const handleCsvUpload = (file: File) => {
        if (!file.name.toLowerCase().endsWith(".csv")) {
            const msg = `Tệp '${file.name}' không phải .csv (DEC-05 chỉ hỗ trợ Ảnh + Văn bản + CSV).`;
            setErrorText(msg);
            message.error(msg);
            return false;
        }
        const reader = new FileReader();
        reader.onload = () => {
            setCsvText(String(reader.result || ""));
            setCsvFilename(file.name);
            setErrorText(null);
            message.success(`Đã nạp bảng CSV: ${file.name}`);
        };
        reader.readAsText(file, "utf-8");
        return false;
    };

    const handleGenerateDraft = async () => {
        if (!prompt.trim() && !csvText.trim() && !imageBase64) {
            message.warning("Vui lòng nhập Prompt/SOP, tải Ảnh mặt bằng hoặc nạp CSV trước khi sinh nháp.");
            return;
        }
        setGenerating(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.generateStudioAiDraft(projectId, {
                prompt: prompt.trim(),
                image_base64: imageBase64,
                image_filename: imageFilename,
                csv_text: csvText.trim() || null,
                csv_filename: csvFilename || (csvText.trim() ? "inline_setup.csv" : null),
                target_scopes: scopes,
            });
            setDraftRes(res);
            message.success(
                `Đã sinh bản nháp Staging (+${res.diff.summary.total_added} thêm, ~${res.diff.summary.total_modified} sửa).`
            );
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Không thể sinh bản nháp AI Multimodal.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setGenerating(false);
        }
    };

    const handleApplyDraft = async () => {
        if (!draftRes) return;
        setApplying(true);
        setErrorText(null);
        try {
            const res = await urbanSimApi.applyStudioDiff(projectId, {
                expected_version: blueprintVersion,
                draft_blueprint: draftRes.draft_blueprint,
                reason: "ai_multimodal_cosetup_apply",
                merge_mode: "merge",
            });
            message.success(`Đã áp dụng thành công! Blueprint nâng lên v${res.blueprint_version} (đã tự lưu bản Undo).`);
            setDraftRes(null);
            onApplied(res.blueprint_version, res.snapshot_id);
            onClose();
        } catch (err) {
            const msg = err instanceof Error ? err.message : "Áp dụng bản nháp thất bại.";
            setErrorText(msg);
            message.error(msg);
        } finally {
            setApplying(false);
        }
    };

    return (
        <Drawer
            title={
                <Space wrap size={6}>
                    <RobotOutlined style={{ color: "#2563eb" }} />
                    <span>AI Đồng thiết lập Đa phương thức (v1 · DEC-05)</span>
                    <Tag color="blue" style={{ margin: 0 }}>Blueprint v{blueprintVersion}</Tag>
                </Space>
            }
            placement="right"
            styles={{ wrapper: { width: Math.min(680, typeof window !== "undefined" ? window.innerWidth - 16 : 680) } }}
            open={open}
            onClose={onClose}
        >
            <Space direction="vertical" size={12} style={{ width: "100%" }}>
                <Alert
                    type="warning"
                    showIcon
                    icon={<WarningOutlined />}
                    message="Phạm vi v1 (DEC-05): Chỉ hỗ trợ Ảnh (PNG/JPG/WEBP) + Văn bản/SOP + CSV · Nhãn UNVERIFIED_EXPLORATORY"
                    description="Từ chối tự động PDF/CAD/Audio. Mọi SĐT, Email, CCCD trong Văn bản/CSV được tự động ẩn danh PII (INV-H07) trước khi sinh bản nháp có Visual Diff Trước ↔ Sau."
                    action={
                        <Button
                            size="small"
                            onClick={() => {
                                setPrompt(SAMPLE_PROMPT);
                                setCsvText(SAMPLE_CSV);
                                setCsvFilename("mau_tram_bom_pccc.csv");
                                setDraftRes(null);
                                setErrorText(null);
                            }}
                        >
                            Điền mẫu SOP + CSV
                        </Button>
                    }
                />

                {errorText && <Alert type="error" showIcon message={errorText} />}

                <Card size="small" title="1. Đầu vào Đa phương thức (Ảnh + Văn bản + CSV)">
                    <Space direction="vertical" size={10} style={{ width: "100%" }}>
                        <div>
                            <Text strong style={{ fontSize: 12 }}>Mô tả kịch bản / Tài liệu SOP (Văn bản):</Text>
                            <TextArea
                                rows={3}
                                style={{ marginTop: 4 }}
                                value={prompt}
                                onChange={(e) => setPrompt(e.target.value)}
                                placeholder="Mô tả khu vực, vật thể, nhân sự hoặc kịch bản sự cố cần bổ sung..."
                            />
                        </div>
                        <Space wrap>
                            <Upload beforeUpload={handleImageUpload} showUploadList={false} accept=".png,.jpg,.jpeg,.webp">
                                <Button icon={<PictureOutlined />}>
                                    {imageFilename ? `Ảnh: ${imageFilename}` : "Tải Ảnh Mặt bằng (PNG/JPG/WEBP)"}
                                </Button>
                            </Upload>
                            <Upload beforeUpload={handleCsvUpload} showUploadList={false} accept=".csv">
                                <Button icon={<FileExcelOutlined />}>
                                    {csvFilename ? `CSV: ${csvFilename}` : "Tải Bảng CSV (Khu vực/Vật thể/Nhân sự)"}
                                </Button>
                            </Upload>
                        </Space>
                        <div>
                            <Text strong style={{ fontSize: 12 }}>Nội dung CSV (có thể dán trực tiếp):</Text>
                            <TextArea
                                rows={4}
                                style={{ marginTop: 4, fontFamily: "monospace", fontSize: 11 }}
                                value={csvText}
                                onChange={(e) => setCsvText(e.target.value)}
                                placeholder="kind,name,role_code,zone_key,asset_code,x_pct,y_pct,floor"
                            />
                        </div>
                        <div>
                            <Text strong style={{ fontSize: 12, display: "block", marginBottom: 4 }}>Phạm vi đồng thiết lập:</Text>
                            <Checkbox.Group
                                value={scopes}
                                onChange={(vals) => setScopes(vals as string[])}
                                options={[
                                    { label: "Khu vực", value: "zones" },
                                    { label: "Vật thể & Phương tiện", value: "assets" },
                                    { label: "Nhân sự & Cư dân", value: "personas" },
                                    { label: "Sự kiện Domino", value: "events" },
                                ]}
                            />
                        </div>
                        <Button
                            type="primary"
                            icon={<UploadOutlined />}
                            loading={generating}
                            onClick={() => void handleGenerateDraft()}
                            block
                        >
                            AI Phân tích &amp; Sinh Bản nháp (Staging Draft + Visual Diff)
                        </Button>
                    </Space>
                </Card>

                {draftRes && (
                    <Card
                        size="small"
                        style={{ borderColor: "#93c5fd", background: "#f8fafc" }}
                        title={
                            <Space wrap size={6}>
                                <CheckCircleOutlined style={{ color: "#16a34a" }} />
                                <span>2. Visual Diff Trước ↔ Sau (Staging)</span>
                                <Tag color="green" style={{ margin: 0 }}>+{draftRes.diff.summary.total_added} Thêm</Tag>
                                <Tag color="blue" style={{ margin: 0 }}>~{draftRes.diff.summary.total_modified} Sửa</Tag>
                                <Tag color="red" style={{ margin: 0 }}>-{draftRes.diff.summary.total_removed} Xóa</Tag>
                                <Tag color="orange" style={{ margin: 0 }}>{draftRes.calibration_label}</Tag>
                            </Space>
                        }
                    >
                        <Space direction="vertical" size={8} style={{ width: "100%" }}>
                            <Space wrap size={6}>
                                {draftRes.input_summary.image_meta && (
                                    <Tag color="cyan">
                                        Ảnh {draftRes.input_summary.image_meta.width}×{draftRes.input_summary.image_meta.height}
                                    </Tag>
                                )}
                                <Tag color="purple">Làn đa phương tiện gợi ý: {draftRes.lanes_preview.length}</Tag>
                                <Tag color="gold">
                                    PII đã ẩn danh: SĐT={draftRes.pii_redactions.phone || 0}, Email={draftRes.pii_redactions.email || 0}, CCCD={draftRes.pii_redactions.id_number || 0}
                                </Tag>
                            </Space>

                            {Object.entries(draftRes.diff.entities).map(([entityKey, ediff]) => {
                                const tot = ediff.added.length + ediff.modified.length + ediff.removed.length;
                                if (tot === 0) return null;
                                return (
                                    <Card
                                        key={entityKey}
                                        size="small"
                                        type="inner"
                                        title={`${ENTITY_LABEL_VI[entityKey] || entityKey} (+${ediff.added.length} / ~${ediff.modified.length} / -${ediff.removed.length})`}
                                    >
                                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                            {ediff.added.map((it) => (
                                                <div key={`add-${it.key}`} style={{ fontSize: 12 }}>
                                                    <Tag color="green" style={{ marginInlineEnd: 6 }}>+ THÊM</Tag>
                                                    <Text strong>{it.label}</Text> <Text type="secondary">({it.key})</Text>
                                                </div>
                                            ))}
                                            {ediff.modified.map((it) => (
                                                <div key={`mod-${it.key}`} style={{ fontSize: 12 }}>
                                                    <Tag color="blue" style={{ marginInlineEnd: 6 }}>~ SỬA</Tag>
                                                    <Text strong>{it.label}</Text>{" "}
                                                    <Text type="secondary">[{it.changed_fields.join(", ")}]</Text>
                                                </div>
                                            ))}
                                            {ediff.removed.map((it) => (
                                                <div key={`rem-${it.key}`} style={{ fontSize: 12 }}>
                                                    <Tag color="red" style={{ marginInlineEnd: 6 }}>- XÓA</Tag>
                                                    <Text>{it.label}</Text>
                                                </div>
                                            ))}
                                        </Space>
                                    </Card>
                                );
                            })}

                            <Space wrap style={{ width: "100%", justifyContent: "flex-end", marginTop: 6 }}>
                                <Button onClick={() => setDraftRes(null)}>Hủy bản nháp</Button>
                                <Button
                                    type="primary"
                                    loading={applying}
                                    disabled={!draftRes.diff.summary.has_changes}
                                    onClick={() => void handleApplyDraft()}
                                >
                                    Áp dụng Bản nháp vào Dự án (Lock v{blueprintVersion})
                                </Button>
                            </Space>
                        </Space>
                    </Card>
                )}
            </Space>
        </Drawer>
    );
};
