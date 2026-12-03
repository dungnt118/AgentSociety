import {
    ArrowLeftOutlined,
    DeleteOutlined,
    EditOutlined,
    PlusOutlined,
    SafetyCertificateOutlined,
    SaveOutlined,
    SyncOutlined,
    ThunderboltOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Collapse,
    Drawer,
    Empty,
    Form,
    Grid,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
    Row,
    Select,
    Space,
    Spin,
    Switch,
    Table,
    Tag,
    Typography,
    message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import React, { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
    ConnectorPresetItem,
    ConnectorTestCallResponse,
    urbanSimApi,
    UrbanSimConnector,
    UrbanSimProjectSummary,
    WebAppPresetKey,
    WebAppProfile,
} from "../../services/urbanSimApi";

const { Title, Text, Paragraph } = Typography;
const { TextArea } = Input;

interface ConnectorFormValues {
    connector_key: string;
    name: string;
    description: string;
    connector_type: "REST" | "MCP" | "FEED" | "ATLAS_PRESET";
    preset_id?: string | null;
    base_url: string;
    allowed_hosts_text: string;
    auth_type: "NONE" | "API_KEY_HEADER" | "BEARER" | "BASIC";
    auth_header_name: string;
    auth_secret?: string;
    clear_secret?: boolean;
    trust_level: "TRUSTED_GUIDANCE" | "UNTRUSTED";
    cache_mode: "live" | "record" | "replay" | "frozen";
    mcp_manifest_hash?: string;
    timeout_seconds: number;
    max_concurrency: number;
    quota_per_min: number;
    max_calls_per_sim_hour: number;
    max_response_bytes: number;
    qa_protocol_mode?: "auto" | "sync" | "async_sse";
    bypass_cache?: boolean;
    enabled: boolean;
    operations_json: string;
    access_selector_json: string;
    feed_config_json: string;
}

export default function ConnectorsPage() {
    const { projectId = "" } = useParams();
    const navigate = useNavigate();
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;

    const [loading, setLoading] = useState(true);
    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [connectors, setConnectors] = useState<UrbanSimConnector[]>([]);
    const [presets, setPresets] = useState<ConnectorPresetItem[]>([]);
    const [drawerOpen, setDrawerOpen] = useState(false);
    const [editing, setEditing] = useState<UrbanSimConnector | null>(null);
    const [saving, setSaving] = useState(false);
    const [migratingAtlas, setMigratingAtlas] = useState(false);

    const [testModalConn, setTestModalConn] = useState<UrbanSimConnector | null>(null);
    const [testOpName, setTestOpName] = useState<string>("");
    const [testArgsJson, setTestArgsJson] = useState<string>('{"question": "Xin hướng dẫn quy trình"}');
    const [testMockRawJson, setTestMockRawJson] = useState<string>("");
    const [testLoading, setTestLoading] = useState(false);
    const [testResult, setTestResult] = useState<ConnectorTestCallResponse | null>(null);

    const [form] = Form.useForm<ConnectorFormValues>();
    const [webForm] = Form.useForm<{
        preset_key: WebAppPresetKey;
        enabled: boolean;
        app_name: string;
        default_url: string;
        auth_strategy: "FORM_LOGIN" | "NONE" | "STORAGE_STATE";
        discovery_mode: "AUTO_FORM" | "CUSTOM_SELECTORS";
        guardrail_mode: "READ_ONLY" | "SAFE_WRITE" | "FULL_RBAC";
        record_prefix: string;
        locale: string;
        login_path_markers_text: string;
        username_selectors_text: string;
        password_selectors_text: string;
        submit_selectors_text: string;
        overlay_dismiss_selectors_text: string;
        blocked_keywords_text: string;
        allowed_hosts_text: string;
    }>();
    const [savingWebProfile, setSavingWebProfile] = useState(false);

    const syncWebFormFromProfile = useCallback(
        (prof?: WebAppProfile | null) => {
            if (!prof) return;
            webForm.setFieldsValue({
                preset_key: prof.preset_key,
                enabled: Boolean(prof.enabled),
                app_name: prof.app_name,
                default_url: prof.default_url || "",
                auth_strategy: prof.auth_strategy,
                discovery_mode: prof.discovery_mode,
                guardrail_mode: prof.guardrail_mode,
                record_prefix: prof.record_prefix || "[SIM]",
                locale: prof.locale || "vi-VN",
                login_path_markers_text: (prof.login_path_markers || []).join("\n"),
                username_selectors_text: (prof.username_selectors || []).join("\n"),
                password_selectors_text: (prof.password_selectors || []).join("\n"),
                submit_selectors_text: (prof.submit_selectors || []).join("\n"),
                overlay_dismiss_selectors_text: (prof.overlay_dismiss_selectors || []).join("\n"),
                blocked_keywords_text: (prof.blocked_keywords || []).join("\n"),
                allowed_hosts_text: (prof.allowed_hosts || []).join("\n"),
            });
        },
        [webForm]
    );

    const reloadData = useCallback(async () => {
        if (!projectId) return;
        const [proj, items, presetList] = await Promise.all([
            urbanSimApi.getProject(projectId),
            urbanSimApi.listConnectors(projectId),
            urbanSimApi.listConnectorPresets(projectId),
        ]);
        setProject(proj);
        setConnectors(items);
        setPresets(presetList);
        syncWebFormFromProfile(proj.web_app_profile);
    }, [projectId, syncWebFormFromProfile]);

    const handleSaveWebProfile = async (vals: Record<string, unknown>) => {
        if (!projectId) return;
        const splitLines = (raw: unknown) =>
            String(raw || "")
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean);
        setSavingWebProfile(true);
        try {
            const res = await urbanSimApi.updateWebAppProfile(projectId, {
                preset_key: vals.preset_key as WebAppPresetKey,
                enabled: Boolean(vals.enabled),
                app_name: String(vals.app_name || "Ứng dụng Web").trim(),
                default_url: String(vals.default_url || "").trim(),
                auth_strategy: vals.auth_strategy as WebAppProfile["auth_strategy"],
                discovery_mode: vals.discovery_mode as WebAppProfile["discovery_mode"],
                guardrail_mode: vals.guardrail_mode as WebAppProfile["guardrail_mode"],
                record_prefix: String(vals.record_prefix || "[SIM]").trim(),
                locale: String(vals.locale || "vi-VN").trim(),
                login_path_markers: splitLines(vals.login_path_markers_text),
                username_selectors: splitLines(vals.username_selectors_text),
                password_selectors: splitLines(vals.password_selectors_text),
                submit_selectors: splitLines(vals.submit_selectors_text),
                overlay_dismiss_selectors: splitLines(vals.overlay_dismiss_selectors_text),
                blocked_keywords: splitLines(vals.blocked_keywords_text),
                allowed_hosts: splitLines(vals.allowed_hosts_text),
            });
            setProject(res.project);
            syncWebFormFromProfile(res.web_app_profile);
            message.success("Đã lưu Hồ sơ Ứng dụng Web (SSOT đồng bộ 2 chiều với /atlas)");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu Hồ sơ Web App thất bại");
        } finally {
            setSavingWebProfile(false);
        }
    };

    useEffect(() => {
        let active = true;
        async function init() {
            try {
                await reloadData();
            } catch (err) {
                if (active) {
                    message.error(err instanceof Error ? err.message : "Không tải được danh sách Connector");
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void init();
        return () => {
            active = false;
        };
    }, [reloadData]);

    const openCreateFromPreset = (preset?: ConnectorPresetItem) => {
        setEditing(null);
        const p = preset;
        form.setFieldsValue({
            connector_key: p?.connector_key || "custom_api",
            name: p?.name || "Kết nối API Mới",
            description: p?.description || "",
            connector_type: p?.connector_type || "REST",
            preset_id: p?.preset_id || null,
            base_url: p?.base_url || "https://api.example.com",
            allowed_hosts_text: (p?.allowed_hosts || []).join("\n"),
            auth_type: p?.auth_type || "NONE",
            auth_header_name: p?.auth_header_name || "X-API-KEY",
            auth_secret: "",
            clear_secret: false,
            trust_level: p?.trust_level || "UNTRUSTED",
            cache_mode: p?.cache_mode || "live",
            mcp_manifest_hash: "",
            timeout_seconds: p?.timeout_seconds ?? 30,
            max_concurrency: p?.max_concurrency ?? 3,
            quota_per_min: p?.quota_per_min ?? 25,
            max_calls_per_sim_hour: p?.max_calls_per_sim_hour ?? 12,
            max_response_bytes: p?.max_response_bytes ?? 2_097_152,
            qa_protocol_mode: p?.qa_protocol_mode ?? "auto",
            bypass_cache: Boolean(p?.bypass_cache),
            enabled: true,
            operations_json: JSON.stringify(p?.operations || [], null, 2),
            access_selector_json: JSON.stringify(p?.access_selector || {}, null, 2),
            feed_config_json: p?.feed_config ? JSON.stringify(p.feed_config, null, 2) : "",
        });
        setDrawerOpen(true);
    };

    const openEdit = (conn: UrbanSimConnector) => {
        setEditing(conn);
        form.setFieldsValue({
            connector_key: conn.connector_key,
            name: conn.name,
            description: conn.description,
            connector_type: conn.connector_type,
            preset_id: conn.preset_id || null,
            base_url: conn.base_url,
            allowed_hosts_text: (conn.allowed_hosts || []).join("\n"),
            auth_type: conn.auth_type,
            auth_header_name: conn.auth_header_name,
            auth_secret: "",
            clear_secret: false,
            trust_level: conn.trust_level,
            cache_mode: conn.cache_mode,
            mcp_manifest_hash: conn.mcp_manifest_hash || "",
            timeout_seconds: conn.timeout_seconds,
            max_concurrency: conn.max_concurrency,
            quota_per_min: conn.quota_per_min,
            max_calls_per_sim_hour: conn.max_calls_per_sim_hour,
            max_response_bytes: conn.max_response_bytes,
            qa_protocol_mode: conn.qa_protocol_mode ?? "auto",
            bypass_cache: Boolean(conn.bypass_cache),
            enabled: conn.enabled,
            operations_json: JSON.stringify(conn.operations || [], null, 2),
            access_selector_json: JSON.stringify(conn.access_selector || {}, null, 2),
            feed_config_json: conn.feed_config ? JSON.stringify(conn.feed_config, null, 2) : "",
        });
        setDrawerOpen(true);
    };

    const handleSave = async (values: ConnectorFormValues) => {
        if (!projectId) return;
        let operations: unknown[];
        let accessSelector: Record<string, unknown>;
        let feedConfig: Record<string, unknown> | null = null;
        try {
            operations = JSON.parse(values.operations_json || "[]");
            if (!Array.isArray(operations)) throw new Error("operations phải là mảng JSON.");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "JSON operations không hợp lệ");
            return;
        }
        try {
            accessSelector = JSON.parse(values.access_selector_json || "{}");
        } catch {
            message.error("JSON access_selector không hợp lệ");
            return;
        }
        if (values.feed_config_json && values.feed_config_json.trim()) {
            try {
                feedConfig = JSON.parse(values.feed_config_json);
            } catch {
                message.error("JSON feed_config không hợp lệ");
                return;
            }
        }

        const payload: Record<string, unknown> = {
            connector_key: values.connector_key.trim(),
            name: values.name.trim(),
            description: values.description || "",
            connector_type: values.connector_type,
            preset_id: values.preset_id || null,
            base_url: values.base_url.trim(),
            allowed_hosts: (values.allowed_hosts_text || "")
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean),
            auth_type: values.auth_type,
            auth_header_name: values.auth_header_name || "X-API-KEY",
            trust_level: values.trust_level,
            cache_mode: values.cache_mode,
            mcp_manifest_hash: values.mcp_manifest_hash?.trim() || null,
            timeout_seconds: values.timeout_seconds,
            max_concurrency: values.max_concurrency,
            quota_per_min: values.quota_per_min,
            max_calls_per_sim_hour: values.max_calls_per_sim_hour,
            max_response_bytes: values.max_response_bytes,
            qa_protocol_mode: values.qa_protocol_mode ?? "auto",
            bypass_cache: Boolean(values.bypass_cache),
            enabled: values.enabled,
            operations,
            access_selector: accessSelector,
            feed_config: feedConfig,
        };
        if (values.clear_secret) {
            payload.clear_secret = true;
        } else if (values.auth_secret && values.auth_secret.trim()) {
            payload.auth_secret = values.auth_secret.trim();
        }

        setSaving(true);
        try {
            if (editing) {
                await urbanSimApi.updateConnector(projectId, editing.id, payload);
                message.success("Đã cập nhật Connector.");
            } else {
                await urbanSimApi.createConnector(projectId, payload);
                message.success("Đã tạo Connector mới.");
            }
            setDrawerOpen(false);
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu Connector thất bại");
        } finally {
            setSaving(false);
        }
    };

    const handleToggleEnabled = async (conn: UrbanSimConnector, nextEnabled: boolean) => {
        try {
            await urbanSimApi.updateConnector(projectId, conn.id, { enabled: nextEnabled });
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không đổi được trạng thái");
        }
    };

    const handleDelete = async (conn: UrbanSimConnector) => {
        try {
            await urbanSimApi.deleteConnector(projectId, conn.id);
            message.success(`Đã xóa '${conn.name}'.`);
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa thất bại");
        }
    };

    const handleMigrateAtlas = async () => {
        if (!projectId) return;
        setMigratingAtlas(true);
        try {
            await urbanSimApi.migrateAtlasToConnector(projectId);
            message.success("Đã đồng bộ EvidenceAtlas thành preset Connector 'evidence_atlas'.");
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Đồng bộ Atlas thất bại");
        } finally {
            setMigratingAtlas(false);
        }
    };

    const openTestModal = (conn: UrbanSimConnector) => {
        setTestModalConn(conn);
        setTestOpName(conn.operations?.[0]?.op_name || "");
        setTestArgsJson('{"question": "Hướng dẫn xử lý phản ánh cư dân"}');
        setTestMockRawJson("");
        setTestResult(null);
    };

    const handleRunTestCall = async () => {
        if (!projectId || !testModalConn) return;
        let args: Record<string, unknown>;
        let mockRaw: unknown = undefined;
        try {
            args = testArgsJson.trim() ? JSON.parse(testArgsJson) : {};
        } catch {
            message.error("JSON args không hợp lệ");
            return;
        }
        if (testMockRawJson.trim()) {
            try {
                mockRaw = JSON.parse(testMockRawJson);
            } catch {
                message.error("JSON mock_raw_response không hợp lệ");
                return;
            }
        }
        setTestLoading(true);
        try {
            const res = await urbanSimApi.testCallConnector(projectId, testModalConn.id, {
                operation_name: testOpName,
                args,
                mock_raw_response: mockRaw,
            });
            setTestResult(res);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Thử gọi thất bại");
        } finally {
            setTestLoading(false);
        }
    };

    const columns: ColumnsType<UrbanSimConnector> = [
        {
            title: "Kênh / Connector",
            key: "name",
            render: (_, row) => (
                <Space direction="vertical" size={2}>
                    <Space size={6} wrap>
                        <Text strong>{row.name}</Text>
                        <Tag>{row.connector_key}</Tag>
                    </Space>
                    <Text type="secondary" style={{ fontSize: 12 }}>{row.base_url}</Text>
                </Space>
            ),
        },
        {
            title: "Loại & Bảo mật",
            key: "type_trust",
            render: (_, row) => (
                <Space wrap size={4}>
                    <Tag color="blue">{row.connector_type}</Tag>
                    <Tag color={row.trust_level === "TRUSTED_GUIDANCE" ? "green" : "orange"}>
                        {row.trust_level === "TRUSTED_GUIDANCE" ? "TRUSTED_GUIDANCE" : "UNTRUSTED"}
                    </Tag>
                    <Tag>{row.cache_mode}</Tag>
                </Space>
            ),
        },
        {
            title: "Operations",
            key: "ops",
            render: (_, row) => (
                <Space wrap size={4}>
                    {(row.operations || []).map((op) => (
                        <Tag key={op.op_name} color={op.mode === "WRITE" ? "volcano" : "cyan"}>
                            {op.op_name} ({op.mode})
                        </Tag>
                    ))}
                </Space>
            ),
        },
        {
            title: "Bật",
            key: "enabled",
            width: 80,
            render: (_, row) => (
                <Switch
                    checked={row.enabled}
                    onChange={(val) => void handleToggleEnabled(row, val)}
                />
            ),
        },
        {
            title: "Thao tác",
            key: "actions",
            render: (_, row) => (
                <Space wrap size={6}>
                    <Button
                        size="small"
                        icon={<ThunderboltOutlined />}
                        onClick={() => openTestModal(row)}
                    >
                        Thử gọi
                    </Button>
                    <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(row)}>
                        Sửa
                    </Button>
                    <Popconfirm
                        title={`Xóa Connector '${row.name}'?`}
                        onConfirm={() => void handleDelete(row)}
                    >
                        <Button size="small" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                </Space>
            ),
        },
    ];

    if (loading) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
            </div>
        );
    }

    return (
        <div style={{ padding: isMobile ? 12 : 16, maxWidth: 1280, margin: "0 auto", overflowX: "hidden" }}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between">
                        <Col xs={24} md={14}>
                            <Space wrap>
                                <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/urban-sim")}>
                                    Trung tâm Mô phỏng
                                </Button>
                                <Title level={4} style={{ margin: 0 }}>
                                    Kết nối Bên ngoài (Connectors & Channels)
                                </Title>
                            </Space>
                            <div style={{ marginTop: 4 }}>
                                <Text type="secondary">Dự án: {project?.name}</Text>
                            </div>
                        </Col>
                        <Col xs={24} md={10} style={{ display: "flex", justifyContent: isMobile ? "flex-start" : "flex-end" }}>
                            <Space wrap>
                                <Button
                                    icon={<SyncOutlined />}
                                    loading={migratingAtlas}
                                    onClick={() => void handleMigrateAtlas()}
                                >
                                    Chuyển từ Atlas cũ
                                </Button>
                                <Button
                                    type="primary"
                                    icon={<PlusOutlined />}
                                    onClick={() => openCreateFromPreset(presets[2])}
                                >
                                    Tạo Connector
                                </Button>
                            </Space>
                        </Col>
                    </Row>
                </Card>

                <Alert
                    type="info"
                    showIcon
                    icon={<SafetyCertificateOutlined />}
                    message="Kiến trúc Zero-Hardcode & Phòng thủ Taint Tracking"
                    description="Kênh có trust_level=UNTRUSTED (như RagFlow, REST bên ngoài) sẽ tự động bọc nhãn cảnh báo và bị Taint Tracking chặn bơm nội dung >= 24 ký tự sang thao tác ghi ứng dụng Web."
                />

                <Card
                    size="small"
                    title={
                        <Space wrap>
                            <span>Hồ sơ Ứng dụng Web (WebAppProfile · SSOT)</span>
                            <Tag color={project?.web_app_profile?.enabled === false ? "default" : "blue"}>
                                {project?.web_app_profile?.enabled === false ? "Đang tắt (no_web_app)" : (project?.web_app_profile?.app_name || "Web App")}
                            </Tag>
                        </Space>
                    }
                    extra={
                        <Button size="small" type="link" onClick={() => navigate(`/urban-sim/${projectId}/atlas`)}>
                            Đồng bộ /atlas
                        </Button>
                    }
                >
                    <Form form={webForm} layout="vertical" onFinish={(vals) => void handleSaveWebProfile(vals as unknown as Record<string, unknown>)}>
                        <Row gutter={12}>
                            <Col xs={24} sm={12} md={6}>
                                <Form.Item name="preset_key" label="Preset">
                                    <Select
                                        options={[
                                            { value: "generic_web_app", label: "Generic Web App" },
                                            { value: "no_web_app", label: "Không dùng Web (no_web_app)" },
                                            { value: "demego_qltn_pilot", label: "Demego QLTN Pilot" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={4}>
                                <Form.Item name="enabled" label="Bật Web App" valuePropName="checked">
                                    <Switch />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={7}>
                                <Form.Item name="app_name" label="Tên Ứng dụng Web">
                                    <Input placeholder="vd: CRM Nội bộ / HIS / Portal" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={7}>
                                <Form.Item name="default_url" label="URL mặc định">
                                    <Input placeholder="https://app.example.com" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Form.Item name="auth_strategy" label="Chiến lược Đăng nhập">
                                    <Select
                                        options={[
                                            { value: "FORM_LOGIN", label: "FORM_LOGIN (Tài khoản/MK)" },
                                            { value: "NONE", label: "NONE (Không cần đăng nhập)" },
                                            { value: "STORAGE_STATE", label: "STORAGE_STATE (Phiên lưu sẵn)" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Form.Item name="guardrail_mode" label="Chế độ Guardrail (SSOT)">
                                    <Select
                                        options={[
                                            { value: "SAFE_WRITE", label: "SAFE_WRITE (Khuyên dùng)" },
                                            { value: "READ_ONLY", label: "READ_ONLY (Chỉ đọc)" },
                                            { value: "FULL_RBAC", label: "FULL_RBAC" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Form.Item name="record_prefix" label="Tiền tố ghi mô phỏng">
                                    <Input placeholder="[SIM]" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Form.Item name="locale" label="Ngôn ngữ trình duyệt (BCP-47)">
                                    <Input placeholder="vi-VN" />
                                </Form.Item>
                            </Col>
                        </Row>

                        <Collapse
                            size="small"
                            style={{ marginBottom: 12 }}
                            items={[
                                {
                                    key: "advanced",
                                    label: "Cấu hình nâng cao: CSS Selectors, Login Markers & Từ khóa Guardrail (mỗi dòng 1 mục)",
                                    children: (
                                        <Row gutter={12}>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="discovery_mode" label="Chế độ tìm form đăng nhập">
                                                    <Select
                                                        options={[
                                                            { value: "AUTO_FORM", label: "AUTO_FORM (Tự dò)" },
                                                            { value: "CUSTOM_SELECTORS", label: "CUSTOM_SELECTORS" },
                                                        ]}
                                                    />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="login_path_markers_text" label="Dấu hiệu URL trang login">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="allowed_hosts_text" label="Allowed Hosts (tùy chọn)">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="username_selectors_text" label="Username Selectors">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="password_selectors_text" label="Password Selectors">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24} md={8}>
                                                <Form.Item name="submit_selectors_text" label="Submit / Overlay Close Selectors">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                            <Col xs={24}>
                                                <Form.Item name="blocked_keywords_text" label="Từ khóa nút bị chặn trong SAFE_WRITE">
                                                    <TextArea rows={3} />
                                                </Form.Item>
                                            </Col>
                                        </Row>
                                    ),
                                },
                            ]}
                        />
                        <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={savingWebProfile}>
                            Lưu Hồ sơ Ứng dụng Web
                        </Button>
                    </Form>
                </Card>

                <Card size="small" title="Mẫu Dựng sẵn (Quick Presets)">
                    <Row gutter={[10, 10]}>
                        {presets.map((p) => (
                            <Col xs={24} sm={12} md={8} key={p.preset_id}>
                                <Card
                                    size="small"
                                    hoverable
                                    onClick={() => openCreateFromPreset(p)}
                                    style={{ height: "100%" }}
                                >
                                    <Space direction="vertical" size={4} style={{ width: "100%" }}>
                                        <Space wrap style={{ justifyContent: "space-between", width: "100%" }}>
                                            <Text strong>{p.name}</Text>
                                            <Tag color={p.trust_level === "TRUSTED_GUIDANCE" ? "green" : "orange"}>
                                                {p.connector_type}
                                            </Tag>
                                        </Space>
                                        <Paragraph type="secondary" ellipsis={{ rows: 2 }} style={{ margin: 0, fontSize: 12 }}>
                                            {p.description}
                                        </Paragraph>
                                    </Space>
                                </Card>
                            </Col>
                        ))}
                    </Row>
                </Card>

                <Card size="small" title={`Danh sách Connectors (${connectors.length})`}>
                    {connectors.length === 0 ? (
                        <Empty description="Chưa có Connector nào. Hãy chọn một Preset ở trên hoặc tạo mới." />
                    ) : (
                        <Table
                            rowKey="id"
                            columns={columns}
                            dataSource={connectors}
                            pagination={false}
                            scroll={{ x: "max-content" }}
                        />
                    )}
                </Card>
            </Space>

            <Drawer
                open={drawerOpen}
                title={editing ? `Sửa Connector: ${editing.name}` : "Tạo Connector mới"}
                styles={{ wrapper: { width: isMobile ? "100%" : 720 } }}
                onClose={() => setDrawerOpen(false)}
            >
                <Form form={form} layout="vertical" onFinish={handleSave}>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="connector_key" label="connector_key" rules={[{ required: true }]}>
                                <Input placeholder="vd: ragflow_qa" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="name" label="Tên hiển thị" rules={[{ required: true }]}>
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="connector_type" label="Loại Connector">
                                <Select
                                    options={[
                                        { value: "REST", label: "REST" },
                                        { value: "MCP", label: "MCP" },
                                        { value: "FEED", label: "FEED" },
                                        { value: "ATLAS_PRESET", label: "ATLAS_PRESET" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="trust_level" label="Mức tin cậy (Taint & Policy)">
                                <Select
                                    options={[
                                        { value: "UNTRUSTED", label: "UNTRUSTED (Mặc định - Bật Taint Guard)" },
                                        { value: "TRUSTED_GUIDANCE", label: "TRUSTED_GUIDANCE (Nội bộ tin cậy)" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                    </Row>

                    <Form.Item name="base_url" label="Base URL" rules={[{ required: true }]}>
                        <Input placeholder="https://api.example.com" />
                    </Form.Item>
                    <Form.Item name="description" label="Mô tả">
                        <Input />
                    </Form.Item>

                    <Row gutter={12}>
                        <Col xs={24} sm={8}>
                            <Form.Item name="auth_type" label="Xác thực HTTP">
                                <Select
                                    options={[
                                        { value: "NONE", label: "NONE" },
                                        { value: "API_KEY_HEADER", label: "API_KEY_HEADER" },
                                        { value: "BEARER", label: "BEARER" },
                                        { value: "BASIC", label: "BASIC" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={8}>
                            <Form.Item name="auth_header_name" label="Tên Auth Header">
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={8}>
                            <Form.Item name="cache_mode" label="Chế độ Tape/Cache">
                                <Select
                                    options={[
                                        { value: "live", label: "live" },
                                        { value: "record", label: "record (Ghi tape)" },
                                        { value: "replay", label: "replay (Tái lập strict)" },
                                        { value: "frozen", label: "frozen" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                    </Row>

                    <Form.Item name="auth_secret" label="Secret / API Key (mã hóa Fernet, không lộ sang LLM)">
                        <Input.Password
                            autoComplete="new-password"
                            placeholder={editing?.has_secret ? `${editing.secret_masked} (đã lưu mã hóa)` : "Nhập secret mới"}
                        />
                    </Form.Item>
                    {editing?.has_secret && (
                        <Form.Item name="clear_secret" valuePropName="checked">
                            <Checkbox>Xóa secret đã lưu</Checkbox>
                        </Form.Item>
                    )}

                    <Row gutter={12}>
                        <Col xs={12} sm={6}>
                            <Form.Item name="timeout_seconds" label="Timeout (s)">
                                <InputNumber min={1} max={240} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="max_concurrency" label="Luồng song song">
                                <InputNumber min={1} max={16} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="quota_per_min" label="Quota / phút">
                                <InputNumber min={1} max={5000} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="max_calls_per_sim_hour" label="Calls / giờ sim">
                                <InputNumber min={1} max={120} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={12} sm={6}>
                            <Form.Item name="enabled" label="Kích hoạt" valuePropName="checked">
                                <Switch />
                            </Form.Item>
                        </Col>
                    </Row>

                    <Form.Item noStyle shouldUpdate={(prev, cur) => prev.connector_type !== cur.connector_type}>
                        {({ getFieldValue }) =>
                            getFieldValue("connector_type") === "ATLAS_PRESET" ? (
                                <Row gutter={12}>
                                    <Col xs={24} sm={16}>
                                        <Form.Item name="qa_protocol_mode" label="Chế độ giao thức QA API (Atlas)">
                                            <Select
                                                options={[
                                                    { value: "auto", label: "auto — Sync trước, tự chuyển Async SSE khi 429 quá tải" },
                                                    { value: "async_sse", label: "async_sse — Ưu tiên Async 202 + SSE (/events)" },
                                                    { value: "sync", label: "sync — Chỉ gọi Sync (/qa-bot/ask)" },
                                                ]}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} sm={8}>
                                        <Form.Item name="bypass_cache" label="Bỏ qua Cache 15p" valuePropName="checked">
                                            <Switch />
                                        </Form.Item>
                                    </Col>
                                </Row>
                            ) : null
                        }
                    </Form.Item>

                    <Form.Item name="allowed_hosts_text" label="allowed_hosts (mỗi dòng 1 host)">
                        <TextArea rows={2} placeholder="ragflow.example.com" />
                    </Form.Item>
                    <Form.Item name="mcp_manifest_hash" label="MCP Manifest SHA-256 (tùy chọn)">
                        <Input placeholder="sha256 hex..." />
                    </Form.Item>
                    <Form.Item name="operations_json" label="Operations JSON (Jinja2 sandbox + JMESPath mapping)">
                        <TextArea rows={8} style={{ fontFamily: "monospace", fontSize: 12 }} />
                    </Form.Item>
                    <Form.Item name="access_selector_json" label="Access Selector JSON (group_types, role_codes, write_allowlist_agent_ids)">
                        <TextArea rows={4} style={{ fontFamily: "monospace", fontSize: 12 }} />
                    </Form.Item>
                    <Form.Item name="feed_config_json" label="Feed Config JSON (tùy chọn cho loại FEED)">
                        <TextArea rows={4} style={{ fontFamily: "monospace", fontSize: 12 }} />
                    </Form.Item>

                    <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>
                        Lưu Connector
                    </Button>
                </Form>
            </Drawer>

            <Modal
                open={Boolean(testModalConn)}
                title={`Thử gọi 3 lớp: ${testModalConn?.name || ""}`}
                footer={null}
                width={isMobile ? "96%" : 760}
                onCancel={() => setTestModalConn(null)}
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Row gutter={[12, 12]}>
                        <Col xs={24} sm={10}>
                            <Text strong>Operation</Text>
                            <Select
                                style={{ width: "100%", marginTop: 4 }}
                                value={testOpName}
                                onChange={(val) => setTestOpName(val)}
                                options={(testModalConn?.operations || []).map((o) => ({
                                    value: o.op_name,
                                    label: `${o.op_name} (${o.mode})`,
                                }))}
                            />
                        </Col>
                        <Col xs={24} sm={14}>
                            <Text strong>Tham số `args` (JSON)</Text>
                            <TextArea
                                rows={2}
                                style={{ marginTop: 4, fontFamily: "monospace", fontSize: 12 }}
                                value={testArgsJson}
                                onChange={(e) => setTestArgsJson(e.target.value)}
                            />
                        </Col>
                    </Row>

                    <div>
                        <Text type="secondary" style={{ fontSize: 12 }}>
                            Tùy chọn `mock_raw_response` JSON (để kiểm thử JMESPath & Translator cục bộ không cần mạng):
                        </Text>
                        <TextArea
                            rows={3}
                            style={{ marginTop: 4, fontFamily: "monospace", fontSize: 12 }}
                            placeholder='{"answer": "Giá dịch vụ 1.234.000đ/tháng"}'
                            value={testMockRawJson}
                            onChange={(e) => setTestMockRawJson(e.target.value)}
                        />
                    </div>

                    <Button
                        type="primary"
                        icon={<ThunderboltOutlined />}
                        loading={testLoading}
                        onClick={() => void handleRunTestCall()}
                    >
                        Chạy Thử gọi (Raw → Mapped → Persona-Voice)
                    </Button>

                    {testResult && (
                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                            {testResult.mapping_error && (
                                <Alert
                                    type="error"
                                    showIcon
                                    message={`MAPPING_ERROR: Thiếu trường bắt buộc (${testResult.missing_fields.join(", ")})`}
                                    description="Đã dừng pipeline trước bước Translator theo chuẩn fail-closed."
                                />
                            )}
                            {!testResult.mapping_error && !testResult.ok && testResult.error && (
                                <Alert type="error" showIcon message={testResult.error} />
                            )}
                            <Card size="small" title="1. Raw Response (Đã ẩn secret)">
                                <pre style={{ margin: 0, maxHeight: 160, overflow: "auto", fontSize: 12 }}>
                                    {JSON.stringify(testResult.raw, null, 2)}
                                </pre>
                            </Card>
                            <Card size="small" title="2. Mapped Deterministic (JMESPath)">
                                <pre style={{ margin: 0, maxHeight: 160, overflow: "auto", fontSize: 12 }}>
                                    {JSON.stringify(testResult.mapped, null, 2)}
                                </pre>
                            </Card>
                            <Card
                                size="small"
                                title={
                                    <Space wrap>
                                        <span>3. Persona-Voice</span>
                                        <Tag color={testResult.numeric_preserved ? "green" : "red"}>
                                            {testResult.numeric_preserved ? "Bảo toàn số liệu 100%" : "Chưa khớp số liệu"}
                                        </Tag>
                                        {testResult.fallback_used && <Tag color="orange">Fallback TEMPLATE</Tag>}
                                        {testResult.as_of && <Tag>as_of: {testResult.as_of}</Tag>}
                                    </Space>
                                }
                            >
                                <Paragraph style={{ margin: 0 }}>
                                    {testResult.persona_voice || "(Không gọi Translator)"}
                                </Paragraph>
                            </Card>
                        </Space>
                    )}
                </Space>
            </Modal>
        </div>
    );
}
