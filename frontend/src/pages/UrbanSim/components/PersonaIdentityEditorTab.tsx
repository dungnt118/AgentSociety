import {
    DeleteOutlined,
    PlusOutlined,
    UserOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Input,
    InputNumber,
    Row,
    Select,
    Slider,
    Space,
    Tag,
    Typography,
} from "antd";
import React from "react";
import { BehavioralEconomicsTraits, PersonIdentitySpec } from "../../../services/urbanSimApi";

const DEFAULT_BEHAVIORAL_ECON: BehavioralEconomicsTraits = {
    reciprocity: 0.58,
    inequity_aversion: 0.55,
    risk_tolerance: 0.45,
    satisficing: 0.58,
    present_bias: 0.52,
    pinned: false,
};

const BEHAVIORAL_ECON_AXES: Array<{
    key: keyof Omit<BehavioralEconomicsTraits, "pinned">;
    label: string;
    hint: string;
}> = [
    { key: "reciprocity", label: "Có đi có lại (Reciprocity)", hint: "Cao = đáp trả thiện chí / tin tưởng nhau" },
    { key: "inequity_aversion", label: "Ác cảm bất công (Inequity Aversion)", hint: "Cao = phản đối chia chác lệch lạc" },
    { key: "risk_tolerance", label: "Chấp nhận rủi ro (Risk Tolerance)", hint: "Cao = dám đặt niềm tin hoặc thử nghiệm mới" },
    { key: "satisficing", label: "Chọn vừa đủ tốt (Satisficing)", hint: "Cao = không vắt kiệt lợi ích từng đồng cuối" },
    { key: "present_bias", label: "Thiên vị hiện tại (Present Bias)", hint: "Cao = ưu tiên kết quả ngay trước mắt" },
];

const { Text } = Typography;
const { TextArea } = Input;

const KNOWN_ROUTE_PRESETS: Array<{ key: string; label: string }> = [
    { key: "/dashboard", label: "Tổng quan vận hành" },
    { key: "/residents", label: "Tra cứu cư dân & căn hộ" },
    { key: "/feedback", label: "Quản lý phản ánh cư dân" },
    { key: "/tasks", label: "Công việc thực thi" },
    { key: "/finance/invoices", label: "Công nợ & Phiếu thu" },
];

const KNOWN_PROC_PRESETS: Array<{ key: string; label: string }> = [
    { key: "lookup_resident_apartment", label: "Tra cứu căn hộ & nhân khẩu trên QLTN" },
    { key: "create_and_assign_feedback_ticket", label: "Tạo và điều phối phiếu phản ánh" },
    { key: "reconcile_service_fee_debt", label: "Đối soát công nợ & phí dịch vụ tháng" },
    { key: "register_parking_card", label: "Đăng ký thẻ xe & kiểm tra bãi xe" },
];

interface PersonaIdentityEditorTabProps {
    spec: PersonIdentitySpec;
    homeZone?: string;
    groupType?: "BQL" | "RESIDENT";
    onChange: (next: PersonIdentitySpec) => void;
}

