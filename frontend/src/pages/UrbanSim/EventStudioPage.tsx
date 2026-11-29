import {
    ArrowLeftOutlined,
    CalendarOutlined,
    DeleteOutlined,
    ExperimentOutlined,
    FireOutlined,
    PlayCircleOutlined,
    PlusOutlined,
    ThunderboltOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Drawer,
    Empty,
    Form,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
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
import { useNavigate, useParams } from "react-router";
import {
    EventDryRunResponse,
    urbanSimApi,
    UrbanSimCheckpoint,
    UrbanSimEventSchedule,
    UrbanSimEventTemplate,
    UrbanSimProjectSummary,
    UrbanSimZone,
} from "../../services/urbanSimApi";

const { Title, Text } = Typography;
const { TextArea } = Input;

const EventStudioPage: React.FC = () => {
    const { projectId } = useParams<{ projectId: string }>();
    const navigate = useNavigate();

    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [templates, setTemplates] = useState<UrbanSimEventTemplate[]>([]);
    const [schedules, setSchedules] = useState<UrbanSimEventSchedule[]>([]);
    const [zones, setZones] = useState<UrbanSimZone[]>([]);
    const [checkpoints, setCheckpoints] = useState<UrbanSimCheckpoint[]>([]);
    const [loading, setLoading] = useState(false);

    const [tplModalOpen, setTplModalOpen] = useState(false);
    const [editingTpl, setEditingTpl] = useState<UrbanSimEventTemplate | null>(null);
    const [tplForm] = Form.useForm();

    const [schDrawerOpen, setSchDrawerOpen] = useState(false);
    const [editingSch, setEditingSch] = useState<UrbanSimEventSchedule | null>(null);
    const [schForm] = Form.useForm();

    const [drySeed, setDrySeed] = useState<number>(42);
    const [dryDays, setDryDays] = useState<number>(1);
    const [dryRunning, setDryRunning] = useState(false);
    const [dryResult, setDryResult] = useState<EventDryRunResponse | null>(null);

    const loadAll = useCallback(async () => {
        if (!projectId) return;
        setLoading(true);
        try {
            const [proj, tpls, schs, zns, cps] = await Promise.all([
                urbanSimApi.getProject(projectId),
                urbanSimApi.listEventTemplates(projectId),
                urbanSimApi.listEventSchedules(projectId),
                urbanSimApi.listZones(projectId),
                urbanSimApi.listCheckpoints(projectId),
            ]);
            setProject(proj);
            setTemplates(tpls);
            setSchedules(schs);
            setZones(zns.items || []);
            setCheckpoints(cps.items || []);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tải được Event Studio");
        } finally {
            setLoading(false);
        }
    }, [projectId]);

    useEffect(() => {
        const t = window.setTimeout(() => {
            void loadAll();
        }, 0);
        return () => window.clearTimeout(t);
    }, [loadAll]);

    const openCreateTemplate = () => {
        setEditingTpl(null);
        tplForm.setFieldsValue({
            template_key: "",
            name: "",
            category: "hazard",
            description: "",
            severity_default: 0.75,
            phases_json: JSON.stringify(
                [
                    {
                        phase_name: "onset",
                        duration_minutes: 15,
                        hazard_level: 0.45,
                        health_loss_per_hour: 0.05,
                        stress_gain_per_hour: 0.18,
                        fatigue_gain_per_hour: 0.08,
                        block_zone: false,
                        close_checkpoints: true,
                        sensory_cue: "Xuất hiện dấu hiệu sự cố ban đầu.",
                    },
                    {
                        phase_name: "peak",
                        duration_minutes: 45,
                        hazard_level: 0.85,
                        health_loss_per_hour: 0.14,
                        stress_gain_per_hour: 0.32,
                        fatigue_gain_per_hour: 0.16,
                        block_zone: true,
                        close_checkpoints: true,
                        sensory_cue: "Sự cố đạt đỉnh, lối đi chính bị phong tỏa.",
                    },
                    {
                        phase_name: "subsiding",
                        duration_minutes: 25,
                        hazard_level: 0.25,
                        health_loss_per_hour: 0.02,
                        stress_gain_per_hour: 0.06,
                        fatigue_gain_per_hour: 0.04,
                        block_zone: false,
                        close_checkpoints: false,
                        sensory_cue: "Sự cố giảm dần sau khi được xử lý.",
                    },
                ],
                null,
                2
            ),
        });
        setTplModalOpen(true);
    };

    const openEditTemplate = (tpl: UrbanSimEventTemplate) => {
        setEditingTpl(tpl);
        tplForm.setFieldsValue({
            template_key: tpl.template_key,
            name: tpl.name,
            category: tpl.category,
            description: tpl.description,
            severity_default: tpl.severity_default,
            phases_json: JSON.stringify(tpl.phases || [], null, 2),
        });
        setTplModalOpen(true);
    };

    const handleSaveTemplate = async () => {
        if (!projectId) return;
        try {
            const vals = await tplForm.validateFields();
            let parsedPhases: unknown[] = [];
            try {
                const raw = JSON.parse(String(vals.phases_json || "[]"));
                if (!Array.isArray(raw)) throw new Error("phases phải là mảng JSON");
                parsedPhases = raw;
            } catch (e) {
                message.error(e instanceof Error ? e.message : "JSON pha sự kiện không hợp lệ");
                return;
            }
            const payload = {
                template_key: vals.template_key,
                name: vals.name,
                category: vals.category,
                description: vals.description || "",
                severity_default: Number(vals.severity_default || 0.7),
                phases: parsedPhases,
            };
            if (editingTpl) {
                await urbanSimApi.updateEventTemplate(projectId, editingTpl.id, payload);
                message.success("Đã cập nhật mẫu sự kiện.");
            } else {
                await urbanSimApi.createEventTemplate(projectId, payload);
                message.success("Đã tạo mẫu sự kiện mới.");
            }
            setTplModalOpen(false);
            await loadAll();
        } catch (err) {
            if (err && typeof err === "object" && "errorFields" in err) return;
            message.error(err instanceof Error ? err.message : "Không thể lưu mẫu sự kiện");
        }
    };

    const openCreateSchedule = () => {
        setEditingSch(null);
        schForm.setFieldsValue({
            template_key: templates[0]?.template_key || "flood_basement_b1",
            name: "",
            trigger_mode: "SCHEDULED",
            start_offset_minutes: 15,
            poisson_rate_per_day: 1.5,
            target_zones: zones[0] ? [zones[0].zone_key] : [],
            target_checkpoints: [],
            severity_override: undefined,
            enabled: true,
        });
        setSchDrawerOpen(true);
    };

    const openEditSchedule = (sch: UrbanSimEventSchedule) => {
        setEditingSch(sch);
        schForm.setFieldsValue({
            template_key: sch.template_key,
            name: sch.name,
            trigger_mode: sch.trigger_mode,
            start_offset_minutes: sch.start_offset_minutes,
            poisson_rate_per_day: sch.poisson_rate_per_day,
            target_zones: sch.target_zones || [],
            target_checkpoints: sch.target_checkpoints || [],
            severity_override: sch.severity_override ?? undefined,
            enabled: sch.enabled,
        });
        setSchDrawerOpen(true);
    };

    const handleSaveSchedule = async () => {
        if (!projectId) return;
        try {
            const vals = await schForm.validateFields();
            const payload = {
                template_key: vals.template_key,
                name: vals.name,
                trigger_mode: vals.trigger_mode,
                start_offset_minutes: Number(vals.start_offset_minutes || 0),
                poisson_rate_per_day: Number(vals.poisson_rate_per_day || 0),
                target_zones: vals.target_zones || [],
                target_checkpoints: vals.target_checkpoints || [],
                severity_override:
                    vals.severity_override !== undefined && vals.severity_override !== null
                        ? Number(vals.severity_override)
                        : null,
                enabled: Boolean(vals.enabled),
            };
            if (editingSch) {
                await urbanSimApi.updateEventSchedule(projectId, editingSch.id, payload);
                message.success("Đã cập nhật lịch sự kiện.");
            } else {
                await urbanSimApi.createEventSchedule(projectId, payload);
                message.success("Đã tạo lịch sự kiện.");
            }
            setSchDrawerOpen(false);
            await loadAll();
        } catch (err) {
            if (err && typeof err === "object" && "errorFields" in err) return;
            message.error(err instanceof Error ? err.message : "Không thể lưu lịch sự kiện");
        }
    };

    const handleDryRun = async () => {
        if (!projectId) return;
        setDryRunning(true);
        try {
            const res = await urbanSimApi.dryRunEventSchedules(projectId, {
                run_seed: drySeed,
                sim_days: dryDays,
            });
            setDryResult(res);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lỗi chạy thử lịch");
        } finally {
            setDryRunning(false);
        }
    };

    return (
        <div style={{ padding: "16px 20px", maxWidth: 1360, margin: "0 auto", overflowX: "hidden" }}>
            <Space
                wrap
                style={{
                    width: "100%",
                    justifyContent: "space-between",
                    marginBottom: 16,
                    gap: 12,
                }}
            >
                <Space wrap>
                    <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/urban-sim")}>
                        Điều phối
                    </Button>
                    <div>
                        <Title level={4} style={{ margin: 0 }}>
                            <FireOutlined style={{ color: "#ef4444", marginRight: 8 }} />
                            Event Studio · Sự kiện Thế giới ({project?.name || "..."})
                        </Title>
                        <Text type="secondary" style={{ fontSize: 13 }}>
                            Mẫu sự kiện khai báo dữ liệu đa pha, lịch ngẫu nhiên Poisson theo seed & kiểm tra chồng lấn có trần.
                        </Text>
                    </div>
                </Space>
                <Space wrap>
                    <Button
                        icon={<ExperimentOutlined />}
                        type="primary"
                        ghost
                        onClick={() => navigate(`/urban-sim/${projectId}/experiments`)}
                    >
                        Phòng thí nghiệm (A/B)
                    </Button>
                </Space>
            </Space>

            <Alert
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
                message="Zero-Hardcode Event Engine (DEC-V3-04 · DEC-V3-08 OPT-08-B)"
                description="Mọi sự kiện (ngập lụt, bão, cháy, mất điện, tai nạn...) định nghĩa qua pha dữ liệu (onset → peak → subsiding). Khi chồng lấn cùng zone, hệ thống tự giới hạn tốc độ tổn thương theo cap an toàn và giữ trần trạng thái sinh mạng ở HOSPITALIZED."
            />

            <Tabs
                defaultActiveKey="templates"
                items={[
                    {
                        key: "templates",
                        label: `Thư viện Mẫu sự kiện (${templates.length})`,
                        children: (
                            <Card
                                size="small"
                                title="Danh mục Mẫu sự kiện khai báo"
                                extra={
                                    <Button type="primary" size="small" icon={<PlusOutlined />} onClick={openCreateTemplate}>
                                        Thêm mẫu sự kiện
                                    </Button>
                                }
                            >
                                <Table
                                    rowKey="id"
                                    loading={loading}
                                    dataSource={templates}
                                    scroll={{ x: 640 }}
                                    pagination={{ pageSize: 12 }}
                                    columns={[
                                        {
                                            title: "Mã / Tên sự kiện",
                                            key: "name",
                                            render: (_, r) => (
                                                <div>
                                                    <div style={{ fontWeight: 600 }}>{r.name}</div>
                                                    <Text code style={{ fontSize: 11 }}>{r.template_key}</Text>
                                                    {r.is_builtin && <Tag color="blue" style={{ marginLeft: 6 }}>Mặc định</Tag>}
                                                </div>
                                            ),
                                        },
                                        {
                                            title: "Nhóm & Mức độ",
                                            key: "cat",
                                            width: 170,
                                            render: (_, r) => (
                                                <Space direction="vertical" size={2}>
                                                    <Tag>{r.category}</Tag>
                                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                                        Severity: {Math.round(r.severity_default * 100)}%
                                                    </Text>
                                                </Space>
                                            ),
                                        },
                                        {
                                            title: "Các pha",
                                            key: "phases",
                                            render: (_, r) => (
                                                <Space wrap size={[4, 4]}>
                                                    {(r.phases || []).map((ph, idx) => (
                                                        <Tag
                                                            key={`${r.id}-${idx}`}
                                                            color={ph.block_zone ? "red" : ph.hazard_level >= 0.6 ? "orange" : "default"}
                                                        >
                                                            {ph.phase_name} ({ph.duration_minutes}p · H={Math.round(ph.hazard_level * 100)}%)
                                                        </Tag>
                                                    ))}
                                                </Space>
                                            ),
                                        },
                                        {
                                            title: "Thao tác",
                                            key: "actions",
                                            width: 130,
                                            render: (_, r) => (
                                                <Space>
                                                    <Button size="small" onClick={() => openEditTemplate(r)}>
                                                        Sửa
                                                    </Button>
                                                    <Popconfirm
                                                        title="Xóa mẫu sự kiện này?"
                                                        onConfirm={async () => {
                                                            if (!projectId) return;
                                                            await urbanSimApi.deleteEventTemplate(projectId, r.id);
                                                            await loadAll();
                                                        }}
                                                    >
                                                        <Button size="small" danger icon={<DeleteOutlined />} />
                                                    </Popconfirm>
                                                </Space>
                                            ),
                                        },
                                    ]}
                                />
                            </Card>
                        ),
                    },
                    {
                        key: "schedules",
                        label: `Lịch kích hoạt & Dry-run (${schedules.length})`,
                        children: (
                            <Space direction="vertical" style={{ width: "100%" }} size={16}>
                                <Card
                                    size="small"
                                    title="Lịch sự kiện tự động (Hẹn giờ / Poisson ngẫu nhiên)"
                                    extra={
                                        <Button type="primary" size="small" icon={<PlusOutlined />} onClick={openCreateSchedule}>
                                            Thêm lịch sự kiện
                                        </Button>
                                    }
                                >
                                    {schedules.length === 0 ? (
                                        <Empty description="Chưa có lịch sự kiện nào. Bạn vẫn có thể bơm sự kiện trực tiếp trong Run Monitor." />
                                    ) : (
                                        <Table
                                            rowKey="id"
                                            dataSource={schedules}
                                            scroll={{ x: 640 }}
                                            pagination={false}
                                            columns={[
                                                {
                                                    title: "Sự kiện",
                                                    key: "name",
                                                    render: (_, r) => (
                                                        <div>
                                                            <div style={{ fontWeight: 600 }}>{r.name}</div>
                                                            <Text code style={{ fontSize: 11 }}>{r.template_key}</Text>
                                                        </div>
                                                    ),
                                                },
                                                {
                                                    title: "Chế độ kích hoạt",
                                                    key: "mode",
                                                    render: (_, r) => (
                                                        <Space direction="vertical" size={2}>
                                                            <Tag color={r.trigger_mode === "POISSON" ? "purple" : "cyan"}>
                                                                {r.trigger_mode}
                                                            </Tag>
                                                            <Text style={{ fontSize: 12 }}>
                                                                {r.trigger_mode === "POISSON"
                                                                    ? `Tần suất: ${r.poisson_rate_per_day}/ngày`
                                                                    : `Mốc +${r.start_offset_minutes} phút`}
                                                            </Text>
                                                        </Space>
                                                    ),
                                                },
                                                {
                                                    title: "Khu vực mục tiêu",
                                                    key: "zones",
                                                    render: (_, r) => (
                                                        <Space wrap size={[4, 4]}>
                                                            {(r.target_zones || []).map((z) => (
                                                                <Tag key={z}>{z}</Tag>
                                                            ))}
                                                        </Space>
                                                    ),
                                                },
                                                {
                                                    title: "Thao tác",
                                                    key: "act",
                                                    width: 130,
                                                    render: (_, r) => (
                                                        <Space>
                                                            <Button size="small" onClick={() => openEditSchedule(r)}>Sửa</Button>
                                                            <Popconfirm
                                                                title="Xóa lịch này?"
                                                                onConfirm={async () => {
                                                                    if (!projectId) return;
                                                                    await urbanSimApi.deleteEventSchedule(projectId, r.id);
                                                                    await loadAll();
                                                                }}
                                                            >
                                                                <Button size="small" danger icon={<DeleteOutlined />} />
                                                            </Popconfirm>
                                                        </Space>
                                                    ),
                                                },
                                            ]}
                                        />
                                    )}
                                </Card>

                                <Card
                                    size="small"
                                    title={
                                        <Space>
                                            <CalendarOutlined />
                                            <span>Chạy thử Lịch (Dry-run) & Kiểm tra Chồng lấn</span>
                                        </Space>
                                    }
                                >
                                    <Space wrap style={{ marginBottom: 12 }}>
                                        <span>Run Seed:</span>
                                        <InputNumber value={drySeed} onChange={(v) => setDrySeed(Number(v ?? 42))} min={0} />
                                        <span>Số ngày sim:</span>
                                        <InputNumber value={dryDays} onChange={(v) => setDryDays(Number(v ?? 1))} min={1} max={30} />
                                        <Button
                                            type="primary"
                                            icon={<PlayCircleOutlined />}
                                            loading={dryRunning}
                                            onClick={handleDryRun}
                                        >
                                            Chạy thử lịch (Dry-run)
                                        </Button>
                                    </Space>

                                    {dryResult && (
                                        <Space direction="vertical" style={{ width: "100%" }} size={12}>
                                            {dryResult.overlap_warnings.length > 0 ? (
                                                <Alert
                                                    type="warning"
                                                    showIcon
                                                    icon={<WarningOutlined />}
                                                    message={`Phát hiện ${dryResult.overlap_warnings.length} khung giờ chồng lấn cùng zone (đã tự áp trần gộp cap)`}
                                                    description={
                                                        <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                                                            {dryResult.overlap_warnings.map((w, idx) => (
                                                                <li key={idx}>
                                                                    Zone <b>{w.zone_key}</b> (+{w.start_offset_minutes}p → +{w.end_offset_minutes}p):{" "}
                                                                    {w.event_names.join(" + ")} · Tổn hao thô {w.raw_sum_health_loss_per_hour}/h → Capped{" "}
                                                                    <b>{w.capped_health_loss_per_hour}/h</b>
                                                                </li>
                                                            ))}
                                                        </ul>
                                                    }
                                                />
                                            ) : (
                                                <Alert type="success" showIcon message="Không phát hiện chồng lấn sự cố nguy hiểm trong khung thời gian chạy thử." />
                                            )}

                                            <Table
                                                size="small"
                                                rowKey="occurrence_id"
                                                dataSource={dryResult.planned_events}
                                                scroll={{ x: 560 }}
                                                pagination={{ pageSize: 10 }}
                                                columns={[
                                                    {
                                                        title: "Mốc thời gian",
                                                        key: "t",
                                                        render: (_, r) => `+${r.start_offset_minutes}p → +${r.end_offset_minutes}p`,
                                                    },
                                                    { title: "Sự kiện", dataIndex: "name", key: "name" },
                                                    {
                                                        title: "Chế độ",
                                                        dataIndex: "trigger_mode",
                                                        key: "mode",
                                                        render: (m: string) => <Tag color={m === "POISSON" ? "purple" : "cyan"}>{m}</Tag>,
                                                    },
                                                    {
                                                        title: "Khu vực",
                                                        dataIndex: "target_zones",
                                                        key: "z",
                                                        render: (zs: string[]) => zs.map((z) => <Tag key={z}>{z}</Tag>),
                                                    },
                                                ]}
                                            />
                                        </Space>
                                    )}
                                </Card>
                            </Space>
                        ),
                    },
                ]}
            />

            <Modal
                open={tplModalOpen}
                title={editingTpl ? `Sửa mẫu: ${editingTpl.name}` : "Thêm Mẫu sự kiện Thế giới"}
                onCancel={() => setTplModalOpen(false)}
                onOk={handleSaveTemplate}
                width={680}
                okText="Lưu mẫu sự kiện"
            >
                <Form form={tplForm} layout="vertical">
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="template_key" label="Mã mẫu (slug)" rules={[{ required: true }]}>
                                <Input disabled={Boolean(editingTpl)} placeholder="vd: flood_basement_b1" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="name" label="Tên hiển thị" rules={[{ required: true }]}>
                                <Input placeholder="vd: Ngập hầm B1" />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="category" label="Nhóm sự kiện">
                                <Select
                                    options={[
                                        { value: "hydro_weather", label: "Thiên tai / Ngập lụt / Bão" },
                                        { value: "fire", label: "Cháy nổ / Khói" },
                                        { value: "utility", label: "Hạ tầng Điện / Nước" },
                                        { value: "facility", label: "Thang máy / Kỹ thuật" },
                                        { value: "structural", label: "Sụt lún / Công trình" },
                                        { value: "health", label: "Y tế / Dịch bệnh / Ngộ độc" },
                                        { value: "transport", label: "Tai nạn giao thông" },
                                        { value: "hazard", label: "Khác" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="severity_default" label="Mức độ mặc định (0.1 - 1.0)">
                                <InputNumber min={0.1} max={1.0} step={0.05} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Form.Item name="description" label="Mô tả nghiệp vụ">
                        <Input />
                    </Form.Item>
                    <Form.Item name="phases_json" label="Cấu hình các pha (JSON Array)" rules={[{ required: true }]}>
                        <TextArea rows={10} style={{ fontFamily: "monospace", fontSize: 12 }} />
                    </Form.Item>
                </Form>
            </Modal>

            <Drawer
                open={schDrawerOpen}
                title={editingSch ? `Sửa lịch: ${editingSch.name}` : "Thêm Lịch sự kiện"}
                onClose={() => setSchDrawerOpen(false)}
                width={Math.min(520, typeof window !== "undefined" ? window.innerWidth - 16 : 520)}
                extra={
                    <Button type="primary" icon={<ThunderboltOutlined />} onClick={handleSaveSchedule}>
                        Lưu lịch
                    </Button>
                }
            >
                <Form form={schForm} layout="vertical">
                    <Form.Item name="template_key" label="Chọn Mẫu sự kiện" rules={[{ required: true }]}>
                        <Select
                            options={templates.map((t) => ({ value: t.template_key, label: `${t.name} (${t.template_key})` }))}
                        />
                    </Form.Item>
                    <Form.Item name="name" label="Tên lịch sự kiện" rules={[{ required: true }]}>
                        <Input placeholder="vd: Mưa ngập hầm B1 lúc 09:30" />
                    </Form.Item>
                    <Form.Item name="trigger_mode" label="Chế độ kích hoạt">
                        <Select
                            options={[
                                { value: "SCHEDULED", label: "SCHEDULED — Đúng mốc phút sim" },
                                { value: "POISSON", label: "POISSON — Ngẫu nhiên có seed theo tần suất/ngày" },
                                { value: "MANUAL_ONLY", label: "MANUAL_ONLY — Chỉ bơm thủ công khi chạy" },
                            ]}
                        />
                    </Form.Item>
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="start_offset_minutes" label="Mốc phút từ đầu Run">
                                <InputNumber min={0} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="poisson_rate_per_day" label="Tần suất Poisson (lần/ngày)">
                                <InputNumber min={0} max={20} step={0.25} style={{ width: "100%" }} />
                            </Form.Item>
                        </Col>
                    </Row>
                    <Form.Item name="target_zones" label="Khu vực (Zones) ảnh hưởng">
                        <Select
                            mode="multiple"
                            options={zones.map((z) => ({ value: z.zone_key, label: `${z.name} (${z.zone_key})` }))}
                        />
                    </Form.Item>
                    <Form.Item name="target_checkpoints" label="Chốt/Pin đóng cửa thêm (nếu có)">
                        <Select
                            mode="multiple"
                            options={checkpoints.map((c) => ({ value: c.checkpoint_key, label: `${c.name} (${c.checkpoint_key})` }))}
                        />
                    </Form.Item>
                    <Form.Item name="severity_override" label="Ghi đè mức độ (0.1 - 1.0, tùy chọn)">
                        <InputNumber min={0.1} max={1.0} step={0.05} style={{ width: "100%" }} />
                    </Form.Item>
                    <Form.Item name="enabled" label="Kích hoạt" valuePropName="checked">
                        <Switch />
                    </Form.Item>
                </Form>
            </Drawer>
        </div>
    );
};

export default EventStudioPage;
