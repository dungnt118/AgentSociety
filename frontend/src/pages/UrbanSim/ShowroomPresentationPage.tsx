/**
 * Phase 5 (WI-12, AC-10, DEC-07): Frameless 100vw x 100vh Showroom LED/TV Kiosk Mode (Read-Only)
 * & Pairing QR/Code Modal for iPad/Mobile Presenter Remote. Strictly NO Hologram (DEC-07 / AC-11 excluded).
 */

import {
    ArrowLeftOutlined,
    CopyOutlined,
    EyeOutlined,
    LockOutlined,
    MobileOutlined,
    QrcodeOutlined,
    StopOutlined,
    ThunderboltOutlined,
    WifiOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Modal,
    Segmented,
    Space,
    Spin,
    Tag,
    Typography,
    message,
} from "antd";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import {
    type PairingTokenInfo,
    type PhysicalAssetsLiveSnapshot,
    type ShowroomOverlayState,
    urbanSimApi,
    type UrbanSimRunState,
    type WorldEventsState,
} from "../../services/urbanSimApi";
import { DockedMindXRayPanel, SocietyXRayItem } from "./components/DockedMindXRayPanel";
import { IsometricUrbanMapCanvas } from "./components/IsometricUrbanMapCanvas";
import { PresenterRemoteController } from "./components/PresenterRemoteController";
import type { IsoRotationAngle, MapViewStyle } from "./utils/isometricDioramaRenderer";
import type { PositionedAgent } from "./utils/playbackEngine";

const ThreeUrbanDioramaCanvas = React.lazy(() => import("./components/ThreeUrbanDioramaCanvas"));

const { Text, Title } = Typography;

