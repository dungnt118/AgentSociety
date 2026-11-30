import {
    BranchesOutlined,
    CheckCircleOutlined,
    CompassOutlined,
    ExclamationCircleOutlined,
    HistoryOutlined,
    InfoCircleOutlined,
    SwapOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Empty,
    Row,
    Space,
    Tag,
    Typography,
} from "antd";
import React from "react";
import {
    EpistemicKnowledgeEntry,
    PersonaTimelineResponse,
} from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;

interface PersonaIdentityEpistemicTabProps {
    timeline: PersonaTimelineResponse;
    onJumpToStep: (stepIndex: number) => void;
}

function renderStatusTag(status: string) {
    if (status === "mastered") {
        return <Tag color="green">Đã thành thạo</Tag>;
    }
    if (status === "learned") {
        return <Tag color="blue">Vừa học được</Tag>;
    }
    return <Tag color="default">Chưa biết</Tag>;
}

function renderSourceLabel(source: string): string {
    switch (source) {
        case "initial_profile":
            return "Hồ sơ ban đầu";
        case "direct_experience":
            return "Tự trải nghiệm thực tế";
        case "support_cskh":
            return "Học từ CSKH / Hỗ trợ";
        case "colleague":
            return "Nghe từ đồng nghiệp / hàng xóm";
        case "rumor":
            return "Tin truyền miệng";
        default:
            return source;
    }
}

