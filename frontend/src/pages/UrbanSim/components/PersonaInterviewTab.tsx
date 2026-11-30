import {
    CheckCircleOutlined,
    CommentOutlined,
    SafetyCertificateOutlined,
    SendOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import { Alert, Button, Card, Input, Space, Tag, Typography, message } from "antd";
import React, { useState } from "react";
import { AgentInterviewResponse, urbanSimApi } from "../../../services/urbanSimApi";

const { Text, Paragraph } = Typography;

const QUICK_QUESTIONS = [
    "Vì sao anh/chị hành động hoặc bỏ dở bước trên phần mềm trong ca vừa rồi?",
    "Có điều gì khiến anh/chị cảm thấy chưa yên tâm hoặc phải hỏi thêm CSKH?",
    "Nếu gặp tình huống tương tự ngày mai, anh/chị sẽ làm khác đi thế nào?",
];

export interface PersonaInterviewTabProps {
    projectId: string;
    runId: string;
    agentId: number;
}

export const PersonaInterviewTab: React.FC<PersonaInterviewTabProps> = ({
    projectId,
    runId,
    agentId,
}) => {
    const [questionText, setQuestionText] = useState("");
    const [loading, setLoading] = useState(false);
    const [history, setHistory] = useState<AgentInterviewResponse[]>([]);

    const handleAsk = async (rawQuestion?: string) => {
        const q = (rawQuestion ?? questionText).trim();
        if (!q) {
            message.warning("Vui lòng nhập câu hỏi phỏng vấn.");
            return;
        }
        setLoading(true);
        try {
            const res = await urbanSimApi.interviewRunAgent(projectId, runId, agentId, {
                questions: [q],
                top_k_memories: 30,
            });
            setHistory((prev) => [res, ...prev]);
            if (!rawQuestion) {
                setQuestionText("");
            }
        } catch (err) {
            message.error(
                err instanceof Error ? err.message : "Không thể phỏng vấn nhân vật lúc này."
            );
        } finally {
            setLoading(false);
        }
    };

    return (
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Alert
                type="info"
                showIcon
                icon={<WarningOutlined />}
                message="Chế độ Phỏng vấn Nội tâm Chỉ đọc (0-Byte Mutation · INV-H07)"
                description="Cảnh báo Chống Nhân Hóa: Câu trả lời dưới đây do mô hình hành vi suy diễn từ hồ sơ và tối đa 30 ký ức gần/liên quan nhất — KHÔNG phải ý thức thật. Toàn bộ trí nhớ gốc của nhân vật được giữ nguyên 0 byte thay đổi (xác thực SHA-256 trước/sau)."
            />

            <Card size="small" title="Đặt câu hỏi trực tiếp cho nhân vật">
                <Space direction="vertical" size="small" style={{ width: "100%" }}>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                        {QUICK_QUESTIONS.map((qq) => (
                            <Button
                                key={qq}
                                size="small"
                                disabled={loading}
                                onClick={() => void handleAsk(qq)}
                            >
                                {qq.length > 52 ? `${qq.slice(0, 52)}...` : qq}
                            </Button>
                        ))}
                    </div>
                    <Input.TextArea
                        rows={2}
                        value={questionText}
                        onChange={(e) => setQuestionText(e.target.value)}
                        placeholder="Ví dụ: Tại sao anh/chị lại bực bội khi màn hình báo lỗi 500?"
                    />
                    <Button
                        type="primary"
                        icon={<SendOutlined />}
                        loading={loading}
                        onClick={() => void handleAsk()}
                    >
                        Phỏng vấn (Chỉ đọc 0-Byte)
                    </Button>
                </Space>
            </Card>

            {history.map((item, idx) => (
                <Card
                    key={`${item.workspace_sha256_after}-${idx}`}
                    size="small"
                    style={{ background: "#ffffff", borderColor: "#b7eb8f" }}
                    title={
                        <Space wrap>
                            <CommentOutlined style={{ color: "#722ed1" }} />
                            <Text strong>{item.agent_name}</Text>
                            <Tag color={item.llm_role_used === "behavior" ? "purple" : "blue"}>
                                {item.llm_role_used === "behavior"
                                    ? `GPU Hành vi (${item.llm_model_used})`
                                    : `Tuyến Mặc định (${item.llm_model_used})`}
                            </Tag>
                            {item.zero_mutation_verified ? (
                                <Tag color="success" icon={<CheckCircleOutlined />}>
                                    0 byte thay đổi trí nhớ (SHA-256 khớp)
                                </Tag>
                            ) : (
                                <Tag color="error">Cảnh báo thay đổi SHA-256</Tag>
                            )}
                        </Space>
                    }
                >
                    <Space direction="vertical" size="small" style={{ width: "100%" }}>
                        {item.turns.map((t, tidx) => (
                            <div
                                key={tidx}
                                style={{
                                    padding: "8px 10px",
                                    borderRadius: 6,
                                    background: "#f8fafc",
                                    border: "1px solid #e2e8f0",
                                }}
                            >
                                <Text type="secondary" style={{ fontSize: 12, display: "block" }}>
                                    Câu hỏi: {t.question}
                                </Text>
                                <Paragraph style={{ margin: "6px 0 4px", fontSize: 13 }}>
                                    “{t.answer}”
                                </Paragraph>
                                {t.cited_ids.length > 0 && (
                                    <Space wrap size={4}>
                                        <Text type="secondary" style={{ fontSize: 11 }}>
                                            Dẫn chứng ký ức:
                                        </Text>
                                        {t.cited_ids.map((cid) => (
                                            <Tag key={cid} color="geekblue" style={{ fontSize: 10 }}>
                                                {cid}
                                            </Tag>
                                        ))}
                                    </Space>
                                )}
                            </div>
                        ))}
                        <Text type="secondary" style={{ fontSize: 11 }}>
                            <SafetyCertificateOutlined style={{ marginRight: 4 }} />
                            Truy hồi top-{item.recalled_count} ký ức · SHA-256 trước=
                            <code>{item.workspace_sha256_before.slice(0, 12)}</code> · sau=
                            <code>{item.workspace_sha256_after.slice(0, 12)}</code>
                        </Text>
                    </Space>
                </Card>
            ))}
        </Space>
    );
};