export const ShowroomPresentationPage: React.FC<{ forceMode?: "kiosk" | "remote" }> = ({ forceMode }) => {
    const { projectId = "", runId = "" } = useParams<{ projectId: string; runId: string }>();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();

    const effectiveMode: "kiosk" | "remote" =
        forceMode || (searchParams.get("mode") === "remote" ? "remote" : "kiosk");

    const [runState, setRunState] = useState<UrbanSimRunState | null>(null);
    const [loading, setLoading] = useState(true);
    const [viewStyle, setViewStyle] = useState<MapViewStyle>("3d");
    const [isoRotation, setIsoRotation] = useState<IsoRotationAngle>(0);
    const [wsConnected, setWsConnected] = useState(false);
    const [xrayOpen, setXrayOpen] = useState(false);
    const [selectedAgentId, setSelectedAgentId] = useState<number | "ALL">("ALL");

    const [activeOverlay, setActiveOverlay] = useState<ShowroomOverlayState | null>(null);
    const [pairingModalOpen, setPairingModalOpen] = useState(false);
    const [remotePairing, setRemotePairing] = useState<(PairingTokenInfo & { token: string }) | null>(null);
    const [issuingPairing, setIssuingPairing] = useState(false);
    const [lastDirectiveText, setLastDirectiveText] = useState<string | null>(null);
    const wsRef = useRef<WebSocket | null>(null);

    useEffect(() => {
        if (!projectId || !runId) return;
        let cancelled = false;
        void Promise.all([
            urbanSimApi.getRunState(projectId, runId),
            urbanSimApi.listShowroomBranches(projectId, runId).catch(() => null),
        ])
            .then(([st, br]) => {
                if (cancelled) return;
                setRunState(st);
                if (br?.active_overlay) setActiveOverlay(br.active_overlay);
            })
            .catch((err) => {
                if (!cancelled) {
                    message.error(err instanceof Error ? err.message : "Không tải được dữ liệu Showroom.");
                }
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, [projectId, runId]);

    // Kiosk Read-Only WebSocket listener receiving real-time Presenter Remote directives & Live-Shock VFX
    useEffect(() => {
        if (effectiveMode !== "kiosk" || !projectId || !runId || typeof WebSocket === "undefined") return;
        let closed = false;
        const url = urbanSimApi.buildRunStateStreamWsUrl(projectId, runId, { hz: 10 });
        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => {
            if (!closed) setWsConnected(true);
        };
        ws.onmessage = (evt) => {
            if (closed) return;
            try {
                const msg = JSON.parse(String(evt.data || "{}"));
                if (msg.type === "snapshot" && msg.showroom_overlay) {
                    setActiveOverlay(msg.showroom_overlay);
                } else if (msg.type === "showroom_branch_activated" || msg.type === "showroom_live_shock") {
                    if (msg.overlay) {
                        setActiveOverlay(msg.overlay);
                        setLastDirectiveText(
                            `⚡ ${msg.overlay.title} (VFX ${msg.overlay.vfx_ms} ms · Phản xạ ${msg.overlay.reaction_ms} ms)`
                        );
                    }
                } else if (msg.type === "showroom_reset") {
                    setActiveOverlay(null);
                    setLastDirectiveText("Đã khôi phục trạng thái gốc từ Presenter Remote.");
                } else if (msg.type === "showroom_directive") {
                    const act = String(msg.action || "");
                    const pl = (msg.payload || {}) as Record<string, unknown>;
                    if (act === "view_mode" && (pl.style === "3d" || pl.style === "isometric")) {
                        setViewStyle(pl.style);
                        setLastDirectiveText(`Remote chuyển góc nhìn: ${pl.style === "3d" ? "3D PBR" : "2.5D Isometric"}`);
                    } else if (act === "toggle_xray") {
                        setXrayOpen(Boolean(pl.open));
                        setLastDirectiveText(`Remote ${pl.open ? "mở" : "ẩn"} Kính X-Quang Nội tâm`);
                    } else if (act === "camera_preset") {
                        if (typeof pl.angle === "number") {
                            setIsoRotation(([0, 90, 180, 270].includes(pl.angle) ? pl.angle : 0) as IsoRotationAngle);
                            setLastDirectiveText(`Remote xoay góc camera: ${pl.angle}°`);
                        } else {
                            setLastDirectiveText("Remote đổi góc nghiêng camera");
                        }
                    }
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
    }, [effectiveMode, projectId, runId]);

    const handleIssueRemotePairing = async () => {
        setIssuingPairing(true);
        try {
            const res = await urbanSimApi.issuePairingToken(projectId, runId, {
                role: "presenter_remote",
                ttl_seconds: 900,
                label: "iPad / Điện thoại Thuyết trình",
            });
            setRemotePairing(res.pairing);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không phát hành được mã ghép đôi.");
        } finally {
            setIssuingPairing(false);
        }
    };

    const handleToggleLockPairing = async () => {
        if (!remotePairing) return;
        try {
            const res = await urbanSimApi.lockPairingToken(projectId, runId, remotePairing.token_id, !remotePairing.locked);
            setRemotePairing({ ...remotePairing, ...res.pairing });
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể khóa token.");
        }
    };

    const handleRevokePairing = async () => {
        if (!remotePairing) return;
        try {
            await urbanSimApi.revokePairingToken(projectId, runId, remotePairing.token_id);
            setRemotePairing(null);
            message.success("Đã thu hồi mã ghép đôi Presenter Remote tức thì (FND-04).");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Thu hồi token thất bại.");
        }
    };

    const positionedAgents: PositionedAgent[] = useMemo(() => {
        if (!runState) return [];
        const zoneMap = new Map(runState.zones.map((z) => [z.zone_key, z]));
        return (runState.agent_statuses || []).map((ag) => {
            const z = zoneMap.get(ag.current_zone || "");
            const x = ag.current_x_pct ?? z?.center_x_pct ?? 50;
            const y = ag.current_y_pct ?? z?.center_y_pct ?? 50;
            return {
                agent: ag,
                baseX: x,
                baseY: y,
                renderX: x,
                renderY: y,
                inTransit: ag.movement_status === "in_transit",
            };
        });
    }, [runState]);

    const mergedWorldEvents: WorldEventsState | undefined = useMemo(() => {
        const base = runState?.world_events;
        if (!activeOverlay) return base;
        return activeOverlay.world_events;
    }, [runState, activeOverlay]);

    const mergedPhysicalAssets: PhysicalAssetsLiveSnapshot | null = useMemo(() => {
        const base = runState?.physical_assets ?? null;
        if (!activeOverlay || !activeOverlay.asset_overrides || Object.keys(activeOverlay.asset_overrides).length === 0) {
            return base;
        }
        const mergedAssets = {
            ...(base?.assets || {}),
            ...(activeOverlay.asset_overrides as unknown as PhysicalAssetsLiveSnapshot["assets"]),
        };
        return {
            step_idx: base?.step_idx ?? runState?.run.step_count ?? 0,
            assets: mergedAssets,
            vehicles: base?.vehicles || {},
            agent_inventory: base?.agent_inventory || {},
            agent_vehicles: base?.agent_vehicles || {},
            agent_queue_waits: base?.agent_queue_waits || {},
        };
    }, [runState, activeOverlay]);

    const activeCanvasAgentId: number | null =
        selectedAgentId === "ALL" ? null : selectedAgentId;

    const inspectedAgentObj = useMemo(() => {
        if (!runState?.agent_statuses?.length || selectedAgentId === "ALL") return null;
        return runState.agent_statuses.find((a) => a.agent_id === selectedAgentId) || null;
    }, [runState, selectedAgentId]);

    const showroomSocietyItems = useMemo<SocietyXRayItem[]>(() => {
        if (!runState?.agent_statuses?.length) return [];
        const clock = runState.sim_clock?.current_sim_time || "Live";
        return runState.agent_statuses
            .filter((a) => a.lifecycle_status !== "DORMANT_STANDBY")
            .map((a) => ({
                id: `sr-${a.agent_id}-${a.last_action_sim_time || clock}`,
                clock_label: a.last_action_sim_time || clock,
                agent_id: a.agent_id,
                agent_name: a.full_name,
                group_type: a.group_type,
                avatar_icon: a.avatar_icon || undefined,
                stream: a.inner_thought ? "MIND" : a.last_action_stream || "COMM",
                action: a.last_action || "status",
                summary:
                    a.inner_thought ||
                    a.last_action_summary ||
                    a.current_activity ||
                    `Đang ở ${a.current_zone}`,
                zone_key: a.current_zone,
                ok: a.last_action_ok ?? true,
                is_alert:
                    a.group_type === "EMERGENCY_STANDBY" ||
                    (a.human_state?.stress ?? 0) >= 0.65,
                is_standby_dispatch: a.group_type === "EMERGENCY_STANDBY",
            }));
    }, [runState]);

    const clockHour = useMemo(() => {
        const raw = runState?.sim_clock?.current_sim_time;
        if (!raw) return 10;
        const m = String(raw).match(/(\d{1,2}):(\d{2})/);
        if (m) return Number(m[1]) + Number(m[2]) / 60;
        const d = new Date(raw);
        return Number.isNaN(d.getTime()) ? 10 : d.getHours() + d.getMinutes() / 60;
    }, [runState?.sim_clock?.current_sim_time]);

    if (effectiveMode === "remote") {
        return (
            <PresenterRemoteController
                projectId={projectId}
                runId={runId}
                zones={(runState?.zones || []).map((z) => ({ zone_key: z.zone_key, name: z.name }))}
            />
        );
    }

    if (loading || !runState) {
        return (
            <div style={{ width: "100vw", height: "100vh", display: "flex", alignItems: "center", justifyContent: "center", background: "#0f172a", color: "#f8fafc" }}>
                <Space direction="vertical" align="center">
                    <Spin size="large" />
                    <Text style={{ color: "#cbd5e1" }}>Đang khởi tạo Chế độ Trình diễn Showroom LED/TV Kiosk...</Text>
                </Space>
            </div>
        );
    }

    const remoteUrl = remotePairing
        ? `${window.location.origin}/urban-sim/${projectId}/runs/${runId}/remote?token=${encodeURIComponent(remotePairing.token)}`
        : `${window.location.origin}/urban-sim/${projectId}/runs/${runId}/remote`;

    return (
        <div
            data-testid="showroom-kiosk-stage"
            style={{
                position: "fixed",
                inset: 0,
                width: "100vw",
                height: "100vh",
                background: "#0f172a",
                overflow: "hidden",
            }}
        >
            {/* Full-Viewport 3D PBR / 2.5D Isometric Stage */}
            {viewStyle === "3d" ? (
                <React.Suspense
                    fallback={
                        <div style={{ width: "100%", height: "100%", display: "flex", alignItems: "center", justifyContent: "center", color: "#cbd5e1" }}>
                            Đang nạp Không gian 3D PBR...
                        </div>
                    }
                >
                    <ThreeUrbanDioramaCanvas
                        zones={runState.zones}
                        checkpoints={runState.checkpoints || []}
                        positionedAgents={positionedAgents}
                        livePhysicalAssets={mergedPhysicalAssets}
                        worldEvents={mergedWorldEvents}
                        wsStreamConnected={wsConnected}
                        clockHour={clockHour}
                        showAmbience
                        showCommArcs
                        showCheckpoints
                        showZoneLabels
                        showAgentNames
                        showBubbles
                        selectedAgentId={activeCanvasAgentId}
                        scientificTruth={runState.scientific_truth ?? null}
                        aspectRatio={runState.digital_map?.map_aspect_ratio ?? 1.6}
                        minHeight={typeof window !== "undefined" ? window.innerHeight : 760}
                        onSelectAgent={(aid) => setSelectedAgentId(aid)}
                        onFallbackTo25D={() => setViewStyle("isometric")}
                    />
                </React.Suspense>
            ) : (
                <IsometricUrbanMapCanvas
                    zones={runState.zones}
                    checkpoints={runState.checkpoints || []}
                    positionedAgents={positionedAgents}
                    livePhysicalAssets={mergedPhysicalAssets}
                    worldEvents={mergedWorldEvents}
                    wsStreamConnected={wsConnected}
                    clockHour={clockHour}
                    showAmbience
                    showCommArcs
                    showCheckpoints
                    showZoneLabels
                    showAgentNames
                    showBubbles
                    rotation={isoRotation}
                    onRotationChange={setIsoRotation}
                    selectedAgentId={activeCanvasAgentId}
                    scientificTruth={runState.scientific_truth ?? null}
                    aspectRatio={runState.digital_map?.map_aspect_ratio ?? 1.6}
                    minHeight={typeof window !== "undefined" ? window.innerHeight : 760}
                    onSelectAgent={(aid) => setSelectedAgentId(aid)}
                />
            )}

            {/* Top Floating Broadcast Bar (Frameless Kiosk Chrome) */}
            <div
                data-testid="showroom-kiosk-topbar"
                style={{
                    position: "absolute",
                    top: 12,
                    left: "50%",
                    transform: "translateX(-50%)",
                    zIndex: 1060,
                    display: "flex",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                    padding: "6px 14px",
                    borderRadius: 999,
                    background: "rgba(15, 23, 42, 0.88)",
                    backdropFilter: "blur(10px)",
                    border: "1px solid rgba(56, 189, 248, 0.45)",
                    boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
                }}
            >
                <Button
                    size="small"
                    icon={<ArrowLeftOutlined />}
                    onClick={() => navigate(`/urban-sim/${projectId}/runs/${runId}/monitor`)}
                >
                    Monitor
                </Button>
                <Tag color="cyan" style={{ margin: 0, fontWeight: 700 }}>
                    SHOWROOM KIOSK (CHỈ ĐỌC)
                </Tag>
                <Tag color={wsConnected ? "green" : "default"} icon={<WifiOutlined />} style={{ margin: 0 }}>
                    {wsConnected ? "WS Live" : "Đang kết nối..."}
                </Tag>
                <Segmented
                    size="small"
                    value={viewStyle}
                    onChange={(v) => setViewStyle(v as MapViewStyle)}
                    options={[
                        { label: "3D PBR", value: "3d" },
                        { label: "2.5D", value: "isometric" },
                    ]}
                />
                <Button
                    size="small"
                    type={xrayOpen ? "primary" : "default"}
                    data-testid="showroom-xray-toggle-btn"
                    icon={<EyeOutlined />}
                    onClick={() => setXrayOpen((v) => !v)}
                >
                    {xrayOpen ? "Ẩn X-Quang" : "Kính X-Quang"}
                </Button>
                <Button
                    size="small"
                    type="primary"
                    data-testid="showroom-open-pairing-btn"
                    icon={<QrcodeOutlined />}
                    onClick={() => {
                        setPairingModalOpen(true);
                        if (!remotePairing) void handleIssueRemotePairing();
                    }}
                >
                    Ghép đôi iPad/Mobile
                </Button>
            </div>

            {/* Bottom Live Broadcast Ticker (Shock Latency & Fast Reactions) */}
            {(activeOverlay || lastDirectiveText) && (
                <div
                    data-testid="showroom-live-ticker"
                    style={{
                        position: "absolute",
                        left: 16,
                        right: 16,
                        bottom: 14,
                        zIndex: 1060,
                        padding: "10px 16px",
                        borderRadius: 12,
                        background: "rgba(15, 23, 42, 0.92)",
                        border: "1px solid rgba(251, 146, 60, 0.65)",
                        color: "#f8fafc",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 12,
                        flexWrap: "wrap",
                    }}
                >
                    <Space wrap size={8}>
                        <Tag color="volcano" icon={<ThunderboltOutlined />} style={{ margin: 0, fontWeight: 700 }}>
                            {activeOverlay ? activeOverlay.title : "Đồng bộ từ Remote"}
                        </Tag>
                        {activeOverlay && (
                            <Text style={{ color: "#fde68a", fontSize: 12.5 }}>
                                VFX: <b>{activeOverlay.vfx_ms} ms</b> · Phản xạ đầu tiên: <b>{activeOverlay.reaction_ms} ms</b>
                                {activeOverlay.first_reactions[0]
                                    ? ` · #${activeOverlay.first_reactions[0].agent_id} ${activeOverlay.first_reactions[0].full_name}: “${activeOverlay.first_reactions[0].speech}”`
                                    : ""}
                            </Text>
                        )}
                        {!activeOverlay && lastDirectiveText && (
                            <Text style={{ color: "#e2e8f0", fontSize: 12.5 }}>{lastDirectiveText}</Text>
                        )}
                    </Space>
                    <Tag color="orange" style={{ margin: 0 }}>UNVERIFIED_EXPLORATORY</Tag>
                </div>
            )}

            {/* Overlay Toggle Panel: Kính X-Quang Xã hội / Nội tâm (No layout squeeze!) */}
            {xrayOpen && (
                <div
                    data-testid="showroom-xray-overlay"
                    style={{
                        position: "fixed",
                        top: 64,
                        right: 14,
                        bottom: 74,
                        width: "min(430px, 92vw)",
                        minWidth: 0,
                        zIndex: 1075,
                        overflowY: "auto",
                        overflowX: "hidden",
                        borderRadius: 12,
                        background: "rgba(255, 255, 255, 0.96)",
                        boxShadow: "0 16px 40px rgba(15,23,42,0.38)",
                        border: "1px solid rgba(148,163,184,0.45)",
                    }}
                >
                    <DockedMindXRayPanel
                        projectId={projectId}
                        runId={runId}
                        mode="live"
                        selectedAgentId={selectedAgentId}
                        agent={inspectedAgentObj}
                        allAgents={runState.agent_statuses || []}
                        currentStepIndex={runState.run.step_count}
                        currentClockLabel={runState.sim_clock?.current_sim_time ?? undefined}
                        webAppEnabled={runState.project.web_app_enabled}
                        webAppName={runState.project.name}
                        societyItems={showroomSocietyItems}
                        standbySummary={runState.standby_summary ?? null}
                        onSelectAgent={(aid) => setSelectedAgentId(aid)}
                        onOpenFullTimeline={() => {}}
                        onClose={() => setXrayOpen(false)}
                        scrollBodyMaxHeight="calc(100dvh - 240px)"
                    />
                </div>
            )}

            {/* Ephemeral Pairing Modal (FND-04: TTL, 6-char Code, Lock, Revoke) */}
            <Modal
                title={
                    <Space>
                        <MobileOutlined style={{ color: "#2563eb" }} />
                        <span>Ghép đôi Bộ điều khiển iPad / Điện thoại (FND-04)</span>
                    </Space>
                }
                open={pairingModalOpen}
                onCancel={() => setPairingModalOpen(false)}
                footer={[
                    <Button key="close" onClick={() => setPairingModalOpen(false)}>Đóng</Button>,
                    <Button
                        key="new"
                        type="primary"
                        loading={issuingPairing}
                        onClick={() => void handleIssueRemotePairing()}
                    >
                        Cấp mã ghép đôi mới
                    </Button>,
                ]}
            >
                <Space direction="vertical" size={12} style={{ width: "100%" }}>
                    <Alert
                        type="info"
                        showIcon
                        message="Màn hình LED/TV Kiosk chạy ở chế độ Chỉ đọc (Read-Only)"
                        description="Mọi thao tác chuyển nhánh Pre-Baked & tiêm sự cố Live đều được thực hiện từ iPad/Điện thoại thông qua Ephemeral Signed Pairing Token có TTL 15 phút, giới hạn tốc độ (429) và quyền Khóa/Thu hồi tức thì."
                    />
                    {remotePairing ? (
                        <Card size="small" style={{ background: "#f8fafc" }}>
                            <Space direction="vertical" size={8} style={{ width: "100%", textAlign: "center" }}>
                                <Text type="secondary">Mã ghép đôi 6 ký tự nhập trên iPad / Điện thoại:</Text>
                                <Title
                                    level={2}
                                    data-testid="showroom-pairing-code-display"
                                    style={{ margin: 0, letterSpacing: 6, color: "#1d4ed8" }}
                                >
                                    {remotePairing.pairing_code}
                                </Title>
                                <Space wrap style={{ justifyContent: "center" }}>
                                    <Tag color="blue">Vai trò: presenter_remote</Tag>
                                    <Tag color="gold">TTL: {Math.round(remotePairing.ttl_remaining_seconds / 60)} phút</Tag>
                                    <Tag color={remotePairing.locked ? "red" : "green"}>
                                        {remotePairing.locked ? "Đã khóa 1 thiết bị" : "Sẵn sàng ghép đôi"}
                                    </Tag>
                                </Space>
                                <Space wrap style={{ justifyContent: "center", marginTop: 6 }}>
                                    <Button
                                        size="small"
                                        icon={<CopyOutlined />}
                                        onClick={() => {
                                            void navigator.clipboard?.writeText(remoteUrl);
                                            message.success("Đã sao chép đường dẫn Remote!");
                                        }}
                                    >
                                        Sao chép Link Remote
                                    </Button>
                                    <Button
                                        size="small"
                                        icon={<LockOutlined />}
                                        onClick={() => void handleToggleLockPairing()}
                                    >
                                        {remotePairing.locked ? "Mở khóa" : "Khóa thiết bị"}
                                    </Button>
                                    <Button
                                        size="small"
                                        danger
                                        icon={<StopOutlined />}
                                        onClick={() => void handleRevokePairing()}
                                    >
                                        Thu hồi ngay
                                    </Button>
                                </Space>
                            </Space>
                        </Card>
                    ) : (
                        <div style={{ textAlign: "center", padding: 16 }}>
                            <Spin spinning={issuingPairing} />
                        </div>
                    )}
                </Space>
            </Modal>
        </div>
    );
};

export default ShowroomPresentationPage;
