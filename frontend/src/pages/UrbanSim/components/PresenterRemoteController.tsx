/**
 * Phase 5 (WI-12, AC-10, AC-12, FND-04): Touch-First Presenter Remote Controller for iPad & iPhone Safari (390px).
 * Pairs securely via 6-char pairing code or signed ?token=..., triggers Pre-Baked Branches & Hybrid Live-Shock (<=1.5s),
 * sends WebSocket camera/view/X-Ray directives to LED/TV Kiosk, and enforces Lock/Revoke/429 cleanly.
 */

import {
    CompassOutlined,
    EyeOutlined,
    FireOutlined,
    LockOutlined,
    ReloadOutlined,
    SafetyCertificateOutlined,
    StopOutlined,
    ThunderboltOutlined,
    WifiOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Input,
    Row,
    Select,
    Slider,
    Space,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import {
    type PairingTokenInfo,
    type ShowroomBranchItem,
    type ShowroomOverlayState,
    urbanSimApi,
} from "../../../services/urbanSimApi";

const { Title, Text } = Typography;

export interface PresenterRemoteControllerProps {
    projectId: string;
    runId: string;
    zones?: Array<{ zone_key: string; name: string }>;
}

export const PresenterRemoteController: React.FC<PresenterRemoteControllerProps> = ({
    projectId,
    runId,
    zones = [],
}) => {
    const [searchParams] = useSearchParams();
    const initialToken = searchParams.get("token") || "";

    const [pairingCodeInput, setPairingCodeInput] = useState("");
    const [pairingBusy, setPairingBusy] = useState(false);
    const [activeToken, setActiveToken] = useState<string>(initialToken);
    const [pairingInfo, setPairingInfo] = useState<PairingTokenInfo | null>(null);
    const [wsConnected, setWsConnected] = useState(false);
    const wsRef = useRef<WebSocket | null>(null);

    const [branches, setBranches] = useState<ShowroomBranchItem[]>([]);
    const [activeOverlay, setActiveOverlay] = useState<ShowroomOverlayState | null>(null);
    const [statusBanner, setStatusBanner] = useState<{ type: "success" | "warning" | "error" | "info"; text: string } | null>(null);
    const [busyAction, setBusyAction] = useState<string | null>(null);

    // Live-Shock Form
    const [shockKind, setShockKind] = useState<"flood" | "fire" | "power_water_outage" | "broken_asset">("flood");
    const [targetZone, setTargetZone] = useState<string>(zones[0]?.zone_key || "SEC_CONTROL");
    const [shockLabel, setShockLabel] = useState<string>("Ngập cục bộ & Hỏng Barie Hầm B1");
    const [severity, setSeverity] = useState<number>(0.88);
    const [kioskXRayOpen, setKioskXRayOpen] = useState<boolean>(false);

    const effectiveTargetZone =
        zones.length > 0 && !zones.some((z) => z.zone_key === targetZone)
            ? zones[0].zone_key
            : targetZone;

    // Load Pre-Baked Branches
    useEffect(() => {
        let cancelled = false;
        void urbanSimApi
            .listShowroomBranches(projectId, runId)
            .then((res) => {
                if (cancelled) return;
                setBranches(res.branches || []);
                if (res.active_overlay) setActiveOverlay(res.active_overlay);
            })
            .catch(() => undefined);
        return () => {
            cancelled = true;
        };
    }, [projectId, runId]);

    // Connect Presenter Remote WebSocket once paired
    useEffect(() => {
        if (!activeToken || typeof WebSocket === "undefined") {
            return;
        }
        let closed = false;
        const url = urbanSimApi.buildRunStateStreamWsUrl(projectId, runId, { token: activeToken, hz: 5 });
        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => {
            if (!closed) setWsConnected(true);
        };
        ws.onmessage = (evt) => {
            if (closed) return;
            try {
                const msg = JSON.parse(String(evt.data || "{}"));
                if (msg.type === "error") {
                    setStatusBanner({ type: "error", text: `${msg.code}: ${msg.detail || "Lệnh bị từ chối."}` });
                } else if (msg.type === "control_ack") {
                    setStatusBanner({ type: "success", text: `Đã đồng bộ lệnh '${msg.action}' tới màn hình Kiosk!` });
                } else if (msg.type === "showroom_live_shock" || msg.type === "showroom_branch_activated") {
                    if (msg.overlay) setActiveOverlay(msg.overlay);
                } else if (msg.type === "showroom_reset") {
                    setActiveOverlay(null);
                }
            } catch {
                // ignore
            }
        };
        ws.onclose = () => {
            if (!closed) setWsConnected(false);
        };
        return () => {
            closed = true;
            setWsConnected(false);
            wsRef.current = null;
            if (ws.readyState <= WebSocket.OPEN) ws.close();
        };
    }, [projectId, runId, activeToken]);

    const handleExchangeCode = async () => {
        const code = pairingCodeInput.trim().toUpperCase();
        if (!code) {
            message.warning("Vui lòng nhập mã ghép đôi 6 ký tự từ màn hình Kiosk.");
            return;
        }
        setPairingBusy(true);
        setStatusBanner(null);
        try {
            const res = await urbanSimApi.exchangePairingCode(projectId, runId, code);
            setActiveToken(res.pairing.token);
            setPairingInfo(res.pairing);
            setStatusBanner({
                type: "success",
                text: `Ghép đôi thành công (${res.pairing.role}) · Mã ${res.pairing.pairing_code}!`,
            });
        } catch (err) {
            setStatusBanner({
                type: "error",
                text: err instanceof Error ? err.message : "Mã ghép đôi không hợp lệ hoặc đã hết hạn.",
            });
        } finally {
            setPairingBusy(false);
        }
    };

    const sendWsCommand = useCallback((action: string, payload: Record<string, unknown> = {}) => {
        const ws = wsRef.current;
        if (!ws || ws.readyState !== WebSocket.OPEN) {
            setStatusBanner({ type: "warning", text: "Chưa kết nối WebSocket Presenter Remote. Vui lòng ghép đôi trước." });
            return;
        }
        ws.send(JSON.stringify({ type: "remote_command", action, payload }));
    }, []);

    const handleActivateBranch = async (branchId: string) => {
        if (!activeToken) {
            setStatusBanner({ type: "warning", text: "Cần ghép đôi Presenter Remote token trước khi chuyển nhánh." });
            return;
        }
        setBusyAction(branchId);
        try {
            const res = await urbanSimApi.activateShowroomBranch(projectId, runId, branchId, activeToken);
            setActiveOverlay(res.overlay);
            setStatusBanner({
                type: "success",
                text: `Đã bật nhánh '${res.overlay.title}' trong ${res.overlay.vfx_ms} ms (đã gửi tới ${res.overlay.kiosks_notified ?? 0} Kiosk).`,
            });
        } catch (err) {
            setStatusBanner({
                type: "error",
                text: err instanceof Error ? err.message : "Chuyển nhánh thất bại.",
            });
        } finally {
            setBusyAction(null);
        }
    };

    const handleTriggerLiveShock = async () => {
        if (!activeToken) {
            setStatusBanner({ type: "warning", text: "Cần ghép đôi Presenter Remote token trước khi tiêm sự cố." });
            return;
        }
        setBusyAction("live_shock");
        try {
            const res = await urbanSimApi.triggerShowroomLiveShock(projectId, runId, activeToken, {
                shock_kind: shockKind,
                label: shockLabel.trim() || `Sự cố Live (${shockKind})`,
                target_zone: effectiveTargetZone,
                severity,
            });
            setActiveOverlay(res.overlay);
            setStatusBanner({
                type: "success",
                text: `Tiêm Live-Shock thành công! VFX ${res.overlay.vfx_ms} ms · Phản xạ ${res.overlay.reaction_ms} ms · ${res.overlay.first_reactions.length} tác tử phản hồi.`,
            });
        } catch (err) {
            setStatusBanner({
                type: "error",
                text: err instanceof Error ? err.message : "Tiêm Live-Shock bị từ chối.",
            });
        } finally {
            setBusyAction(null);
        }
    };

    const handleResetOverlay = async () => {
        if (!activeToken) return;
        setBusyAction("reset");
        try {
            await urbanSimApi.resetShowroomOverlay(projectId, runId, activeToken);
            setActiveOverlay(null);
            setStatusBanner({ type: "info", text: "Đã xóa sự cố trình diễn & khôi phục trạng thái gốc trên Kiosk." });
        } catch (err) {
            setStatusBanner({ type: "error", text: err instanceof Error ? err.message : "Reset thất bại." });
        } finally {
            setBusyAction(null);
        }
    };

    const handleLockToken = async () => {
        if (!pairingInfo) return;
        try {
            const res = await urbanSimApi.lockPairingToken(projectId, runId, pairingInfo.token_id, !pairingInfo.locked);
            setPairingInfo(res.pairing);
            setStatusBanner({
                type: "info",
                text: res.pairing.locked ? "Đã khóa token cho thiết bị hiện tại (FND-04)." : "Đã mở khóa token.",
            });
        } catch (err) {
            setStatusBanner({ type: "error", text: err instanceof Error ? err.message : "Không thể khóa token." });
        }
    };

    const handleRevokeToken = async () => {
        if (!pairingInfo) return;
        try {
            await urbanSimApi.revokePairingToken(projectId, runId, pairingInfo.token_id);
            setActiveToken("");
            setPairingInfo(null);
            setStatusBanner({ type: "warning", text: "Đã thu hồi token tức thì (FND-04). Phiên điều khiển đã đóng." });
        } catch (err) {
            setStatusBanner({ type: "error", text: err instanceof Error ? err.message : "Thu hồi token thất bại." });
        }
    };

    return (
        <div
            data-testid="presenter-remote-root"
            style={{
                minHeight: "100vh",
                maxWidth: 640,
                margin: "0 auto",
                padding: "14px 12px 28px",
                background: "#0f172a",
                color: "#f8fafc",
                overflowX: "clip",
                boxSizing: "border-box",
            }}
        >
            <Space direction="vertical" size={12} style={{ width: "100%" }}>
                {/* Header */}
                <Card
                    size="small"
                    style={{ background: "#1e293b", borderColor: "#334155" }}
                    styles={{ body: { padding: 12 } }}
                >
                    <Space direction="vertical" size={6} style={{ width: "100%" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                            <Title level={5} style={{ margin: 0, color: "#38bdf8" }}>
                                Điều khiển Showroom (iPad / Mobile)
                            </Title>
                            <Tag color={wsConnected ? "green" : "default"} icon={<WifiOutlined />} style={{ margin: 0 }}>
                                {wsConnected ? "WS Remote Live" : "Chưa ghép đôi"}
                            </Tag>
                        </div>
                        <Space wrap size={6}>
                            <Tag color="orange" style={{ margin: 0 }}>UNVERIFIED_EXPLORATORY</Tag>
                            <Tag color="blue" style={{ margin: 0 }}>FND-04 RBAC</Tag>
                            {pairingInfo && (
                                <Tag color="purple" style={{ margin: 0 }}>
                                    Mã {pairingInfo.pairing_code} · {pairingInfo.locked ? "Đã khóa" : "Đang mở"}
                                </Tag>
                            )}
                        </Space>
                    </Space>
                </Card>

                {statusBanner && (
                    <Alert
                        data-testid="remote-status-banner"
                        type={statusBanner.type}
                        showIcon
                        message={statusBanner.text}
                    />
                )}

                {/* Pairing Gate */}
                {!activeToken ? (
                    <Card
                        size="small"
                        title={<span style={{ color: "#f8fafc" }}>1. Ghép đôi An toàn với Màn hình Kiosk</span>}
                        style={{ background: "#1e293b", borderColor: "#334155" }}
                    >
                        <Space direction="vertical" size={10} style={{ width: "100%" }}>
                            <Text style={{ color: "#cbd5e1", fontSize: 13 }}>
                                Nhập mã ghép đôi 6 ký tự hiển thị trên màn hình LED/TV Kiosk để nhận quyền điều khiển Presenter Remote.
                            </Text>
                            <Input
                                size="large"
                                data-testid="remote-pairing-code-input"
                                placeholder="VD: A7K9P2"
                                maxLength={12}
                                value={pairingCodeInput}
                                onChange={(e) => setPairingCodeInput(e.target.value.toUpperCase())}
                                style={{ fontWeight: 700, letterSpacing: 2, textAlign: "center" }}
                            />
                            <Button
                                type="primary"
                                size="large"
                                block
                                data-testid="remote-pair-submit-btn"
                                icon={<SafetyCertificateOutlined />}
                                loading={pairingBusy}
                                onClick={() => void handleExchangeCode()}
                                style={{ minHeight: 46 }}
                            >
                                Kết nối Presenter Remote
                            </Button>
                        </Space>
                    </Card>
                ) : (
                    <>
                        {/* Camera & Kiosk View Controls */}
                        <Card
                            size="small"
                            title={<span style={{ color: "#f8fafc" }}>1. Điều khiển Góc nhìn &amp; Kính X-Quang Kiosk</span>}
                            style={{ background: "#1e293b", borderColor: "#334155" }}
                        >
                            <Space direction="vertical" size={10} style={{ width: "100%" }}>
                                <Row gutter={[8, 8]}>
                                    <Col span={12}>
                                        <Button
                                            block
                                            size="large"
                                            type="primary"
                                            data-testid="remote-view-3d-btn"
                                            onClick={() => sendWsCommand("view_mode", { style: "3d" })}
                                        >
                                            Chế độ 3D PBR
                                        </Button>
                                    </Col>
                                    <Col span={12}>
                                        <Button
                                            block
                                            size="large"
                                            data-testid="remote-view-25d-btn"
                                            onClick={() => sendWsCommand("view_mode", { style: "isometric" })}
                                        >
                                            Chế độ 2.5D
                                        </Button>
                                    </Col>
                                </Row>
                                <Row gutter={[8, 8]}>
                                    {([0, 90, 180, 270] as const).map((deg) => (
                                        <Col span={6} key={deg}>
                                            <Button
                                                block
                                                onClick={() => sendWsCommand("camera_preset", { angle: deg })}
                                                style={{ minHeight: 42 }}
                                            >
                                                {deg}°
                                            </Button>
                                        </Col>
                                    ))}
                                </Row>
                                <Row gutter={[8, 8]}>
                                    <Col span={12}>
                                        <Button
                                            block
                                            size="large"
                                            icon={<CompassOutlined />}
                                            onClick={() => sendWsCommand("camera_preset", { tilt: "toggle" })}
                                        >
                                            Chim bay / Phối cảnh
                                        </Button>
                                    </Col>
                                    <Col span={12}>
                                        <Button
                                            block
                                            size="large"
                                            type={kioskXRayOpen ? "primary" : "default"}
                                            data-testid="remote-toggle-xray-btn"
                                            icon={<EyeOutlined />}
                                            onClick={() => {
                                                const next = !kioskXRayOpen;
                                                setKioskXRayOpen(next);
                                                sendWsCommand("toggle_xray", { open: next });
                                            }}
                                        >
                                            {kioskXRayOpen ? "Ẩn X-Quang" : "Bật X-Quang"}
                                        </Button>
                                    </Col>
                                </Row>
                            </Space>
                        </Card>

                        {/* Instant Pre-Baked Branches */}
                        <Card
                            size="small"
                            title={<span style={{ color: "#f8fafc" }}>2. Nhánh Kịch bản Pre-Baked Tức thì</span>}
                            style={{ background: "#1e293b", borderColor: "#334155" }}
                        >
                            <Space direction="vertical" size={8} style={{ width: "100%" }}>
                                {branches.map((br) => (
                                    <Button
                                        key={br.branch_id}
                                        block
                                        size="large"
                                        type={activeOverlay?.branch_id === br.branch_id ? "primary" : "default"}
                                        data-testid={`remote-branch-${br.branch_id}`}
                                        loading={busyAction === br.branch_id}
                                        onClick={() => void handleActivateBranch(br.branch_id)}
                                        style={{
                                            height: "auto",
                                            padding: "10px 12px",
                                            textAlign: "left",
                                            whiteSpace: "normal",
                                        }}
                                    >
                                        <div style={{ fontWeight: 700 }}>{br.title}</div>
                                        <div style={{ fontSize: 11.5, opacity: 0.78 }}>{br.subtitle}</div>
                                    </Button>
                                ))}
                            </Space>
                        </Card>

                        {/* Hybrid Live-Shock Deck */}
                        <Card
                            size="small"
                            title={
                                <span style={{ color: "#fb923c" }}>
                                    <ThunderboltOutlined /> 3. Tiêm Hybrid Live-Shock (≤ 1.5s · Rate-Limit)
                                </span>
                            }
                            style={{ background: "#1e293b", borderColor: "#7c2d12" }}
                        >
                            <Space direction="vertical" size={10} style={{ width: "100%" }}>
                                <Row gutter={[8, 8]}>
                                    <Col span={12}>
                                        <Text style={{ color: "#cbd5e1", fontSize: 12 }}>Loại sự cố:</Text>
                                        <Select
                                            value={shockKind}
                                            onChange={(v) => setShockKind(v)}
                                            style={{ width: "100%", marginTop: 4 }}
                                            options={[
                                                { value: "flood", label: "🌊 Ngập hầm / Mưa lớn" },
                                                { value: "broken_asset", label: "🚧 Hỏng Barie / Thiết bị" },
                                                { value: "power_water_outage", label: "⚡ Mất điện / Nước" },
                                                { value: "fire", label: "🔥 Cháy cục bộ" },
                                            ]}
                                        />
                                    </Col>
                                    <Col span={12}>
                                        <Text style={{ color: "#cbd5e1", fontSize: 12 }}>Khu vực tâm chấn:</Text>
                                        <Select
                                            value={effectiveTargetZone}
                                            onChange={setTargetZone}
                                            style={{ width: "100%", marginTop: 4 }}
                                            options={
                                                zones.length > 0
                                                    ? zones.map((z) => ({ value: z.zone_key, label: z.name }))
                                                    : [{ value: "SEC_CONTROL", label: "Hầm B1 & An ninh" }]
                                            }
                                        />
                                    </Col>
                                </Row>
                                <div>
                                    <Text style={{ color: "#cbd5e1", fontSize: 12 }}>Nhãn hiển thị trên màn hình Kiosk:</Text>
                                    <Input
                                        value={shockLabel}
                                        onChange={(e) => setShockLabel(e.target.value)}
                                        style={{ marginTop: 4 }}
                                    />
                                </div>
                                <div>
                                    <Text style={{ color: "#cbd5e1", fontSize: 12 }}>
                                        Cường độ sự cố: {Math.round(severity * 100)}%
                                    </Text>
                                    <Slider min={0.2} max={1.0} step={0.05} value={severity} onChange={setSeverity} />
                                </div>
                                <Button
                                    type="primary"
                                    danger
                                    size="large"
                                    block
                                    data-testid="remote-trigger-live-shock-btn"
                                    icon={<FireOutlined />}
                                    loading={busyAction === "live_shock"}
                                    onClick={() => void handleTriggerLiveShock()}
                                    style={{ minHeight: 48, fontWeight: 700 }}
                                >
                                    TIÊM SỰ CỐ LIVE NGAY (VFX ≤ 200ms)
                                </Button>
                                <Row gutter={[8, 8]}>
                                    <Col span={8}>
                                        <Button
                                            block
                                            icon={<ReloadOutlined />}
                                            loading={busyAction === "reset"}
                                            onClick={() => void handleResetOverlay()}
                                        >
                                            Khôi phục
                                        </Button>
                                    </Col>
                                    <Col span={8}>
                                        <Button
                                            block
                                            icon={<LockOutlined />}
                                            disabled={!pairingInfo}
                                            onClick={() => void handleLockToken()}
                                        >
                                            {pairingInfo?.locked ? "Mở khóa" : "Khóa"}
                                        </Button>
                                    </Col>
                                    <Col span={8}>
                                        <Button
                                            block
                                            danger
                                            icon={<StopOutlined />}
                                            disabled={!pairingInfo}
                                            onClick={() => void handleRevokeToken()}
                                        >
                                            Thu hồi
                                        </Button>
                                    </Col>
                                </Row>
                            </Space>
                        </Card>

                        {activeOverlay && (
                            <Card
                                size="small"
                                title={<span style={{ color: "#4ade80" }}>Phản xạ Hiện trường ({activeOverlay.first_reactions.length})</span>}
                                style={{ background: "#1e293b", borderColor: "#14532d" }}
                            >
                                <Space direction="vertical" size={6} style={{ width: "100%" }}>
                                    <Text style={{ color: "#e2e8f0", fontSize: 12 }}>
                                        VFX: <b>{activeOverlay.vfx_ms} ms</b> · Phản xạ đầu tiên: <b>{activeOverlay.reaction_ms} ms</b>
                                    </Text>
                                    {activeOverlay.first_reactions.slice(0, 3).map((r) => (
                                        <div
                                            key={r.agent_id}
                                            style={{
                                                padding: "6px 8px",
                                                borderRadius: 8,
                                                background: "rgba(15, 23, 42, 0.7)",
                                                fontSize: 12,
                                                color: "#e2e8f0",
                                            }}
                                        >
                                            <b>#{r.agent_id} {r.full_name}</b>: “{r.speech}”
                                        </div>
                                    ))}
                                </Space>
                            </Card>
                        )}
                    </>
                )}
            </Space>
        </div>
    );
};

export default PresenterRemoteController;
