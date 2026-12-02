import {
    ArrowRightOutlined,
    CodeOutlined,
    DeleteOutlined,
    PlusOutlined,
    ThunderboltOutlined,
} from "@ant-design/icons";
import {
    Button,
    Card,
    Col,
    Collapse,
    Input,
    InputNumber,
    Row,
    Select,
    Slider,
    Space,
    Switch,
    Tag,
    Typography,
} from "antd";
import React from "react";

const { Text } = Typography;
const { TextArea } = Input;

export interface VisualEventPhase {
    phase_name: string;
    duration_minutes: number;
    hazard_level: number;
    health_loss_per_hour: number;
    stress_gain_per_hour: number;
    fatigue_gain_per_hour: number;
    block_zone: boolean;
    close_checkpoints: boolean;
    sensory_cue: string;
}

export interface VisualDominoRule {
    delay_minutes: number;
    condition_asset_code?: string;
    condition_asset_status?: string;
    spawn_template_key: string;
    target_zones: string[];
}

interface VisualDominoEventGraphProps {
    phases: VisualEventPhase[];
    onChangePhases: (next: VisualEventPhase[]) => void;
    dominoRules?: VisualDominoRule[];
    onChangeDominoRules?: (next: VisualDominoRule[]) => void;
    availableZones?: Array<{ zone_key: string; name: string }>;
    availableTemplates?: Array<{ template_key: string; name: string }>;
    availableAssets?: Array<{ asset_code: string; name: string }>;
    rootEventName?: string;
}

const PHASE_COLORS: Record<string, string> = {
    onset: "orange",
    peak: "red",
    subsiding: "green",
};

