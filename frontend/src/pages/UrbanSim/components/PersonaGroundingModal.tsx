import {
    CheckCircleOutlined,
    CloseCircleOutlined,
    CloudUploadOutlined,
    DatabaseOutlined,
    DeleteOutlined,
    DesktopOutlined,
    FileTextOutlined,
    SafetyCertificateOutlined,
    ThunderboltOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
    Progress,
    Radio,
    Row,
    Select,
    Space,
    Switch,
    Table,
    Tabs,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useState } from "react";
import {
    BehaviorLogImportResponse,
    GroundingStudioTemplatesResponse,
    GuidedInterviewGroundingResponse,
    LabMemoryRecord,
    RealHumanBatchImportItem,
    RealHumanBatchImportResponse,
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

const GRADE_COLOR: Record<string, string> = {
    HIGH: "green",
    MEDIUM: "orange",
    LOW: "red",
};

export const PersonaGroundingModal: React.FC<PersonaGroundingModalProps> = ({
    open,
    projectId,
    personas,
    onClose,
    onCompleted,
}) => {
    const [tabKey, setTabKey] = useState<"guided" | "batch_csv" | "behavior_log" | "seed_batch" | "lab_memory">("guided");
    const [running, setRunning] = useState(false);
    const [templates, setTemplates] = useState<GroundingStudioTemplatesResponse | null>(null);

    // Tab 5: Progressive Lab Memory (Phase 2 WI-06, INV-H05, FND-08)
    const [labRecords, setLabRecords] = useState<LabMemoryRecord[]>([]);
    const [labTotal, setLabTotal] = useState<number>(0);
    const [labMaxQuota, setLabMaxQuota] = useState<number>(500);
    const [labNoteText, setLabNoteText] = useState<string>("");
    const [labTopic, setLabTopic] = useState<string>("operations_note");
    const [labBusy, setLabBusy] = useState<boolean>(false);
    const [labError, setLabError] = useState<string | null>(null);

    const refreshLabMemory = useCallback(async () => {
        if (!projectId) return;
        setLabBusy(true);
        setLabError(null);
        try {
            const res = await urbanSimApi.listLabMemory(projectId, 100);
            setLabRecords(res.items || []);
            setLabTotal(res.total_count || 0);
            setLabMaxQuota(res.max_quota || 500);
        } catch (err) {
            setLabError(err instanceof Error ? err.message : "Không tải được Bộ nhớ Phòng Lab.");
        } finally {
            setLabBusy(false);
        }
    }, [projectId]);

    const handleGenerateLabMemory = async () => {
        setLabBusy(true);
        try {
            const res = await urbanSimApi.generateLabMemory(projectId, { seed, count: 6 });
            message.success(`AI đã sinh +${res.created_count} quan sát phòng lab (nhãn ${res.calibration_label}).`);
            await refreshLabMemory();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Sinh dữ liệu phòng lab thất bại.");
        } finally {
            setLabBusy(false);
        }
    };

    const handleIngestLabNote = async () => {
        if (!labNoteText.trim()) {
            message.warning("Nhập nội dung ghi chú vận hành trước khi lưu.");
            return;
        }
        setLabBusy(true);
        try {
            const res = await urbanSimApi.ingestLabMemory(projectId, {
                content: labNoteText.trim(),
                source_type: "user_note",
                topic: labTopic || "operations_note",
            });
            setLabNoteText("");
            message.success(
                `Đã lưu vào Bộ nhớ Phòng Lab (${res.record.calibration_label})` +
                    (res.evicted_count > 0 ? ` · Đã xoay vòng LRU ${res.evicted_count} bản ghi cũ.` : ".")
            );
            await refreshLabMemory();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu ghi chú phòng lab thất bại.");
        } finally {
            setLabBusy(false);
        }
    };

    const handleDeleteLabRecord = async (recordId: string) => {
        try {
            await urbanSimApi.deleteLabMemory(projectId, recordId);
            message.success("Đã xóa bản ghi khỏi Bộ nhớ Phòng Lab.");
            await refreshLabMemory();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa bản ghi thất bại.");
        }
    };

    // Tab 1: Guided 6-Module Deep Interview
    const [targetPersonaId, setTargetPersonaId] = useState<string | undefined>(undefined);
    const [consentId, setConsentId] = useState<string>("CONSENT-ML-2026-001");
    const [scrubApt, setScrubApt] = useState<boolean>(true);
    const [guidedModules, setGuidedModules] = useState<Record<string, string>>({});
    const [guidedPreview, setGuidedPreview] = useState<GuidedInterviewGroundingResponse | null>(null);

    // Tab 2: Batch CSV / JSONL Real-Human Import
    const [batchFmt, setBatchFmt] = useState<"csv" | "jsonl">("csv");
    const [batchRaw, setBatchRaw] = useState<string>("");
    const [batchDefaultConsent, setBatchDefaultConsent] = useState<string>("CONSENT-ML-BATCH-2026");
    const [batchScrubApt, setBatchScrubApt] = useState<boolean>(true);
    const [batchPreview, setBatchPreview] = useState<RealHumanBatchImportResponse | null>(null);

    // Tab 3: Observed Computer-Use Behavior Log (GUM-style)
    const [logPersonaId, setLogPersonaId] = useState<string | undefined>(undefined);
    const [logRaw, setLogRaw] = useState<string>("");
    const [logPreview, setLogPreview] = useState<BehaviorLogImportResponse | null>(null);

    // Tab 4: Legacy Seed Batch Enrichment
    const [batchMode, setBatchMode] = useState<"exploratory_enriched" | "survey_anchored">("exploratory_enriched");
    const [seed, setSeed] = useState<number>(42);
    const [overwriteExisting, setOverwriteExisting] = useState<boolean>(false);

    useEffect(() => {
        if (!open || !projectId) return;
        let active = true;
        urbanSimApi
            .getGroundingStudioTemplates(projectId)
            .then((tpl) => {
                if (active) setTemplates(tpl);
            })
            .catch(() => {});
        return () => {
            active = false;
        };
    }, [open, projectId]);

    const effectiveTargetPersonaId = targetPersonaId || personas[0]?.id;
    const effectiveLogPersonaId = logPersonaId || personas[0]?.id;

    const handleGuidedRun = async (applyImmediately: boolean) => {
        if (!consentId.trim()) {
            message.error("Bắt buộc nhập Mã đồng thuận (consent_id) theo INV-H07.");
            return;
        }
        setRunning(true);
        try {
            const res = await urbanSimApi.runGuidedInterviewGrounding(projectId, {
                persona_id: effectiveTargetPersonaId,
                consent_id: consentId.trim(),
                modules: guidedModules,
                scrub_apartment_codes: scrubApt,
                apply_immediately: applyImmediately,
            });
            setGuidedPreview(res);
            if (applyImmediately) {
                message.success(`Đã ẩn danh & lưu Bản sắc 3 lớp (Điểm chất lượng ${res.quality.score_0_100}/100).`);
                await onCompleted();
            } else {
                message.success(`Đã kiểm toán PII & chấm điểm chất lượng: ${res.quality.score_0_100}/100 (${res.quality.grade}).`);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể xử lý phỏng vấn 6 mô-đun");
        } finally {
            setRunning(false);
        }
    };

    const handleBatchImport = async (applyImmediately: boolean) => {
        if (!batchRaw.trim()) {
            message.warning("Vui lòng dán nội dung CSV/JSONL hoặc bấm điền bộ mẫu 5 người thật.");
            return;
        }
        setRunning(true);
        try {
            const res = await urbanSimApi.runBatchRealHumanImport(projectId, {
                format: batchFmt,
                raw_content: batchRaw,
                default_consent_id: batchDefaultConsent.trim() || null,
                scrub_apartment_codes: batchScrubApt,
                apply_immediately: applyImmediately,
                seed: 42,
            });
            setBatchPreview(res);
            if (applyImmediately) {
                message.success(`Đã áp dụng ${res.applied_count}/${res.total_rows} hồ sơ người thật vào dự án.`);
                await onCompleted();
            } else {
                message.success(
                    `Dry-run: ${res.valid_count}/${res.total_rows} hợp lệ · Chất lượng TB ${res.mean_quality_score}/100.`
                );
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Nạp hàng loạt thất bại");
        } finally {
            setRunning(false);
        }
    };

    const handleBehaviorLog = async (applyImmediately: boolean) => {
        if (!logRaw.trim()) {
            message.warning("Vui lòng dán JSONL log thao tác thật hoặc bấm điền mẫu GUM.");
            return;
        }
        setRunning(true);
        try {
            const res = await urbanSimApi.runBehaviorLogImport(projectId, {
                persona_id: effectiveLogPersonaId,
                raw_jsonl: logRaw,
                apply_immediately: applyImmediately,
            });
            setLogPreview(res);
            if (applyImmediately) {
                message.success("Đã cập nhật ngưỡng ma sát & bản đồ màn hình từ nhật ký thao tác thật.");
                await onCompleted();
            } else {
                message.success(`Đã trích xuất ${res.behavior_profile.total_events} sự kiện thao tác thật.`);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể phân tích log thao tác");
        } finally {
            setRunning(false);
        }
    };

    const handleRunSeedBatch = async () => {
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

    const handleFileUpload = (file: File) => {
        const reader = new FileReader();
        reader.onload = () => {
            setBatchRaw(String(reader.result || ""));
            if (file.name.toLowerCase().endsWith(".jsonl") || file.name.toLowerCase().endsWith(".json")) {
                setBatchFmt("jsonl");
            } else {
                setBatchFmt("csv");
            }
            setBatchPreview(null);
        };
        reader.readAsText(file, "utf-8");
    };

    return (
        <Modal
            title={
                <Space>
                    <SafetyCertificateOutlined style={{ color: "#1677ff" }} />
                    <span>Real-Human Grounding Studio (Neo Con Người Thật · Kiểm toán PII & Chất lượng)</span>
                </Space>
            }
            open={open}
            onCancel={onClose}
            footer={null}
            width={920}
        >
            <Tabs
                activeKey={tabKey}
                onChange={(k) => {
                    const next = k as typeof tabKey;
                    setTabKey(next);
                    if (next === "lab_memory") {
                        void refreshLabMemory();
                    }
                }}
                items={[
                    {
                        key: "guided",
                        label: (
                            <Space size={4}>
                                <FileTextOutlined />
                                <span>1. Phỏng vấn 6 Mô-đun</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="info"
                                    showIcon
                                    message="Khung Phỏng vấn sâu 6 Mô-đun (Chuẩn Stanford 1,000 People + Kiểm toán PII INV-H07)"
                                    description="Hệ thống tự động che SĐT, Email, CCCD (và tùy chọn mã căn hộ) trước khi chưng cất Bản sắc 3 lớp và chấm Grounding Quality Score (0–100)."
                                    action={
                                        templates?.sample_guided_modules && (
                                            <Button
                                                size="small"
                                                onClick={() => {
                                                    setGuidedModules({ ...templates.sample_guided_modules });
                                                    setGuidedPreview(null);
                                                }}
                                            >
                                                Điền nhanh mẫu thực địa
                                            </Button>
                                        )
                                    }
                                />
                                <Row gutter={[12, 8]}>
                                    <Col xs={24} md={10}>
                                        <Text strong style={{ fontSize: 12 }}>Nhân vật đích:</Text>
                                        <Select
                                            style={{ width: "100%", marginTop: 4 }}
                                            value={effectiveTargetPersonaId}
                                            onChange={setTargetPersonaId}
                                            options={personas.map((p) => ({
                                                value: p.id,
                                                label: `#${p.agent_id} ${p.full_name} (${p.role_title})`,
                                            }))}
                                        />
                                    </Col>
                                    <Col xs={24} md={8}>
                                        <Text strong style={{ fontSize: 12 }}>Mã đồng thuận (consent_id *):</Text>
                                        <Input
                                            style={{ marginTop: 4 }}
                                            value={consentId}
                                            onChange={(e) => setConsentId(e.target.value)}
                                        />
                                    </Col>
                                    <Col xs={24} md={6}>
                                        <Text strong style={{ fontSize: 12, display: "block" }}>Ẩn luôn mã căn hộ:</Text>
                                        <Switch
                                            style={{ marginTop: 8 }}
                                            checked={scrubApt}
                                            onChange={setScrubApt}
                                            checkedChildren="Ẩn căn hộ"
                                            unCheckedChildren="Giữ"
                                        />
                                    </Col>
                                </Row>

                                <Row gutter={[12, 10]}>
                                    {(templates?.guided_modules || []).map((mod) => (
                                        <Col xs={24} md={12} key={mod.key}>
                                            <Text strong style={{ fontSize: 12 }}>{mod.title_vi}</Text>
                                            <div style={{ fontSize: 11, color: "#64748b", marginBottom: 4 }}>
                                                {mod.prompt_vi}
                                            </div>
                                            <TextArea
                                                rows={2}
                                                value={guidedModules[mod.key] || ""}
                                                onChange={(e) =>
                                                    setGuidedModules((prev) => ({ ...prev, [mod.key]: e.target.value }))
                                                }
                                                placeholder={mod.placeholder}
                                            />
                                        </Col>
                                    ))}
                                </Row>

                                <Space wrap>
                                    <Button loading={running} onClick={() => void handleGuidedRun(false)}>
                                        Kiểm chứng PII &amp; Chấm điểm Chất lượng (Dry-run)
                                    </Button>
                                    <Button type="primary" loading={running} onClick={() => void handleGuidedRun(true)}>
                                        Lưu Bản sắc 3 lớp vào Persona
                                    </Button>
                                </Space>

                                {guidedPreview && (
                                    <Card
                                        size="small"
                                        style={{ background: "#f6ffed", borderColor: "#b7eb8f" }}
                                        title={
                                            <Space wrap>
                                                <CheckCircleOutlined style={{ color: "#52c41a" }} />
                                                <span>Báo cáo Kiểm chứng Grounding</span>
                                                <Tag color={GRADE_COLOR[guidedPreview.quality.grade] || "blue"}>
                                                    Điểm Chất lượng: {guidedPreview.quality.score_0_100}/100 ({guidedPreview.quality.grade})
                                                </Tag>
                                                <Tag color="orange">{guidedPreview.calibration_label}</Tag>
                                            </Space>
                                        }
                                    >
                                        <Row gutter={[12, 8]}>
                                            <Col xs={24} md={10}>
                                                <Progress
                                                    percent={guidedPreview.quality.score_0_100}
                                                    status={guidedPreview.quality.score_0_100 >= 70 ? "success" : "normal"}
                                                />
                                                <Space direction="vertical" size={4} style={{ width: "100%", marginTop: 6 }}>
                                                    {guidedPreview.quality.checks.map((ck) => (
                                                        <div key={ck.key} style={{ fontSize: 12 }}>
                                                            {ck.passed ? (
                                                                <CheckCircleOutlined style={{ color: "#52c41a", marginRight: 6 }} />
                                                            ) : (
                                                                <CloseCircleOutlined style={{ color: "#faad14", marginRight: 6 }} />
                                                            )}
                                                            <Text strong>{ck.label_vi}: </Text>
                                                            <Text type="secondary">{ck.detail_vi}</Text>
                                                        </div>
                                                    ))}
                                                </Space>
                                            </Col>
                                            <Col xs={24} md={14}>
                                                <Space wrap style={{ marginBottom: 6 }}>
                                                    <Tag color="green">SĐT đã che: {guidedPreview.audit.redaction_counts?.phone || 0}</Tag>
                                                    <Tag color="green">Email đã che: {guidedPreview.audit.redaction_counts?.email || 0}</Tag>
                                                    <Tag color="green">CCCD đã che: {guidedPreview.audit.redaction_counts?.id_number || 0}</Tag>
                                                    <Tag color="green">Căn hộ đã che: {guidedPreview.audit.redaction_counts?.apartment_code || 0}</Tag>
                                                </Space>
                                                <Paragraph
                                                    style={{
                                                        fontSize: 12,
                                                        background: "#fff",
                                                        padding: 8,
                                                        borderRadius: 6,
                                                        border: "1px solid #d9f7be",
                                                        maxHeight: 150,
                                                        overflowY: "auto",
                                                        marginBottom: 0,
                                                    }}
                                                >
                                                    {guidedPreview.audit.redacted_preview}
                                                </Paragraph>
                                            </Col>
                                        </Row>
                                    </Card>
                                )}
                            </Space>
                        ),
                    },
                    {
                        key: "batch_csv",
                        label: (
                            <Space size={4}>
                                <CloudUploadOutlined />
                                <span>2. Nạp hàng loạt CSV/JSONL</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="info"
                                    showIcon
                                    message="Nạp 15–30+ hồ sơ người thật từ CSV / JSONL có Bảng Kiểm chứng Trước khi Lưu"
                                    description="Mỗi dòng tự động đối soát consent_id, tẩy PII, đối chiếu vào Persona theo agent_id / role_code, tách điểm Holdout và chấm Grounding Quality Score."
                                    action={
                                        templates?.sample_batch_csv && (
                                            <Button
                                                size="small"
                                                type="primary"
                                                ghost
                                                onClick={() => {
                                                    setBatchFmt("csv");
                                                    setBatchRaw(templates.sample_batch_csv);
                                                    setBatchPreview(null);
                                                }}
                                            >
                                                Dùng bộ mẫu 5 người thật MulberryLane
                                            </Button>
                                        )
                                    }
                                />
                                <Row gutter={[12, 8]} align="bottom">
                                    <Col xs={24} sm={6}>
                                        <Text strong style={{ fontSize: 12 }}>Định dạng:</Text>
                                        <Select
                                            style={{ width: "100%", marginTop: 4 }}
                                            value={batchFmt}
                                            onChange={(v) => setBatchFmt(v)}
                                            options={[
                                                { value: "csv", label: "CSV (Bảng khảo sát)" },
                                                { value: "jsonl", label: "JSONL (Mỗi dòng 1 JSON)" },
                                            ]}
                                        />
                                    </Col>
                                    <Col xs={24} sm={8}>
                                        <Text strong style={{ fontSize: 12 }}>consent_id mặc định (nếu thiếu):</Text>
                                        <Input
                                            style={{ marginTop: 4 }}
                                            value={batchDefaultConsent}
                                            onChange={(e) => setBatchDefaultConsent(e.target.value)}
                                        />
                                    </Col>
                                    <Col xs={12} sm={5}>
                                        <Text strong style={{ fontSize: 12, display: "block" }}>Ẩn mã căn hộ:</Text>
                                        <Switch style={{ marginTop: 8 }} checked={batchScrubApt} onChange={setBatchScrubApt} />
                                    </Col>
                                    <Col xs={12} sm={5}>
                                        <label style={{ display: "inline-block" }}>
                                            <input
                                                type="file"
                                                accept=".csv,.jsonl,.json,.txt"
                                                style={{ display: "none" }}
                                                onChange={(e) => {
                                                    const f = e.target.files?.[0];
                                                    if (f) handleFileUpload(f);
                                                }}
                                            />
                                            <Button icon={<CloudUploadOutlined />} size="middle">
                                                Chọn file
                                            </Button>
                                        </label>
                                    </Col>
                                </Row>

                                <TextArea
                                    rows={6}
                                    value={batchRaw}
                                    onChange={(e) => setBatchRaw(e.target.value)}
                                    placeholder="Dán CSV (agent_id,role_code,consent_id,work_context,software_habits,...) hoặc chọn file..."
                                    style={{ fontFamily: "monospace", fontSize: 11 }}
                                />

                                <Space wrap>
                                    <Button loading={running} onClick={() => void handleBatchImport(false)}>
                                        Chạy Dry-Run Kiểm chứng PII &amp; Chất lượng
                                    </Button>
                                    <Button
                                        type="primary"
                                        loading={running}
                                        disabled={!batchPreview || batchPreview.valid_count === 0}
                                        onClick={() => void handleBatchImport(true)}
                                    >
                                        Áp dụng Lưu Hàng loạt ({batchPreview?.valid_count || 0} hồ sơ)
                                    </Button>
                                </Space>

                                {batchPreview && (
                                    <Card
                                        size="small"
                                        title={
                                            <Space wrap>
                                                <span>Kết quả Kiểm toán Lô ({batchPreview.valid_count}/{batchPreview.total_rows} hợp lệ)</span>
                                                <Tag color="blue">Chất lượng TB: {batchPreview.mean_quality_score}/100</Tag>
                                                <Tag color="green">
                                                    PII đã tẩy: SĐT={batchPreview.total_redactions.phone || 0}, Email={batchPreview.total_redactions.email || 0}, CCCD={batchPreview.total_redactions.id_number || 0}, Căn hộ={batchPreview.total_redactions.apartment_code || 0}
                                                </Tag>
                                                <Tag color="purple">Holdout tách được: {batchPreview.holdout_distribution.length} điểm</Tag>
                                            </Space>
                                        }
                                    >
                                        <Table<RealHumanBatchImportItem>
                                            size="small"
                                            pagination={false}
                                            rowKey="row_index"
                                            scroll={{ x: 700 }}
                                            dataSource={batchPreview.items}
                                            columns={[
                                                {
                                                    title: "Đối tượng khớp",
                                                    key: "p",
                                                    render: (_, r) => (
                                                        <div>
                                                            <Text strong style={{ fontSize: 12 }}>
                                                                #{r.agent_id ?? "?"} {r.full_name || r.role_code}
                                                            </Text>
                                                            <div style={{ fontSize: 11, color: "#64748b" }}>
                                                                {r.consent_id || "Thiếu consent_id"}
                                                            </div>
                                                        </div>
                                                    ),
                                                },
                                                {
                                                    title: "PII đã che",
                                                    key: "pii",
                                                    width: 140,
                                                    render: (_, r) => {
                                                        const tot = Object.values(r.redaction_counts || {}).reduce((a, b) => a + b, 0);
                                                        return (
                                                            <Tag color={r.quality.pii_residual_detected ? "red" : "green"}>
                                                                Che {tot} · Dư 0
                                                            </Tag>
                                                        );
                                                    },
                                                },
                                                {
                                                    title: "Mô-đun",
                                                    key: "mod",
                                                    width: 90,
                                                    render: (_, r) => `${r.quality.modules_filled}/${r.quality.total_modules}`,
                                                },
                                                {
                                                    title: "Holdout",
                                                    key: "ho",
                                                    width: 90,
                                                    render: (_, r) =>
                                                        r.holdout_score !== null && r.holdout_score !== undefined ? (
                                                            <Tag color="purple">{r.holdout_score}</Tag>
                                                        ) : (
                                                            "—"
                                                        ),
                                                },
                                                {
                                                    title: "Chất lượng",
                                                    key: "q",
                                                    width: 125,
                                                    render: (_, r) =>
                                                        r.ok ? (
                                                            <Tag color={GRADE_COLOR[r.quality.grade] || "blue"}>
                                                                {r.quality.score_0_100}/100 ({r.quality.grade})
                                                            </Tag>
                                                        ) : (
                                                            <Tag color="red">LỖI: {r.error}</Tag>
                                                        ),
                                                },
                                            ]}
                                        />
                                    </Card>
                                )}
                            </Space>
                        ),
                    },
                    {
                        key: "behavior_log",
                        label: (
                            <Space size={4}>
                                <DesktopOutlined />
                                <span>3. Nhật ký Thao tác Thật (GUM)</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="info"
                                    showIcon
                                    message="Observed Computer-Use Log Importer (Kiểu GUM)"
                                    description="Nhập nhật ký thao tác thật của nhân sự trên phần mềm (JSONL) để tự động trích xuất độ lì thử lại (retry tolerance), tỷ lệ bỏ cuộc, màn hình thành thạo và màn hình hay vấp lỗi."
                                    action={
                                        templates?.sample_behavior_log_jsonl && (
                                            <Button
                                                size="small"
                                                onClick={() => {
                                                    setLogRaw(templates.sample_behavior_log_jsonl);
                                                    setLogPreview(null);
                                                }}
                                            >
                                                Điền mẫu log thao tác thật
                                            </Button>
                                        )
                                    }
                                />
                                <div>
                                    <Text strong style={{ fontSize: 12 }}>Áp dụng cho nhân vật:</Text>
                                    <Select
                                        style={{ width: "100%", marginTop: 4 }}
                                        value={effectiveLogPersonaId}
                                        onChange={setLogPersonaId}
                                        options={personas.map((p) => ({
                                            value: p.id,
                                            label: `#${p.agent_id} ${p.full_name} (${p.role_title})`,
                                        }))}
                                    />
                                </div>
                                <TextArea
                                    rows={6}
                                    value={logRaw}
                                    onChange={(e) => setLogRaw(e.target.value)}
                                    placeholder='{"screen": "/login", "action": "login_web_app", "ok": false, "channel": "web", "abandoned": true}'
                                    style={{ fontFamily: "monospace", fontSize: 11 }}
                                />
                                <Space wrap>
                                    <Button loading={running} onClick={() => void handleBehaviorLog(false)}>
                                        Phân tích Xem trước (Dry-run)
                                    </Button>
                                    <Button type="primary" loading={running} onClick={() => void handleBehaviorLog(true)}>
                                        Cập nhật Ngưỡng Ma sát &amp; Bản đồ Màn hình
                                    </Button>
                                </Space>

                                {logPreview && (
                                    <Card size="small" style={{ background: "#f0f5ff", borderColor: "#adc6ff" }} title="Tín hiệu Hành vi Trích xuất từ Log Thật">
                                        <Space wrap style={{ marginBottom: 8 }}>
                                            <Tag color="blue">Tổng sự kiện: {logPreview.behavior_profile.total_events}</Tag>
                                            <Tag color="volcano">Tỷ lệ lỗi: {(logPreview.behavior_profile.error_rate * 100).toFixed(0)}%</Tag>
                                            <Tag color="red">Tỷ lệ bỏ cuộc: {(logPreview.behavior_profile.observed_abandon_rate * 100).toFixed(0)}%</Tag>
                                            <Tag color="purple">Ngưỡng thử lại: {logPreview.behavior_profile.observed_retry_tolerance} lần</Tag>
                                            <Tag color="geekblue">Kênh ưu tiên: {logPreview.behavior_profile.preferred_channel}</Tag>
                                        </Space>
                                        <div style={{ fontSize: 12, marginBottom: 4 }}>
                                            <Text strong>Màn hình thành thạo: </Text>
                                            {logPreview.behavior_profile.known_screens.length > 0
                                                ? logPreview.behavior_profile.known_screens.map((s) => <Tag color="green" key={s}>{s}</Tag>)
                                                : "—"}
                                        </div>
                                        <div style={{ fontSize: 12, marginBottom: 6 }}>
                                            <Text strong>Màn hình hay vấp lỗi: </Text>
                                            {logPreview.behavior_profile.struggling_screens.length > 0
                                                ? logPreview.behavior_profile.struggling_screens.map((s) => <Tag color="red" key={s}>{s}</Tag>)
                                                : "—"}
                                        </div>
                                        {logPreview.behavior_profile.derived_quirks_vi.map((q, i) => (
                                            <div key={i} style={{ fontSize: 12, color: "#334155" }}>• {q}</div>
                                        ))}
                                    </Card>
                                )}
                            </Space>
                        ),
                    },
                    {
                        key: "seed_batch",
                        label: (
                            <Space size={4}>
                                <ThunderboltOutlined />
                                <span>4. Làm giàu Khám phá (Seed)</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="warning"
                                    showIcon
                                    message="Minh bạch chuẩn khoa học: Khám phá — Chưa hiệu chỉnh người thật"
                                    description="Tự động tạo lớp tính cách gốc (L0), tiểu sử + mâu thuẫn nội tại + ngưỡng ma sát (L1), tâm thế ngày đầu (L2) gắn nhãn UNVERIFIED_EXPLORATORY."
                                />
                                <Radio.Group value={batchMode} onChange={(e) => setBatchMode(e.target.value)}>
                                    <Space direction="vertical">
                                        <Radio value="exploratory_enriched">
                                            <b>Làm giàu khám phá</b> — Đa dạng hóa theo vai trò, độ tuổi &amp; đặc trưng dự án
                                        </Radio>
                                        <Radio value="survey_anchored">
                                            <b>Neo theo phân phối khảo sát</b> — Neo nhân vật theo nhóm đặc trưng khảo sát đô thị
                                        </Radio>
                                    </Space>
                                </Radio.Group>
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
                                                Tắt tùy chọn này để giữ nguyên những nhân vật bạn đã nạp phỏng vấn thật.
                                            </Text>
                                        </div>
                                    </div>
                                    <Switch checked={overwriteExisting} onChange={setOverwriteExisting} />
                                </div>
                                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                                    <Button onClick={onClose}>Đóng</Button>
                                    <Button type="primary" loading={running} onClick={() => void handleRunSeedBatch()}>
                                        Thực hiện Làm giàu
                                    </Button>
                                </div>
                            </Space>
                        ),
                    },
                    {
                        key: "lab_memory",
                        label: (
                            <Space size={4}>
                                <DatabaseOutlined />
                                <span>5. Bộ nhớ Phòng Lab ({labTotal})</span>
                            </Space>
                        ),
                        children: (
                            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                <Alert
                                    type="warning"
                                    showIcon
                                    message="Bộ nhớ Phòng Lab Tích lũy — Luôn gắn nhãn UNVERIFIED_EXPLORATORY (INV-H05)"
                                    description="Dữ liệu do AI sinh và ghi chú vận hành tích lũy dần qua các phiên chạy được ẩn danh PII tự động (INV-H07) và giới hạn LRU tối đa 500 bản ghi/dự án (FND-08)."
                                />
                                {labError && <Alert type="error" showIcon message={labError} />}
                                <Card size="small" title={`Hạn mức lưu trữ LRU: ${labTotal} / ${labMaxQuota} bản ghi`}>
                                    <Progress
                                        percent={Math.min(100, Math.round((labTotal / Math.max(1, labMaxQuota)) * 100))}
                                        status={labTotal >= labMaxQuota ? "exception" : "active"}
                                        size="small"
                                    />
                                    <Space wrap style={{ marginTop: 8 }}>
                                        <Button type="primary" loading={labBusy} onClick={() => void handleGenerateLabMemory()}>
                                            AI Sinh 6 mẫu Phòng Lab theo ngữ cảnh dự án
                                        </Button>
                                        <Button loading={labBusy} onClick={() => void refreshLabMemory()}>
                                            Tải danh sách ({labRecords.length})
                                        </Button>
                                    </Space>
                                </Card>
                                <Card size="small" title="Bồi đắp thêm Ghi chú / Quan sát Vận hành mới">
                                    <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                        <Input
                                            value={labTopic}
                                            onChange={(e) => setLabTopic(e.target.value)}
                                            placeholder="Chủ đề (vd: peak_hour_queue, tool_readiness...)"
                                        />
                                        <TextArea
                                            rows={3}
                                            value={labNoteText}
                                            onChange={(e) => setLabNoteText(e.target.value)}
                                            placeholder="Nhập quan sát thực tế hoặc tình huống vận hành mới (SĐT/Email/CCCD sẽ tự động ẩn danh)..."
                                        />
                                        <Button type="default" loading={labBusy} onClick={() => void handleIngestLabNote()}>
                                            Lưu tích lũy vào Bộ nhớ Phòng Lab
                                        </Button>
                                    </Space>
                                </Card>
                                {labRecords.length === 0 ? (
                                    <Empty description="Chưa có bản ghi Bộ nhớ Phòng Lab nào. Bấm 'AI Sinh 6 mẫu' hoặc nhập ghi chú ở trên." />
                                ) : (
                                    <div style={{ maxHeight: 260, overflowY: "auto" }}>
                                        <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                            {labRecords.map((rec) => (
                                                <Card key={rec.id} size="small">
                                                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                                                        <div>
                                                            <Space wrap size={4} style={{ marginBottom: 4 }}>
                                                                <Tag color="orange" style={{ margin: 0 }}>{rec.calibration_label}</Tag>
                                                                <Tag color="blue" style={{ margin: 0 }}>{rec.source_type}</Tag>
                                                                <Tag style={{ margin: 0 }}>{rec.topic}</Tag>
                                                            </Space>
                                                            <div style={{ fontSize: 12, color: "#1e293b" }}>{rec.content}</div>
                                                        </div>
                                                        <Popconfirm
                                                            title="Xóa bản ghi này?"
                                                            okText="Xóa"
                                                            cancelText="Hủy"
                                                            onConfirm={() => void handleDeleteLabRecord(rec.id)}
                                                        >
                                                            <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                                                        </Popconfirm>
                                                    </div>
                                                </Card>
                                            ))}
                                        </Space>
                                    </div>
                                )}
                            </Space>
                        ),
                    },
                ]}
            />
        </Modal>
    );
};
