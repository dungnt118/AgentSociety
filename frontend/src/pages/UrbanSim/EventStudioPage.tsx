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
    StandbyResponderSpec,
    urbanSimApi,
    UrbanSimCheckpoint,
    UrbanSimEventSchedule,
    UrbanSimEventTemplate,
    UrbanSimProjectSummary,
    UrbanSimZone,
} from "../../services/urbanSimApi";
import { VisualDominoEventGraph, VisualEventPhase } from "./components/VisualDominoEventGraph";

const { Title, Text } = Typography;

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
    const [tplPhases, setTplPhases] = useState<VisualEventPhase[]>([]);
    const [tplStandbyRoster, setTplStandbyRoster] = useState<StandbyResponderSpec[]>([]);
    const [tplActiveTab, setTplActiveTab] = useState<string>("phases");
    const [syncingTplId, setSyncingTplId] = useState<string | null>(null);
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
        const defaultPhases: VisualEventPhase[] = [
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
        ];
        setTplPhases(defaultPhases);
        setTplStandbyRoster([]);
        setTplActiveTab("phases");
        tplForm.setFieldsValue({
            template_key: "",
            name: "",
            category: "hazard",
            description: "",
            severity_default: 0.75,
        });
        setTplModalOpen(true);
    };

    const openEditTemplate = (tpl: UrbanSimEventTemplate) => {
        setEditingTpl(tpl);
        setTplPhases((tpl.phases || []) as VisualEventPhase[]);
        setTplStandbyRoster(Array.isArray(tpl.standby_roster) ? tpl.standby_roster : []);
        setTplActiveTab("phases");
        tplForm.setFieldsValue({
            template_key: tpl.template_key,
            name: tpl.name,
            category: tpl.category,
            description: tpl.description,
            severity_default: tpl.severity_default,
        });
        setTplModalOpen(true);
    };

    const handleSyncStandby = async (tpl: UrbanSimEventTemplate) => {
        if (!projectId) return;
        setSyncingTplId(tpl.id);
        try {
            const res = await urbanSimApi.syncEventTemplateStandby(projectId, tpl.id);
            message.success(
                `Đã đồng bộ lực lượng dự phòng cho "${tpl.name}": +${res.created_personas} nhân sự, +${res.created_vehicles} phương tiện (tổng ${res.total_standby_personas} nhân sự, ${res.total_standby_vehicles} xe).`
            );
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Đồng bộ lực lượng dự phòng thất bại");
        } finally {
            setSyncingTplId(null);
        }
    };

    const handleSaveTemplate = async () => {
        if (!projectId) return;
        try {
            const vals = await tplForm.validateFields();
            const payload = {
                template_key: vals.template_key,
                name: vals.name,
                category: vals.category,
                description: vals.description || "",
                severity_default: Number(vals.severity_default || 0.7),
                phases: tplPhases,
                standby_roster: tplStandbyRoster,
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
                                            title: "Lực lượng Dự phòng (114/115)",
                                            key: "standby_roster",
                                            render: (_, r) => {
                                                const roster = r.standby_roster || [];
                                                if (roster.length === 0) {
                                                    return <Text type="secondary" style={{ fontSize: 12 }}>—</Text>;
                                                }
                                                return (
                                                    <Space wrap size={[4, 4]}>
                                                        {roster.map((u) => (
                                                            <Tag key={u.unit_key} color="volcano" style={{ margin: 0 }}>
                                                                {u.category === "medical" ? "🚑" : u.category === "security_police" ? "🚓" : "🚒"} {u.label}
                                                            </Tag>
                                                        ))}
                                                    </Space>
                                                );
                                            },
                                        },
                                        {
                                            title: "Thao tác",
                                            key: "actions",
                                            width: 210,
                                            render: (_, r) => (
                                                <Space wrap size={4}>
                                                    <Button size="small" onClick={() => openEditTemplate(r)}>
                                                        Sửa
                                                    </Button>
                                                    {(r.standby_roster || []).length > 0 && (
                                                        <Button
                                                            size="small"
                                                            type="primary"
                                                            ghost
                                                            loading={syncingTplId === r.id}
                                                            data-testid={`event-sync-standby-${r.template_key}`}
                                                            onClick={() => void handleSyncStandby(r)}
                                                        >
                                                            🔄 Đồng bộ
                                                        </Button>
                                                    )}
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
                width="min(780px, 96vw)"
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
                    <Tabs
                        activeKey={tplActiveTab}
                        onChange={setTplActiveTab}
                        items={[
                            {
                                key: "phases",
                                label: `⚡ Các pha diễn biến (${tplPhases.length})`,
                                children: (
                                    <VisualDominoEventGraph
                                        phases={tplPhases}
                                        onChangePhases={setTplPhases}
                                        availableZones={zones.map((z) => ({ zone_key: z.zone_key, name: z.name }))}
                                        availableTemplates={templates.map((t) => ({ template_key: t.template_key, name: t.name }))}
                                    />
                                ),
                            },
                            {
                                key: "standby",
                                label: `🚨 Nhân tố & Phương tiện Dự phòng đi kèm (${tplStandbyRoster.length})`,
                                children: (
                                    <Space direction="vertical" size={10} style={{ width: "100%" }} data-testid="event-studio-standby-tab">
                                        <Alert
                                            type="info"
                                            showIcon
                                            message="Đội dự phòng ngủ đông ($0 token LLM) khi bình thường, tự xuất kích khi sự kiện kích hoạt"
                                            description="Bạn có thể tùy chỉnh đội PCCC 114, Y tế 115, Cứu hộ kỹ thuật hoặc ANTT đi kèm mẫu sự kiện này rồi bấm Đồng bộ vào dự án."
                                        />
                                        <Space wrap>
                                            <Button
                                                size="small"
                                                type="dashed"
                                                icon={<PlusOutlined />}
                                                data-testid="event-add-standby-unit-btn"
                                                onClick={() => {
                                                    const idx = tplStandbyRoster.length + 1;
                                                    setTplStandbyRoster((prev) => [
                                                        ...prev,
                                                        {
                                                            unit_key: `custom_standby_${idx}`,
                                                            label: `Đội Ứng cứu Dự phòng #${idx}`,
                                                            category: "fire_rescue",
                                                            dispatch_trigger: "hybrid",
                                                            min_severity: 0.65,
                                                            dispatch_delay_ticks: 1,
                                                            entry_zone: zones[0]?.zone_key || "SEC_CONTROL",
                                                            hazard_mitigation_rate: 0.35,
                                                            cooldown_ticks: 2,
                                                            personas: [
                                                                {
                                                                    unit_key: `custom_standby_${idx}_lead`,
                                                                    full_name: `Đội trưởng Ứng cứu #${idx}`,
                                                                    role_code: "RESPONDER_FIREFIGHTER",
                                                                    role_title: "Chỉ huy Ứng cứu",
                                                                    avatar_icon: "🧑‍🚒",
                                                                },
                                                            ],
                                                            vehicles: [
                                                                {
                                                                    vehicle_code: `VEH-RESCUE-${idx}`,
                                                                    asset_key: "fire_engine_truck",
                                                                    name: `Xe cứu hỏa #${idx}`,
                                                                    vehicle_type: "emergency",
                                                                    vehicle_subtype: "fire_truck",
                                                                    icon_emoji: "🚒",
                                                                    speed_mps: 14.0,
                                                                    capacity: 6,
                                                                },
                                                            ],
                                                        },
                                                    ]);
                                                }}
                                            >
                                                Thêm đội dự phòng
                                            </Button>
                                            {editingTpl && (
                                                <Button
                                                    size="small"
                                                    type="primary"
                                                    ghost
                                                    loading={syncingTplId === editingTpl.id}
                                                    data-testid="event-modal-sync-standby-btn"
                                                    onClick={() => void handleSyncStandby(editingTpl)}
                                                >
                                                    🔄 Đồng bộ vào dự án
                                                </Button>
                                            )}
                                        </Space>
                                        {tplStandbyRoster.length === 0 ? (
                                            <Empty
                                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                                description="Chưa khai báo đội dự phòng đi kèm mẫu sự kiện này."
                                            />
                                        ) : (
                                            tplStandbyRoster.map((unit, uIdx) => (
                                                <Card
                                                    key={unit.unit_key || uIdx}
                                                    size="small"
                                                    title={
                                                        <Space size={6}>
                                                            <span>
                                                                {unit.category === "medical"
                                                                    ? "🚑"
                                                                    : unit.category === "security_police"
                                                                      ? "🚓"
                                                                      : "🚒"}
                                                            </span>
                                                            <span>{unit.label}</span>
                                                            <Tag style={{ margin: 0 }}>{unit.unit_key}</Tag>
                                                        </Space>
                                                    }
                                                    extra={
                                                        <Button
                                                            size="small"
                                                            danger
                                                            type="text"
                                                            icon={<DeleteOutlined />}
                                                            onClick={() =>
                                                                setTplStandbyRoster((prev) =>
                                                                    prev.filter((_, i) => i !== uIdx)
                                                                )
                                                            }
                                                        />
                                                    }
                                                >
                                                    <Row gutter={[8, 8]}>
                                                        <Col xs={24} sm={12}>
                                                            <Text style={{ fontSize: 11 }}>Tên đội</Text>
                                                            <Input
                                                                size="small"
                                                                value={unit.label}
                                                                onChange={(e) => {
                                                                    const val = e.target.value;
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) => (i === uIdx ? { ...x, label: val } : x))
                                                                    );
                                                                }}
                                                            />
                                                        </Col>
                                                        <Col xs={12} sm={6}>
                                                            <Text style={{ fontSize: 11 }}>Phân loại</Text>
                                                            <Select
                                                                size="small"
                                                                style={{ width: "100%" }}
                                                                value={unit.category}
                                                                onChange={(val) =>
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) => (i === uIdx ? { ...x, category: val } : x))
                                                                    )
                                                                }
                                                                options={[
                                                                    { value: "fire_rescue", label: "🚒 PCCC 114" },
                                                                    { value: "medical", label: "🚑 Y tế 115" },
                                                                    { value: "utility_rescue", label: "🚐 Cứu hộ KT" },
                                                                    { value: "security_police", label: "🚓 ANTT 113" },
                                                                ]}
                                                            />
                                                        </Col>
                                                        <Col xs={12} sm={6}>
                                                            <Text style={{ fontSize: 11 }}>Cơ chế gọi</Text>
                                                            <Select
                                                                size="small"
                                                                style={{ width: "100%" }}
                                                                value={unit.dispatch_trigger || "hybrid"}
                                                                onChange={(val) =>
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) =>
                                                                            i === uIdx ? { ...x, dispatch_trigger: val } : x
                                                                        )
                                                                    )
                                                                }
                                                                options={[
                                                                    { value: "hybrid", label: "Hybrid (Gọi + Tự động)" },
                                                                    { value: "auto_alarm", label: "Tự động báo động" },
                                                                    { value: "manual_call", label: "Chỉ khi BQL/CD gọi" },
                                                                ]}
                                                            />
                                                        </Col>
                                                        <Col xs={12} sm={8}>
                                                            <Text style={{ fontSize: 11 }}>Cổng vào (entry_zone)</Text>
                                                            <Select
                                                                size="small"
                                                                style={{ width: "100%" }}
                                                                value={unit.entry_zone || "SEC_CONTROL"}
                                                                onChange={(val) =>
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) => (i === uIdx ? { ...x, entry_zone: val } : x))
                                                                    )
                                                                }
                                                                options={zones.map((z) => ({
                                                                    value: z.zone_key,
                                                                    label: `${z.name} (${z.zone_key})`,
                                                                }))}
                                                            />
                                                        </Col>
                                                        <Col xs={6} sm={8}>
                                                            <Text style={{ fontSize: 11 }}>Ngưỡng Severity</Text>
                                                            <InputNumber
                                                                size="small"
                                                                min={0.1}
                                                                max={1.0}
                                                                step={0.05}
                                                                style={{ width: "100%" }}
                                                                value={unit.min_severity ?? 0.65}
                                                                onChange={(val) =>
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) =>
                                                                            i === uIdx ? { ...x, min_severity: Number(val ?? 0.65) } : x
                                                                        )
                                                                    )
                                                                }
                                                            />
                                                        </Col>
                                                        <Col xs={6} sm={8}>
                                                            <Text style={{ fontSize: 11 }}>Độ trễ (tick)</Text>
                                                            <InputNumber
                                                                size="small"
                                                                min={0}
                                                                max={10}
                                                                style={{ width: "100%" }}
                                                                value={unit.dispatch_delay_ticks ?? 1}
                                                                onChange={(val) =>
                                                                    setTplStandbyRoster((prev) =>
                                                                        prev.map((x, i) =>
                                                                            i === uIdx ? { ...x, dispatch_delay_ticks: Number(val ?? 1) } : x
                                                                        )
                                                                    )
                                                                }
                                                            />
                                                        </Col>
                                                    </Row>
                                                    <div style={{ marginTop: 6, fontSize: 11.5, color: "#475569" }}>
                                                        Nhân sự: {(unit.personas || []).map((p) => `${p.avatar_icon || "🧑‍🚒"} ${p.full_name}`).join(", ") || "—"}
                                                        {" · "}
                                                        Xe: {(unit.vehicles || []).map((v) => `${v.icon_emoji || "🚒"} ${v.name} (${v.vehicle_code})`).join(", ") || "—"}
                                                    </div>
                                                </Card>
                                            ))
                                        )}
                                    </Space>
                                ),
                            },
                        ]}
                    />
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