export const PersonaIdentityEditorTab: React.FC<PersonaIdentityEditorTabProps> = ({
    spec,
    homeZone = "",
    groupType = "BQL",
    onChange,
}) => {
    const webRoutes = spec.initial_epistemic_seed?.web_routes || {};
    const beTraits: BehavioralEconomicsTraits = {
        ...DEFAULT_BEHAVIORAL_ECON,
        ...(spec.l0.behavioral_economics || {}),
    };
    const masteredRouteKeys = Object.entries(webRoutes)
        .filter(([, v]) => v?.status === "mastered" || v?.status === "learned")
        .map(([k]) => k);

    const applyKnowledgePreset = (kind: "novice" | "experienced") => {
        const nextRoutes: Record<string, { status: "unknown" | "mastered"; confidence: number; label: string }> = {};
        const nextProcs: Record<string, { status: "unknown" | "mastered"; confidence: number; label: string }> = {};
        for (const r of KNOWN_ROUTE_PRESETS) {
            nextRoutes[r.key] = {
                status: kind === "experienced" ? "mastered" : "unknown",
                confidence: kind === "experienced" ? 0.9 : 0.0,
                label: r.label,
            };
        }
        for (const pr of KNOWN_PROC_PRESETS) {
            nextProcs[pr.key] = {
                status: kind === "experienced" ? "mastered" : "unknown",
                confidence: kind === "experienced" ? 0.9 : 0.0,
                label: pr.label,
            };
        }
        onChange({
            ...spec,
            l1: {
                ...spec.l1,
                friction_thresholds: {
                    ...spec.l1.friction_thresholds,
                    max_web_retries_before_help: kind === "experienced" ? 3 : 1,
                },
            },
            initial_epistemic_seed: {
                ...(spec.initial_epistemic_seed || {}),
                spatial_zones: homeZone
                    ? { [homeZone]: { status: "mastered", confidence: 0.95 } }
                    : spec.initial_epistemic_seed?.spatial_zones || {},
                web_routes: nextRoutes,
                procedures: nextProcs,
            },
        });
    };

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Alert
                type={spec.l1.calibration_label === "CALIBRATED_EMPIRICAL" ? "success" : "warning"}
                showIcon
                message={
                    <Space wrap>
                        <span>Chế độ dữ liệu:</span>
                        <Tag color="purple">
                            {spec.l1.grounding_mode === "interview_import"
                                ? "Phỏng vấn thật (Đã ẩn danh)"
                                : spec.l1.grounding_mode === "survey_anchored"
                                  ? "Neo khảo sát"
                                  : "Làm giàu khám phá"}
                        </Tag>
                        <Tag color="orange">{spec.l1.calibration_label || "UNVERIFIED_EXPLORATORY"}</Tag>
                    </Space>
                }
            />

            {/* L0: Bản tính gốc */}
            <Card size="small" title="Lớp 0 — Bản tính gốc & Thiên kiến ra quyết định">
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Đặc tính cốt lõi (nhập rồi nhấn Enter)</Text>
                        <Select
                            mode="tags"
                            style={{ width: "100%", marginTop: 4 }}
                            value={spec.l0.core_traits}
                            onChange={(vals) =>
                                onChange({ ...spec, l0: { ...spec.l0, core_traits: vals } })
                            }
                            placeholder="vd: Nguyên tắc, Ngại công nghệ, Thẳng thắn..."
                        />
                    </div>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Thiên kiến quyết định</Text>
                        <Select
                            mode="tags"
                            style={{ width: "100%", marginTop: 4 }}
                            value={spec.l0.decision_biases}
                            onChange={(vals) =>
                                onChange({ ...spec, l0: { ...spec.l0, decision_biases: vals } })
                            }
                            placeholder="vd: Tin lời hàng xóm hơn thông báo tự động..."
                        />
                    </div>
                </Space>
            </Card>

            {/* L1: Đời sống, mâu thuẫn & ngưỡng ma sát */}
            <Card size="small" title="Lớp 1 — Đời sống, Mâu thuẫn nội tại & Ngưỡng ma sát">
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Tiểu sử & kết cấu đời sống sâu</Text>
                        <TextArea
                            rows={3}
                            style={{ marginTop: 4 }}
                            value={spec.l1.life_texture}
                            onChange={(e) =>
                                onChange({ ...spec, l1: { ...spec.l1, life_texture: e.target.value } })
                            }
                            placeholder="Mô tả thói quen, hoàn cảnh, điều làm nhân vật bực bội hoặc yên tâm..."
                        />
                    </div>

                    <div>
                        <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 6 }}>
                            <Text strong style={{ fontSize: 12 }}>
                                Mâu thuẫn nội tại: Nói một đằng ↔ Thực tế dễ làm ({spec.l1.contradictions.length})
                            </Text>
                            <Button
                                size="small"
                                icon={<PlusOutlined />}
                                onClick={() =>
                                    onChange({
                                        ...spec,
                                        l1: {
                                            ...spec.l1,
                                            contradictions: [
                                                ...spec.l1.contradictions,
                                                {
                                                    stated: "Luôn nói sẽ làm nhanh gọn theo quy trình.",
                                                    actual_tendency: "Gặp giao diện khó hiểu hoặc bị giục gấp dễ chững lại.",
                                                    trigger: "Lỗi bất ngờ hoặc áp lực cao",
                                                },
                                            ],
                                        },
                                    })
                                }
                            >
                                Thêm mâu thuẫn
                            </Button>
                        </Space>
                        <Space direction="vertical" size="small" style={{ width: "100%" }}>
                            {spec.l1.contradictions.map((c, idx) => (
                                <Card
                                    key={idx}
                                    size="small"
                                    style={{ background: "#fff7ed" }}
                                    extra={
                                        <Button
                                            size="small"
                                            danger
                                            icon={<DeleteOutlined />}
                                            onClick={() => {
                                                const next = spec.l1.contradictions.filter((_, i) => i !== idx);
                                                onChange({ ...spec, l1: { ...spec.l1, contradictions: next } });
                                            }}
                                        />
                                    }
                                    title={`Mâu thuẫn #${idx + 1}`}
                                >
                                    <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                        <Input
                                            size="small"
                                            addonBefore="Nói ra"
                                            value={c.stated}
                                            onChange={(e) => {
                                                const next = [...spec.l1.contradictions];
                                                next[idx] = { ...c, stated: e.target.value };
                                                onChange({ ...spec, l1: { ...spec.l1, contradictions: next } });
                                            }}
                                        />
                                        <Input
                                            size="small"
                                            addonBefore="Thực tế"
                                            value={c.actual_tendency}
                                            onChange={(e) => {
                                                const next = [...spec.l1.contradictions];
                                                next[idx] = { ...c, actual_tendency: e.target.value };
                                                onChange({ ...spec, l1: { ...spec.l1, contradictions: next } });
                                            }}
                                        />
                                        <Input
                                            size="small"
                                            addonBefore="Kích hoạt"
                                            value={c.trigger || ""}
                                            onChange={(e) => {
                                                const next = [...spec.l1.contradictions];
                                                next[idx] = { ...c, trigger: e.target.value };
                                                onChange({ ...spec, l1: { ...spec.l1, contradictions: next } });
                                            }}
                                        />
                                    </Space>
                                </Card>
                            ))}
                        </Space>
                    </div>

                    <Row gutter={[12, 8]}>
                        <Col xs={24} sm={12}>
                            <Text style={{ fontSize: 12 }}>Số lần thử web trước khi hỏi hỗ trợ</Text>
                            <InputNumber
                                min={1}
                                max={10}
                                style={{ width: "100%", marginTop: 4 }}
                                value={spec.l1.friction_thresholds.max_web_retries_before_help}
                                onChange={(v) =>
                                    onChange({
                                        ...spec,
                                        l1: {
                                            ...spec.l1,
                                            friction_thresholds: {
                                                ...spec.l1.friction_thresholds,
                                                max_web_retries_before_help: typeof v === "number" ? v : 2,
                                            },
                                        },
                                    })
                                }
                            />
                        </Col>
                        <Col xs={24} sm={12}>
                            <Text style={{ fontSize: 12 }}>
                                Xu hướng từ chối yêu cầu vô lý ({spec.l1.friction_thresholds.refusal_propensity.toFixed(2)})
                            </Text>
                            <Slider
                                min={0}
                                max={1}
                                step={0.05}
                                value={spec.l1.friction_thresholds.refusal_propensity}
                                onChange={(v) =>
                                    onChange({
                                        ...spec,
                                        l1: {
                                            ...spec.l1,
                                            friction_thresholds: {
                                                ...spec.l1.friction_thresholds,
                                                refusal_propensity: Number(v),
                                            },
                                        },
                                    })
                                }
                            />
                        </Col>
                        <Col xs={24} sm={12}>
                            <Text style={{ fontSize: 12 }}>
                                Ngưỡng stress dễ bỏ cuộc ({spec.l1.friction_thresholds.stress_abandon_threshold.toFixed(2)})
                            </Text>
                            <Slider
                                min={0.1}
                                max={1}
                                step={0.05}
                                value={spec.l1.friction_thresholds.stress_abandon_threshold}
                                onChange={(v) =>
                                    onChange({
                                        ...spec,
                                        l1: {
                                            ...spec.l1,
                                            friction_thresholds: {
                                                ...spec.l1.friction_thresholds,
                                                stress_abandon_threshold: Number(v),
                                            },
                                        },
                                    })
                                }
                            />
                        </Col>
                        <Col xs={24} sm={12}>
                            <Text style={{ fontSize: 12 }}>
                                Ngưỡng mệt mỏi đổi lịch trình ({spec.l1.friction_thresholds.fatigue_disruption_threshold.toFixed(2)})
                            </Text>
                            <Slider
                                min={0.1}
                                max={1}
                                step={0.05}
                                value={spec.l1.friction_thresholds.fatigue_disruption_threshold}
                                onChange={(v) =>
                                    onChange({
                                        ...spec,
                                        l1: {
                                            ...spec.l1,
                                            friction_thresholds: {
                                                ...spec.l1.friction_thresholds,
                                                fatigue_disruption_threshold: Number(v),
                                            },
                                        },
                                    })
                                }
                            />
                        </Col>
                    </Row>
                </Space>
            </Card>

            {/* Tầng 2: 5 trục Kinh tế–Hành vi & Khóa tay (Pinned) */}
            <Card
                size="small"
                title={
                    <Space wrap>
                        <span>Tầng 2 — 5 Trục Thiên hướng Kinh tế–Hành vi (Wave H3)</span>
                        <Tag color={beTraits.pinned ? "gold" : "blue"}>
                            {beTraits.pinned ? "Đã khóa tay (Pinned)" : "Theo phân phối dân số"}
                        </Tag>
                    </Space>
                }
                extra={
                    <Checkbox
                        checked={Boolean(beTraits.pinned)}
                        onChange={(e) =>
                            onChange({
                                ...spec,
                                l0: {
                                    ...spec.l0,
                                    behavioral_economics: {
                                        ...beTraits,
                                        pinned: e.target.checked,
                                    },
                                },
                            })
                        }
                    >
                        <Text style={{ fontSize: 12 }}>Khóa tay (Pinned)</Text>
                    </Checkbox>
                }
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                        Điều chỉnh trực tiếp thiên hướng hành vi của nhân vật. Khi bật Pinned, thao tác Gieo phân phối dân số hàng loạt sẽ không ghi đè nhân vật này.
                    </Text>
                    <Row gutter={[16, 4]}>
                        {BEHAVIORAL_ECON_AXES.map((ax) => {
                            const val = Number(beTraits[ax.key] ?? 0.5);
                            return (
                                <Col xs={24} sm={12} key={ax.key}>
                                    <Text strong style={{ fontSize: 12 }}>
                                        {ax.label}: {val.toFixed(2)}
                                    </Text>
                                    <div style={{ fontSize: 11, color: "#64748b" }}>{ax.hint}</div>
                                    <Slider
                                        min={0}
                                        max={1}
                                        step={0.02}
                                        value={val}
                                        onChange={(v) =>
                                            onChange({
                                                ...spec,
                                                l0: {
                                                    ...spec.l0,
                                                    behavioral_economics: {
                                                        ...beTraits,
                                                        [ax.key]: Number(v),
                                                    },
                                                },
                                            })
                                        }
                                    />
                                </Col>
                            );
                        })}
                    </Row>
                </Space>
            </Card>

            {/* Hiểu biết khởi điểm: Người mới vs Kỳ cựu */}
            <Card
                size="small"
                title={
                    <Space size={6}>
                        <UserOutlined />
                        <span>Hiểu biết khởi điểm (Người Mới ↔ Người Cũ)</span>
                    </Space>
                }
                extra={
                    groupType === "BQL" ? (
                        <Space size={4}>
                            <Button size="small" onClick={() => applyKnowledgePreset("novice")}>
                                Đặt thành Người mới
                            </Button>
                            <Button size="small" type="primary" ghost onClick={() => applyKnowledgePreset("experienced")}>
                                Đặt thành Kỳ cựu
                            </Button>
                        </Space>
                    ) : null
                }
            >
                {groupType !== "BQL" ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                        Cư dân không đăng nhập phần mềm nội bộ BQL — chỉ nắm kiến thức khu vực sinh sống và cách liên hệ Lễ tân.
                    </Text>
                ) : (
                    <div>
                        <Text style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                            Các màn hình phần mềm đã biết từ đầu (bỏ chọn hết = Người mới phải hỏi đồng nghiệp / CSKH):
                        </Text>
                        <Select
                            mode="multiple"
                            style={{ width: "100%" }}
                            value={masteredRouteKeys}
                            options={KNOWN_ROUTE_PRESETS.map((r) => ({
                                value: r.key,
                                label: `${r.label} (${r.key})`,
                            }))}
                            onChange={(vals: string[]) => {
                                const nextRoutes: Record<string, { status: "unknown" | "mastered"; confidence: number; label: string }> = {};
                                for (const preset of KNOWN_ROUTE_PRESETS) {
                                    const known = vals.includes(preset.key);
                                    nextRoutes[preset.key] = {
                                        status: known ? "mastered" : "unknown",
                                        confidence: known ? 0.9 : 0.0,
                                        label: preset.label,
                                    };
                                }
                                onChange({
                                    ...spec,
                                    initial_epistemic_seed: {
                                        ...(spec.initial_epistemic_seed || {}),
                                        web_routes: nextRoutes,
                                    },
                                });
                            }}
                        />
                    </div>
                )}
            </Card>

            {/* L2: Tâm thế khởi đầu Ngày 1 */}
            <Card size="small" title="Lớp 2 — Tâm thế khởi đầu Ngày 1 (tự tiến hóa sang Ngày 2, 3...)">
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Tâm thế hiện tại</Text>
                        <TextArea
                            rows={2}
                            style={{ marginTop: 4 }}
                            value={spec.l2.currently}
                            onChange={(e) =>
                                onChange({ ...spec, l2: { ...spec.l2, currently: e.target.value } })
                            }
                        />
                    </div>
                    <div>
                        <Text strong style={{ fontSize: 12 }}>Góc nhìn / Mục tiêu trong ngày</Text>
                        <Input
                            style={{ marginTop: 4 }}
                            value={spec.l2.daily_outlook}
                            onChange={(e) =>
                                onChange({ ...spec, l2: { ...spec.l2, daily_outlook: e.target.value } })
                            }
                        />
                    </div>
                </Space>
            </Card>
        </Space>
    );
};
