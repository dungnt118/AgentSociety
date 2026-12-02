import {
    DeleteOutlined,
    PlusOutlined,
    TeamOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Divider,
    Form,
    Input,
    Modal,
    Row,
    Select,
    Space,
    Switch,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useEffect, useMemo, useState } from "react";
import {
    ResearchActivityCategory,
    ResearchDashboardConfig,
    ResearchDashboardConfigInput,
    ResearchInstrumentQuestion,
    ResearchTargetSelector,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Text } = Typography;

export interface LightweightPersonaOption {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title?: string;
    department?: string;
    group_type?: string;
    software_access_enabled?: boolean;
}

interface ResearchDashboardEditorModalProps {
    open: boolean;
    projectId: string;
    initialDashboard: ResearchDashboardConfig | null;
    personas: LightweightPersonaOption[];
    onClose: () => void;
    onSaved: (saved: ResearchDashboardConfig) => void;
}

const DEFAULT_ACTIVITY_CATS: ResearchActivityCategory[] = [
    { key: "software_usage", label: "Sử dụng Phần mềm QLTN" },
    { key: "support_helpdesk", label: "Hỗ trợ CSKH Thần Nông" },
    { key: "internal_collaboration", label: "Phối hợp Nội bộ BQL" },
    { key: "field_operations", label: "Kiểm tra Hiện trường & Sự vụ" },
    { key: "finance_policy", label: "Tài chính, Công nợ & Chính sách" },
    { key: "community_living", label: "Đời sống & Phản ánh Cư dân" },
];

