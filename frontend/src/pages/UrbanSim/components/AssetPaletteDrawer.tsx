import {
    AppstoreAddOutlined,
    DeleteOutlined,
    ReloadOutlined,
    ToolOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Badge,
    Button,
    Card,
    Divider,
    Drawer,
    Empty,
    Grid,
    Input,
    Popconfirm,
    Segmented,
    Select,
    Space,
    Spin,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useMemo, useState } from "react";
import {
    AssetCategory,
    AssetDefinitionItem,
    DomainPackSummary,
    urbanSimApi,
    UrbanSimPlacedAsset,
    UrbanSimVehicle,
} from "../../../services/urbanSimApi";

const { Text } = Typography;

const CATEGORY_LABELS: Record<AssetCategory, { label: string; color: string }> = {
    portable_tool: { label: "Công cụ cầm tay", color: "blue" },
    infrastructure: { label: "Hạ tầng & Hàng đợi", color: "orange" },
    vehicle: { label: "Phương tiện", color: "green" },
    cosmetic_prop: { label: "Tiểu cảnh", color: "default" },
};

interface AssetPaletteDrawerProps {
    open: boolean;
    projectId: string;
    placedAssets: UrbanSimPlacedAsset[];
    vehicles: UrbanSimVehicle[];
    selectedAssetDef: AssetDefinitionItem | null;
    onSelectAssetDef: (def: AssetDefinitionItem | null) => void;
    onClose: () => void;
    onAssetsChanged: () => void;
}

