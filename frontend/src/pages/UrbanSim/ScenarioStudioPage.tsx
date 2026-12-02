import {
    ArrowLeftOutlined,
    DownloadOutlined,
    HistoryOutlined,
    RobotOutlined,
    RollbackOutlined,
    SafetyCertificateOutlined,
    SaveOutlined,
    ThunderboltOutlined,
    UploadOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Drawer,
    Empty,
    Input,
    InputNumber,
    Popconfirm,
    Row,
    Select,
    Space,
    Spin,
    Table,
    Tabs,
    Tag,
    Typography,
    Upload,
    message,
} from "antd";
import React, { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
    BlueprintSnapshotItem,
    DigitalMapMeta,
    ScenarioBlueprintV2,
    urbanSimApi,
    UrbanSimCheckpoint,
    UrbanSimEventTemplate,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProjectSummary,
    UrbanSimVehicle,
    UrbanSimZone,
} from "../../services/urbanSimApi";
import { AiMultimodalCoSetupDrawer } from "./components/AiMultimodalCoSetupDrawer";
import { UrbanZoneMap } from "./components/UrbanZoneMap";
import {
    VisualDominoEventGraph,
    VisualDominoRule,
    VisualEventPhase,
} from "./components/VisualDominoEventGraph";

const { Title, Text } = Typography;

const DEFAULT_STUDIO_PHASES: VisualEventPhase[] = [
    {
        phase_name: "onset",
        duration_minutes: 10,
        hazard_level: 0.45,
        health_loss_per_hour: 0.04,
        stress_gain_per_hour: 0.16,
        fatigue_gain_per_hour: 0.08,
        block_zone: false,
        close_checkpoints: true,
        sensory_cue: "Xuất hiện cảnh báo sự cố ban đầu tại hiện trường.",
    },
    {
        phase_name: "peak",
        duration_minutes: 30,
        hazard_level: 0.85,
        health_loss_per_hour: 0.12,
        stress_gain_per_hour: 0.3,
        fatigue_gain_per_hour: 0.14,
        block_zone: true,
        close_checkpoints: true,
        sensory_cue: "Sự cố đạt đỉnh, cần đội vận hành xử lý khẩn cấp.",
    },
    {
        phase_name: "subsiding",
        duration_minutes: 15,
        hazard_level: 0.2,
        health_loss_per_hour: 0.01,
        stress_gain_per_hour: 0.05,
        fatigue_gain_per_hour: 0.02,
        block_zone: false,
        close_checkpoints: false,
        sensory_cue: "Sự cố đã được khống chế và dần ổn định.",
    },
];