export const VisualDominoEventGraph: React.FC<VisualDominoEventGraphProps> = ({
    phases,
    onChangePhases,
    dominoRules = [],
    onChangeDominoRules,
    availableZones = [],
    availableTemplates = [],
    availableAssets = [],
    rootEventName = "Sự kiện gốc",
}) => {
    const updatePhase = (idx: number, patch: Partial<VisualEventPhase>) => {
        onChangePhases(phases.map((p, i) => (i === idx ? { ...p, ...patch } : p)));
    };

    const addPhase = () => {
        onChangePhases([
            ...phases,
            {
                phase_name: phases.length === 0 ? "onset" : phases.length === 1 ? "peak" : "subsiding",
                duration_minutes: 20,
                hazard_level: 0.55,
                health_loss_per_hour: 0.05,
                stress_gain_per_hour: 0.18,
                fatigue_gain_per_hour: 0.08,
                block_zone: false,
                close_checkpoints: false,
                sensory_cue: "Dấu hiệu cảm nhận tại hiện trường.",
            },
        ]);
    };

    const removePhase = (idx: number) => {
        if (phases.length <= 1) return;
        onChangePhases(phases.filter((_, i) => i !== idx));
    };

    const addDominoRule = () => {
        if (!onChangeDominoRules) return;
        onChangeDominoRules([
            ...dominoRules,
            {
                delay_minutes: 10,
                condition_asset_code: availableAssets[0]?.asset_code || "",
                condition_asset_status: "BROKEN",
                spawn_template_key: availableTemplates[0]?.template_key || "power_water_outage",
                target_zones: availableZones[0] ? [availableZones[0].zone_key] : [],
            },
        ]);
    };

    const updateDomino = (idx: number, patch: Partial<VisualDominoRule>) => {
        if (!onChangeDominoRules) return;
        onChangeDominoRules(dominoRules.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
    };

    const removeDomino = (idx: number) => {
        if (!onChangeDominoRules) return;
        onChangeDominoRules(dominoRules.filter((_, i) => i !== idx));
    };

    return (
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
            {/* 1. Visual Phase Flow Timeline */}
            <Card
                size="small"
                title={
                    <Space size={6}>
                        <ThunderboltOutlined style={{ color: "#ea580c" }} />
                        <span>Dòng thời gian Pha Sự kiện Trực quan (Zero-JSON · {phases.length} pha)</span>
                    </Space>
                }
                extra={
                    <Button size="small" type="dashed" icon={<PlusOutlined />} onClick={addPhase}>
                        Thêm pha
                    </Button>
                }
            >
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 10 }}>
                    {phases.map((p, idx) => (
                        <React.Fragment key={`pill-${idx}`}>
                            <Tag color={PHASE_COLORS[p.phase_name] || "blue"} style={{ margin: 0, padding: "2px 8px" }}>
                                #{idx + 1} {p.phase_name} · {p.duration_minutes}p · Mức {Math.round(p.hazard_level * 100)}%
                            </Tag>
                            {idx < phases.length - 1 && <ArrowRightOutlined style={{ color: "#94a3b8", fontSize: 11 }} />}
                        </React.Fragment>
                    ))}
                </div>

                <Space direction="vertical" size={8} style={{ width: "100%" }}>
                    {phases.map((p, idx) => (
                        <Card
                            key={`phase-${idx}`}
                            size="small"
                            type="inner"
                            title={
                                <Space size={6}>
                                    <Tag color={PHASE_COLORS[p.phase_name] || "blue"} style={{ margin: 0 }}>
                                        Pha #{idx + 1}
                                    </Tag>
                                    <Input
                                        size="small"
                                        style={{ width: 130 }}
                                        value={p.phase_name}
                                        onChange={(e) => updatePhase(idx, { phase_name: e.target.value })}
                                    />
                                </Space>
                            }
                            extra={
                                <Button
                                    size="small"
                                    type="text"
                                    danger
                                    icon={<DeleteOutlined />}
                                    disabled={phases.length <= 1}
                                    onClick={() => removePhase(idx)}
                                />
                            }
                        >
                            <Row gutter={[10, 8]} align="middle">
                                <Col xs={12} sm={6}>
                                    <Text style={{ fontSize: 11 }}>Thời lượng (phút)</Text>
                                    <InputNumber
                                        size="small"
                                        min={5}
                                        max={1440}
                                        value={p.duration_minutes}
                                        onChange={(v) => updatePhase(idx, { duration_minutes: Number(v ?? 15) })}
                                        style={{ width: "100%" }}
                                    />
                                </Col>
                                <Col xs={12} sm={8}>
                                    <Text style={{ fontSize: 11 }}>Mức độ nguy hiểm ({Math.round(p.hazard_level * 100)}%)</Text>
                                    <Slider
                                        min={0}
                                        max={1}
                                        step={0.05}
                                        value={p.hazard_level}
                                        onChange={(v) => updatePhase(idx, { hazard_level: Number(v) })}
                                        style={{ margin: "4px 6px" }}
                                    />
                                </Col>
                                <Col xs={12} sm={5}>
                                    <Text style={{ fontSize: 11, display: "block" }}>Phong tỏa vùng</Text>
                                    <Switch
                                        size="small"
                                        checked={p.block_zone}
                                        onChange={(v) => updatePhase(idx, { block_zone: v })}
                                        checkedChildren="Khóa"
                                        unCheckedChildren="Mở"
                                    />
                                </Col>
                                <Col xs={12} sm={5}>
                                    <Text style={{ fontSize: 11, display: "block" }}>Đóng chốt</Text>
                                    <Switch
                                        size="small"
                                        checked={p.close_checkpoints}
                                        onChange={(v) => updatePhase(idx, { close_checkpoints: v })}
                                        checkedChildren="Đóng"
                                        unCheckedChildren="Mở"
                                    />
                                </Col>
                                <Col xs={24}>
                                    <Text style={{ fontSize: 11 }}>Dấu hiệu cảm nhận tại hiện trường (PADM Sensory Cue):</Text>
                                    <Input
                                        size="small"
                                        value={p.sensory_cue}
                                        onChange={(e) => updatePhase(idx, { sensory_cue: e.target.value })}
                                        placeholder="vd: Nước tràn qua ram dốc, sàn trơn trượt..."
                                    />
                                </Col>
                            </Row>
                        </Card>
                    ))}
                </Space>
            </Card>

            {/* 2. Visual IF-THEN Domino Chain Builder */}
            {onChangeDominoRules && (
                <Card
                    size="small"
                    title={
                        <Space size={6}>
                            <ThunderboltOutlined style={{ color: "#7c3aed" }} />
                            <span>Sơ đồ Chuỗi Domino IF-THEN Trực quan ({dominoRules.length} luật)</span>
                        </Space>
                    }
                    extra={
                        <Button size="small" type="primary" ghost icon={<PlusOutlined />} onClick={addDominoRule}>
                            Thêm luật Domino
                        </Button>
                    }
                >
                    {dominoRules.length === 0 ? (
                        <Text type="secondary" style={{ fontSize: 12 }}>
                            Chưa có luật Domino dây chuyền. Bấm “Thêm luật Domino” để nối sự kiện kế tiếp bằng thao tác trực quan.
                        </Text>
                    ) : (
                        <Space direction="vertical" size={8} style={{ width: "100%" }}>
                            {dominoRules.map((rule, idx) => (
                                <Card key={`dom-${idx}`} size="small" style={{ background: "#faf5ff", borderColor: "#d8b4fe" }}>
                                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
                                        <Space wrap size={6}>
                                            <Tag color="red" style={{ margin: 0 }}>IF: {rootEventName}</Tag>
                                            <ArrowRightOutlined style={{ color: "#7c3aed" }} />
                                            <Tag color="purple" style={{ margin: 0 }}>
                                                +{rule.delay_minutes} phút {rule.condition_asset_code ? `· ${rule.condition_asset_code}=${rule.condition_asset_status || "BROKEN"}` : ""}
                                            </Tag>
                                            <ArrowRightOutlined style={{ color: "#7c3aed" }} />
                                            <Tag color="volcano" style={{ margin: 0 }}>THEN: {rule.spawn_template_key}</Tag>
                                        </Space>
                                        <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => removeDomino(idx)} />
                                    </div>
                                    <Row gutter={[8, 8]}>
                                        <Col xs={12} sm={5}>
                                            <Text style={{ fontSize: 11 }}>Độ trễ (phút)</Text>
                                            <InputNumber
                                                size="small"
                                                min={1}
                                                max={180}
                                                value={rule.delay_minutes}
                                                onChange={(v) => updateDomino(idx, { delay_minutes: Number(v ?? 10) })}
                                                style={{ width: "100%" }}
                                            />
                                        </Col>
                                        <Col xs={12} sm={7}>
                                            <Text style={{ fontSize: 11 }}>Điều kiện vật thể (tùy chọn)</Text>
                                            <Select
                                                size="small"
                                                allowClear
                                                style={{ width: "100%" }}
                                                value={rule.condition_asset_code || undefined}
                                                onChange={(v) => updateDomino(idx, { condition_asset_code: v || "" })}
                                                options={availableAssets.map((a) => ({ value: a.asset_code, label: `${a.name} (${a.asset_code})` }))}
                                            />
                                        </Col>
                                        <Col xs={12} sm={6}>
                                            <Text style={{ fontSize: 11 }}>Kích hoạt sự kiện kế tiếp</Text>
                                            <Select
                                                size="small"
                                                style={{ width: "100%" }}
                                                value={rule.spawn_template_key}
                                                onChange={(v) => updateDomino(idx, { spawn_template_key: v })}
                                                options={
                                                    availableTemplates.length > 0
                                                        ? availableTemplates.map((t) => ({ value: t.template_key, label: t.name }))
                                                        : [
                                                              { value: "power_water_outage", label: "Mất điện / nước" },
                                                              { value: "elevator_trap", label: "Kẹt thang máy" },
                                                          ]
                                                }
                                            />
                                        </Col>
                                        <Col xs={12} sm={6}>
                                            <Text style={{ fontSize: 11 }}>Khu vực lan truyền</Text>
                                            <Select
                                                size="small"
                                                mode="multiple"
                                                style={{ width: "100%" }}
                                                value={rule.target_zones}
                                                onChange={(v) => updateDomino(idx, { target_zones: v })}
                                                options={availableZones.map((z) => ({ value: z.zone_key, label: z.name }))}
                                            />
                                        </Col>
                                    </Row>
                                </Card>
                            ))}
                        </Space>
                    )}
                </Card>
            )}

            {/* 3. Collapsible Advanced JSON (100% Backward Compatibility) */}
            <Collapse
                size="small"
                items={[
                    {
                        key: "json",
                        label: (
                            <Space size={6}>
                                <CodeOutlined />
                                <span>JSON nâng cao (tùy chọn — tự đồng bộ với trình dựng trực quan)</span>
                            </Space>
                        ),
                        children: (
                            <TextArea
                                rows={6}
                                style={{ fontFamily: "monospace", fontSize: 11 }}
                                value={JSON.stringify(phases, null, 2)}
                                onChange={(e) => {
                                    try {
                                        const parsed = JSON.parse(e.target.value);
                                        if (Array.isArray(parsed)) {
                                            onChangePhases(parsed as VisualEventPhase[]);
                                        }
                                    } catch {
                                        // ignore mid-edit JSON syntax error
                                    }
                                }}
                            />
                        ),
                    },
                ]}
            />
        </Space>
    );
};