export const AssetPaletteDrawer: React.FC<AssetPaletteDrawerProps> = ({
    open,
    projectId,
    placedAssets,
    vehicles,
    selectedAssetDef,
    onSelectAssetDef,
    onClose,
    onAssetsChanged,
}) => {
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;

    const [packs, setPacks] = useState<DomainPackSummary[]>([]);
    const [loading, setLoading] = useState(false);
    const [errorText, setErrorText] = useState<string | null>(null);
    const [activePackKey, setActivePackKey] = useState<string>("urban_residential_ops_v1");
    const [applyingPack, setApplyingPack] = useState(false);
    const [categoryFilter, setCategoryFilter] = useState<string>("all");
    const [searchText, setSearchText] = useState<string>("");

    const loadPacks = useCallback(async () => {
        setLoading(true);
        setErrorText(null);
        try {
            const list = await urbanSimApi.listDomainPacks();
            setPacks(list);
            if (list.length > 0 && !list.some((p) => p.pack_key === activePackKey)) {
                setActivePackKey(list[0].pack_key);
            }
        } catch (err) {
            setErrorText(err instanceof Error ? err.message : "Không thể tải danh mục Domain Pack.");
        } finally {
            setLoading(false);
        }
    }, [activePackKey]);

    const currentPack = useMemo(
        () => packs.find((p) => p.pack_key === activePackKey) || packs[0] || null,
        [packs, activePackKey]
    );

    const filteredDefs = useMemo(() => {
        if (!currentPack) return [];
        const q = searchText.trim().toLowerCase();
        return currentPack.assets.filter((item) => {
            if (categoryFilter !== "all" && item.category !== categoryFilter) {
                return false;
            }
            if (q) {
                return (
                    item.name.toLowerCase().includes(q) ||
                    item.asset_key.toLowerCase().includes(q) ||
                    item.description.toLowerCase().includes(q)
                );
            }
            return true;
        });
    }, [currentPack, categoryFilter, searchText]);

    const handleApplyPack = async (replaceExisting: boolean) => {
        if (!currentPack) return;
        setApplyingPack(true);
        try {
            const res = await urbanSimApi.applyDomainPack(projectId, currentPack.pack_key, replaceExisting);
            message.success(
                `Đã nạp gói "${res.result.pack_name}": +${res.result.added_assets} vật thể, +${res.result.added_vehicles} phương tiện.`
            );
            onAssetsChanged();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Áp dụng Domain Pack thất bại.");
        } finally {
            setApplyingPack(false);
        }
    };

    const handleDeleteAsset = async (asset: UrbanSimPlacedAsset) => {
        try {
            await urbanSimApi.deleteProjectAsset(projectId, asset.id);
            message.success(`Đã xóa "${asset.name}".`);
            onAssetsChanged();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa vật thể thất bại.");
        }
    };

    const handleDeleteVehicle = async (veh: UrbanSimVehicle) => {
        try {
            await urbanSimApi.deleteProjectVehicle(projectId, veh.id);
            message.success(`Đã xóa phương tiện "${veh.name}".`);
            onAssetsChanged();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa phương tiện thất bại.");
        }
    };

    return (
        <Drawer
            title={
                <Space size={8}>
                    <ToolOutlined />
                    <span>Thư viện Vật thể &amp; Phương tiện</span>
                    <Badge count={placedAssets.length + vehicles.length} style={{ backgroundColor: "#0ea5e9" }} />
                </Space>
            }
            placement="right"
            width={isMobile ? "100%" : 440}
            open={open}
            afterOpenChange={(visible) => {
                if (visible) {
                    void loadPacks();
                }
            }}
            onClose={onClose}
            extra={
                <Button size="small" icon={<ReloadOutlined />} onClick={() => void loadPacks()} loading={loading}>
                    Làm mới
                </Button>
            }
        >
            <Space direction="vertical" style={{ width: "100%" }} size={12}>
                {errorText && (
                    <Alert
                        type="error"
                        showIcon
                        message="Lỗi tải thư viện Domain Pack"
                        description={errorText}
                        action={
                            <Button size="small" onClick={() => void loadPacks()}>
                                Thử lại
                            </Button>
                        }
                    />
                )}

                <Card size="small" title="Gói Nghiệp vụ (Business Domain Pack)">
                    <Space direction="vertical" style={{ width: "100%" }} size={8}>
                        <Select
                            style={{ width: "100%" }}
                            value={activePackKey}
                            onChange={(val) => setActivePackKey(val)}
                            loading={loading}
                            options={packs.map((p) => ({
                                value: p.pack_key,
                                label: `${p.name} (${p.total_definitions} mục)`,
                            }))}
                            placeholder="Chọn gói thư viện ngành"
                        />
                        {currentPack && (
                            <Text type="secondary" style={{ fontSize: 12 }}>
                                {currentPack.description}
                            </Text>
                        )}
                        <Space wrap>
                            <Button
                                type="primary"
                                size="small"
                                icon={<AppstoreAddOutlined />}
                                loading={applyingPack}
                                disabled={!currentPack}
                                onClick={() => void handleApplyPack(false)}
                            >
                                Nạp thêm mặc định vào dự án
                            </Button>
                            <Popconfirm
                                title="Thay thế toàn bộ vật thể & xe hiện có bằng bộ mặc định của gói này?"
                                okText="Thay thế"
                                cancelText="Hủy"
                                onConfirm={() => void handleApplyPack(true)}
                            >
                                <Button size="small" danger loading={applyingPack} disabled={!currentPack}>
                                    Nạp lại từ đầu
                                </Button>
                            </Popconfirm>
                        </Space>
                    </Space>
                </Card>

                {selectedAssetDef && (
                    <Alert
                        type="info"
                        showIcon
                        message={`Đang chọn đặt: ${selectedAssetDef.icon_emoji} ${selectedAssetDef.name}`}
                        description="Bấm trực tiếp lên vị trí bất kỳ trên Bản đồ 2D để đặt vật thể/phương tiện này."
                        action={
                            <Button size="small" onClick={() => onSelectAssetDef(null)}>
                                Bỏ chọn
                            </Button>
                        }
                    />
                )}

                <Input.Search
                    allowClear
                    placeholder="Tìm bình chữa cháy, thang máy, barie, xe điện..."
                    value={searchText}
                    onChange={(e) => setSearchText(e.target.value)}
                />

                <Segmented
                    block
                    size="small"
                    value={categoryFilter}
                    onChange={(v) => setCategoryFilter(String(v))}
                    options={[
                        { label: "Tất cả", value: "all" },
                        { label: "Công cụ", value: "portable_tool" },
                        { label: "Hạ tầng", value: "infrastructure" },
                        { label: "Xe", value: "vehicle" },
                        { label: "Tiểu cảnh", value: "cosmetic_prop" },
                    ]}
                />

                {loading ? (
                    <div style={{ textAlign: "center", padding: 24 }}>
                        <Spin tip="Đang tải danh mục vật thể..." />
                    </div>
                ) : filteredDefs.length === 0 ? (
                    <Empty description="Không có hạng mục nào khớp bộ lọc." />
                ) : (
                    <div style={{ maxHeight: 340, overflowY: "auto", paddingRight: 4 }}>
                        <Space direction="vertical" style={{ width: "100%" }} size={8}>
                            {filteredDefs.map((def) => {
                                const isPicked = selectedAssetDef?.asset_key === def.asset_key;
                                const catMeta = CATEGORY_LABELS[def.category] || {
                                    label: def.category,
                                    color: "default",
                                };
                                return (
                                    <Card
                                        key={def.asset_key}
                                        size="small"
                                        hoverable
                                        onClick={() => {
                                            onSelectAssetDef(isPicked ? null : def);
                                            if (!isPicked && isMobile) {
                                                onClose();
                                            }
                                        }}
                                        style={{
                                            borderColor: isPicked ? "#0ea5e9" : undefined,
                                            background: isPicked ? "#f0f9ff" : undefined,
                                        }}
                                    >
                                        <Space align="start" style={{ width: "100%", justifyContent: "space-between" }}>
                                            <Space align="start" size={8}>
                                                <span style={{ fontSize: 20 }}>{def.icon_emoji}</span>
                                                <div>
                                                    <Text strong style={{ display: "block", fontSize: 13 }}>
                                                        {def.name}
                                                    </Text>
                                                    <Space wrap size={4} style={{ marginTop: 2 }}>
                                                        <Tag color={catMeta.color} style={{ margin: 0, fontSize: 11 }}>
                                                            {catMeta.label}
                                                        </Tag>
                                                        {def.queue_capacity > 0 && (
                                                            <Tag style={{ margin: 0, fontSize: 11 }}>
                                                                Hàng đợi: {def.queue_capacity}
                                                            </Tag>
                                                        )}
                                                        {def.speed_mps && (
                                                            <Tag color="cyan" style={{ margin: 0, fontSize: 11 }}>
                                                                {def.speed_mps} m/s
                                                            </Tag>
                                                        )}
                                                    </Space>
                                                    <Text type="secondary" style={{ fontSize: 11, display: "block", marginTop: 4 }}>
                                                        {def.description}
                                                    </Text>
                                                </div>
                                            </Space>
                                            <Button size="small" type={isPicked ? "primary" : "default"}>
                                                {isPicked ? "Đang chọn" : "Đặt"}
                                            </Button>
                                        </Space>
                                    </Card>
                                );
                            })}
                        </Space>
                    </div>
                )}

                <Divider style={{ margin: "8px 0" }}>
                    Đã đặt trên bản đồ ({placedAssets.length} vật thể · {vehicles.length} xe)
                </Divider>

                {placedAssets.length === 0 && vehicles.length === 0 ? (
                    <Empty
                        image={Empty.PRESENTED_IMAGE_SIMPLE}
                        description="Dự án chưa có vật thể nào. Bấm 'Nạp thêm mặc định' hoặc chọn mục ở trên để đặt."
                    />
                ) : (
                    <div style={{ maxHeight: 220, overflowY: "auto", paddingRight: 4 }}>
                        <Space direction="vertical" style={{ width: "100%" }} size={6}>
                            {placedAssets.map((a) => (
                                <div
                                    key={a.id}
                                    style={{
                                        display: "flex",
                                        alignItems: "center",
                                        justifyContent: "space-between",
                                        padding: "6px 8px",
                                        border: "1px solid #e2e8f0",
                                        borderRadius: 6,
                                        fontSize: 12,
                                    }}
                                >
                                    <Space size={6}>
                                        <span>{a.icon_emoji}</span>
                                        <div>
                                            <Text strong style={{ fontSize: 12 }}>{a.name}</Text>
                                            <div style={{ fontSize: 11, color: "#64748b" }}>
                                                {a.asset_code} · {a.zone_key} · Tầng {a.floor}
                                            </div>
                                        </div>
                                    </Space>
                                    <Popconfirm
                                        title={`Xóa "${a.name}"?`}
                                        okText="Xóa"
                                        cancelText="Hủy"
                                        onConfirm={() => void handleDeleteAsset(a)}
                                    >
                                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                                    </Popconfirm>
                                </div>
                            ))}
                            {vehicles.map((v) => (
                                <div
                                    key={v.id}
                                    style={{
                                        display: "flex",
                                        alignItems: "center",
                                        justifyContent: "space-between",
                                        padding: "6px 8px",
                                        border: "1px solid #d1fae5",
                                        background: "#f0fdf4",
                                        borderRadius: 6,
                                        fontSize: 12,
                                    }}
                                >
                                    <Space size={6}>
                                        <span>{v.icon_emoji}</span>
                                        <div>
                                            <Text strong style={{ fontSize: 12 }}>{v.name}</Text>
                                            <div style={{ fontSize: 11, color: "#047857" }}>
                                                {v.vehicle_code} · {v.zone_key} · {v.speed_mps} m/s
                                            </div>
                                        </div>
                                    </Space>
                                    <Popconfirm
                                        title={`Xóa "${v.name}"?`}
                                        okText="Xóa"
                                        cancelText="Hủy"
                                        onConfirm={() => void handleDeleteVehicle(v)}
                                    >
                                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                                    </Popconfirm>
                                </div>
                            ))}
                        </Space>
                    </div>
                )}
            </Space>
        </Drawer>
    );
};