export const PersonaIdentityEpistemicTab: React.FC<PersonaIdentityEpistemicTabProps> = ({
    timeline,
    onJumpToStep,
}) => {
    const spec = timeline.identity_spec || null;
    const l2History = timeline.identity_l2_history || [];
    const l2Current = timeline.identity_l2_current || spec?.l2 || null;
    const emap = timeline.epistemic_map || null;
    const disruptions = timeline.routine_disruptions || [];

    const webEntries: EpistemicKnowledgeEntry[] = Object.values(emap?.web_routes || {});
    const procEntries: EpistemicKnowledgeEntry[] = Object.values(emap?.procedures || {});
    const zoneEntries: EpistemicKnowledgeEntry[] = Object.values(emap?.spatial_zones || {});
    const channelEntries: EpistemicKnowledgeEntry[] = Object.values(emap?.external_channels || {});

    const softwareAndProcs = [...webEntries, ...procEntries, ...channelEntries];
    const masteredCount = timeline.summary.epistemic_known_count ?? 0;
    const learnedCount = timeline.summary.epistemic_learned_count ?? 0;
    const unknownCount = timeline.summary.epistemic_unknown_count ?? 0;

    if (!spec && l2History.length === 0 && !emap && disruptions.length === 0) {
        return (
            <Empty description="Phiên chạy này chưa bật dữ liệu Bản sắc 3 lớp & Bản đồ Tri thức (phiên cũ trước G1)." />
        );
    }

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            {/* 1. Diễn biến Tâm thế qua từng ngày (Lớp 2) */}
            <Card
                size="small"
                title={
                    <Space size={6}>
                        <HistoryOutlined style={{ color: "#722ed1" }} />
                        <span>Diễn biến Tâm thế qua từng ngày (Lớp 2 · {l2History.length || (l2Current ? 1 : 0)} mốc)</span>
                    </Space>
                }
            >
                {l2History.length === 0 && l2Current ? (
                    <Card size="small" style={{ background: "#f8fafc" }}>
                        <Space direction="vertical" size={4} style={{ width: "100%" }}>
                            <Space wrap>
                                <Tag color="purple">Ngày {l2Current.day_index}</Tag>
                                {l2Current.sim_date && <Tag>{l2Current.sim_date}</Tag>}
                            </Space>
                            <Text strong>{l2Current.currently || "Chưa có mô tả tâm thế"}</Text>
                            {l2Current.daily_outlook && (
                                <Text type="secondary" style={{ fontSize: 12 }}>
                                    Góc nhìn hôm nay: {l2Current.daily_outlook}
                                </Text>
                            )}
                        </Space>
                    </Card>
                ) : (
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        {l2History.map((item, idx) => (
                            <Card
                                key={`${item.day_index}-${idx}`}
                                size="small"
                                style={{
                                    background: idx === l2History.length - 1 ? "#faf5ff" : "#f8fafc",
                                    borderColor: idx === l2History.length - 1 ? "#d3adf7" : "#e2e8f0",
                                }}
                            >
                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                        <Space wrap size={6}>
                                            <Tag color="purple">Ngày {item.day_index}</Tag>
                                            {item.sim_date && <Tag>{item.sim_date}</Tag>}
                                            <Tag
                                                color={item.hallucination_guard_passed ? "success" : "warning"}
                                                icon={
                                                    item.hallucination_guard_passed ? (
                                                        <CheckCircleOutlined />
                                                    ) : (
                                                        <ExclamationCircleOutlined />
                                                    )
                                                }
                                            >
                                                {item.hallucination_guard_passed
                                                    ? "Bám sát sự kiện thật"
                                                    : "Đã lọc bớt chi tiết ngoài log"}
                                            </Tag>
                                        </Space>
                                        <Space wrap size={4}>
                                            {(item.evidence_step_refs || []).map((st) => (
                                                <Button
                                                    key={st}
                                                    size="small"
                                                    type="link"
                                                    onClick={() => onJumpToStep(st)}
                                                >
                                                    Xem bước #{st}
                                                </Button>
                                            ))}
                                        </Space>
                                    </Space>
                                    <Paragraph style={{ marginBottom: 0, fontWeight: 500 }}>
                                        {item.currently}
                                    </Paragraph>
                                    {item.daily_outlook && (
                                        <Text type="secondary" style={{ fontSize: 12 }}>
                                            Góc nhìn hôm nay: {item.daily_outlook}
                                        </Text>
                                    )}
                                    {(item.active_concerns || []).length > 0 && (
                                        <Space wrap size={4}>
                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                Mối bận tâm:
                                            </Text>
                                            {item.active_concerns.map((c, ci) => (
                                                <Tag key={ci} style={{ fontSize: 11 }}>
                                                    {c}
                                                </Tag>
                                            ))}
                                        </Space>
                                    )}
                                    {item.grounding_events_summary && (
                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                            Căn cứ: {item.grounding_events_summary}
                                        </Text>
                                    )}
                                </Space>
                            </Card>
                        ))}
                    </Space>
                )}
            </Card>

            {/* 2. Bản đồ Tri thức Cá nhân */}
            <Card
                size="small"
                title={
                    <Space size={6} wrap>
                        <CompassOutlined style={{ color: "#1677ff" }} />
                        <span>Bản đồ Tri thức Cá nhân (Biết gì ↔ Chưa biết gì)</span>
                        <Tag color="green">Thành thạo: {masteredCount}</Tag>
                        <Tag color="blue">Vừa học: {learnedCount}</Tag>
                        <Tag color="default">Chưa biết: {unknownCount}</Tag>
                    </Space>
                }
            >
                {!emap ? (
                    <Empty description="Chưa ghi nhận dữ liệu Bản đồ Tri thức." />
                ) : (
                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                        <div>
                            <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                Màn hình phần mềm, Kênh hỗ trợ & Quy trình nghiệp vụ ({softwareAndProcs.length})
                            </Text>
                            {softwareAndProcs.length === 0 ? (
                                <Text type="secondary" style={{ fontSize: 12 }}>
                                    Nhân vật này không sử dụng phân hệ phần mềm nội bộ.
                                </Text>
                            ) : (
                                <Row gutter={[8, 8]}>
                                    {softwareAndProcs.map((entry) => (
                                        <Col xs={24} sm={12} key={entry.key}>
                                            <Card size="small" style={{ background: "#f8fafc", height: "100%" }}>
                                                <Space direction="vertical" size={2} style={{ width: "100%" }}>
                                                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                        <Text strong style={{ fontSize: 12 }}>
                                                            {entry.label || entry.key}
                                                        </Text>
                                                        {renderStatusTag(entry.status)}
                                                    </Space>
                                                    <Text type="secondary" style={{ fontSize: 11 }}>
                                                        Nguồn: {renderSourceLabel(entry.source)}
                                                        {entry.learned_at_step !== null && entry.learned_at_step !== undefined
                                                            ? ` · Bước #${entry.learned_at_step}`
                                                            : ""}
                                                    </Text>
                                                </Space>
                                            </Card>
                                        </Col>
                                    ))}
                                </Row>
                            )}
                        </div>

                        <div>
                            <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                Khu vực thực địa đã biết ({zoneEntries.length})
                            </Text>
                            <Space wrap size={6}>
                                {zoneEntries.map((ze) => (
                                    <Tag key={ze.key} color={ze.status === "unknown" ? "default" : "green"}>
                                        {ze.label || ze.key} ({renderSourceLabel(ze.source)})
                                    </Tag>
                                ))}
                            </Space>
                        </div>

                        {(emap.history || []).length > 0 && (
                            <div>
                                <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                    Nhật ký chuyển biến hiểu biết trong phiên chạy ({emap.history.length})
                                </Text>
                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                    {emap.history.map((ev, eIdx) => (
                                        <Alert
                                            key={eIdx}
                                            type="info"
                                            showIcon
                                            icon={<SwapOutlined />}
                                            message={
                                                <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                    <span>
                                                        <b>{ev.label || ev.key}</b>: {ev.from_status} → <b>{ev.to_status}</b>
                                                    </span>
                                                    <Button
                                                        size="small"
                                                        type="link"
                                                        onClick={() => onJumpToStep(ev.step)}
                                                    >
                                                        Xem bước #{ev.step}
                                                    </Button>
                                                </Space>
                                            }
                                            description={`${ev.summary_vi} (${renderSourceLabel(ev.source)})`}
                                        />
                                    ))}
                                </Space>
                            </div>
                        )}
                    </Space>
                )}
            </Card>

            {/* 3. Mâu thuẫn nội tại & Phá vỡ lịch trình mềm */}
            <Card
                size="small"
                title={
                    <Space size={6}>
                        <BranchesOutlined style={{ color: "#ea580c" }} />
                        <span>Mâu thuẫn nội tại & Điều chỉnh lịch trình thực tế</span>
                    </Space>
                }
            >
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    {spec && (spec.l1?.contradictions || []).length > 0 && (
                        <div>
                            <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                                Cặp mâu thuẫn Nói ↔ Làm đang chi phối hành vi:
                            </Text>
                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                {spec.l1.contradictions.map((c, cIdx) => (
                                    <Card key={cIdx} size="small" style={{ background: "#fff7ed" }}>
                                        <div>
                                            <Text strong style={{ fontSize: 12 }}>Nói / Giá trị tự nhận:</Text>{" "}
                                            <Text style={{ fontSize: 12 }}>{c.stated}</Text>
                                        </div>
                                        <div>
                                            <Text strong style={{ fontSize: 12, color: "#c2410c" }}>Thực tế dễ làm:</Text>{" "}
                                            <Text style={{ fontSize: 12 }}>{c.actual_tendency}</Text>
                                        </div>
                                        {c.trigger && (
                                            <Text type="secondary" style={{ fontSize: 11 }}>
                                                Kích hoạt khi: {c.trigger}
                                            </Text>
                                        )}
                                    </Card>
                                ))}
                            </Space>
                        </div>
                    )}

                    <div>
                        <Text strong style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
                            Điều chỉnh lịch trình mềm vì căng thẳng / mệt mỏi ({disruptions.length})
                        </Text>
                        {disruptions.length === 0 ? (
                            <Alert
                                type="success"
                                showIcon
                                icon={<InfoCircleOutlined />}
                                message="Thể trạng ổn định — chưa phát sinh lần phá vỡ lịch trình nào."
                            />
                        ) : (
                            <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                {disruptions.map((d, dIdx) => (
                                    <Alert
                                        key={dIdx}
                                        type="warning"
                                        showIcon
                                        message={
                                            <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                                                <span>
                                                    Thay đổi từ <b>{d.original_activity}</b> → <b>{d.suggested_activity}</b>
                                                </span>
                                                <Button
                                                    size="small"
                                                    type="link"
                                                    onClick={() => onJumpToStep(d.step)}
                                                >
                                                    Xem bước #{d.step}
                                                </Button>
                                            </Space>
                                        }
                                        description={d.reason_vi}
                                    />
                                ))}
                            </Space>
                        )}
                    </div>
                </Space>
            </Card>
        </Space>
    );
};