export default function ScenarioStudioPage() {
    const { projectId = "" } = useParams();
    const navigate = useNavigate();

    const [loading, setLoading] = useState(true);
    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [blueprint, setBlueprint] = useState<ScenarioBlueprintV2 | null>(null);
    const [blueprintVersion, setBlueprintVersion] = useState<number>(1);
    const [snapshots, setSnapshots] = useState<BlueprintSnapshotItem[]>([]);
    const [zones, setZones] = useState<UrbanSimZone[]>([]);
    const [checkpoints, setCheckpoints] = useState<UrbanSimCheckpoint[]>([]);
    const [placedAssets, setPlacedAssets] = useState<UrbanSimPlacedAsset[]>([]);
    const [vehicles, setVehicles] = useState<UrbanSimVehicle[]>([]);
    const [personas, setPersonas] = useState<UrbanSimPersona[]>([]);
    const [eventTemplates, setEventTemplates] = useState<UrbanSimEventTemplate[]>([]);
    const [digitalMapMeta, setDigitalMapMeta] = useState<DigitalMapMeta | undefined>(undefined);
    const [hasDigitalMap, setHasDigitalMap] = useState(false);

    const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
    const [undoDrawerOpen, setUndoDrawerOpen] = useState(false);
    const [importing, setImporting] = useState(false);
    const [undoingId, setUndoingId] = useState<string | null>(null);

    // Visual Domino Event Builder state (Zero-JSON)
    const [evKey, setEvKey] = useState("studio_visual_drill_01");
    const [evName, setEvName] = useState("Diễn tập Sự cố Kỹ thuật Tầng Hầm");
    const [evCategory, setEvCategory] = useState("facility");
    const [evSeverity, setEvSeverity] = useState<number>(0.8);
    const [evDesc, setEvDesc] = useState("Tạo trực quan không cần JSON từ Scenario Studio.");
    const [evPhases, setEvPhases] = useState<VisualEventPhase[]>(DEFAULT_STUDIO_PHASES);
    const [evDominoRules, setEvDominoRules] = useState<VisualDominoRule[]>([]);
    const [savingEvent, setSavingEvent] = useState(false);

    const reloadAll = useCallback(async () => {
        if (!projectId) return;
        const [proj, bpRes, zRes, cpRes, astList, vehList, perList, evList] = await Promise.all([
            urbanSimApi.getProject(projectId),
            urbanSimApi.getProjectBlueprint(projectId),
            urbanSimApi.listZones(projectId),
            urbanSimApi.listCheckpoints(projectId).catch(() => ({ has_digital_map: false, items: [] })),
            urbanSimApi.listProjectAssets(projectId).catch(() => []),
            urbanSimApi.listProjectVehicles(projectId).catch(() => []),
            urbanSimApi.listPersonas(projectId).catch(() => []),
            urbanSimApi.listEventTemplates(projectId).catch(() => []),
        ]);
        setProject(proj);
        setBlueprint(bpRes.blueprint);
        setBlueprintVersion(bpRes.blueprint_version || 1);
        setSnapshots(bpRes.snapshots || []);
        setZones(zRes.items || []);
        setCheckpoints(cpRes.items || []);
        setPlacedAssets(astList);
        setVehicles(vehList);
        setPersonas(perList);
        setEventTemplates(evList);
        const resolvedHasMap = Boolean(zRes.has_digital_map ?? cpRes.has_digital_map ?? proj.has_digital_map);
        setHasDigitalMap(resolvedHasMap);
        setDigitalMapMeta({
            has_digital_map: resolvedHasMap,
            map_prompt: zRes.map_prompt ?? proj.map_prompt ?? "",
            map_width: zRes.map_width ?? proj.map_width,
            map_height: zRes.map_height ?? proj.map_height,
            map_aspect_ratio: zRes.map_aspect_ratio ?? proj.map_aspect_ratio ?? 1.6,
            map_image_version: zRes.map_image_version ?? proj.map_image_version ?? 0,
            has_map_image: Boolean(zRes.has_zone_map_image ?? proj.has_zone_map_image),
        });
    }, [projectId]);

    useEffect(() => {
        let active = true;
        async function init() {
            try {
                await reloadAll();
            } catch (err) {
                if (active) {
                    message.error(err instanceof Error ? err.message : "Không tải được Scenario Studio");
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void init();
        return () => {
            active = false;
        };
    }, [reloadAll]);

    const handleExportAspack = () => {
        if (!projectId) return;
        const url = urbanSimApi.getBlueprintExportUrl(projectId);
        window.open(url, "_blank");
        message.success("Đang tải gói ScenarioBlueprint v2 (.aspack.zip · đã tẩy sạch 100% *_enc & PII).");
    };

    const handleImportAspack = async (file: File) => {
        if (!projectId) return false;
        setImporting(true);
        try {
            const res = await urbanSimApi.importBlueprintZip(projectId, file, {
                expected_version: blueprintVersion,
                merge_mode: "replace",
            });
            message.success(
                `Nhập .aspack.zip thành công (SHA-256 xác thực: ${res.verified_sha256.slice(0, 12)}…) → Blueprint v${res.blueprint_version}.`
            );
            await reloadAll();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Nhập .aspack.zip thất bại.");
        } finally {
            setImporting(false);
        }
        return false;
    };

    const handleUndoSnapshot = async (snapshotId: string) => {
        if (!projectId) return;
        setUndoingId(snapshotId);
        try {
            const res = await urbanSimApi.undoStudioSnapshot(projectId, snapshotId, blueprintVersion);
            message.success(
                `Đã hoàn tác về bản lưu v${res.restored_from_version} → Blueprint hiện tại v${res.blueprint_version}.`
            );
            setUndoDrawerOpen(false);
            await reloadAll();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Hoàn tác thất bại.");
        } finally {
            setUndoingId(null);
        }
    };

    const handleSaveVisualEvent = async () => {
        if (!projectId || !evKey.trim() || !evName.trim()) {
            message.warning("Vui lòng nhập mã sự kiện và tên hiển thị.");
            return;
        }
        setSavingEvent(true);
        try {
            const existing = eventTemplates.find((t) => t.template_key === evKey.trim());
            const payload = {
                template_key: evKey.trim(),
                name: evName.trim(),
                category: evCategory,
                description:
                    evDominoRules.length > 0
                        ? `${evDesc.trim()} [Domino: ${evDominoRules.map((r) => `+${r.delay_minutes}p -> ${r.spawn_template_key}`).join("; ")}]`
                        : evDesc.trim(),
                severity_default: evSeverity,
                phases: evPhases,
            };
            if (existing) {
                await urbanSimApi.updateEventTemplate(projectId, existing.id, payload);
                message.success(`Đã cập nhật mẫu sự kiện '${evName}'.`);
            } else {
                await urbanSimApi.createEventTemplate(projectId, payload);
                message.success(`Đã tạo mẫu sự kiện trực quan '${evName}' (0 dòng JSON).`);
            }
            await reloadAll();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu mẫu sự kiện thất bại.");
        } finally {
            setSavingEvent(false);
        }
    };

    if (loading) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
                <div style={{ marginTop: 12 }}>
                    <Text type="secondary">Đang tải Scenario Studio (ScenarioBlueprint v2)...</Text>
                </div>
            </div>
        );
    }

    return (
        <div style={{ padding: 16, maxWidth: 1420, margin: "0 auto", overflowX: "clip" }}>
            <Space direction="vertical" size={14} style={{ width: "100%" }}>
                {/* Header & Unified Dual-Mode Toolbar */}
                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between">
                        <Col xs={24} lg={11}>
                            <Space wrap size={8}>
                                <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/urban-sim?projectId=${projectId}`)}>
                                    Điều phối
                                </Button>
                                <Title level={4} style={{ margin: 0 }}>
                                    Scenario Studio Song thức
                                </Title>
                                <Tag color="blue" style={{ margin: 0, fontWeight: 700 }}>
                                    Blueprint v{blueprintVersion}
                                </Tag>
                                <Tag color="orange" style={{ margin: 0 }}>
                                    UNVERIFIED_EXPLORATORY
                                </Tag>
                            </Space>
                            <div style={{ marginTop: 4 }}>
                                <Text type="secondary">
                                    {project?.name} · Kéo-Thả Thủ công ↔ AI Multimodal (Ảnh + Văn bản + CSV · DEC-05)
                                </Text>
                            </div>
                        </Col>
                        <Col xs={24} lg={13} style={{ display: "flex", justifyContent: "flex-end" }}>
                            <Space wrap size={8}>
                                <Button
                                    type="primary"
                                    icon={<RobotOutlined />}
                                    onClick={() => setAiDrawerOpen(true)}
                                >
                                    AI Đồng thiết lập (Ảnh + Văn bản + CSV)
                                </Button>
                                <Button icon={<DownloadOutlined />} onClick={handleExportAspack}>
                                    Xuất .aspack.zip
                                </Button>
                                <Upload
                                    beforeUpload={(f) => {
                                        void handleImportAspack(f);
                                        return false;
                                    }}
                                    showUploadList={false}
                                    accept=".zip,.aspack.zip"
                                >
                                    <Button icon={<UploadOutlined />} loading={importing}>
                                        Nhập .aspack.zip
                                    </Button>
                                </Upload>
                                <Button icon={<HistoryOutlined />} onClick={() => setUndoDrawerOpen(true)}>
                                    Hoàn tác (Undo · {snapshots.length})
                                </Button>
                            </Space>
                        </Col>
                    </Row>
                </Card>

                {/* Live SSOT KPI Strip */}
                <Row gutter={[10, 10]}>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Khu vực (Zones)</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>{zones.length}</div>
                        </Card>
                    </Col>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Chốt / Pin</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>{checkpoints.length}</div>
                        </Card>
                    </Col>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Vật thể Vật lý</Text>
                            <div style={{ fontSize: 20, fontWeight: 700, color: "#1d4ed8" }}>{placedAssets.length}</div>
                        </Card>
                    </Col>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Phương tiện</Text>
                            <div style={{ fontSize: 20, fontWeight: 700, color: "#0f766e" }}>{vehicles.length}</div>
                        </Card>
                    </Col>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Nhân sự &amp; Cư dân</Text>
                            <div style={{ fontSize: 20, fontWeight: 700 }}>{personas.length}</div>
                        </Card>
                    </Col>
                    <Col xs={12} sm={6} md={4}>
                        <Card size="small">
                            <Text type="secondary" style={{ fontSize: 12 }}>Mẫu Sự kiện</Text>
                            <div style={{ fontSize: 20, fontWeight: 700, color: "#c2410c" }}>{eventTemplates.length}</div>
                        </Card>
                    </Col>
                </Row>

                {/* Main 3-Tab Studio Workspace */}
                <Card size="small">
                    <Tabs
                        defaultActiveKey="map_canvas"
                        items={[
                            {
                                key: "map_canvas",
                                label: "1. Không gian Bản đồ & Kéo-Thả Song thức (2D / 2.5D / 3D)",
                                children: (
                                    <UrbanZoneMap
                                        projectId={projectId}
                                        hasZoneMapImage={Boolean(project?.has_zone_map_image)}
                                        hasDigitalMap={hasDigitalMap}
                                        digitalMap={digitalMapMeta}
                                        staticZones={zones}
                                        checkpoints={checkpoints}
                                        placedAssets={placedAssets}
                                        vehicles={vehicles}
                                        staticPersonas={personas}
                                        editableMap
                                        onMapUpdated={() => void reloadAll()}
                                        onAssetsChanged={() => void reloadAll()}
                                    />
                                ),
                            },
                            {
                                key: "domino_events",
                                label: `2. Sự kiện & Chuỗi Domino Trực quan (Zero-JSON · ${eventTemplates.length})`,
                                children: (
                                    <Space direction="vertical" size={12} style={{ width: "100%" }}>
                                        <Card
                                            size="small"
                                            title={
                                                <Space size={6}>
                                                    <ThunderboltOutlined style={{ color: "#ea580c" }} />
                                                    <span>Tạo / Cập nhật Mẫu Sự kiện &amp; Luật Domino không cần viết JSON</span>
                                                </Space>
                                            }
                                            extra={
                                                <Button
                                                    type="primary"
                                                    icon={<SaveOutlined />}
                                                    loading={savingEvent}
                                                    onClick={() => void handleSaveVisualEvent()}
                                                >
                                                    Lưu mẫu sự kiện vào Dự án
                                                </Button>
                                            }
                                        >
                                            <Row gutter={[10, 10]} style={{ marginBottom: 12 }}>
                                                <Col xs={24} sm={6}>
                                                    <Text strong style={{ fontSize: 12 }}>Mã sự kiện (slug):</Text>
                                                    <Input value={evKey} onChange={(e) => setEvKey(e.target.value)} style={{ marginTop: 4 }} />
                                                </Col>
                                                <Col xs={24} sm={8}>
                                                    <Text strong style={{ fontSize: 12 }}>Tên sự kiện:</Text>
                                                    <Input value={evName} onChange={(e) => setEvName(e.target.value)} style={{ marginTop: 4 }} />
                                                </Col>
                                                <Col xs={12} sm={5}>
                                                    <Text strong style={{ fontSize: 12 }}>Nhóm:</Text>
                                                    <Select
                                                        style={{ width: "100%", marginTop: 4 }}
                                                        value={evCategory}
                                                        onChange={setEvCategory}
                                                        options={[
                                                            { value: "facility", label: "Kỹ thuật / Thang máy" },
                                                            { value: "hydro_weather", label: "Ngập lụt / Mưa bão" },
                                                            { value: "utility", label: "Điện / Nước" },
                                                            { value: "fire", label: "Cháy nổ / Khói" },
                                                            { value: "hazard", label: "Khác" },
                                                        ]}
                                                    />
                                                </Col>
                                                <Col xs={12} sm={5}>
                                                    <Text strong style={{ fontSize: 12 }}>Mức độ (0.1 → 1.0):</Text>
                                                    <InputNumber
                                                        min={0.1}
                                                        max={1.0}
                                                        step={0.05}
                                                        value={evSeverity}
                                                        onChange={(v) => setEvSeverity(Number(v ?? 0.8))}
                                                        style={{ width: "100%", marginTop: 4 }}
                                                    />
                                                </Col>
                                                <Col xs={24}>
                                                    <Text strong style={{ fontSize: 12 }}>Mô tả nghiệp vụ:</Text>
                                                    <Input value={evDesc} onChange={(e) => setEvDesc(e.target.value)} style={{ marginTop: 4 }} />
                                                </Col>
                                            </Row>

                                            <VisualDominoEventGraph
                                                phases={evPhases}
                                                onChangePhases={setEvPhases}
                                                dominoRules={evDominoRules}
                                                onChangeDominoRules={setEvDominoRules}
                                                availableZones={zones.map((z) => ({ zone_key: z.zone_key, name: z.name }))}
                                                availableTemplates={eventTemplates.map((t) => ({ template_key: t.template_key, name: t.name }))}
                                                availableAssets={placedAssets.map((a) => ({ asset_code: a.asset_code, name: a.name }))}
                                                rootEventName={evName || evKey}
                                            />
                                        </Card>

                                        <Card size="small" title={`Danh sách Mẫu Sự kiện hiện có (${eventTemplates.length})`}>
                                            <Table
                                                size="small"
                                                rowKey="id"
                                                pagination={{ pageSize: 8 }}
                                                dataSource={eventTemplates}
                                                columns={[
                                                    { title: "Mã", dataIndex: "template_key", key: "k", render: (v: string) => <Tag>{v}</Tag> },
                                                    { title: "Tên sự kiện", dataIndex: "name", key: "n" },
                                                    { title: "Nhóm", dataIndex: "category", key: "c", render: (v: string) => <Tag color="blue">{v}</Tag> },
                                                    { title: "Số pha", key: "p", render: (_, r) => `${(r.phases || []).length} pha` },
                                                    { title: "Mô tả", dataIndex: "description", key: "d", ellipsis: true },
                                                ]}
                                            />
                                        </Card>
                                    </Space>
                                ),
                            },
                            {
                                key: "blueprint_audit",
                                label: `3. Gói Blueprint v2 & Lịch sử Undo (${snapshots.length})`,
                                children: (
                                    <Space direction="vertical" size={12} style={{ width: "100%" }}>
                                        <Alert
                                            type="success"
                                            showIcon
                                            icon={<SafetyCertificateOutlined />}
                                            message={`Bảo mật ScenarioBlueprint v2 (FND-03 & FND-05) — Phiên bản hiện hành: v${blueprintVersion}`}
                                            description="Xuất .aspack.zip tự động tẩy sạch 100% *_enc (login_password_enc, atlas_api_key_enc, auth_secret_enc) và ẩn danh PII. Nhập .aspack.zip xác thực SHA-256 trong thư mục staging, chặn zip-slip và commit nguyên tử trong 1 transaction SQLite."
                                        />
                                        <Card size="small" title={`Lịch sử Bản lưu Hoàn tác — Undo Snapshots (${snapshots.length} / 20)`}>
                                            {snapshots.length === 0 ? (
                                                <Empty description="Chưa có bản lưu Undo nào. Hệ thống sẽ tự động tạo bản lưu trước mỗi lần Apply AI Draft hoặc Nhập .aspack.zip." />
                                            ) : (
                                                <Table
                                                    size="small"
                                                    rowKey="id"
                                                    pagination={false}
                                                    dataSource={snapshots}
                                                    columns={[
                                                        { title: "Phiên bản", dataIndex: "blueprint_version", key: "v", render: (v: number) => <Tag color="blue">v{v}</Tag> },
                                                        { title: "Lý do lưu", dataIndex: "reason", key: "r" },
                                                        {
                                                            title: "Quy mô thực thể",
                                                            key: "c",
                                                            render: (_, r) => (
                                                                <Space wrap size={4}>
                                                                    <Tag>{r.counts.zones} khu</Tag>
                                                                    <Tag>{r.counts.placed_assets} vật thể</Tag>
                                                                    <Tag>{r.counts.vehicles} xe</Tag>
                                                                    <Tag>{r.counts.personas} persona</Tag>
                                                                </Space>
                                                            ),
                                                        },
                                                        {
                                                            title: "Thao tác",
                                                            key: "act",
                                                            render: (_, r) => (
                                                                <Popconfirm
                                                                    title={`Hoàn tác toàn bộ dự án về bản lưu v${r.blueprint_version}?`}
                                                                    okText="Hoàn tác"
                                                                    cancelText="Hủy"
                                                                    onConfirm={() => void handleUndoSnapshot(r.id)}
                                                                >
                                                                    <Button
                                                                        size="small"
                                                                        icon={<RollbackOutlined />}
                                                                        loading={undoingId === r.id}
                                                                    >
                                                                        Khôi phục v{r.blueprint_version}
                                                                    </Button>
                                                                </Popconfirm>
                                                            ),
                                                        },
                                                    ]}
                                                />
                                            )}
                                        </Card>
                                        {blueprint && (
                                            <Card size="small" title="Xem trước Cấu trúc ScenarioBlueprint v2 (Chỉ đọc · 0 bí mật *_enc)">
                                                <pre style={{ maxHeight: 280, overflow: "auto", fontSize: 11, background: "#0f172a", color: "#e2e8f0", padding: 12, borderRadius: 8, margin: 0 }}>
                                                    {JSON.stringify(
                                                        {
                                                            schema_version: blueprint.schema_version,
                                                            blueprint_version: blueprint.blueprint_version,
                                                            calibration_label: blueprint.calibration_label,
                                                            counts: {
                                                                zones: blueprint.zones.length,
                                                                checkpoints: blueprint.checkpoints.length,
                                                                personas: blueprint.personas.length,
                                                                placed_assets: blueprint.placed_assets.length,
                                                                vehicles: blueprint.vehicles.length,
                                                                event_templates: blueprint.event_templates.length,
                                                            },
                                                        },
                                                        null,
                                                        2
                                                    )}
                                                </pre>
                                            </Card>
                                        )}
                                    </Space>
                                ),
                            },
                        ]}
                    />
                </Card>
            </Space>

            <AiMultimodalCoSetupDrawer
                open={aiDrawerOpen}
                projectId={projectId}
                blueprintVersion={blueprintVersion}
                onClose={() => setAiDrawerOpen(false)}
                onApplied={() => void reloadAll()}
            />

            <Drawer
                title={`Lịch sử Hoàn tác Blueprint (${snapshots.length} bản lưu)`}
                placement="right"
                styles={{ wrapper: { width: Math.min(460, typeof window !== "undefined" ? window.innerWidth - 16 : 460) } }}
                open={undoDrawerOpen}
                onClose={() => setUndoDrawerOpen(false)}
            >
                {snapshots.length === 0 ? (
                    <Empty description="Chưa có bản lưu Undo nào." />
                ) : (
                    <Space direction="vertical" size={8} style={{ width: "100%" }}>
                        {snapshots.map((s) => (
                            <Card key={s.id} size="small">
                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                                    <div>
                                        <Space size={6}>
                                            <Tag color="blue" style={{ margin: 0 }}>v{s.blueprint_version}</Tag>
                                            <Text strong>{s.reason}</Text>
                                        </Space>
                                        <div style={{ fontSize: 11, color: "#64748b", marginTop: 4 }}>
                                            {s.counts.zones} khu · {s.counts.placed_assets} vật thể · {s.counts.personas} persona
                                        </div>
                                    </div>
                                    <Button
                                        size="small"
                                        type="primary"
                                        ghost
                                        icon={<RollbackOutlined />}
                                        loading={undoingId === s.id}
                                        onClick={() => void handleUndoSnapshot(s.id)}
                                    >
                                        Khôi phục
                                    </Button>
                                </div>
                            </Card>
                        ))}
                    </Space>
                )}
            </Drawer>
        </div>
    );
}