export const ResearchDashboardEditorModal: React.FC<ResearchDashboardEditorModalProps> = ({
    open,
    projectId,
    initialDashboard,
    personas,
    onClose,
    onSaved,
}) => {
    const [saving, setSaving] = useState(false);
    const [templates, setTemplates] = useState<
        Array<Omit<ResearchDashboardConfigInput, "enabled" | "auto_run_post_simulation"> & { template_id: string }>
    >([]);

    const [name, setName] = useState("");
    const [description, setDescription] = useState("");
    const [researchTopic, setResearchTopic] = useState("");
    const [enabled, setEnabled] = useState(true);
    const [autoRun, setAutoRun] = useState(true);
    const [toneMode, setToneMode] = useState<"candid_unfiltered" | "balanced_professional">("candid_unfiltered");

    const [selector, setSelector] = useState<ResearchTargetSelector>({
        mode: "custom_agents",
        agent_ids: [],
        group_types: [],
        role_codes: [],
        departments: [],
        software_access_only: null,
        exclude_agent_ids: [],
    });
    const [categories, setCategories] = useState<ResearchActivityCategory[]>(DEFAULT_ACTIVITY_CATS);
    const [questions, setQuestions] = useState<ResearchInstrumentQuestion[]>([]);

    useEffect(() => {
        if (!open) return;
        const timer = window.setTimeout(() => {
            urbanSimApi
                .getResearchDashboardTemplates()
                .then((tpls) => setTemplates(tpls))
                .catch(() => undefined);

            if (initialDashboard) {
                setName(initialDashboard.name);
                setDescription(initialDashboard.description || "");
                setResearchTopic(initialDashboard.research_topic || "");
                setEnabled(Boolean(initialDashboard.enabled));
                setAutoRun(Boolean(initialDashboard.auto_run_post_simulation));
                setToneMode(initialDashboard.tone_mode || "candid_unfiltered");
                setSelector({
                    mode: initialDashboard.target_selector?.mode || "custom_agents",
                    agent_ids: initialDashboard.target_selector?.agent_ids || [],
                    group_types: initialDashboard.target_selector?.group_types || [],
                    role_codes: initialDashboard.target_selector?.role_codes || [],
                    departments: initialDashboard.target_selector?.departments || [],
                    software_access_only: initialDashboard.target_selector?.software_access_only ?? null,
                    exclude_agent_ids: initialDashboard.target_selector?.exclude_agent_ids || [],
                });
                setCategories(
                    initialDashboard.activity_categories?.length
                        ? initialDashboard.activity_categories
                        : DEFAULT_ACTIVITY_CATS
                );
                setQuestions(initialDashboard.questions || []);
            } else {
                setName("");
                setDescription("");
                setResearchTopic("");
                setEnabled(true);
                setAutoRun(true);
                setToneMode("candid_unfiltered");
                setSelector({
                    mode: "custom_agents",
                    agent_ids: [],
                    group_types: [],
                    role_codes: [],
                    departments: [],
                    software_access_only: null,
                    exclude_agent_ids: [],
                });
                setCategories(DEFAULT_ACTIVITY_CATS.slice(0, 3));
                setQuestions([
                    {
                        id: "q_1",
                        label: "Đánh giá vấn đề nghiên cứu",
                        category_key: "software_usage",
                        prompt: "Trong ca vừa qua, cảm nhận thẳng thắn nhất của bạn là gì? Hãy nêu rõ điểm hài lòng hoặc bực bội nhất.",
                        metric_type: "likert_1_7",
                        scale_min: 1,
                        scale_max: 7,
                        polarity: "positive_high",
                        options: [],
                        require_verbatim_quote: true,
                    },
                ]);
            }
        }, 0);
        return () => window.clearTimeout(timer);
    }, [open, initialDashboard]);

    const roleOptions = useMemo(() => {
        const set = new Set<string>();
        personas.forEach((p) => {
            if (p.role_code) set.add(p.role_code);
        });
        return Array.from(set).map((rc) => ({ value: rc, label: rc }));
    }, [personas]);

    const deptOptions = useMemo(() => {
        const set = new Set<string>();
        personas.forEach((p) => {
            if (p.department) set.add(p.department);
        });
        return Array.from(set).map((d) => ({ value: d, label: d }));
    }, [personas]);

    const matchedPreview = useMemo(() => {
        const excluded = new Set(selector.exclude_agent_ids || []);
        let list: LightweightPersonaOption[] = [];
        if (selector.mode === "all") {
            list = [...personas];
        } else if (selector.mode === "custom_agents") {
            const wanted = new Set(selector.agent_ids || []);
            list = personas.filter((p) => wanted.has(p.agent_id));
        } else if (selector.mode === "group_type") {
            const wanted = new Set((selector.group_types || []).map((g) => g.toUpperCase()));
            list = personas.filter((p) => wanted.has(String(p.group_type || "").toUpperCase()));
        } else if (selector.mode === "role_codes") {
            const wanted = new Set((selector.role_codes || []).map((r) => r.toUpperCase()));
            list = personas.filter((p) => wanted.has(String(p.role_code || "").toUpperCase()));
        } else if (selector.mode === "departments") {
            const wanted = new Set((selector.departments || []).map((d) => d.toLowerCase()));
            list = personas.filter((p) => wanted.has(String(p.department || "").toLowerCase()));
        } else if (selector.mode === "software_access") {
            const wantAcc = selector.software_access_only !== false;
            list = personas.filter((p) => Boolean(p.software_access_enabled) === wantAcc);
        }
        return list.filter((p) => !excluded.has(p.agent_id)).sort((a, b) => a.agent_id - b.agent_id);
    }, [personas, selector]);

    const applyTemplate = (tplId: string) => {
        const tpl = templates.find((t) => t.template_id === tplId);
        if (!tpl) return;
        setName(tpl.name);
        setDescription(tpl.description || "");
        setResearchTopic(tpl.research_topic || "");
        setToneMode(tpl.tone_mode || "candid_unfiltered");
        setSelector(tpl.target_selector);
        setCategories(tpl.activity_categories?.length ? tpl.activity_categories : DEFAULT_ACTIVITY_CATS);
        setQuestions(tpl.questions || []);
        message.success(`Đã nạp mẫu "${tpl.name}"`);
    };

    const handleSave = async () => {
        if (!name.trim()) {
            message.warning("Vui lòng nhập tên Bộ Dashboard.");
            return;
        }
        if (questions.length === 0) {
            message.warning("Vui lòng thêm ít nhất 1 câu hỏi nghiên cứu.");
            return;
        }
        const payload: ResearchDashboardConfigInput = {
            name: name.trim(),
            description: description.trim(),
            research_topic: researchTopic.trim(),
            enabled,
            auto_run_post_simulation: autoRun,
            tone_mode: toneMode,
            target_selector: selector,
            activity_categories: categories,
            questions,
            sort_order: initialDashboard?.sort_order ?? 0,
        };
        setSaving(true);
        try {
            const res = initialDashboard
                ? await urbanSimApi.updateResearchDashboard(projectId, initialDashboard.id, payload)
                : await urbanSimApi.createResearchDashboard(projectId, payload);
            message.success(initialDashboard ? "Đã cập nhật Bộ Dashboard" : "Đã tạo Bộ Dashboard mới");
            onSaved(res.dashboard);
            onClose();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể lưu Bộ Dashboard");
        } finally {
            setSaving(false);
        }
    };

    return (
        <Modal
            open={open}
            title={
                initialDashboard
                    ? `Chỉnh sửa Bộ Dashboard: ${initialDashboard.name}`
                    : "Thiết kế Bộ Dashboard Nghiên cứu Mới (Tùy chọn Đối tượng)"
            }
            width={880}
            onCancel={onClose}
            onOk={() => void handleSave()}
            okText={initialDashboard ? "Lưu thay đổi" : "Tạo Bộ Dashboard"}
            cancelText="Hủy"
            confirmLoading={saving}
        >
            <Form layout="vertical">
                {!initialDashboard && templates.length > 0 && (
                    <Card size="small" style={{ marginBottom: 12, background: "#f8fafc" }}>
                        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                            <Text strong>Khởi tạo nhanh từ mẫu chuẩn (hoặc tự thiết kế bên dưới):</Text>
                            <Select
                                placeholder="Chọn mẫu Bộ Dashboard..."
                                style={{ width: 360 }}
                                onChange={applyTemplate}
                                options={templates.map((t) => ({
                                    value: t.template_id,
                                    label: t.name,
                                }))}
                            />
                        </Space>
                    </Card>
                )}

                <Row gutter={12}>
                    <Col xs={24} md={14}>
                        <Form.Item label="Tên Bộ Dashboard" required>
                            <Input
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                placeholder="VD: Đánh giá Quản trị Cấp Lãnh đạo (Giám đốc & Trợ lý)"
                            />
                        </Form.Item>
                    </Col>
                    <Col xs={24} md={10}>
                        <Form.Item label="Sắc thái trả lời của Nhân vật">
                            <Select
                                value={toneMode}
                                onChange={setToneMode}
                                options={[
                                    { value: "candid_unfiltered", label: "Thẳng thắn đời thực (Chống lịch sự giả)" },
                                    { value: "balanced_professional", label: "Trung tính chuyên nghiệp" },
                                ]}
                            />
                        </Form.Item>
                    </Col>
                    <Col xs={24} md={16}>
                        <Form.Item label="Chủ đề nghiên cứu trọng tâm">
                            <Input
                                value={researchTopic}
                                onChange={(e) => setResearchTopic(e.target.value)}
                                placeholder="VD: Cảm nhận hiệu quả phần mềm vs làm thủ công"
                            />
                        </Form.Item>
                    </Col>
                    <Col xs={12} md={4}>
                        <Form.Item label="Kích hoạt">
                            <Switch checked={enabled} onChange={setEnabled} />
                        </Form.Item>
                    </Col>
                    <Col xs={12} md={4}>
                        <Form.Item label="Tự chạy cuối Run">
                            <Switch checked={autoRun} onChange={setAutoRun} />
                        </Form.Item>
                    </Col>
                </Row>

                <Divider plain>
                    <Space size={6}>
                        <TeamOutlined />
                        <span>Bộ chọn Tập Đối tượng Áp dụng Riêng (Không ép cả quần thể)</span>
                    </Space>
                </Divider>

                <Row gutter={12}>
                    <Col xs={24} md={10}>
                        <Form.Item label="Phương thức chọn đối tượng">
                            <Select
                                value={selector.mode}
                                onChange={(val) =>
                                    setSelector((prev) => ({
                                        ...prev,
                                        mode: val,
                                    }))
                                }
                                options={[
                                    { value: "custom_agents", label: "Chọn đích danh từng Persona cụ thể" },
                                    { value: "role_codes", label: "Theo Vai trò (role_code)" },
                                    { value: "group_type", label: "Theo Nhóm (BQL / RESIDENT)" },
                                    { value: "departments", label: "Theo Phòng ban / Tòa nhà" },
                                    { value: "software_access", label: "Theo quyền dùng Phần mềm" },
                                    { value: "all", label: "Toàn bộ Persona (kèm loại trừ nếu cần)" },
                                ]}
                            />
                        </Form.Item>
                    </Col>

                    <Col xs={24} md={14}>
                        {selector.mode === "custom_agents" && (
                            <Form.Item label="Chọn đích danh các nhân vật">
                                <Select
                                    mode="multiple"
                                    value={selector.agent_ids}
                                    onChange={(vals) => setSelector((p) => ({ ...p, agent_ids: vals }))}
                                    placeholder="Chọn 1 hoặc nhiều nhân vật (VD: #1 Giám đốc, #2 Trợ lý)..."
                                    options={personas.map((p) => ({
                                        value: p.agent_id,
                                        label: `#${p.agent_id} ${p.full_name} (${p.role_code})`,
                                    }))}
                                />
                            </Form.Item>
                        )}
                        {selector.mode === "group_type" && (
                            <Form.Item label="Chọn Nhóm nhân vật">
                                <Select
                                    mode="multiple"
                                    value={selector.group_types}
                                    onChange={(vals) => setSelector((p) => ({ ...p, group_types: vals }))}
                                    options={[
                                        { value: "BQL", label: "Nhóm Ban Quản Lý (BQL)" },
                                        { value: "RESIDENT", label: "Nhóm Cư dân (RESIDENT)" },
                                    ]}
                                />
                            </Form.Item>
                        )}
                        {selector.mode === "role_codes" && (
                            <Form.Item label="Chọn các Vai trò (role_code)">
                                <Select
                                    mode="multiple"
                                    value={selector.role_codes}
                                    onChange={(vals) => setSelector((p) => ({ ...p, role_codes: vals }))}
                                    options={roleOptions}
                                />
                            </Form.Item>
                        )}
                        {selector.mode === "departments" && (
                            <Form.Item label="Chọn Phòng ban / Khu vực">
                                <Select
                                    mode="multiple"
                                    value={selector.departments}
                                    onChange={(vals) => setSelector((p) => ({ ...p, departments: vals }))}
                                    options={deptOptions}
                                />
                            </Form.Item>
                        )}
                        {selector.mode === "software_access" && (
                            <Form.Item label="Điều kiện quyền sử dụng Phần mềm">
                                <Select
                                    value={selector.software_access_only !== false ? "yes" : "no"}
                                    onChange={(v) =>
                                        setSelector((p) => ({ ...p, software_access_only: v === "yes" }))
                                    }
                                    options={[
                                        { value: "yes", label: "Chỉ nhóm CÓ quyền thao tác phần mềm (software_access=true)" },
                                        { value: "no", label: "Chỉ nhóm KHÔNG thao tác phần mềm" },
                                    ]}
                                />
                            </Form.Item>
                        )}
                    </Col>

                    <Col xs={24}>
                        <Form.Item label="Loại trừ cá nhân (tùy chọn)">
                            <Select
                                mode="multiple"
                                allowClear
                                value={selector.exclude_agent_ids}
                                onChange={(vals) => setSelector((p) => ({ ...p, exclude_agent_ids: vals }))}
                                placeholder="Chọn nhân vật muốn loại khỏi bộ Dashboard này..."
                                options={personas.map((p) => ({
                                    value: p.agent_id,
                                    label: `#${p.agent_id} ${p.full_name}`,
                                }))}
                            />
                        </Form.Item>
                    </Col>
                </Row>

                <Alert
                    type={matchedPreview.length > 0 ? "info" : "warning"}
                    showIcon
                    style={{ marginBottom: 14 }}
                    message={`Xem trước tập đối tượng: Khớp ${matchedPreview.length} / ${personas.length} nhân vật`}
                    description={
                        matchedPreview.length === 0 ? (
                            "Chưa có nhân vật nào được chọn. Hãy chọn ít nhất 1 nhân vật hoặc nhóm đối tượng."
                        ) : (
                            <Space wrap size={4} style={{ marginTop: 4 }}>
                                {matchedPreview.map((p) => (
                                    <Tag key={p.agent_id} color={p.group_type === "BQL" ? "blue" : "purple"}>
                                        #{p.agent_id} {p.full_name}
                                    </Tag>
                                ))}
                            </Space>
                        )
                    }
                />

                <Divider plain>
                    Danh sách Câu hỏi & Tiêu chuẩn Phân loại Cảm xúc ({questions.length})
                </Divider>

                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    {questions.map((q, idx) => (
                        <Card
                            key={`${q.id}-${idx}`}
                            size="small"
                            title={`Câu ${idx + 1}: ${q.label || q.id}`}
                            extra={
                                <Button
                                    size="small"
                                    danger
                                    icon={<DeleteOutlined />}
                                    onClick={() => setQuestions((prev) => prev.filter((_, i) => i !== idx))}
                                />
                            }
                        >
                            <Row gutter={8}>
                                <Col xs={24} md={10}>
                                    <Form.Item label="Tên chỉ số ngắn" style={{ marginBottom: 8 }}>
                                        <Input
                                            value={q.label}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setQuestions((prev) =>
                                                    prev.map((it, i) => (i === idx ? { ...it, label: v } : it))
                                                );
                                            }}
                                        />
                                    </Form.Item>
                                </Col>
                                <Col xs={12} md={7}>
                                    <Form.Item label="Loại hoạt động" style={{ marginBottom: 8 }}>
                                        <Select
                                            value={q.category_key}
                                            onChange={(v) =>
                                                setQuestions((prev) =>
                                                    prev.map((it, i) => (i === idx ? { ...it, category_key: v } : it))
                                                )
                                            }
                                            options={categories.map((c) => ({ value: c.key, label: c.label }))}
                                        />
                                    </Form.Item>
                                </Col>
                                <Col xs={12} md={7}>
                                    <Form.Item label="Kiểu chấm điểm" style={{ marginBottom: 8 }}>
                                        <Select
                                            value={q.metric_type}
                                            onChange={(v) =>
                                                setQuestions((prev) =>
                                                    prev.map((it, i) =>
                                                        i === idx
                                                            ? {
                                                                  ...it,
                                                                  metric_type: v,
                                                                  scale_min: v === "percent_0_100" ? 0 : 1,
                                                                  scale_max: v === "percent_0_100" ? 100 : 7,
                                                              }
                                                            : it
                                                    )
                                                )
                                            }
                                            options={[
                                                { value: "likert_1_7", label: "Thang Likert 1–7" },
                                                { value: "percent_0_100", label: "Thang Phần trăm 0–100%" },
                                                { value: "open_text", label: "Tự luận + Tự động chấm % cảm xúc" },
                                            ]}
                                        />
                                    </Form.Item>
                                </Col>
                                <Col xs={24} md={18}>
                                    <Form.Item label="Nội dung câu hỏi phỏng vấn" style={{ marginBottom: 0 }}>
                                        <Input.TextArea
                                            rows={2}
                                            value={q.prompt}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setQuestions((prev) =>
                                                    prev.map((it, i) => (i === idx ? { ...it, prompt: v } : it))
                                                );
                                            }}
                                        />
                                    </Form.Item>
                                </Col>
                                <Col xs={24} md={6}>
                                    <Form.Item label="Chiều hướng thang điểm" style={{ marginBottom: 0 }}>
                                        <Select
                                            value={q.polarity}
                                            onChange={(v) =>
                                                setQuestions((prev) =>
                                                    prev.map((it, i) => (i === idx ? { ...it, polarity: v } : it))
                                                )
                                            }
                                            options={[
                                                { value: "positive_high", label: "Điểm cao = Tích cực" },
                                                { value: "negative_high", label: "Điểm cao = Bực bội/Áp lực" },
                                            ]}
                                        />
                                    </Form.Item>
                                </Col>
                            </Row>
                        </Card>
                    ))}
                    <Button
                        type="dashed"
                        block
                        icon={<PlusOutlined />}
                        onClick={() =>
                            setQuestions((prev) => [
                                ...prev,
                                {
                                    id: `q_${Date.now().toString(36).slice(-4)}_${prev.length + 1}`,
                                    label: `Câu hỏi ${prev.length + 1}`,
                                    category_key: categories[0]?.key || "software_usage",
                                    prompt: "",
                                    metric_type: "likert_1_7",
                                    scale_min: 1,
                                    scale_max: 7,
                                    polarity: "positive_high",
                                    options: [],
                                    require_verbatim_quote: true,
                                },
                            ])
                        }
                    >
                        Thêm câu hỏi mới vào Bộ Dashboard
                    </Button>
                </Space>
            </Form>
        </Modal>
    );
};
