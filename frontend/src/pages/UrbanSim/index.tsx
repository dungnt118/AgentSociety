import {
    ApiOutlined,
    CaretRightOutlined,
    ClockCircleOutlined,
    DeleteOutlined,
    ExperimentOutlined,
    EyeOutlined,
    PauseOutlined,
    PlusOutlined,
    QuestionCircleOutlined,
    ReloadOutlined,
    SaveOutlined,
    TeamOutlined,
    ThunderboltOutlined,
    VideoCameraOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Col,
    Collapse,
    Form,
    Grid,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
    Popover,
    Row,
    Select,
    Space,
    Spin,
    Switch,
    Table,
    Tag,
    Tooltip,
    Typography,
    message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import dayjs from "dayjs";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import {
    DigitalMapMeta,
    DomainPackSummary,
    HumanityMechanicsConfig,
    PreflightReport,
    ResearchDashboardConfig,
    urbanSimApi,
    UrbanSimCheckpoint,
    UrbanSimPersona,
    UrbanSimPlacedAsset,
    UrbanSimProjectSummary,
    UrbanSimRun,
    UrbanSimVehicle,
    UrbanSimZone,
    WebAppPresetKey,
} from "../../services/urbanSimApi";
import { UrbanZoneMap } from "./components/UrbanZoneMap";
import { RubricJsonEditor } from "./components/RubricJsonEditor";
import { ResearchDashboardEditorModal } from "./components/ResearchDashboardEditorModal";
import { MarkdownRichTextEditor } from "../../components/MarkdownRichTextEditor";

const { Title, Text } = Typography;

const RUN_STATUS_COLORS: Record<string, string> = {
    CREATED: "default",
    STARTING: "processing",
    RUNNING: "processing",
    PAUSING: "warning",
    PAUSED: "orange",
    RESUMING: "processing",
    COMPLETED: "success",
    COMPLETED_WITH_ERRORS: "gold",
    FAILED: "error",
};

interface ProjectFormValues {
    name: string;
    description: string;
    default_portal_url: string;
    router_type: "react" | "codegen";
    num_steps: number;
    tick_seconds: number;
    start_time_iso: string;
    max_react_turns: number;
    max_cost_usd_per_run: number;
    pilot_mode: boolean;
    llm_config_id?: string | null;
    behavior_llm_config_id?: string | null;
    enable_dual_model_behavior?: boolean;
    behavioral_realism_mode?: "authentic" | "strict_qa";
    adaptive_tick_enabled?: boolean;
    fractal_drainage_steps?: number;
    humanity_mechanics_config?: Partial<HumanityMechanicsConfig>;
    enable_sociological_debrief?: boolean;
    enable_pre_shift_intention_survey?: boolean;
    enable_competency_prepost_quiz?: boolean;
    competency_rubric_json?: string | null;
}

interface NewProjectValues {
    slug: string;
    name: string;
    description?: string;
    web_app_preset?: WebAppPresetKey;
    domain_pack_key?: string | null;
    default_portal_url: string;
    seed_mulberrylane_template: boolean;
    enable_sociological_debrief?: boolean;
    enable_pre_shift_intention_survey?: boolean;
    enable_dual_model_behavior?: boolean;
}

function formatDurationShort(totalSeconds: number): string {
    if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return "0 giây";
    const sec = Math.round(totalSeconds);
    const days = Math.floor(sec / 86400);
    const hours = Math.floor((sec % 86400) / 3600);
    const minutes = Math.floor((sec % 3600) / 60);
    const remSec = sec % 60;
    const parts: string[] = [];
    if (days > 0) parts.push(`${days} ngày`);
    if (hours > 0) parts.push(`${hours} giờ`);
    if (minutes > 0 && days === 0) parts.push(`${minutes} phút`);
    if (remSec > 0 && days === 0 && hours === 0) parts.push(`${remSec} giây`);
    return parts.join(" ") || `${sec} giây`;
}

function formatRunTimestamp(iso?: string | null): string | null {
    if (!iso) return null;
    const parsed = dayjs(iso);
    return parsed.isValid() ? parsed.format("DD/MM/YYYY HH:mm:ss") : null;
}

function getRunTimingInfo(run: UrbanSimRun): {
    startText: string;
    durationText: string;
    isRunning: boolean;
    tooltipLines: string[];
} {
    const startIso = run.started_at || run.created_at;
    const startText = formatRunTimestamp(startIso) || "—";
    const isRunning = ["STARTING", "RUNNING", "RESUMING"].includes(run.status);
    const isPaused = ["PAUSED", "PAUSING"].includes(run.status);
    const endIso = isRunning
        ? null
        : isPaused
          ? run.paused_at || run.ended_at || run.updated_at
          : run.ended_at || run.updated_at;

    let durationText = "Chưa bắt đầu";
    if (run.started_at) {
        const startMs = Date.parse(run.started_at);
        const endMs = isRunning ? Date.now() : endIso ? Date.parse(endIso) : NaN;
        if (!Number.isNaN(startMs) && !Number.isNaN(endMs)) {
            const diffSec = Math.max(0, (endMs - startMs) / 1000);
            if (diffSec === 0) {
                durationText = "0 giây";
            } else if (diffSec < 1) {
                durationText = "< 1 giây";
            } else {
                durationText = formatDurationShort(diffSec);
            }
        } else {
            durationText = "—";
        }
    }

    const tooltipLines: string[] = [];
    const createdText = formatRunTimestamp(run.created_at);
    const startedText = formatRunTimestamp(run.started_at);
    const pausedText = formatRunTimestamp(run.paused_at);
    const endedText = formatRunTimestamp(run.ended_at);
    if (createdText) tooltipLines.push(`Tạo lúc: ${createdText}`);
    if (startedText) tooltipLines.push(`Bắt đầu: ${startedText}`);
    if (pausedText) tooltipLines.push(`Tạm dừng: ${pausedText}`);
    if (endedText) tooltipLines.push(`Kết thúc: ${endedText}`);

    return { startText, durationText, isRunning, tooltipLines };
}

function formatSimTimeWindow(startIso: string | undefined, totalSeconds: number): string | null {
    if (!startIso || !Number.isFinite(totalSeconds) || totalSeconds <= 0) return null;
    const raw = startIso.trim();
    const epochMs = Date.parse(raw);
    if (Number.isNaN(epochMs)) return null;

    // Giữ nguyên múi giờ ghi trong chuỗi ISO (vd +07:00, Z) để không lệch theo trình duyệt
    let offsetMinutes = -new Date(epochMs).getTimezoneOffset();
    const tzMatch = raw.match(/(Z|[+-]\d{2}:?\d{2})$/i);
    if (tzMatch) {
        const tz = tzMatch[1];
        if (tz.toUpperCase() === "Z") {
            offsetMinutes = 0;
        } else {
            const sign = tz[0] === "-" ? -1 : 1;
            const digits = tz.slice(1).replace(":", "");
            const hh = Number(digits.slice(0, 2));
            const mm = Number(digits.slice(2, 4));
            if (Number.isFinite(hh) && Number.isFinite(mm)) {
                offsetMinutes = sign * (hh * 60 + mm);
            }
        }
    }

    const fmt = (ms: number) => {
        const d = new Date(ms + offsetMinutes * 60_000);
        const hh = String(d.getUTCHours()).padStart(2, "0");
        const mm = String(d.getUTCMinutes()).padStart(2, "0");
        const dd = String(d.getUTCDate()).padStart(2, "0");
        const mo = String(d.getUTCMonth() + 1).padStart(2, "0");
        return { time: `${hh}:${mm}`, date: `${dd}/${mo}` };
    };

    const startFmt = fmt(epochMs);
    const endFmt = fmt(epochMs + totalSeconds * 1000);
    if (startFmt.date === endFmt.date) {
        return `${startFmt.time} → ${endFmt.time} (${startFmt.date})`;
    }
    return `${startFmt.time} ${startFmt.date} → ${endFmt.time} ${endFmt.date}`;
}

function FieldHelpPopover({ title, content }: { title: string; content: React.ReactNode }) {
    return (
        <Popover
            trigger="click"
            title={title}
            content={<div style={{ maxWidth: 320, fontSize: 13, lineHeight: 1.5 }}>{content}</div>}
        >
            <QuestionCircleOutlined
                aria-label={`Giải thích: ${title}`}
                onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                }}
                style={{ color: "#1677ff", cursor: "pointer", marginLeft: 4, fontSize: 13 }}
            />
        </Popover>
    );
}

export default function UrbanSimConsolePage() {
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const mapSectionRef = useRef<HTMLDivElement | null>(null);
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;
    const [loading, setLoading] = useState(true);
    const [projects, setProjects] = useState<UrbanSimProjectSummary[]>([]);
    const [selectedId, setSelectedId] = useState<string>("");
    const [preflight, setPreflight] = useState<PreflightReport | null>(null);
    const [runs, setRuns] = useState<UrbanSimRun[]>([]);
    const [zones, setZones] = useState<UrbanSimZone[]>([]);
    const [checkpoints, setCheckpoints] = useState<UrbanSimCheckpoint[]>([]);
    const [placedAssets, setPlacedAssets] = useState<UrbanSimPlacedAsset[]>([]);
    const [vehicles, setVehicles] = useState<UrbanSimVehicle[]>([]);
    const [domainPacks, setDomainPacks] = useState<DomainPackSummary[]>([]);
    const [digitalMapMeta, setDigitalMapMeta] = useState<DigitalMapMeta | undefined>(undefined);
    const [hasDigitalMap, setHasDigitalMap] = useState<boolean>(false);
    const [personas, setPersonas] = useState<UrbanSimPersona[]>([]);
    const [researchDashboards, setResearchDashboards] = useState<ResearchDashboardConfig[]>([]);
    const [rdEditorOpen, setRdEditorOpen] = useState(false);
    const [editingRd, setEditingRd] = useState<ResearchDashboardConfig | null>(null);
    const [llmConfigs, setLlmConfigs] = useState<Array<{ id: string; name: string; modelLabel: string }>>([]);
    const [saving, setSaving] = useState(false);
    const [actionLoading, setActionLoading] = useState(false);
    const [insertingTemplate, setInsertingTemplate] = useState(false);
    const [createModalOpen, setCreateModalOpen] = useState(false);
    const [form] = Form.useForm<ProjectFormValues>();
    const [createForm] = Form.useForm<NewProjectValues>();
    const watchedNumSteps = Form.useWatch("num_steps", form);
    const watchedTickSeconds = Form.useWatch("tick_seconds", form);
    const watchedStartTimeIso = Form.useWatch("start_time_iso", form);

    const selectedProject = projects.find((p) => p.id === selectedId) || null;
    const totalPersonasCount = selectedProject?.stats?.total_personas ?? 22;
    const activePersonasCount = selectedProject?.stats?.active_personas ?? totalPersonasCount;
    const pilotPersonasCount = selectedProject?.stats?.pilot_personas ?? 10;
    const suggestedRoles = useMemo(() => {
        const map = new Map<string, string>();
        for (const p of personas) {
            if (p.group_type === "BQL" && p.role_code && !map.has(p.role_code)) {
                map.set(p.role_code, p.role_title || "");
            }
        }
        return Array.from(map.entries()).map(([role_code, role_title]) => ({
            role_code,
            role_title,
        }));
    }, [personas]);
    const effectiveNumSteps = Number(watchedNumSteps ?? selectedProject?.num_steps ?? 0);
    const effectiveTickSeconds = Number(watchedTickSeconds ?? selectedProject?.tick_seconds ?? 0);
    const totalSimSeconds =
        effectiveNumSteps > 0 && effectiveTickSeconds > 0
            ? effectiveNumSteps * effectiveTickSeconds
            : 0;
    const perTickText = effectiveTickSeconds > 0 ? formatDurationShort(effectiveTickSeconds) : null;
    const totalSimText = totalSimSeconds > 0 ? formatDurationShort(totalSimSeconds) : null;
    const simWindowText = formatSimTimeWindow(
        watchedStartTimeIso ?? selectedProject?.start_time_iso,
        totalSimSeconds
    );
    const latestRun = runs[0] || null;
    const isLatestActive = Boolean(
        latestRun && ["STARTING", "RUNNING", "PAUSING", "RESUMING"].includes(latestRun.status)
    );
    const canResumeLatest = Boolean(
        latestRun && ["PAUSED", "FAILED", "COMPLETED_WITH_ERRORS"].includes(latestRun.status)
    );

    const reloadDigitalMap = useCallback(async (projectId: string) => {
        const [projDetail, zoneRes, cpRes, personaList] = await Promise.all([
            urbanSimApi.getProject(projectId),
            urbanSimApi.listZones(projectId),
            urbanSimApi.listCheckpoints(projectId).catch(() => ({ has_digital_map: false, items: [] })),
            urbanSimApi.listPersonas(projectId).catch(() => null),
        ]);
        // Only update digital map / project summary metadata; NEVER overwrite Project Form fields
        setProjects((prev) => prev.map((p) => (p.id === projectId ? projDetail : p)));
        setZones(zoneRes.items || []);
        setCheckpoints(cpRes.items || []);
        if (personaList) {
            setPersonas(personaList);
        }
        const resolvedHasDigitalMap = Boolean(
            zoneRes.has_digital_map ?? cpRes.has_digital_map ?? projDetail.has_digital_map
        );
        setHasDigitalMap(resolvedHasDigitalMap);
        setDigitalMapMeta({
            has_digital_map: resolvedHasDigitalMap,
            map_prompt: zoneRes.map_prompt ?? projDetail.map_prompt ?? "",
            map_width: zoneRes.map_width ?? projDetail.map_width,
            map_height: zoneRes.map_height ?? projDetail.map_height,
            map_aspect_ratio: zoneRes.map_aspect_ratio ?? projDetail.map_aspect_ratio ?? 1.6,
            map_image_version: zoneRes.map_image_version ?? projDetail.map_image_version ?? 0,
            has_map_image: Boolean(zoneRes.has_zone_map_image ?? projDetail.has_zone_map_image),
        });
    }, []);

    const reloadPhysicalAssets = useCallback(async (projectId: string) => {
        const [assetsList, vehList] = await Promise.all([
            urbanSimApi.listProjectAssets(projectId).catch(() => []),
            urbanSimApi.listProjectVehicles(projectId).catch(() => []),
        ]);
        setPlacedAssets(assetsList);
        setVehicles(vehList);
    }, []);

    const loadProjectDetails = useCallback(async (projectId: string) => {
        const [projDetail, pf, runList, zoneRes, cpRes, personaList, rdRes, assetsList, vehList, packsList] = await Promise.all([
            urbanSimApi.getProject(projectId),
            urbanSimApi.getPreflight(projectId),
            urbanSimApi.listRuns(projectId),
            urbanSimApi.listZones(projectId),
            urbanSimApi.listCheckpoints(projectId).catch(() => ({ has_digital_map: false, items: [] })),
            urbanSimApi.listPersonas(projectId).catch(() => []),
            urbanSimApi.listResearchDashboards(projectId).catch(() => ({ dashboards: [], total_active_personas: 0 })),
            urbanSimApi.listProjectAssets(projectId).catch(() => []),
            urbanSimApi.listProjectVehicles(projectId).catch(() => []),
            urbanSimApi.listDomainPacks().catch(() => []),
        ]);
        setProjects((prev) => prev.map((p) => (p.id === projectId ? projDetail : p)));
        setPreflight(pf);
        setRuns(runList);
        setZones(zoneRes.items || []);
        setCheckpoints(cpRes.items || []);
        setPlacedAssets(assetsList);
        setVehicles(vehList);
        setDomainPacks(packsList);
        setResearchDashboards(rdRes.dashboards || []);
        const resolvedHasDigitalMap = Boolean(
            zoneRes.has_digital_map ?? cpRes.has_digital_map ?? projDetail.has_digital_map
        );
        setHasDigitalMap(resolvedHasDigitalMap);
        setDigitalMapMeta({
            has_digital_map: resolvedHasDigitalMap,
            map_prompt: zoneRes.map_prompt ?? projDetail.map_prompt ?? "",
            map_width: zoneRes.map_width ?? projDetail.map_width,
            map_height: zoneRes.map_height ?? projDetail.map_height,
            map_aspect_ratio: zoneRes.map_aspect_ratio ?? projDetail.map_aspect_ratio ?? 1.6,
            map_image_version: zoneRes.map_image_version ?? projDetail.map_image_version ?? 0,
            has_map_image: Boolean(zoneRes.has_zone_map_image ?? projDetail.has_zone_map_image),
        });
        setPersonas(personaList);
        form.setFieldsValue({
            name: projDetail.name,
            description: projDetail.description,
            default_portal_url: projDetail.default_portal_url,
            router_type: projDetail.router_type,
            num_steps: projDetail.num_steps,
            tick_seconds: projDetail.tick_seconds,
            start_time_iso: projDetail.start_time_iso,
            max_react_turns: projDetail.max_react_turns,
            max_cost_usd_per_run: projDetail.max_cost_usd_per_run,
            pilot_mode: projDetail.pilot_mode,
            llm_config_id: projDetail.llm_config_id ?? undefined,
            behavior_llm_config_id: projDetail.behavior_llm_config_id ?? undefined,
            enable_dual_model_behavior: projDetail.enable_dual_model_behavior ?? true,
            behavioral_realism_mode: projDetail.behavioral_realism_mode ?? "authentic",
            adaptive_tick_enabled: Boolean(projDetail.adaptive_tick_enabled),
            fractal_drainage_steps: projDetail.fractal_drainage_steps ?? 2,
            humanity_mechanics_config: projDetail.humanity_mechanics_config,
            enable_sociological_debrief: projDetail.enable_sociological_debrief ?? true,
            enable_pre_shift_intention_survey: projDetail.enable_pre_shift_intention_survey ?? true,
            enable_competency_prepost_quiz: Boolean(projDetail.enable_competency_prepost_quiz),
            competency_rubric_json: projDetail.competency_rubric_json ?? "",
        });
    }, [form]);

    useEffect(() => {
        let active = true;
        const requestedProjectId = searchParams.get("projectId");
        const focusTarget = searchParams.get("focus");
        async function initLoad() {
            try {
                const [list, llmList] = await Promise.all([
                    urbanSimApi.listProjects(),
                    urbanSimApi.listLlmConfigs().catch(() => []),
                ]);
                if (!active) return;
                setProjects(list);
                setLlmConfigs(
                    llmList.map((item) => {
                        const first = item.config?.[0];
                        const suffix = first?.model
                            ? ` (${first.provider || 'llm'}: ${first.model} · Reasoning: ${(first.thinking || 'off').toUpperCase()})`
                            : '';
                        return { id: item.id, name: item.name, modelLabel: `${item.name}${suffix}` };
                    })
                );
                if (list.length > 0) {
                    const matched = requestedProjectId
                        ? list.find((p) => p.id === requestedProjectId || p.slug === requestedProjectId)
                        : null;
                    const targetId = matched ? matched.id : list[0].id;
                    setSelectedId(targetId);
                    await loadProjectDetails(targetId);
                    if (active && focusTarget === "map") {
                        window.setTimeout(() => {
                            mapSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                        }, 150);
                    }
                }
            } catch (err) {
                if (active) {
                    message.error(err instanceof Error ? err.message : "Không tải được danh sách dự án");
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void initLoad();
        return () => {
            active = false;
        };
    }, [loadProjectDetails, searchParams]);

    useEffect(() => {
        if (!selectedId || !isLatestActive) return;
        const timer = window.setInterval(async () => {
            try {
                const [runList, pf] = await Promise.all([
                    urbanSimApi.listRuns(selectedId),
                    urbanSimApi.getPreflight(selectedId),
                ]);
                setRuns(runList);
                setPreflight(pf);
            } catch {
                // ignore transient polling failure
            }
        }, 3000);
        return () => window.clearInterval(timer);
    }, [selectedId, isLatestActive]);

    const handleSelectProject = async (pid: string) => {
        setSelectedId(pid);
        try {
            await loadProjectDetails(pid);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tải được chi tiết dự án");
        }
    };

    const handleSaveConfig = async (values: ProjectFormValues) => {
        if (!selectedId) return;
        setSaving(true);
        try {
            const cleanRubric = (values.competency_rubric_json || "").trim();
            await urbanSimApi.updateProject(selectedId, {
                ...values,
                llm_config_id: values.llm_config_id ?? null,
                behavior_llm_config_id: values.behavior_llm_config_id ?? null,
                enable_dual_model_behavior: values.enable_dual_model_behavior ?? true,
                behavioral_realism_mode: values.behavioral_realism_mode ?? "authentic",
                adaptive_tick_enabled: Boolean(values.adaptive_tick_enabled),
                fractal_drainage_steps: values.fractal_drainage_steps ?? 2,
                humanity_mechanics_config: values.humanity_mechanics_config
                    ? {
                          ...(selectedProject?.humanity_mechanics_config || {}),
                          ...values.humanity_mechanics_config,
                      }
                    : selectedProject?.humanity_mechanics_config,
                enable_sociological_debrief: values.enable_sociological_debrief ?? true,
                enable_pre_shift_intention_survey: values.enable_pre_shift_intention_survey ?? true,
                enable_competency_prepost_quiz: Boolean(values.enable_competency_prepost_quiz),
                competency_rubric_json: cleanRubric ? cleanRubric : null,
            });
            await loadProjectDetails(selectedId);
            message.success("Đã lưu cấu hình dự án vào Database (áp dụng ở Start/Restart tiếp theo).");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu cấu hình thất bại");
        } finally {
            setSaving(false);
        }
    };

    const handleInsertScenarioTemplate = async (targetForm: "edit" | "create") => {
        setInsertingTemplate(true);
        try {
            const tpl = await urbanSimApi.getScenarioBriefTemplate();
            if (!tpl) {
                message.warning("Backend chưa có mẫu thực trạng mặc định.");
                return;
            }
            if (targetForm === "edit") {
                form.setFieldValue("description", tpl);
            } else {
                createForm.setFieldValue("description", tpl);
            }
            message.success("Đã chèn mẫu Thực trạng Khu đô thị chi tiết.");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không tải được mẫu thực trạng");
        } finally {
            setInsertingTemplate(false);
        }
    };

    const handleCreateProject = async (values: NewProjectValues) => {
        try {
            const created = await urbanSimApi.createProject({
                ...values,
                enable_sociological_debrief: values.enable_sociological_debrief ?? true,
                enable_pre_shift_intention_survey: values.enable_pre_shift_intention_survey ?? true,
            });
            const list = await urbanSimApi.listProjects();
            setProjects(list);
            setSelectedId(created.id);
            setCreateModalOpen(false);
            createForm.resetFields();
            await loadProjectDetails(created.id);
            message.success(`Đã tạo dự án "${created.name}".`);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Tạo dự án thất bại");
        }
    };

    const handleRunAction = async (kind: "start" | "pause" | "resume" | "restart", runId?: string) => {
        if (!selectedId) return;
        setActionLoading(true);
        try {
            if (kind === "start") {
                const run = await urbanSimApi.startRun(selectedId);
                message.success(`Đã khởi chạy Run #${run.run_number}.`);
            } else if (kind === "pause" && runId) {
                await urbanSimApi.pauseRun(selectedId, runId);
                message.info("Đã gửi tín hiệu Pause — mô phỏng sẽ dừng sạch sau tick hiện tại.");
            } else if (kind === "resume" && runId) {
                const run = await urbanSimApi.resumeRun(selectedId, runId);
                message.success(`Đã tiếp tục Run #${run.run_number}.`);
            } else if (kind === "restart") {
                const run = await urbanSimApi.restartRun(selectedId);
                message.success(`Đã Restart áp dụng cấu hình DB mới vào Run #${run.run_number}.`);
            }
            await loadProjectDetails(selectedId);
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Thao tác điều khiển Run thất bại");
        } finally {
            setActionLoading(false);
        }
    };

    const handleDeleteRun = async (runId: string) => {
        if (!selectedId) return;
        try {
            await urbanSimApi.deleteRun(selectedId, runId);
            await loadProjectDetails(selectedId);
            message.success("Đã xóa Run và dọn toàn bộ thư mục artifacts.");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Không thể xóa Run");
        }
    };

    const runColumns: ColumnsType<UrbanSimRun> = [
        {
            title: "Run #",
            dataIndex: "run_number",
            key: "run_number",
            render: (val: number, rec) => (
                <Space direction="vertical" size={0}>
                    <Text strong>Run #{val}</Text>
                    <Text type="secondary" style={{ fontSize: 11 }}>{rec.id}</Text>
                </Space>
            ),
        },
        {
            title: "Trạng thái",
            dataIndex: "status",
            key: "status",
            render: (st: string, rec) => (
                <Space direction="vertical" size={2}>
                    <Tag color={RUN_STATUS_COLORS[st] || "default"}>{st}</Tag>
                    {rec.pause_reason && <Text type="secondary" style={{ fontSize: 11 }}>{rec.pause_reason}</Text>}
                </Space>
            ),
        },
        {
            title: "Phạm vi",
            key: "scope",
            render: (_, rec) => (
                <Space direction="vertical" size={0}>
                    <Text>{rec.pilot_mode ? "Pilot" : "Đầy đủ"} ({rec.active_agent_count} tác nhân)</Text>
                    <Text type="secondary" style={{ fontSize: 11 }}>Router: {rec.router_type}</Text>
                </Space>
            ),
        },
        {
            title: "Tiến độ",
            key: "progress",
            render: (_, rec) => <Text>{rec.step_count} / {rec.total_steps} tick</Text>,
        },
        {
            title: "Thời gian",
            key: "timing",
            sorter: (a, b) => Date.parse(a.started_at || a.created_at) - Date.parse(b.started_at || b.created_at),
            render: (_, rec) => {
                const { startText, durationText, isRunning, tooltipLines } = getRunTimingInfo(rec);
                const content = (
                    <Space direction="vertical" size={0}>
                        <Text>{startText}</Text>
                        <Text type={isRunning ? "warning" : "secondary"} style={{ fontSize: 11 }}>
                            <ClockCircleOutlined style={{ marginRight: 4 }} />
                            {isRunning ? `Đang chạy · ${durationText}` : durationText}
                        </Text>
                    </Space>
                );
                return tooltipLines.length > 0 ? (
                    <Tooltip
                        title={
                            <div style={{ fontSize: 12 }}>
                                {tooltipLines.map((line) => (
                                    <div key={line}>{line}</div>
                                ))}
                            </div>
                        }
                    >
                        {content}
                    </Tooltip>
                ) : (
                    content
                );
            },
        },
        {
            title: "Chi phí Token",
            key: "cost",
            render: (_, rec) => (
                <Space direction="vertical" size={0}>
                    <Text>${Number(rec.total_cost_usd || 0).toFixed(4)}</Text>
                    <Text type="secondary" style={{ fontSize: 11 }}>{Number(rec.total_tokens || 0).toLocaleString()} tokens</Text>
                </Space>
            ),
        },
        {
            title: "Hành động",
            key: "actions",
            render: (_, rec) => (
                <Space wrap>
                    <Button
                        size="small"
                        type="primary"
                        ghost
                        icon={<EyeOutlined />}
                        onClick={() => navigate(`/urban-sim/${selectedId}/runs/${rec.id}/monitor`)}
                    >
                        Live Monitor
                    </Button>
                    {rec.step_count > 0 && (
                        <Button
                            size="small"
                            data-testid={`run-replay-btn-${rec.id}`}
                            icon={<VideoCameraOutlined />}
                            onClick={() => navigate(`/urban-sim/${selectedId}/runs/${rec.id}/monitor?tab=replay`)}
                        >
                            Xem lại
                        </Button>
                    )}
                    {["PAUSED", "FAILED", "COMPLETED_WITH_ERRORS"].includes(rec.status) && !isLatestActive && (
                        <Button
                            size="small"
                            icon={<CaretRightOutlined />}
                            onClick={() => handleRunAction("resume", rec.id)}
                        >
                            Resume
                        </Button>
                    )}
                    {!["STARTING", "RUNNING", "PAUSING", "RESUMING"].includes(rec.status) && (
                        <Popconfirm title="Xóa Run này và toàn bộ ảnh/log trên ổ đĩa?" onConfirm={() => handleDeleteRun(rec.id)}>
                            <Button size="small" danger icon={<DeleteOutlined />} />
                        </Popconfirm>
                    )}
                </Space>
            ),
        },
    ];

    if (loading) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
                <div style={{ marginTop: 12 }}><Text type="secondary">Đang tải Trung tâm Mô phỏng Khu đô thị...</Text></div>
            </div>
        );
    }

    return (
        <div style={{ padding: "16px", maxWidth: 1380, margin: "0 auto" }}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between">
                        <Col xs={24} lg={14}>
                            <Title level={4} style={{ margin: 0 }}>
                                Mô phỏng Vận hành Khu đô thị (Dynamic DB Control Plane)
                            </Title>
                            <Text type="secondary">
                                Cấu hình linh động 100% trên Database (Zero Beijing Map) — Hỗ trợ Start / Pause / Resume / Restart
                            </Text>
                        </Col>
                        <Col xs={24} lg={10} style={{ display: "flex", justifyContent: isMobile ? "flex-start" : "flex-end", minWidth: 0 }}>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, width: "100%", justifyContent: isMobile ? "flex-start" : "flex-end", minWidth: 0 }}>
                                <Select
                                    aria-label="Chọn dự án mô phỏng"
                                    style={{ flex: isMobile ? "1 1 100%" : "0 1 300px", minWidth: 0, maxWidth: "100%" }}
                                    value={selectedId}
                                    onChange={handleSelectProject}
                                    options={projects.map((p) => ({ value: p.id, label: p.name }))}
                                />
                                <Button icon={<PlusOutlined />} onClick={() => setCreateModalOpen(true)}>
                                    Dự án mới
                                </Button>
                            </div>
                        </Col>
                    </Row>
                </Card>

                {selectedProject && (
                    <>
                        <Row gutter={[12, 12]}>
                            <Col xs={24} sm={12} md={6}>
                                <Card size="small" hoverable onClick={() => navigate(`/urban-sim/${selectedId}/personas`)}>
                                    <Text type="secondary">Ma trận Nhân sự & Cư dân</Text>
                                    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
                                        {selectedProject.stats.bql_count} BQL · {selectedProject.stats.resident_count} Cư dân
                                    </div>
                                    <Tag color="blue" style={{ marginTop: 6 }} icon={<TeamOutlined />}>
                                        {selectedProject.web_app_profile?.enabled === false
                                            ? "Không dùng Web App"
                                            : `Tài khoản ${selectedProject.web_app_profile?.app_name || "Web"}: ${selectedProject.stats.bql_credentials_configured}/${selectedProject.stats.bql_count}`}
                                    </Tag>
                                </Card>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Card size="small" hoverable onClick={() => navigate(`/urban-sim/${selectedId}/atlas`)}>
                                    <Text type="secondary">Cổng CSKH EvidenceAtlas</Text>
                                    <div style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                                        {selectedProject.stats.atlas_key_configured ? "Đã nhập API Key" : "Chưa nhập API Key"}
                                    </div>
                                    <Tag
                                        color={selectedProject.stats.atlas_verified_at ? "green" : "orange"}
                                        style={{ marginTop: 6 }}
                                        icon={<ApiOutlined />}
                                    >
                                        {selectedProject.stats.atlas_verified_at ? "Đã xác thực /api/v1/me" : "Cần kiểm tra kết nối"}
                                    </Tag>
                                </Card>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Card size="small">
                                    <Text type="secondary">Phạm vi Tác nhân mỗi Run</Text>
                                    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
                                        {selectedProject.pilot_mode
                                            ? `Pilot (${selectedProject.stats.pilot_personas} tác nhân)`
                                            : `Đầy đủ (${selectedProject.stats.active_personas} tác nhân)`}
                                    </div>
                                    <Text type="secondary" style={{ fontSize: 12 }}>
                                        Router: {selectedProject.router_type === "react" ? "ReAct (Web UI)" : "CodeGen"}
                                    </Text>
                                </Card>
                            </Col>
                            <Col xs={24} sm={12} md={6}>
                                <Card size="small">
                                    <Text type="secondary">Ngân sách & Lần chạy mới nhất</Text>
                                    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
                                        Trần ${selectedProject.max_cost_usd_per_run.toFixed(2)} / Run
                                    </div>
                                    {latestRun ? (
                                        <Tag color={RUN_STATUS_COLORS[latestRun.status] || "default"} style={{ marginTop: 6 }}>
                                            Run #{latestRun.run_number}: {latestRun.status}
                                        </Tag>
                                    ) : (
                                        <Text type="secondary" style={{ fontSize: 12 }}>Chưa có Run nào</Text>
                                    )}
                                </Card>
                            </Col>
                        </Row>

                        {preflight && preflight.warnings.length > 0 && (
                            <Alert
                                type={preflight.ready_for_l2_sandbox ? "info" : "warning"}
                                showIcon
                                message={
                                    preflight.ready_for_l2_sandbox
                                        ? "Sẵn sàng chạy thực tế Sandbox L2"
                                        : "Kiểm tra điều kiện sẵn sàng (Preflight)"
                                }
                                description={
                                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                                        {preflight.warnings.map((w, idx) => (
                                            <li key={idx}>{w}</li>
                                        ))}
                                    </ul>
                                }
                                action={
                                    <Space direction="vertical" size={4}>
                                        <Button size="small" onClick={() => navigate(`/urban-sim/${selectedId}/personas`)}>
                                            Cấu hình Tài khoản BQL
                                        </Button>
                                        <Button size="small" onClick={() => navigate(`/urban-sim/${selectedId}/atlas`)}>
                                            Cấu hình Atlas Key
                                        </Button>
                                    </Space>
                                }
                            />
                        )}

                        <Card size="small" title="Điều khiển Vòng đời Mô phỏng (Lifecycle Control)">
                            <Space wrap>
                                <Button
                                    type="primary"
                                    icon={<CaretRightOutlined />}
                                    loading={actionLoading}
                                    disabled={isLatestActive || !preflight?.ready_for_l1}
                                    onClick={() => handleRunAction("start")}
                                >
                                    Bắt đầu Run mới (Start)
                                </Button>
                                <Button
                                    icon={<PauseOutlined />}
                                    loading={actionLoading}
                                    disabled={!isLatestActive || !latestRun}
                                    onClick={() => latestRun && handleRunAction("pause", latestRun.id)}
                                >
                                    Tạm dừng (Pause)
                                </Button>
                                <Button
                                    icon={<CaretRightOutlined />}
                                    loading={actionLoading}
                                    disabled={!canResumeLatest || isLatestActive || !latestRun}
                                    onClick={() => latestRun && handleRunAction("resume", latestRun.id)}
                                >
                                    Tiếp tục (Resume)
                                </Button>
                                <Popconfirm
                                    title="Biên dịch cấu hình DB mới nhất và tạo Run mới?"
                                    onConfirm={() => handleRunAction("restart")}
                                    disabled={isLatestActive}
                                >
                                    <Button icon={<ReloadOutlined />} loading={actionLoading} disabled={isLatestActive}>
                                        Khởi chạy lại áp dụng DB (Restart)
                                    </Button>
                                </Popconfirm>
                                {latestRun && (
                                    <Button
                                        type="default"
                                        icon={<EyeOutlined />}
                                        onClick={() => navigate(`/urban-sim/${selectedId}/runs/${latestRun.id}/monitor`)}
                                    >
                                        Mở Live Monitor (Run #{latestRun.run_number})
                                    </Button>
                                )}
                                {latestRun && latestRun.step_count > 0 && (
                                    <Button
                                        type="default"
                                        icon={<VideoCameraOutlined />}
                                        onClick={() =>
                                            navigate(`/urban-sim/${selectedId}/runs/${latestRun.id}/monitor?tab=replay`)
                                        }
                                    >
                                        Xem lại Video (Run #{latestRun.run_number})
                                    </Button>
                                )}
                                <Button icon={<TeamOutlined />} onClick={() => navigate(`/urban-sim/${selectedId}/personas`)}>
                                    Quản lý Persona ({selectedProject.stats.total_personas ?? (selectedProject.stats.bql_count + selectedProject.stats.resident_count)})
                                </Button>
                                <Button icon={<ApiOutlined />} onClick={() => navigate(`/urban-sim/${selectedId}/atlas`)}>
                                    EvidenceAtlas & Guardrail
                                </Button>
                                <Button icon={<ApiOutlined />} onClick={() => navigate(`/urban-sim/${selectedId}/connectors`)}>
                                    Kết nối Bên ngoài
                                </Button>
                                <Button icon={<ThunderboltOutlined />} onClick={() => navigate(`/urban-sim/${selectedId}/events`)}>
                                    Event Studio (Sự kiện)
                                </Button>
                                <Button icon={<ExperimentOutlined />} onClick={() => navigate(`/urban-sim/${selectedId}/experiments`)}>
                                    Phòng thí nghiệm (A/B)
                                </Button>
                                <Button
                                    type="primary"
                                    ghost
                                    icon={<ThunderboltOutlined />}
                                    onClick={() => navigate(`/urban-sim/${selectedId}/studio`)}
                                >
                                    Scenario Studio (Kéo-Thả ↔ AI)
                                </Button>
                                <Button
                                    onClick={() => {
                                        window.open(urbanSimApi.getBlueprintExportUrl(selectedId), "_blank");
                                        message.success("Đang tải gói .aspack.zip (đã tẩy sạch 100% *_enc & PII).");
                                    }}
                                >
                                    Xuất .aspack.zip
                                </Button>
                            </Space>
                        </Card>

                        <Card size="small" title="Cấu hình Dự án & Kịch bản (Lưu động Database)">
                            <Form form={form} layout="vertical" onFinish={handleSaveConfig}>
                                <Row gutter={12}>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="name"
                                            label="Tên dự án"
                                            rules={[{ required: true, message: "Nhập tên dự án" }]}
                                            extra="Tên hiển thị trên danh sách chọn dự án, trang Giám sát Run và báo cáo đánh giá."
                                        >
                                            <Input placeholder="vd: Chung cư MulberryLane — Vận hành Toàn cảnh (21 Persona)" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="default_portal_url"
                                            label="URL Ứng dụng Web mặc định"
                                            extra="Link ứng dụng Web mặc định cho dự án (có thể để trống nếu tắt Web App hoặc chỉ dùng giao tiếp tác nhân)."
                                        >
                                            <Input placeholder="vd: https://app.example.com (hoặc để trống nếu no_web_app)" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} sm={12} md={6}>
                                        <Form.Item
                                            name="router_type"
                                            label={
                                                <span>
                                                    Chiến lược Router
                                                    <FieldHelpPopover
                                                        title="Chiến lược điều phối công cụ (Router)"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    <strong>ReActRouter (Khuyên dùng):</strong> Tác nhân suy nghĩ từng bước, bấm Web QLTN hoặc hỏi CSKH theo phản hồi thực tế sau mỗi lượt.
                                                                </div>
                                                                <div>
                                                                    <strong>CodeGenRouter:</strong> Sinh mã để gọi công cụ hàng loạt, phù hợp kịch bản mô phỏng thuần túy không cần tương tác Web UI.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            extra="Chọn ReAct cho kịch bản có thao tác trình duyệt Web QLTN."
                                        >
                                            <Select
                                                options={[
                                                    { value: "react", label: "ReActRouter (Khuyên dùng Web UI)" },
                                                    { value: "codegen", label: "CodeGenRouter" },
                                                ]}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={12} sm={6} md={4}>
                                        <Form.Item
                                            name="num_steps"
                                            label={
                                                <span>
                                                    Số bước (Ticks)
                                                    <FieldHelpPopover
                                                        title="Số bước mô phỏng (Ticks)"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Tổng số vòng lặp chạy nối tiếp của kịch bản. Ở mỗi Tick, tất cả tác nhân đang bật sẽ đọc tin mới, suy nghĩ và hành động 1 lượt.
                                                                </div>
                                                                <div>
                                                                    <strong>Công thức:</strong> Tổng thời gian giả lập = <code>Số bước × Giây/Tick</code>
                                                                    {totalSimText ? (
                                                                        <> (hiện tại: <strong>{effectiveNumSteps} × {perTickText} = {totalSimText}</strong>).</>
                                                                    ) : "."}
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            extra={totalSimText ? `Tổng: ${totalSimText} giả lập` : undefined}
                                            rules={[{ required: true }]}
                                        >
                                            <InputNumber min={1} max={200} style={{ width: "100%" }} />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={12} sm={6} md={4}>
                                        <Form.Item
                                            name="tick_seconds"
                                            label={
                                                <span>
                                                    Giây / Tick
                                                    <FieldHelpPopover
                                                        title="Bước nhảy thời gian giả lập (Giây / Tick)"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Mỗi Tick cộng thêm số giây này vào <strong>đồng hồ giả lập</strong>{perTickText ? <> (hiện tại <strong>{effectiveTickSeconds}s = {perTickText}/tick</strong>)</> : ""}.
                                                                </div>
                                                                <div>
                                                                    <strong>Không chờ thời gian thực:</strong> hệ thống chạy xong thao tác của các tác nhân là sang Tick tiếp theo ngay, không ngủ chờ đủ {perTickText || "thời gian này"} ngoài đời.
                                                                </div>
                                                                <div>
                                                                    <strong>Đánh đổi:</strong> Giá trị càng nhỏ thì nhịp thời gian càng chi tiết nhưng cần nhiều Tick hơn → tốn nhiều token và chạy lâu hơn.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            extra={perTickText ? `= ${perTickText} / tick` : undefined}
                                            rules={[{ required: true }]}
                                        >
                                            <InputNumber min={60} max={86400} style={{ width: "100%" }} />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={12} sm={12} md={5}>
                                        <Form.Item
                                            name="max_cost_usd_per_run"
                                            label="Trần ngân sách (USD)"
                                            extra="Chạm ngưỡng này Run sẽ tự tạm dừng an toàn (vd: 5.0 USD)."
                                        >
                                            <InputNumber min={0.1} max={500} step={0.5} placeholder="vd: 5.0" style={{ width: "100%" }} />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={12} sm={12} md={5}>
                                        <Form.Item
                                            name="pilot_mode"
                                            label={`Chế độ Pilot (${pilotPersonasCount} tác nhân)`}
                                            valuePropName="checked"
                                            extra={`Pilot chạy ${pilotPersonasCount} tác nhân nòng cốt để test nhanh; Full chạy đủ ${activePersonasCount} tác nhân.`}
                                        >
                                            <Switch
                                                checkedChildren={`Pilot (${pilotPersonasCount})`}
                                                unCheckedChildren={`Full (${activePersonasCount})`}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="llm_config_id"
                                            label="Cấu hình LLM liên thông (từ menu LLM)"
                                            extra={
                                                <Space wrap size={4} style={{ marginTop: 4 }}>
                                                    {preflight?.effective_llm_model && (
                                                        <Tag color="green" style={{ margin: 0 }}>
                                                            Model hiệu lực: {preflight.effective_llm_model}
                                                        </Tag>
                                                    )}
                                                    {preflight?.effective_llm_thinking && (
                                                        <Tag color="blue" style={{ margin: 0 }}>
                                                            Reasoning: {preflight.effective_llm_thinking.toUpperCase()}
                                                        </Tag>
                                                    )}
                                                    <Button
                                                        type="link"
                                                        size="small"
                                                        style={{ padding: 0, height: 'auto' }}
                                                        onClick={() => navigate('/llms')}
                                                    >
                                                        Mở trang Cấu hình AI / LLM
                                                    </Button>
                                                </Space>
                                            }
                                        >
                                            <Select
                                                allowClear
                                                placeholder="Mặc định (.env Runtime) hoặc chọn bộ LLM đã lưu"
                                                options={llmConfigs.map((l) => ({ value: l.id, label: l.modelLabel }))}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="behavior_llm_config_id"
                                            label="Mô hình GPU Hành vi (Dual-Model · Gate G4)"
                                            extra="Gợi ý cân bằng Chi phí ↔ Chất lượng: CPU dùng gpt-6-luna ($0.10/$0.50); GPU mặc định khuyến nghị gpt-6.1-terra ($1.00/$5.00 · nhanh & tự nhiên); tùy chọn chiều sâu gpt-6.2-sol ($2.00/$10.00). Đổi tự do theo từng dự án."
                                        >
                                            <Select
                                                allowClear
                                                placeholder="Tự động (.env Behavior hoặc lùi an toàn về Mặc định)"
                                                options={llmConfigs.map((l) => ({ value: l.id, label: l.modelLabel }))}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="enable_dual_model_behavior"
                                            label="Bật tách tuyến CPU (Công cụ) ↔ GPU (Hành vi) (Gate G4 · INV-H06)"
                                            valuePropName="checked"
                                            extra="Mặc định BẬT tích lũy cùng toàn bộ G1 + G2 + G3 + G4."
                                        >
                                            <Switch checkedChildren="Đang bật (Mặc định)" unCheckedChildren="Tắt (Single-Model)" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="behavioral_realism_mode"
                                            label="Chế độ chân thực hành vi (Wave H1 · INV-H09)"
                                            extra="Chế độ Chân thực cho phép nhân vật ngập ngừng, hỏi đồng nghiệp hoặc tạm dừng khi quá tải thay vì cưỡng chế QA-bot."
                                        >
                                            <Select
                                                options={[
                                                    { value: "authentic", label: "Chân thực như người thật (Khuyến nghị)" },
                                                    { value: "strict_qa", label: "Kiểm thử QA nghiêm ngặt" },
                                                ]}
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="adaptive_tick_enabled"
                                            label="Nhịp Thời Gian Fractal (Wave H2)"
                                            valuePropName="checked"
                                            extra="Tự động thu gọn bước 120s khi có sự cố/phiếu CSKH nóng, 300s ban ngày và giãn 1800s ban đêm tĩnh."
                                        >
                                            <Switch checkedChildren="Fractal (120s/300s/1800s)" unCheckedChildren="Tick cố định" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="fractal_drainage_steps"
                                            label="Bước hạ cánh cuối Run (Drainage Window · Wave H2)"
                                            extra="Tối đa số bước 120s chạy bù cuối Run để xử lý nốt phiếu CSKH hoặc lời hứa đang treo (0..6)."
                                        >
                                            <InputNumber min={0} max={6} style={{ width: "100%" }} />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={12}>
                                        <Form.Item
                                            name="start_time_iso"
                                            label={
                                                <span>
                                                    Mốc thời gian bắt đầu mô phỏng (ISO-8601)
                                                    <FieldHelpPopover
                                                        title="Đồng hồ giả lập vs Thời gian thực"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Mốc giờ khởi điểm đưa vào bối cảnh của tác nhân. Sau mỗi Tick, đồng hồ giả lập tự cộng thêm <strong>Giây / Tick</strong>.
                                                                </div>
                                                                <div>
                                                                    Lưu ý: Các phiếu/bản ghi tạo trực tiếp trên phần mềm QLTN sandbox vẫn mang thời gian thực của máy chủ tại lúc thao tác.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            extra={
                                                simWindowText && perTickText
                                                    ? `Khung giờ giả lập: ${simWindowText} · ${effectiveNumSteps} ticks × ${perTickText}`
                                                    : undefined
                                            }
                                        >
                                            <Input placeholder="vd: 2026-06-15T08:00:00+07:00" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={24}>
                                        <Form.Item
                                            name="description"
                                            label={
                                                <Space wrap size={6}>
                                                    <span>Bối cảnh &amp; Thực trạng Khu đô thị (Scenario Brief)</span>
                                                    <Tag color="green" style={{ margin: 0 }}>Nạp vào Agent</Tag>
                                                    <FieldHelpPopover
                                                        title="Vai trò của Bối cảnh & Thực trạng Khu đô thị"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Khác với mô tả hành chính thông thường, nội dung này được <strong>nạp trực tiếp vào nhận thức ngữ cảnh (Environment Context / building_context.scenario_brief)</strong> giúp mọi nhân sự BQL và Cư dân nắm đúng thực trạng khu đô thị trước khi hành động.
                                                                </div>
                                                                <div>
                                                                    <strong>Ví dụ nên viết cụ thể:</strong>
                                                                    <br />• Quy mô tòa nhà, hạng mục đang vận hành &amp; tồn đọng thực tế (phí công nợ, thang máy, PCCC, bảo trì)
                                                                    <br />• Các vấn đề nổi cộm từ cư dân &amp; quy trình phối hợp BQL ↔ Kế toán ↔ CSKH EvidenceAtlas.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                    <Button
                                                        size="small"
                                                        loading={insertingTemplate}
                                                        onClick={() => void handleInsertScenarioTemplate("edit")}
                                                    >
                                                        Chèn mẫu Thực trạng chi tiết
                                                    </Button>
                                                </Space>
                                            }
                                            extra="Viết càng cụ thể các thực trạng tại khu đô thị càng giúp Agent phản ánh sát nghiệp vụ thực tế (giới hạn 4.000 ký tự khi nạp vào runtime)."
                                        >
                                            <MarkdownRichTextEditor
                                                minRows={5}
                                                maxRows={14}
                                                defaultMode="split"
                                            />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={24}>
                                        <Form.Item
                                            name="enable_pre_shift_intention_survey"
                                            label={
                                                <span>
                                                    Bật Khảo sát Ý định Đầu ca để đo Nói–Làm (Gate G3 · Say–Do Pre-Survey)
                                                    <FieldHelpPopover
                                                        title="Đo Khoảng cách Nói–Làm (Say–Do Gap) Không Thiên lệch Hậu nghiệm"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Mặc định <strong>BẬT</strong>. Trước khi vào Tick 1 của bất kỳ Run mới nào, nhân vật trả lời 2 câu cam kết đầu ca (cách tiếp cận phần mềm/hỏi CSKH &amp; nguyên tắc chi tiêu) tại <strong>Tick 0</strong>.
                                                                </div>
                                                                <div>
                                                                    • Giúp tab <strong>Kiểm toán Khoa học → Mục 2 (Nói–Làm)</strong> luôn có đủ cam kết đầu ca đối chiếu với hành động thật trên WebApp/CSKH/Kinh tế — tránh thiên lệch <em>biện minh sau sự việc</em>.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            valuePropName="checked"
                                            extra="Mặc định BẬT tích lũy cùng G1 (Bản sắc 3 lớp & Bản đồ Tri thức), G2 (Trí nhớ 3D & Phản tư) và G3 (8 dạng méo mó & Nói–Làm) cho mọi Run đơn lẻ và Lô thí nghiệm mới."
                                        >
                                            <Switch checkedChildren="Đang bật (Mặc định)" unCheckedChildren="Tắt" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={24}>
                                        <Form.Item
                                            name="enable_sociological_debrief"
                                            label={
                                                <span>
                                                    Bật Phỏng vấn Cuối ca &amp; Thu thập Lỗ hổng Tri thức/Phần mềm (Sociological Debrief)
                                                    <FieldHelpPopover
                                                        title="Đo lường Xã hội học & Triangulation Hậu nghiệm"
                                                        content={
                                                            <Space direction="vertical" size={6}>
                                                                <div>
                                                                    Mặc định <strong>BẬT</strong>. Cuối mỗi ca Run mới, các nhân sự BQL trả lời bảng hỏi xã hội học ngắn gọn (không phụ thuộc bộ đáp án quiz cứng):
                                                                </div>
                                                                <div>
                                                                    • <strong>UMUX-Lite (0–100)</strong> &amp; <strong>SEQ (1–7)</strong>: Mức độ hữu ích &amp; dễ sử dụng phần mềm QLTN.<br />
                                                                    • <strong>Workload Subset</strong> &amp; <strong>DeLone &amp; McLean CSKH Quality</strong>: Nỗ lực/áp lực &amp; chất lượng hỗ trợ từ EvidenceAtlas.<br />
                                                                    • <strong>Critical Incident Technique (CIT ≤ 3 sự cố/nhân sự)</strong>: Tự động đối chiếu hậu kiểm với log thực tế (Behavioral Triangulation) để xuất backlog Thiếu Tri thức CSKH, Lỗi UX Phần mềm &amp; Tắc nghẽn Quy trình.
                                                                </div>
                                                            </Space>
                                                        }
                                                    />
                                                </span>
                                            }
                                            valuePropName="checked"
                                            extra="Khuyên BẬT để thu thập mức độ hài lòng (UMUX-Lite, SEQ, Workload) và danh sách sự cố CIT đã đối chứng log QLTN/CSKH."
                                        >
                                            <Switch checkedChildren="Đang bật (Mặc định)" unCheckedChildren="Tắt" />
                                        </Form.Item>
                                    </Col>
                                    <Col xs={24} md={24}>
                                        <Collapse
                                            size="small"
                                            style={{ marginBottom: 16 }}
                                            items={[
                                                {
                                                    key: "advanced-competency-quiz",
                                                    label: "Cấu hình Đánh giá Nâng cao (Tùy chọn: Pre/Post Quiz & Rubric Phân hệ)",
                                                    children: (
                                                        <Row gutter={12}>
                                                            <Col xs={24} md={24}>
                                                                <Form.Item
                                                                    name="enable_competency_prepost_quiz"
                                                                    label={
                                                                        <span>
                                                                            Bật khảo sát Tri thức Pre/Post Quiz (Marx-Cummings c)
                                                                            <FieldHelpPopover
                                                                                title="Cơ chế Khảo sát Tri thức Pre/Post Quiz"
                                                                                content={
                                                                                    <Space direction="vertical" size={6}>
                                                                                        <div>
                                                                                            Tùy chọn mở rộng khi cần đo tiến bộ theo bộ câu hỏi mẫu cố định. Khi bật, hệ thống chèn <strong>2 bài trắc nghiệm</strong> vào Run mới cho nhóm BQL dùng phần mềm (<code>software_access_enabled</code>):
                                                                                        </div>
                                                                                        <div>
                                                                                            <strong>1. Pre-Test (Tick 0):</strong> Đo kiến thức nền trước khi tác nhân bắt đầu thao tác QLTN.
                                                                                        </div>
                                                                                        <div>
                                                                                            <strong>2. Post-Test (Sau Tick cuối):</strong> Chế độ <em>Open-Notes Retrieval</em> — tác nhân được phép tra cứu trí nhớ &amp; ghi chú <code>notes/</code> đã tích lũy sau khi dùng QLTN và hỏi CSKH EvidenceAtlas.
                                                                                        </div>
                                                                                        <div>
                                                                                            <strong>Mã trả lời:</strong> <code>OPT_A..OPT_D</code> hoặc <code>CHUA_BIET</code> (đo độ trung thực nhận thức, tránh đoán bừa) để tính chỉ số tiến bộ chuẩn hóa <strong>Marx-Cummings c</strong> ở tab <em>Đánh giá Năng lực</em>.
                                                                                        </div>
                                                                                    </Space>
                                                                                }
                                                                            />
                                                                        </span>
                                                                    }
                                                                    valuePropName="checked"
                                                                    extra="Mặc định TẮT vì có thể bộ tri thức nạp vào chưa hoàn chỉnh. Chỉ bật khi bạn muốn đo lường theo bộ câu hỏi đáp án cố định bên dưới."
                                                                >
                                                                    <Switch checkedChildren="Bật Pre/Post" unCheckedChildren="Tắt" />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={24} md={24}>
                                                                <Form.Item
                                                                    name="competency_rubric_json"
                                                                    label={
                                                                        <span>
                                                                            Rubric phân hệ &amp; bộ câu hỏi tùy biến (&lt;= 64KB)
                                                                            <FieldHelpPopover
                                                                                title="Cách cấu hình Rubric Phân hệ & Bộ câu hỏi"
                                                                                content={
                                                                                    <Space direction="vertical" size={6}>
                                                                                        <div>
                                                                                            Dùng để tùy biến <strong>quy chuẩn đánh giá từng vai trò BQL</strong> (<code>roles</code>) và <strong>ngân hàng câu hỏi Pre/Post Quiz</strong> (<code>quiz_questions</code>) cho dự án mới ngoài MulberryLane.
                                                                                        </div>
                                                                                        <div>
                                                                                            <strong>Nếu để trống:</strong> Hệ thống tự nạp chuẩn mặc định MulberryLane (bao gồm cả <code>BQL_ACCOUNTANT</code> và fallback <code>BQL_STAFF</code>) từ Backend.
                                                                                        </div>
                                                                                        <div>
                                                                                            <strong>Cấu hình trực quan &amp; Import/Export:</strong> Cho phép thêm/sửa vai trò và câu hỏi bằng bảng biểu trực quan đồng bộ 2 chiều với mã nguồn JSON hoặc Import/Export tệp <code>.json</code>.
                                                                                        </div>
                                                                                    </Space>
                                                                                }
                                                                            />
                                                                        </span>
                                                                    }
                                                                    extra="Để trống để dùng chuẩn mặc định MulberryLane (đọc trực tiếp từ Backend). Bấm 'Tùy chỉnh từ chuẩn MulberryLane', 'Tạo Rubric trống' hoặc 'Import JSON' để thiết lập cho dự án khác."
                                                                >
                                                                    <RubricJsonEditor
                                                                        projectSlug={selectedProject?.slug}
                                                                        suggestedRoles={suggestedRoles}
                                                                    />
                                                                </Form.Item>
                                                            </Col>
                                                        </Row>
                                                    ),
                                                },
                                                {
                                                    key: "humanity_mechanics",
                                                    label: "Cấu hình Khoa học Đặc tính Con người (Tầng 1 · Wave H3)",
                                                    children: (
                                                        <Row gutter={[16, 8]}>
                                                            <Col xs={24} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "population_prior_preset"]}
                                                                    label="Phân phối tâm lý–hành vi dân số"
                                                                >
                                                                    <Select
                                                                        options={[
                                                                            { value: "balanced_human", label: "Balanced Human (Cân bằng chuẩn)" },
                                                                            { value: "high_trust_cooperative", label: "High Trust Cooperative (Hợp tác cao)" },
                                                                            { value: "pragmatic_cautious", label: "Pragmatic Cautious (Thực dụng thận trọng)" },
                                                                            { value: "custom", label: "Tùy chỉnh" },
                                                                        ]}
                                                                    />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "work_friction_stress_scale"]}
                                                                    label="Hệ số Stress ma sát công việc (0..2.5)"
                                                                >
                                                                    <InputNumber min={0} max={2.5} step={0.1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "emotional_contagion_scale"]}
                                                                    label="Hệ số Lây lan cảm xúc (0..2.5)"
                                                                >
                                                                    <InputNumber min={0} max={2.5} step={0.1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "recovery_rate_scale"]}
                                                                    label="Tốc độ hồi phục stress/mệt mỏi (0.2..2.5)"
                                                                >
                                                                    <InputNumber min={0.2} max={2.5} step={0.1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "broken_promise_expiry_ticks"]}
                                                                    label="Số tick quá hạn lời hứa (1..12)"
                                                                >
                                                                    <InputNumber min={1} max={12} step={1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "broken_promise_trust_penalty"]}
                                                                    label="Phạt tin cậy khi thất hứa (0..0.5)"
                                                                >
                                                                    <InputNumber min={0} max={0.5} step={0.02} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "rumor_drift_min_hop"]}
                                                                    label="Hop tối thiểu tam sao thất bản (1..5)"
                                                                >
                                                                    <InputNumber min={1} max={5} step={1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "rumor_drift_intensity"]}
                                                                    label="Cường độ tam sao thất bản (0..2.0)"
                                                                >
                                                                    <InputNumber min={0} max={2.0} step={0.1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "mundane_chat_affinity"]}
                                                                    label="Tần suất trò chuyện đời thường (0..2.0)"
                                                                >
                                                                    <InputNumber min={0} max={2.0} step={0.1} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "fractal_hot_stress_threshold"]}
                                                                    label="Ngưỡng stress thu gọn 120s Fractal (0.4..0.95)"
                                                                >
                                                                    <InputNumber min={0.4} max={0.95} step={0.02} style={{ width: "100%" }} />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "enable_iss_l2"]}
                                                                    label="Bật Tâm thế Ngày (ISS L2)"
                                                                    valuePropName="checked"
                                                                >
                                                                    <Switch />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "enable_reflection"]}
                                                                    label="Bật Suy ngẫm Phân tầng (Reflection)"
                                                                    valuePropName="checked"
                                                                >
                                                                    <Switch />
                                                                </Form.Item>
                                                            </Col>
                                                            <Col xs={12} md={8}>
                                                                <Form.Item
                                                                    name={["humanity_mechanics_config", "enable_epistemic_map"]}
                                                                    label="Bật Bản đồ Tri thức (Epistemic Map)"
                                                                    valuePropName="checked"
                                                                >
                                                                    <Switch />
                                                                </Form.Item>
                                                            </Col>
                                                        </Row>
                                                    ),
                                                },
                                            ]}
                                        />
                                    </Col>
                                </Row>
                                <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>
                                    Lưu cấu hình vào Database
                                </Button>
                            </Form>
                        </Card>

                        <Card
                            size="small"
                            title={
                                <Space size={8}>
                                    <ExperimentOutlined style={{ color: "#1d4ed8" }} />
                                    <span>
                                        Thiết kế Nhiều Bộ Dashboard Nghiên cứu (Wave H3.5 · {researchDashboards.length})
                                    </span>
                                </Space>
                            }
                            extra={
                                <Button
                                    type="primary"
                                    ghost
                                    size="small"
                                    icon={<PlusOutlined />}
                                    onClick={() => {
                                        setEditingRd(null);
                                        setRdEditorOpen(true);
                                    }}
                                >
                                    Tạo Bộ Dashboard mới
                                </Button>
                            }
                        >
                            <Space direction="vertical" size="small" style={{ width: "100%" }}>
                                <Text type="secondary" style={{ fontSize: 12 }}>
                                    Mỗi Bộ Dashboard có tập đối tượng chọn riêng (đích danh persona, nhóm BQL/Cư dân, vai trò hoặc phòng ban) và tự động thu hoạch báo cáo sau khi Run kết thúc ở chế độ 0-Byte Read-Only.
                                </Text>
                                <Row gutter={[10, 10]}>
                                    {researchDashboards.map((rd) => (
                                        <Col xs={24} md={12} key={rd.id}>
                                            <Card
                                                size="small"
                                                title={rd.name}
                                                extra={
                                                    <Space size={4}>
                                                        <Button
                                                            size="small"
                                                            onClick={() => {
                                                                setEditingRd(rd);
                                                                setRdEditorOpen(true);
                                                            }}
                                                        >
                                                            Chỉnh sửa
                                                        </Button>
                                                        <Popconfirm
                                                            title="Xóa Bộ Dashboard này?"
                                                            onConfirm={async () => {
                                                                await urbanSimApi.deleteResearchDashboard(
                                                                    selectedProject.id,
                                                                    rd.id
                                                                );
                                                                void loadProjectDetails(selectedProject.id);
                                                            }}
                                                        >
                                                            <Button size="small" danger icon={<DeleteOutlined />} />
                                                        </Popconfirm>
                                                    </Space>
                                                }
                                            >
                                                <Space wrap size={4}>
                                                    <Tag color={(rd.matched_count ?? 0) > 0 ? "blue" : "warning"}>
                                                        Khớp {rd.matched_count ?? 0} đối tượng
                                                    </Tag>
                                                    <Tag>{rd.questions.length} câu hỏi</Tag>
                                                    <Tag color={rd.auto_run_post_simulation ? "green" : "default"}>
                                                        {rd.auto_run_post_simulation ? "Tự chạy cuối Run" : "Chạy thủ công"}
                                                    </Tag>
                                                </Space>
                                                {rd.matched_preview_names && rd.matched_preview_names.length > 0 && (
                                                    <div style={{ marginTop: 6, fontSize: 11, color: "#475569" }}>
                                                        Đối tượng: {rd.matched_preview_names.join(", ")}
                                                    </div>
                                                )}
                                            </Card>
                                        </Col>
                                    ))}
                                </Row>
                            </Space>
                        </Card>

                        <ResearchDashboardEditorModal
                            open={rdEditorOpen}
                            projectId={selectedProject.id}
                            initialDashboard={editingRd}
                            personas={personas.map((p) => ({
                                agent_id: p.agent_id,
                                full_name: p.full_name,
                                role_code: p.role_code,
                                role_title: p.role_title,
                                department: p.department,
                                group_type: p.group_type,
                                software_access_enabled: p.software_access_enabled,
                            }))}
                            onClose={() => setRdEditorOpen(false)}
                            onSaved={() => void loadProjectDetails(selectedProject.id)}
                        />

                        <div ref={mapSectionRef}>
                            <UrbanZoneMap
                                projectId={selectedProject.id}
                                hasZoneMapImage={selectedProject.has_zone_map_image}
                                hasDigitalMap={hasDigitalMap}
                                digitalMap={digitalMapMeta}
                                staticZones={zones}
                                checkpoints={checkpoints}
                                placedAssets={placedAssets}
                                vehicles={vehicles}
                                staticPersonas={personas}
                                editableMap
                                onMapUpdated={() => void reloadDigitalMap(selectedProject.id)}
                                onAssetsChanged={() => void reloadPhysicalAssets(selectedProject.id)}
                            />
                        </div>

                        <Card size="small" title={`Lịch sử các lần chạy (${runs.length})`}>
                            <Table
                                rowKey="id"
                                columns={runColumns}
                                dataSource={runs}
                                pagination={{ pageSize: 6 }}
                                scroll={{ x: "max-content" }}
                                locale={{ emptyText: "Chưa có lần chạy nào. Hãy bấm Bắt đầu Run mới." }}
                            />
                        </Card>
                    </>
                )}
            </Space>

            <Modal
                title="Tạo dự án mô phỏng khu đô thị mới"
                open={createModalOpen}
                width={isMobile ? "96vw" : 760}
                onCancel={() => setCreateModalOpen(false)}
                onOk={() => createForm.submit()}
                okText="Tạo dự án"
                cancelText="Hủy"
            >
                <Form
                    form={createForm}
                    layout="vertical"
                    initialValues={{
                        web_app_preset: "generic_web_app",
                        domain_pack_key: "urban_residential_ops_v1",
                        default_portal_url: "",
                        seed_mulberrylane_template: false,
                        enable_sociological_debrief: true,
                        enable_pre_shift_intention_survey: true,
                        enable_dual_model_behavior: true,
                    }}
                    onValuesChange={(changed) => {
                        if (changed.web_app_preset === "demego_qltn_pilot") {
                            createForm.setFieldsValue({
                                default_portal_url: "https://mulberrylane.sandbox.demego.vn",
                                seed_mulberrylane_template: true,
                            });
                        } else if (changed.web_app_preset === "no_web_app") {
                            createForm.setFieldsValue({
                                default_portal_url: "",
                            });
                        }
                    }}
                    onFinish={handleCreateProject}
                >
                    <Form.Item
                        name="slug"
                        label="Mã định danh (slug)"
                        rules={[{ required: true, message: "Nhập slug không dấu (vd: phong-kham-noi-khu)" }]}
                        extra="Dùng làm mã định danh duy nhất trên URL và thư mục lưu trữ (chỉ gồm chữ thường, số, dấu gạch ngang)."
                    >
                        <Input placeholder="vd: du-an-nghien-cuu-01" />
                    </Form.Item>
                    <Form.Item
                        name="name"
                        label="Tên dự án"
                        rules={[{ required: true, message: "Nhập tên dự án" }]}
                        extra="Tên đầy đủ dễ nhận biết khi chuyển đổi giữa nhiều dự án mô phỏng."
                    >
                        <Input placeholder="vd: Mô phỏng Vận hành Hệ thống CRM / Phòng khám" />
                    </Form.Item>
                    <Form.Item
                        name="web_app_preset"
                        label="Chế độ Ứng dụng Web (Preset)"
                        extra="Tự chọn loại ứng dụng web tác nhân sẽ tương tác, hoặc tắt hoàn toàn trình duyệt."
                    >
                        <Select
                            options={[
                                { value: "generic_web_app", label: "Web App Tổng quát (Tự cấu hình URL & Auth bất kỳ)" },
                                { value: "no_web_app", label: "Không dùng Web App (Chỉ mô phỏng xã hội & kênh API/giao tiếp)" },
                                { value: "demego_qltn_pilot", label: "Thí điểm Demego QLTN (MulberryLane Pilot)" },
                            ]}
                        />
                    </Form.Item>
                    <Form.Item
                        name="domain_pack_key"
                        label="Gói Nghiệp vụ & Thư viện Vật thể (Business Domain Pack)"
                        extra="Nạp sẵn thư viện công cụ cầm tay, hạ tầng hàng đợi và đội phương tiện đặc thù của ngành vào dự án mới."
                    >
                        <Select
                            allowClear
                            placeholder="Không nạp gói vật thể mặc định"
                            options={
                                domainPacks.length > 0
                                    ? domainPacks.map((dp) => ({
                                          value: dp.pack_key,
                                          label: `${dp.name} (${dp.total_definitions} hạng mục)`,
                                      }))
                                    : [
                                          {
                                              value: "urban_residential_ops_v1",
                                              label: "Quản lý Vận hành Khu Đô thị & Chung cư (v1 · 36 hạng mục)",
                                          },
                                      ]
                            }
                        />
                    </Form.Item>
                    <Form.Item
                        name="description"
                        label={
                            <Space wrap size={6}>
                                <span>Bối cảnh &amp; Thực trạng Dự án (Scenario Brief)</span>
                                <Tag color="green" style={{ margin: 0 }}>Nạp vào Agent</Tag>
                                <Button
                                    size="small"
                                    loading={insertingTemplate}
                                    onClick={() => void handleInsertScenarioTemplate("create")}
                                >
                                    Chèn mẫu Thực trạng chi tiết
                                </Button>
                            </Space>
                        }
                        extra="Ghi rõ thực trạng bối cảnh, các nhóm vấn đề nổi cộm và đầu việc để Agent nhận thức chính xác."
                    >
                        <MarkdownRichTextEditor
                            minRows={4}
                            maxRows={10}
                            defaultMode="edit"
                            allowFullscreen={false}
                        />
                    </Form.Item>
                    <Form.Item noStyle shouldUpdate={(prev, cur) => prev.web_app_preset !== cur.web_app_preset}>
                        {({ getFieldValue }) =>
                            getFieldValue("web_app_preset") === "no_web_app" ? null : (
                                <Form.Item
                                    name="default_portal_url"
                                    label="URL Ứng dụng Web mặc định (không bắt buộc nếu cấu hình sau tại /connectors)"
                                    extra="Địa chỉ trang web đích mà các tác nhân có quyền phần mềm sẽ truy cập."
                                >
                                    <Input placeholder="vd: https://app.example.com" />
                                </Form.Item>
                            )
                        }
                    </Form.Item>
                    <Form.Item
                        name="enable_pre_shift_intention_survey"
                        label="Bật Khảo sát Ý định Đầu ca để đo Nói–Làm (Gate G3 · Say–Do)"
                        valuePropName="checked"
                        extra="Mặc định BẬT tích lũy cùng toàn bộ G1 + G2 + G3 + G4 để mọi Run mới đều có bảng đối chiếu Nói–Làm đầy đủ."
                    >
                        <Switch checkedChildren="Đang bật (Mặc định)" unCheckedChildren="Tắt" />
                    </Form.Item>
                    <Form.Item
                        name="enable_dual_model_behavior"
                        label="Bật tách tuyến CPU (Công cụ) ↔ GPU (Hành vi) (Gate G4 · INV-H06)"
                        valuePropName="checked"
                        extra="Mặc định BẬT để tách tuyến tâm lý/khảo sát sang GPU Hành vi (lùi an toàn về Mặc định nếu chưa trỏ endpoint riêng)."
                    >
                        <Switch checkedChildren="Đang bật (Mặc định)" unCheckedChildren="Tắt" />
                    </Form.Item>
                    <Form.Item
                        name="seed_mulberrylane_template"
                        label="Nạp kèm bộ Nhân sự & Bản đồ mẫu (Thí điểm MulberryLane)"
                        valuePropName="checked"
                        extra="Tùy chọn tiện ích: bật nếu muốn sinh nhanh 22 nhân sự & 9 khu vực mẫu để thử nghiệm ngay."
                    >
                        <Switch />
                    </Form.Item>
                </Form>
            </Modal>
        </div>
    );
}
