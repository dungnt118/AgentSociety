import {
    ArrowLeftOutlined,
    CheckCircleOutlined,
    DeleteOutlined,
    EditOutlined,
    LockOutlined,
    PlusOutlined,
    SearchOutlined,
    ThunderboltOutlined,
    UserSwitchOutlined,
    WarningOutlined,
} from "@ant-design/icons";
import {
    Alert,
    Button,
    Card,
    Checkbox,
    Col,
    Drawer,
    Form,
    Grid,
    Input,
    InputNumber,
    Modal,
    Popconfirm,
    Row,
    Segmented,
    Select,
    Slider,
    Space,
    Spin,
    Switch,
    Table,
    Tabs,
    Tag,
    Typography,
    message,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import React, { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
    PopulationPriorPresetKey,
    PersonaProfileTraits,
    PersonaPsychConfig,
    PersonaSocialHouseholdConfig,
    PersonIdentitySpec,
    urbanSimApi,
    UrbanSimPersona,
    UrbanSimProjectSummary,
    UrbanSimSkillOption,
    UrbanSimZone,
} from "../../services/urbanSimApi";
import { PersonaGroundingModal } from "./components/PersonaGroundingModal";
import { PersonaIdentityEditorTab } from "./components/PersonaIdentityEditorTab";

function createDefaultIdentitySpec(fullName = "", roleTitle = "", homeZone = ""): PersonIdentitySpec {
    return {
        schema_version: 1,
        l0: {
            core_traits: ["Thực tế", "Cẩn trọng trong công việc"],
            decision_biases: ["Ưu tiên cách xử lý quen thuộc"],
            big_five_anchor: {
                openness: 0.5,
                conscientiousness: 0.6,
                extraversion: 0.5,
                agreeableness: 0.55,
                neuroticism: 0.45,
            },
        },
        l1: {
            life_texture: fullName
                ? `${fullName} (${roleTitle || "Thành viên"}) sinh hoạt và làm việc quanh khu vực ${homeZone || "trung tâm"}.`
                : "",
            quirks: [],
            contradictions: [
                {
                    stated: "Muốn xử lý công việc nhanh gọn và tự chủ.",
                    actual_tendency: "Gặp giao diện lạ hoặc rắc rối quá 2 lần sẽ chững lại và đi hỏi hỗ trợ.",
                    trigger: "Gặp lỗi màn hình hoặc quy trình chưa từng thao tác",
                },
            ],
            friction_thresholds: {
                max_web_retries_before_help: 2,
                stress_abandon_threshold: 0.72,
                refusal_propensity: 0.45,
                fatigue_disruption_threshold: 0.75,
            },
            grounding_mode: "exploratory_enriched",
            calibration_label: "UNVERIFIED_EXPLORATORY",
            consent_id: null,
            anonymized: false,
        },
        l2: {
            day_index: 1,
            sim_date: "",
            currently: "Bắt đầu ngày mới theo nhịp sinh hoạt và công việc quen thuộc.",
            daily_outlook: "Giải quyết tốt việc phát sinh trong ngày.",
            active_concerns: [],
            recent_impressions: {},
            evidence_step_refs: [],
        },
        initial_epistemic_seed: {
            spatial_zones: homeZone ? { [homeZone]: { status: "mastered", confidence: 0.95 } } : {},
            web_routes: {},
            procedures: {},
        },
    };
}

function defaultSocialHouseholdConfig(agentId?: number, homeZone?: string): PersonaSocialHouseholdConfig {
    return {
        household_id: agentId ? `HH-${homeZone || "LOBBY"}-${agentId}` : "",
        household_role: "HEAD",
        dependents: [],
        wallet: {
            balance_vnd: 15000000,
            credit_limit_vnd: 5000000,
            monthly_income_vnd: 20000000,
            daily_expense_vnd: 250000,
        },
        relationships: [],
    };
}

const BIG_FIVE_META = [
    { key: "openness", label: "Cởi mở (Openness)" },
    { key: "conscientiousness", label: "Tận tâm (Conscientiousness)" },
    { key: "extraversion", label: "Hướng ngoại (Extraversion)" },
    { key: "agreeableness", label: "Hòa nhã (Agreeableness)" },
    { key: "neuroticism", label: "Nhạy cảm / Lo âu (Neuroticism)" },
] as const;

const CAPABILITY_META = [
    { key: "digital_literacy", label: "Kỹ năng số (Digital)" },
    { key: "reading_literacy", label: "Đọc hiểu văn bản" },
    { key: "language_proficiency", label: "Diễn đạt ngôn ngữ" },
    { key: "trust_in_bql", label: "Tin cậy BQL" },
    { key: "risk_perception", label: "Nhận thức rủi ro" },
] as const;

const INFO_CHANNEL_OPTS = [
    { value: "loa_phuong", label: "Loa khu đô thị" },
    { value: "bang_tin", label: "Bảng tin sảnh / thang máy" },
    { value: "nhom_chat_toa", label: "Nhóm chat tòa nhà" },
    { value: "app_cu_dan", label: "Ứng dụng cư dân" },
    { value: "bao_chi", label: "Báo chí / Mạng XH" },
    { value: "truyen_mieng", label: "Truyền miệng hàng xóm" },
];

function defaultPsychConfig(): PersonaPsychConfig {
    return {
        big_five: {
            openness: 0.5,
            conscientiousness: 0.55,
            extraversion: 0.5,
            agreeableness: 0.55,
            neuroticism: 0.45,
        },
        capabilities: {
            digital_literacy: 0.6,
            reading_literacy: 0.65,
            language_proficiency: 0.7,
            trust_in_bql: 0.55,
            risk_perception: 0.5,
        },
        info_channels: ["nhom_chat_toa", "bang_tin"],
        provenance: {},
        calibration_label: "UNVERIFIED_EXPLORATORY",
    };
}

const { Title, Text } = Typography;
const { TextArea } = Input;

const LEGACY_WEB_SKILL_ID = "env:DemegoWebPortalEnv@bql-qltn-ops-vn";
const CANONICAL_WEB_SKILL_ID = "env:WebAppBrowserEnv@web-app-closed-loop-ops";
const WEB_APP_SKILL_IDS = new Set([LEGACY_WEB_SKILL_ID, CANONICAL_WEB_SKILL_ID]);

const PERSONALITY_TAG_SUGGESTIONS = [
    "Cẩn thận",
    "Nhiệt tình",
    "Nghiêm túc",
    "Khó tính",
    "Chu đáo",
    "Kỹ tính",
    "Nhanh nhẹn",
    "Ưa sạch sẽ",
    "Hay giao lưu",
    "Thích thể thao",
];

const PERSONA_ICON_PRESETS = [
    "👔", "📋", "🛎️", "🛡️", "👮", "👷", "🔧", "🧮",
    "🧹", "🧑‍💼", "🧑", "👨", "👩", "🏃", "🚴", "🐕", "🧑‍🚒", "👨‍⚕️", "🦺", "🚒", "🚑",
];

function resolveDefaultPersonaIconFE(roleCode = "", groupType = "BQL", fullName = ""): string {
    const rc = roleCode.toUpperCase();
    const low = fullName.toLowerCase();
    if (groupType === "EMERGENCY_STANDBY") {
        if (rc.includes("DOCTOR") || rc.includes("PARAMEDIC") || rc.includes("MED")) return "👨‍⚕️";
        if (rc.includes("FIRE")) return "🧑‍🚒";
        if (rc.includes("POLICE")) return "👮";
        return "🦺";
    }
    if (groupType === "RESIDENT") {
        if (low.includes("bà ") || low.includes("chị ") || low.includes("cô ")) return "👩";
        if (low.includes("ông ") || low.includes("anh ") || low.includes("chú ")) return "👨";
        return "🧑";
    }
    const map: Record<string, string> = {
        BQL_DIRECTOR: "👔",
        BQL_ASSISTANT: "📋",
        BQL_RECEPTIONIST: "🛎️",
        SEC_LEAD: "🛡️",
        SEC_STAFF: "👮",
        ENG_LEAD: "👷",
        ENG_STAFF: "🔧",
        BQL_ACCOUNTANT: "🧮",
    };
    if (map[rc]) return map[rc];
    if (rc.includes("SEC")) return "👮";
    if (rc.includes("ENG") || rc.includes("TECH")) return "🔧";
    if (rc.includes("ACCOUNT")) return "🧮";
    return "🧑‍💼";
}

interface PersonaFormValues {
    agent_id?: number;
    full_name: string;
    role_code: string;
    role_title: string;
    department: string;
    group_type: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY";
    activation_mode?: "always_active" | "standby_reserve" | string;
    bound_event_templates_text?: string;
    assigned_vehicle_key?: string | null;
    software_access_enabled: boolean;
    is_pilot_member: boolean;
    is_active: boolean;
    home_zone: string;
    avatar_icon?: string;
    portal_url?: string;
    login_username?: string;
    login_password?: string;
    clear_password?: boolean;
    domain_knowledge_prompt: string;
    initial_tasks_text: string;
    default_activated_skill_ids?: string[];
    disabled_skill_ids?: string[];
    trait_age?: number | null;
    trait_gender?: string;
    trait_occupation?: string;
    trait_personality_tags?: string[];
    trait_communication_style?: string;
    trait_daily_routine?: string;
    trait_background_story?: string;
}

export default function PersonaMatrixPage() {
    const { projectId = "" } = useParams();
    const navigate = useNavigate();
    const screens = Grid.useBreakpoint();
    const isMobile = screens.md === false;

    const [loading, setLoading] = useState(true);
    const [project, setProject] = useState<UrbanSimProjectSummary | null>(null);
    const [personas, setPersonas] = useState<UrbanSimPersona[]>([]);
    const [zones, setZones] = useState<UrbanSimZone[]>([]);
    const [availableSkills, setAvailableSkills] = useState<UrbanSimSkillOption[]>([]);
    const [groupFilter, setGroupFilter] = useState<"ALL" | "BQL" | "RESIDENT" | "EMERGENCY_STANDBY">("ALL");
    const [searchText, setSearchText] = useState("");
    const [drawerOpen, setDrawerOpen] = useState(false);
    const [editing, setEditing] = useState<UrbanSimPersona | null>(null);
    const [saving, setSaving] = useState(false);
    const [syncingAccounting, setSyncingAccounting] = useState(false);
    const [sampleModalOpen, setSampleModalOpen] = useState(false);
    const [sampleSeed, setSampleSeed] = useState<number>(42);
    const [sampleOverwriteManual, setSampleOverwriteManual] = useState(false);
    const [samplingPsych, setSamplingPsych] = useState(false);
    const [priorModalOpen, setPriorModalOpen] = useState(false);
    const [priorPreset, setPriorPreset] = useState<PopulationPriorPresetKey>("balanced_human");
    const [priorSeed, setPriorSeed] = useState<number>(42);
    const [priorRespectPinned, setPriorRespectPinned] = useState(true);
    const [applyingPrior, setApplyingPrior] = useState(false);
    const [drawerPsych, setDrawerPsych] = useState<PersonaPsychConfig>(defaultPsychConfig());
    const [psychTouched, setPsychTouched] = useState(false);
    const [drawerHousehold, setDrawerHousehold] = useState<PersonaSocialHouseholdConfig>(defaultSocialHouseholdConfig());
    const [householdTouched, setHouseholdTouched] = useState(false);
    const [drawerIdentity, setDrawerIdentity] = useState<PersonIdentitySpec>(createDefaultIdentitySpec());
    const [identityTouched, setIdentityTouched] = useState(false);
    const [groundingModalOpen, setGroundingModalOpen] = useState(false);
    const [form] = Form.useForm<PersonaFormValues>();

    const reloadData = useCallback(async () => {
        if (!projectId) return;
        const [proj, perList, zoneRes, skillList] = await Promise.all([
            urbanSimApi.getProject(projectId),
            urbanSimApi.listPersonas(projectId),
            urbanSimApi.listZones(projectId),
            urbanSimApi.listAvailableSkills().catch(() => []),
        ]);
        setProject(proj);
        setPersonas(perList);
        setZones(zoneRes.items || []);
        setAvailableSkills(skillList);
    }, [projectId]);

    useEffect(() => {
        let active = true;
        async function initLoad() {
            try {
                await reloadData();
            } catch (err) {
                if (active) {
                    message.error(err instanceof Error ? err.message : "Không tải được danh sách Nhân sự & Cư dân");
                }
            } finally {
                if (active) setLoading(false);
            }
        }
        void initLoad();
        return () => {
            active = false;
        };
    }, [reloadData]);

    const openEditDrawer = (persona: UrbanSimPersona | null) => {
        setEditing(persona);
        setPsychTouched(false);
        setHouseholdTouched(false);
        setIdentityTouched(false);
        if (persona) {
            const defId = createDefaultIdentitySpec(persona.full_name, persona.role_title, persona.home_zone);
            setDrawerIdentity(persona.identity_spec ? { ...defId, ...persona.identity_spec } : defId);
            const defHh = defaultSocialHouseholdConfig(persona.agent_id, persona.home_zone);
            const curHh = persona.social_household;
            setDrawerHousehold(
                curHh
                    ? {
                          ...defHh,
                          ...curHh,
                          wallet: { ...defHh.wallet, ...(curHh.wallet || {}) },
                          dependents: [...(curHh.dependents || [])],
                          relationships: [...(curHh.relationships || [])],
                      }
                    : defHh
            );
            setDrawerPsych(
                persona.persona_psych
                    ? {
                          ...defaultPsychConfig(),
                          ...persona.persona_psych,
                          big_five: { ...defaultPsychConfig().big_five, ...persona.persona_psych.big_five },
                          capabilities: { ...defaultPsychConfig().capabilities, ...persona.persona_psych.capabilities },
                          provenance: { ...(persona.persona_psych.provenance || {}) },
                      }
                    : defaultPsychConfig()
            );
            const traits = persona.profile_traits || {};
            const defaultActivated =
                persona.default_activated_skill_ids ??
                (persona.group_type === "BQL" && persona.software_access_enabled
                    ? [CANONICAL_WEB_SKILL_ID]
                    : ["env:UrbanCommAndIncidentEnv@urban-resident-vn"]);
            form.setFieldsValue({
                agent_id: persona.agent_id,
                full_name: persona.full_name,
                role_code: persona.role_code,
                role_title: persona.role_title,
                department: persona.department,
                group_type: persona.group_type,
                activation_mode: persona.activation_mode || (persona.group_type === "EMERGENCY_STANDBY" ? "standby_reserve" : "always_active"),
                bound_event_templates_text: (persona.bound_event_templates || []).join(", "),
                assigned_vehicle_key: persona.assigned_vehicle_key || "",
                software_access_enabled: persona.software_access_enabled,
                is_pilot_member: persona.is_pilot_member,
                is_active: persona.is_active,
                home_zone: persona.home_zone,
                avatar_icon:
                    persona.avatar_icon ||
                    resolveDefaultPersonaIconFE(persona.role_code, persona.group_type, persona.full_name),
                portal_url: persona.portal_url || "",
                login_username: persona.login_username || "",
                login_password: "",
                clear_password: false,
                domain_knowledge_prompt: persona.domain_knowledge_prompt,
                initial_tasks_text: (persona.initial_tasks || []).join("\n"),
                default_activated_skill_ids: defaultActivated,
                disabled_skill_ids: persona.disabled_skill_ids || [],
                trait_age: traits.age ?? null,
                trait_gender: traits.gender || undefined,
                trait_occupation: traits.occupation || "",
                trait_personality_tags: traits.personality_tags || [],
                trait_communication_style: traits.communication_style || "",
                trait_daily_routine: traits.daily_routine || "",
                trait_background_story: traits.background_story || "",
            });
        } else {
            setDrawerPsych(defaultPsychConfig());
            setDrawerHousehold(defaultSocialHouseholdConfig(undefined, zones[0]?.zone_key));
            setDrawerIdentity(createDefaultIdentitySpec("", "Nhân sự BQL", zones[0]?.zone_key || ""));
            form.setFieldsValue({
                full_name: "",
                role_code: "BQL_STAFF",
                role_title: "Nhân sự BQL",
                department: "Ban Quản lý",
                group_type: "BQL",
                software_access_enabled: true,
                is_pilot_member: false,
                is_active: true,
                home_zone: zones[0]?.zone_key || "",
                avatar_icon: "🧑‍💼",
                portal_url: project?.default_portal_url || "",
                login_username: "",
                login_password: "",
                clear_password: false,
                domain_knowledge_prompt: "",
                initial_tasks_text: "",
                default_activated_skill_ids: [CANONICAL_WEB_SKILL_ID],
                disabled_skill_ids: [],
                trait_age: null,
                trait_gender: undefined,
                trait_occupation: "",
                trait_personality_tags: [],
                trait_communication_style: "",
                trait_daily_routine: "",
                trait_background_story: "",
            });
        }
        setDrawerOpen(true);
    };

    const handleSubmit = async (values: PersonaFormValues) => {
        if (!projectId) return;
        setSaving(true);
        const tasks = (values.initial_tasks_text || "")
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean);
        const swEnabled = values.group_type === "RESIDENT" ? false : Boolean(values.software_access_enabled);
        const activatedSkills = (values.default_activated_skill_ids || []).filter(
            (sid) => swEnabled || !WEB_APP_SKILL_IDS.has(sid)
        );
        const disabledSkills = (values.disabled_skill_ids || []).filter(
            (sid) => !activatedSkills.includes(sid)
        );
        const profileTraits: PersonaProfileTraits = {};
        if (typeof values.trait_age === "number" && Number.isFinite(values.trait_age)) {
            profileTraits.age = values.trait_age;
        }
        if (values.trait_gender && values.trait_gender.trim()) {
            profileTraits.gender = values.trait_gender.trim();
        }
        if (values.trait_occupation && values.trait_occupation.trim()) {
            profileTraits.occupation = values.trait_occupation.trim();
        }
        if (values.trait_personality_tags && values.trait_personality_tags.length > 0) {
            profileTraits.personality_tags = values.trait_personality_tags;
        }
        if (values.trait_communication_style && values.trait_communication_style.trim()) {
            profileTraits.communication_style = values.trait_communication_style.trim();
        }
        if (values.trait_daily_routine && values.trait_daily_routine.trim()) {
            profileTraits.daily_routine = values.trait_daily_routine.trim();
        }
        if (values.trait_background_story && values.trait_background_story.trim()) {
            profileTraits.background_story = values.trait_background_story.trim();
        }

        const payload: Record<string, unknown> = {
            full_name: values.full_name,
            role_code: values.role_code,
            role_title: values.role_title,
            department: values.department,
            group_type: values.group_type,
            activation_mode:
                values.activation_mode ||
                (values.group_type === "EMERGENCY_STANDBY" ? "standby_reserve" : "always_active"),
            bound_event_templates: (values.bound_event_templates_text || "")
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean),
            assigned_vehicle_key: (values.assigned_vehicle_key || "").trim() || null,
            software_access_enabled: swEnabled,
            is_pilot_member: values.is_pilot_member,
            is_active: values.is_active,
            home_zone: values.home_zone,
            avatar_icon: (values.avatar_icon || "").trim() || undefined,
            portal_url: (values.portal_url ?? "").trim(),
            login_username: (values.login_username ?? "").trim(),
            domain_knowledge_prompt: values.domain_knowledge_prompt,
            initial_tasks: tasks,
            default_activated_skill_ids: activatedSkills,
            disabled_skill_ids: disabledSkills,
            profile_traits: Object.keys(profileTraits).length > 0 ? profileTraits : {},
        };
        if (psychTouched || editing?.persona_psych) {
            payload.persona_psych = drawerPsych;
        }
        if (householdTouched || editing?.social_household) {
            payload.social_household = drawerHousehold;
        }
        if (identityTouched || editing?.identity_spec) {
            payload.identity_spec = drawerIdentity;
        }
        if (values.clear_password) {
            payload.clear_password = true;
        } else if (values.login_password && values.login_password.trim()) {
            payload.login_password = values.login_password.trim();
        }
        if (!editing && values.agent_id) {
            payload.agent_id = values.agent_id;
        }

        try {
            if (editing) {
                await urbanSimApi.updatePersona(projectId, editing.id, payload);
                message.success(`Đã cập nhật "${values.full_name}".`);
            } else {
                await urbanSimApi.createPersona(projectId, payload);
                message.success(`Đã thêm Persona "${values.full_name}".`);
            }
            setDrawerOpen(false);
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Lưu Persona thất bại");
        } finally {
            setSaving(false);
        }
    };

    const handleQuickToggle = async (persona: UrbanSimPersona, field: "is_active" | "is_pilot_member", val: boolean) => {
        try {
            await urbanSimApi.updatePersona(projectId, persona.id, { [field]: val });
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Cập nhật nhanh thất bại");
        }
    };

    const handleDelete = async (personaId: string) => {
        try {
            await urbanSimApi.deletePersona(projectId, personaId);
            await reloadData();
            message.success("Đã xóa Persona.");
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Xóa Persona thất bại");
        }
    };

    const handleSamplePsych = async () => {
        if (!projectId) return;
        setSamplingPsych(true);
        try {
            const res = await urbanSimApi.samplePersonasPsych(projectId, {
                seed: Number.isFinite(sampleSeed) ? sampleSeed : 42,
                overwrite_manual: sampleOverwriteManual,
            });
            message.success(
                `Đã sinh tâm lý theo seed ${res.seed} cho ${res.sampled_count} Persona (hash: ${res.population_hash.slice(0, 10)}…).`
            );
            setSampleModalOpen(false);
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Sinh tâm lý thất bại");
        } finally {
            setSamplingPsych(false);
        }
    };

    const handleApplyPopulationPrior = async () => {
        if (!projectId) return;
        setApplyingPrior(true);
        try {
            const res = await urbanSimApi.applyPopulationPrior(projectId, {
                preset: priorPreset,
                seed: Number.isFinite(priorSeed) ? priorSeed : 42,
                respect_pinned: priorRespectPinned,
                also_save_project_prior: true,
            });
            message.success(
                `Đã áp phân phối "${res.preset}" (seed ${res.seed}) cho ${res.updated_count} nhân vật` +
                    (res.skipped_pinned_count > 0
                        ? ` · Giữ nguyên ${res.skipped_pinned_count} nhân vật khóa tay (Pinned).`
                        : ".")
            );
            setPriorModalOpen(false);
            await reloadData();
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Áp phân phối dân số thất bại");
        } finally {
            setApplyingPrior(false);
        }
    };

    const handleSyncAccountingPersona = async () => {
        if (!projectId) return;
        setSyncingAccounting(true);
        try {
            const res = await urbanSimApi.syncAccountingPersona(projectId);
            await reloadData();
            if (res.created) {
                message.success(`Đã bổ sung vai trò Kế toán Công nợ (#${res.persona.agent_id} ${res.persona.full_name}).`);
            } else {
                message.info(`Dự án đã có vai trò Kế toán Công nợ (#${res.persona.agent_id} ${res.persona.full_name}).`);
            }
        } catch (err) {
            message.error(err instanceof Error ? err.message : "Đồng bộ Kế toán Công nợ thất bại");
        } finally {
            setSyncingAccounting(false);
        }
    };

    const filtered = personas.filter((p) => {
        if (groupFilter !== "ALL" && p.group_type !== groupFilter) return false;
        if (!searchText.trim()) return true;
        const q = searchText.trim().toLowerCase();
        return (
            p.full_name.toLowerCase().includes(q) ||
            p.role_title.toLowerCase().includes(q) ||
            p.department.toLowerCase().includes(q) ||
            p.home_zone.toLowerCase().includes(q) ||
            String(p.agent_id) === q
        );
    });

    const columns: ColumnsType<UrbanSimPersona> = [
        {
            title: "ID",
            dataIndex: "agent_id",
            key: "agent_id",
            width: 78,
            render: (id: number, p: UrbanSimPersona) => (
                <Space size={4}>
                    <span style={{ fontSize: 16 }}>
                        {p.avatar_icon || resolveDefaultPersonaIconFE(p.role_code, p.group_type, p.full_name)}
                    </span>
                    <Text strong>#{id}</Text>
                </Space>
            ),
        },
        {
            title: "Họ tên & Chức danh",
            key: "identity",
            render: (_, p) => (
                <Space direction="vertical" size={0}>
                    <Text strong>{p.full_name}</Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                        {p.role_title} · {p.department}
                    </Text>
                </Space>
            ),
        },
        {
            title: "Nhóm & Khu vực",
            key: "group",
            render: (_, p) => {
                const traits = p.profile_traits || {};
                const customSkillCount = (p.default_activated_skill_ids || []).length;
                const webRoutes = p.identity_spec?.initial_epistemic_seed?.web_routes || {};
                const masteredRoutesCount = Object.values(webRoutes).filter(
                    (entry) => entry?.status === "mastered" || entry?.status === "learned"
                ).length;
                return (
                    <Space direction="vertical" size={2}>
                        <Space wrap size={4}>
                            <Tag
                                color={
                                    p.group_type === "EMERGENCY_STANDBY"
                                        ? "red"
                                        : p.group_type === "BQL"
                                          ? "blue"
                                          : "purple"
                                }
                            >
                                {p.group_type === "EMERGENCY_STANDBY"
                                    ? "🚨 Lực lượng Dự phòng"
                                    : p.group_type === "BQL"
                                      ? "Ban Quản lý (BQL)"
                                      : "Cư dân Chủ hộ"}
                            </Tag>
                            <Tag color={p.identity_spec ? "green" : "default"} style={{ fontSize: 11, marginInlineEnd: 0 }}>
                                {p.identity_spec ? "3 Lớp L0–L2" : "Cơ bản"}
                            </Tag>
                            {p.group_type === "BQL" && p.identity_spec && (
                                <Tag
                                    color={masteredRoutesCount > 0 ? "geekblue" : "gold"}
                                    style={{ fontSize: 11, marginInlineEnd: 0 }}
                                >
                                    {masteredRoutesCount > 0 ? "Kỳ cựu" : "Người mới"}
                                </Tag>
                            )}
                        </Space>
                        <Text type="secondary" style={{ fontSize: 11 }}>
                            Khu vực: {p.home_zone}
                        </Text>
                        <Space wrap size={4}>
                            {customSkillCount > 0 && (
                                <Tag color="cyan" icon={<ThunderboltOutlined />} style={{ fontSize: 11, marginInlineEnd: 0 }}>
                                    {customSkillCount} kỹ năng
                                </Tag>
                            )}
                            {(traits.personality_tags || []).slice(0, 2).map((tag) => (
                                <Tag key={tag} style={{ fontSize: 11, marginInlineEnd: 0 }}>
                                    {tag}
                                </Tag>
                            ))}
                        </Space>
                    </Space>
                );
            },
        },
        {
            title: "Ứng dụng Web & Tài khoản",
            key: "portal",
            render: (_, p) => {
                if (project?.web_app_profile?.enabled === false) {
                    return <Tag color="default">Tắt Web App (no_web_app)</Tag>;
                }
                if (!p.software_access_enabled || p.group_type === "RESIDENT") {
                    return (
                        <Tag icon={<LockOutlined />} color="default">
                            Không dùng phần mềm (Chỉ giao tiếp trực tiếp)
                        </Tag>
                    );
                }
                return (
                    <Space direction="vertical" size={2}>
                        <Text style={{ fontSize: 12 }}>
                            URL: {p.portal_url || project?.default_portal_url}
                        </Text>
                        {p.account_configured ? (
                            <Tag color="green" icon={<CheckCircleOutlined />}>
                                {p.login_username} · MK: {p.password_masked || "••••••"}
                            </Tag>
                        ) : (
                            <Tag color="warning" icon={<WarningOutlined />}>
                                {p.login_username ? `Thiếu MK (${p.login_username})` : "Chưa cấu hình tài khoản"}
                            </Tag>
                        )}
                    </Space>
                );
            },
        },
        {
            title: "Pilot / Bật",
            key: "flags",
            render: (_, p) => (
                <Space>
                    <Switch
                        size="small"
                        checked={p.is_pilot_member}
                        checkedChildren="Pilot"
                        unCheckedChildren="Full"
                        onChange={(val) => void handleQuickToggle(p, "is_pilot_member", val)}
                    />
                    <Switch
                        size="small"
                        checked={p.is_active}
                        checkedChildren="Bật"
                        unCheckedChildren="Tắt"
                        onChange={(val) => void handleQuickToggle(p, "is_active", val)}
                    />
                </Space>
            ),
        },
        {
            title: "Thao tác",
            key: "actions",
            render: (_, p) => (
                <Space>
                    <Button size="small" icon={<EditOutlined />} onClick={() => openEditDrawer(p)}>
                        Sửa
                    </Button>
                    <Popconfirm title={`Xóa Persona #${p.agent_id}?`} onConfirm={() => void handleDelete(p.id)}>
                        <Button size="small" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                </Space>
            ),
        },
    ];

    if (loading) {
        return (
            <div style={{ padding: 48, textAlign: "center" }}>
                <Spin size="large" />
                <div style={{ marginTop: 12 }}><Text type="secondary">Đang tải danh sách Persona...</Text></div>
            </div>
        );
    }

    const bqlCount = personas.filter((p) => p.group_type === "BQL").length;
    const resCount = personas.filter((p) => p.group_type === "RESIDENT").length;
    const standbyCount = personas.filter((p) => p.group_type === "EMERGENCY_STANDBY").length;
    const hasAccountantPersona = personas.some((p) => p.role_code === "BQL_ACCOUNTANT");

    return (
        <div style={{ padding: "16px", maxWidth: 1380, margin: "0 auto" }}>
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between">
                        <Col xs={24} md={16}>
                            <Space wrap>
                                <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/urban-sim")}>
                                    Trung tâm Mô phỏng
                                </Button>
                                <Title level={4} style={{ margin: 0 }}>
                                    Ma trận Nhân sự & Cư dân ({personas.length} Persona)
                                </Title>
                            </Space>
                            <div style={{ marginTop: 4 }}>
                                <Text type="secondary">
                                    Dự án: {project?.name} · {bqlCount} Ban Quản lý (kiến thức phần mềm ban đầu = 0) + {resCount} Cư dân Chủ hộ
                                </Text>
                            </div>
                        </Col>
                        <Col xs={24} md={8} style={{ display: "flex", justifyContent: "flex-end" }}>
                            <Space wrap>
                                <Button icon={<UserSwitchOutlined />} onClick={() => setGroundingModalOpen(true)}>
                                    Làm giàu Nhân cách / Nạp Phỏng vấn
                                </Button>
                                <Button icon={<ThunderboltOutlined />} onClick={() => setSampleModalOpen(true)}>
                                    Sinh tâm lý theo Seed
                                </Button>
                                <Button icon={<UserSwitchOutlined />} onClick={() => setPriorModalOpen(true)}>
                                    Áp Phân phối Dân số (Seed)
                                </Button>
                                <Button type="primary" icon={<PlusOutlined />} onClick={() => openEditDrawer(null)}>
                                    Thêm Persona
                                </Button>
                            </Space>
                        </Col>
                    </Row>
                </Card>

                <Alert
                    type="info"
                    showIcon
                    message="Nguyên tắc bảo mật mật khẩu & Phân quyền"
                    description="Mật khẩu đăng nhập của từng nhân sự được mã hóa bằng Fernet AES trước khi lưu SQLite và luôn hiển thị dạng ẩn (••••••). Nhóm ngoài quyền (RESIDENT) bị khóa kỹ năng Web App ở cả Prompt lẫn tầng Tool ACL."
                />

                {!hasAccountantPersona &&
                    (project?.web_app_profile?.preset_key === "demego_qltn_pilot" ||
                        project?.slug === "mulberrylane") && (
                    <Alert
                        type="warning"
                        showIcon
                        message="Chưa có vai trò Kế toán Công nợ & Phí dịch vụ (BQL_ACCOUNTANT)"
                        description="Dự án khu đô thị nên có nhân sự Kế toán Công nợ để kiểm thử hóa đơn phí quản lý, thanh toán & đối soát sổ quỹ (vẫn bảo toàn an toàn không bấm khóa sổ/xóa chứng từ)."
                        action={
                            <Button
                                type="primary"
                                size="small"
                                icon={<PlusOutlined />}
                                loading={syncingAccounting}
                                onClick={() => void handleSyncAccountingPersona()}
                            >
                                Bổ sung Kế toán Công nợ (BQL_ACCOUNTANT)
                            </Button>
                        }
                    />
                )}

                <Card size="small">
                    <Row gutter={[12, 12]} align="middle" justify="space-between" style={{ marginBottom: 12 }}>
                        <Col xs={24} md={16}>
                            <Segmented
                                data-testid="persona-group-filter"
                                value={groupFilter}
                                onChange={(val) => setGroupFilter(val as "ALL" | "BQL" | "RESIDENT" | "EMERGENCY_STANDBY")}
                                options={[
                                    { label: `Tất cả (${personas.length})`, value: "ALL" },
                                    { label: `BQL (${bqlCount})`, value: "BQL" },
                                    { label: `Cư dân (${resCount})`, value: "RESIDENT" },
                                    { label: `🚨 Dự phòng (${standbyCount})`, value: "EMERGENCY_STANDBY" },
                                ]}
                            />
                        </Col>
                        <Col xs={24} md={8}>
                            <Input
                                prefix={<SearchOutlined />}
                                placeholder="Tìm theo tên, chức danh, khu vực..."
                                value={searchText}
                                onChange={(e) => setSearchText(e.target.value)}
                                allowClear
                            />
                        </Col>
                    </Row>

                    <Table
                        rowKey="id"
                        columns={columns}
                        dataSource={filtered}
                        pagination={{ pageSize: 25 }}
                        scroll={{ x: "max-content" }}
                    />
                </Card>
            </Space>

            <Drawer
                title={editing ? `Cấu hình Persona #${editing.agent_id}: ${editing.full_name}` : "Thêm Persona mới"}
                placement="right"
                styles={{ wrapper: { width: isMobile ? "100%" : 560 } }}
                open={drawerOpen}
                onClose={() => setDrawerOpen(false)}
                extra={
                    <Space>
                        <Button onClick={() => setDrawerOpen(false)}>Đóng</Button>
                        <Button type="primary" loading={saving} onClick={() => form.submit()}>
                            Lưu thay đổi
                        </Button>
                    </Space>
                }
            >
                <Form form={form} layout="vertical" onFinish={handleSubmit}>
                    <Tabs
                        defaultActiveKey="profile"
                        items={[
                            {
                                key: "profile",
                                label: "Hồ sơ & Kỹ năng",
                                children: (
                                    <>
                    {!editing && (
                        <Form.Item name="agent_id" label="Mã Agent ID (để trống tự tăng)">
                            <InputNumber min={1} style={{ width: "100%" }} />
                        </Form.Item>
                    )}
                    <Row gutter={12}>
                        <Col xs={24} sm={12}>
                            <Form.Item name="full_name" label="Họ và tên" rules={[{ required: true }]}>
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="role_title" label="Chức danh" rules={[{ required: true }]}>
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="group_type" label="Nhóm vai trò">
                                <Select
                                    options={[
                                        { value: "BQL", label: "Ban Quản lý / Điều hành (Dùng Web App + Cổng hỗ trợ)" },
                                        { value: "RESIDENT", label: "Cư dân Chủ hộ (Chỉ giao tiếp Lễ tân)" },
                                        { value: "EMERGENCY_STANDBY", label: "🚨 Lực lượng Ứng cứu Dự phòng (114 / 115 / Cứu hộ)" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="activation_mode" label="Chế độ kích hoạt">
                                <Select
                                    options={[
                                        { value: "always_active", label: "Hoạt động thường xuyên (always_active)" },
                                        { value: "standby_reserve", label: "⏳ Dự phòng ngủ đông ($0 token khi bình thường)" },
                                    ]}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="bound_event_templates_text" label="Sự kiện kích hoạt (phân tách dấu phẩy)">
                                <Input placeholder="vd: gas_explosion, medical_emergency" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="assigned_vehicle_key" label="Mã phương tiện đi kèm">
                                <Input placeholder="vd: VEH-FIRE-114" />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="home_zone" label="Khu vực mặc định">
                                <Select
                                    placeholder="Chọn khu vực từ Sơ đồ Khu đô thị"
                                    options={zones.map((z) => ({ value: z.zone_key, label: `${z.name} (${z.zone_key})` }))}
                                />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="role_code" label="Mã vai trò">
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24} sm={12}>
                            <Form.Item name="department" label="Phòng ban / Tòa">
                                <Input />
                            </Form.Item>
                        </Col>
                        <Col xs={24}>
                            <Form.Item name="avatar_icon" label="Icon đại diện trên Bản đồ Số (thay cho badge số)">
                                <Input style={{ width: 120 }} placeholder="vd: 👮" />
                            </Form.Item>
                            <Space wrap size={4} style={{ marginTop: -8, marginBottom: 12 }}>
                                {PERSONA_ICON_PRESETS.map((ic) => (
                                    <Button
                                        key={ic}
                                        size="small"
                                        onClick={() => form.setFieldValue("avatar_icon", ic)}
                                    >
                                        {ic}
                                    </Button>
                                ))}
                            </Space>
                        </Col>
                    </Row>

                    <Form.Item noStyle shouldUpdate={(prev, cur) => prev.group_type !== cur.group_type}>
                        {({ getFieldValue }) => {
                            const grp = getFieldValue("group_type");
                            if (grp === "RESIDENT") {
                                return (
                                    <Alert
                                        type="info"
                                        showIcon
                                        style={{ marginBottom: 12 }}
                                        message="Cư dân không đăng nhập phần mềm BQL — chỉ gửi sự vụ tới Lễ tân."
                                    />
                                );
                            }
                            return (
                                <Card size="small" title="Tài khoản đăng nhập Web App (nếu có)" style={{ marginBottom: 12 }}>
                                    <Form.Item name="software_access_enabled" label="Cho phép truy cập Web App" valuePropName="checked">
                                        <Switch />
                                    </Form.Item>
                                    <Form.Item name="portal_url" label="URL Web App riêng (để trống dùng WebAppProfile dự án)">
                                        <Input placeholder="https://app.example.com" />
                                    </Form.Item>
                                    <Form.Item name="login_username" label="Tên đăng nhập / Email">
                                        <Input autoComplete="off" placeholder="vd: operator@example.com" />
                                    </Form.Item>
                                    <Form.Item
                                        name="login_password"
                                        label="Mật khẩu (để trống nếu giữ nguyên mật khẩu cũ)"
                                    >
                                        <Input.Password
                                            autoComplete="new-password"
                                            placeholder={
                                                editing?.has_password
                                                    ? `${editing.password_masked || "••••••"} (đã lưu)`
                                                    : "Nhập mật khẩu"
                                            }
                                        />
                                    </Form.Item>
                                    {editing?.has_password && (
                                        <Form.Item name="clear_password" valuePropName="checked" style={{ marginBottom: 0 }}>
                                            <Checkbox>Xóa mật khẩu đã lưu khỏi Database</Checkbox>
                                        </Form.Item>
                                    )}
                                </Card>
                            );
                        }}
                    </Form.Item>

                    <Row gutter={12}>
                        <Col span={12}>
                            <Form.Item name="is_pilot_member" label="Thuộc nhóm Pilot (9 tác nhân)" valuePropName="checked">
                                <Switch />
                            </Form.Item>
                        </Col>
                        <Col span={12}>
                            <Form.Item name="is_active" label="Kích hoạt khi chạy" valuePropName="checked">
                                <Switch />
                            </Form.Item>
                        </Col>
                    </Row>

                    <Card
                        size="small"
                        title={
                            <Space>
                                <ThunderboltOutlined />
                                <span>Kỹ năng Agent từ Kho /skills</span>
                            </Space>
                        }
                        extra={
                            <Button type="link" size="small" onClick={() => navigate("/skills")}>
                                Mở Kho Kỹ năng (/skills)
                            </Button>
                        }
                        style={{ marginBottom: 12 }}
                    >
                        <Form.Item noStyle shouldUpdate={(prev, cur) => prev.group_type !== cur.group_type || prev.software_access_enabled !== cur.software_access_enabled}>
                            {({ getFieldValue }) => {
                                const isSwAllowed = getFieldValue("group_type") !== "RESIDENT" && Boolean(getFieldValue("software_access_enabled"));
                                const skillOpts = availableSkills.map((sk) => {
                                    const requiresSw = sk.requires_software_access || WEB_APP_SKILL_IDS.has(sk.skill_id);
                                    const legacySuffix =
                                        sk.skill_id === LEGACY_WEB_SKILL_ID
                                            ? " (v2 legacy — tự nâng cấp sang WebAppBrowserEnv)"
                                            : "";
                                    return {
                                        value: sk.skill_id,
                                        label: `${sk.name} [${sk.source_label}]${legacySuffix}${requiresSw && !isSwAllowed ? " (Khóa — cần quyền Web App)" : ""}`,
                                        disabled: requiresSw && !isSwAllowed,
                                    };
                                });
                                return (
                                    <>
                                        <Form.Item
                                            name="default_activated_skill_ids"
                                            label="Kỹ năng kích hoạt mặc định cho nhân vật"
                                            extra="Các kỹ năng (SKILL.md) đã chọn sẽ được nạp thẳng vào Agent khi chạy mô phỏng."
                                        >
                                            <Select
                                                mode="multiple"
                                                allowClear
                                                showSearch
                                                optionFilterProp="label"
                                                placeholder="Chọn kỹ năng từ /skills hoặc kỹ năng vai trò"
                                                options={skillOpts}
                                            />
                                        </Form.Item>
                                        <Form.Item
                                            name="disabled_skill_ids"
                                            label="Kỹ năng tắt (không dùng)"
                                            style={{ marginBottom: 0 }}
                                        >
                                            <Select
                                                mode="multiple"
                                                allowClear
                                                showSearch
                                                optionFilterProp="label"
                                                placeholder="Chọn kỹ năng cần tắt với nhân vật này (nếu có)"
                                                options={availableSkills.map((sk) => ({
                                                    value: sk.skill_id,
                                                    label: `${sk.name} [${sk.source_label}]`,
                                                }))}
                                            />
                                        </Form.Item>
                                    </>
                                );
                            }}
                        </Form.Item>
                    </Card>

                    <Card size="small" title="Đặc tính cá nhân & Thói quen (Profile Traits)" style={{ marginBottom: 12 }}>
                        <Row gutter={12}>
                            <Col xs={12} sm={8}>
                                <Form.Item name="trait_age" label="Tuổi">
                                    <InputNumber min={6} max={100} style={{ width: "100%" }} placeholder="vd: 34" />
                                </Form.Item>
                            </Col>
                            <Col xs={12} sm={8}>
                                <Form.Item name="trait_gender" label="Giới tính">
                                    <Select
                                        allowClear
                                        placeholder="Chọn"
                                        options={[
                                            { value: "Nam", label: "Nam" },
                                            { value: "Nữ", label: "Nữ" },
                                            { value: "Khác", label: "Khác" },
                                        ]}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={8}>
                                <Form.Item name="trait_occupation" label="Nghề nghiệp">
                                    <Input placeholder="vd: Kỹ sư phần mềm" />
                                </Form.Item>
                            </Col>
                            <Col xs={24}>
                                <Form.Item name="trait_personality_tags" label="Thẻ tính cách (chọn hoặc tự nhập)">
                                    <Select
                                        mode="tags"
                                        allowClear
                                        placeholder="vd: Cẩn thận, Khó tính, Thích thể thao..."
                                        options={PERSONALITY_TAG_SUGGESTIONS.map((t) => ({ value: t, label: t }))}
                                    />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="trait_communication_style" label="Phong cách giao tiếp">
                                    <Input placeholder="vd: Thẳng thắn, đòi hỏi xử lý nhanh" />
                                </Form.Item>
                            </Col>
                            <Col xs={24} sm={12}>
                                <Form.Item name="trait_daily_routine" label="Thói quen theo khung giờ">
                                    <Input placeholder="vd: Sáng 07:00 chạy bộ, Tối 19:00 bơi/BBQ" />
                                </Form.Item>
                            </Col>
                            <Col xs={24}>
                                <Form.Item name="trait_background_story" label="Hoàn cảnh / Tiểu sử chi tiết" style={{ marginBottom: 0 }}>
                                    <TextArea rows={2} placeholder="Mô tả bối cảnh sống, gia đình, mối quan tâm nổi bật của nhân vật..." />
                                </Form.Item>
                            </Col>
                        </Row>
                    </Card>

                    <Form.Item name="domain_knowledge_prompt" label="Kiến thức nghiệp vụ chuyên môn (KHÔNG chứa hướng dẫn phần mềm)">
                        <TextArea rows={4} />
                    </Form.Item>

                    <Form.Item name="initial_tasks_text" label="Các nhiệm vụ / tình huống khởi đầu (mỗi dòng 1 ý)">
                        <TextArea rows={4} />
                    </Form.Item>
                                    </>
                                ),
                            },
                            {
                                key: "psych",
                                label: "Tâm lý & Năng lực",
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        <Alert
                                            type="warning"
                                            showIcon
                                            message="Khám phá kịch bản — chưa hiệu chỉnh dữ liệu thật"
                                            description="Trường được bạn chỉnh tay sẽ gắn nhãn MANUAL và được giữ nguyên khi chạy 'Sinh tâm lý theo Seed' (trừ khi bật tùy chọn ghi đè)."
                                        />
                                        <Card size="small" title="Big Five (Nhân cách định lượng)">
                                            {BIG_FIVE_META.map((item) => {
                                                const val = drawerPsych.big_five[item.key];
                                                const prov = drawerPsych.provenance?.[`big_five.${item.key}`] || (psychTouched ? "MANUAL" : "SAMPLED");
                                                return (
                                                    <div key={item.key} style={{ marginBottom: 10 }}>
                                                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                                                            <Text>{item.label}</Text>
                                                            <Space size={6}>
                                                                <Tag color={prov === "MANUAL" ? "blue" : "purple"}>{prov}</Tag>
                                                                <Text strong>{val.toFixed(2)}</Text>
                                                            </Space>
                                                        </div>
                                                        <Slider
                                                            min={0}
                                                            max={1}
                                                            step={0.05}
                                                            value={val}
                                                            onChange={(v) => {
                                                                setPsychTouched(true);
                                                                setDrawerPsych((prev) => ({
                                                                    ...prev,
                                                                    big_five: { ...prev.big_five, [item.key]: Number(v) },
                                                                    provenance: { ...(prev.provenance || {}), [`big_five.${item.key}`]: "MANUAL" },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                );
                                            })}
                                        </Card>
                                        <Card size="small" title="Năng lực tiếp nhận thông tin & Niềm tin">
                                            {CAPABILITY_META.map((item) => {
                                                const val = drawerPsych.capabilities[item.key];
                                                const prov = drawerPsych.provenance?.[`capabilities.${item.key}`] || (psychTouched ? "MANUAL" : "SAMPLED");
                                                return (
                                                    <div key={item.key} style={{ marginBottom: 10 }}>
                                                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                                                            <Text>{item.label}</Text>
                                                            <Space size={6}>
                                                                <Tag color={prov === "MANUAL" ? "blue" : "purple"}>{prov}</Tag>
                                                                <Text strong>{val.toFixed(2)}</Text>
                                                            </Space>
                                                        </div>
                                                        <Slider
                                                            min={0}
                                                            max={1}
                                                            step={0.05}
                                                            value={val}
                                                            onChange={(v) => {
                                                                setPsychTouched(true);
                                                                setDrawerPsych((prev) => ({
                                                                    ...prev,
                                                                    capabilities: { ...prev.capabilities, [item.key]: Number(v) },
                                                                    provenance: { ...(prev.provenance || {}), [`capabilities.${item.key}`]: "MANUAL" },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                );
                                            })}
                                            <div style={{ marginTop: 8 }}>
                                                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                                                    <Text>Kênh tiếp nhận thông tin ưu tiên</Text>
                                                    <Tag color={(drawerPsych.provenance?.info_channels || "SAMPLED") === "MANUAL" ? "blue" : "purple"}>
                                                        {drawerPsych.provenance?.info_channels || "SAMPLED"}
                                                    </Tag>
                                                </div>
                                                <Select
                                                    mode="multiple"
                                                    style={{ width: "100%" }}
                                                    value={drawerPsych.info_channels}
                                                    options={INFO_CHANNEL_OPTS}
                                                    onChange={(vals) => {
                                                        setPsychTouched(true);
                                                        setDrawerPsych((prev) => ({
                                                            ...prev,
                                                            info_channels: vals,
                                                            provenance: { ...(prev.provenance || {}), info_channels: "MANUAL" },
                                                        }));
                                                    }}
                                                />
                                            </div>
                                        </Card>
                                    </Space>
                                ),
                            },
                            {
                                key: "household",
                                label: "Hộ & Quan hệ",
                                children: (
                                    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                                        <Card size="small" title="Hộ gia đình & Sơ tán đồng bộ">
                                            <Row gutter={12}>
                                                <Col xs={24} sm={12}>
                                                    <div style={{ marginBottom: 8 }}>
                                                        <Text>Mã Hộ gia đình</Text>
                                                        <Input
                                                            value={drawerHousehold.household_id || ""}
                                                            placeholder="vd: HH-TOWER_A-1"
                                                            onChange={(e) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({ ...prev, household_id: e.target.value }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                                <Col xs={24} sm={12}>
                                                    <div style={{ marginBottom: 8 }}>
                                                        <Text>Vai trò trong hộ</Text>
                                                        <Select
                                                            style={{ width: "100%" }}
                                                            value={drawerHousehold.household_role || "HEAD"}
                                                            options={[
                                                                { value: "HEAD", label: "Chủ hộ (HEAD)" },
                                                                { value: "MEMBER", label: "Thành viên (MEMBER)" },
                                                                { value: "DEPENDENT", label: "Phụ thuộc (DEPENDENT)" },
                                                            ]}
                                                            onChange={(val) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({ ...prev, household_role: val }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                            </Row>
                                            <div style={{ marginTop: 6 }}>
                                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                                                    <Text strong>Người phụ thuộc đi cùng ({(drawerHousehold.dependents || []).length})</Text>
                                                    <Button
                                                        size="small"
                                                        icon={<PlusOutlined />}
                                                        onClick={() => {
                                                            setHouseholdTouched(true);
                                                            setDrawerHousehold((prev) => ({
                                                                ...prev,
                                                                dependents: [...(prev.dependents || []), { name: "Thành viên nhỏ", relation: "child", age: 8 }],
                                                            }));
                                                        }}
                                                    >
                                                        Thêm
                                                    </Button>
                                                </div>
                                                {(drawerHousehold.dependents || []).map((dep, dIdx) => (
                                                    <Row gutter={8} key={dIdx} style={{ marginBottom: 6 }} align="middle">
                                                        <Col xs={10}>
                                                            <Input
                                                                size="small"
                                                                value={dep.name}
                                                                placeholder="Tên"
                                                                onChange={(e) => {
                                                                    setHouseholdTouched(true);
                                                                    const next = [...(drawerHousehold.dependents || [])];
                                                                    next[dIdx] = { ...dep, name: e.target.value };
                                                                    setDrawerHousehold((prev) => ({ ...prev, dependents: next }));
                                                                }}
                                                            />
                                                        </Col>
                                                        <Col xs={7}>
                                                            <Input
                                                                size="small"
                                                                value={dep.relation}
                                                                placeholder="Quan hệ"
                                                                onChange={(e) => {
                                                                    setHouseholdTouched(true);
                                                                    const next = [...(drawerHousehold.dependents || [])];
                                                                    next[dIdx] = { ...dep, relation: e.target.value };
                                                                    setDrawerHousehold((prev) => ({ ...prev, dependents: next }));
                                                                }}
                                                            />
                                                        </Col>
                                                        <Col xs={4}>
                                                            <InputNumber
                                                                size="small"
                                                                min={1}
                                                                max={100}
                                                                style={{ width: "100%" }}
                                                                value={dep.age ?? undefined}
                                                                onChange={(v) => {
                                                                    setHouseholdTouched(true);
                                                                    const next = [...(drawerHousehold.dependents || [])];
                                                                    next[dIdx] = { ...dep, age: typeof v === "number" ? v : null };
                                                                    setDrawerHousehold((prev) => ({ ...prev, dependents: next }));
                                                                }}
                                                            />
                                                        </Col>
                                                        <Col xs={3}>
                                                            <Button
                                                                size="small"
                                                                danger
                                                                icon={<DeleteOutlined />}
                                                                onClick={() => {
                                                                    setHouseholdTouched(true);
                                                                    const next = (drawerHousehold.dependents || []).filter((_, i) => i !== dIdx);
                                                                    setDrawerHousehold((prev) => ({ ...prev, dependents: next }));
                                                                }}
                                                            />
                                                        </Col>
                                                    </Row>
                                                ))}
                                            </div>
                                        </Card>

                                        <Card size="small" title="Ví tài chính tối thiểu (VND)">
                                            <Row gutter={12}>
                                                <Col xs={24} sm={12}>
                                                    <div style={{ marginBottom: 8 }}>
                                                        <Text>Số dư hiện tại</Text>
                                                        <InputNumber
                                                            style={{ width: "100%" }}
                                                            step={500000}
                                                            value={drawerHousehold.wallet?.balance_vnd ?? 15000000}
                                                            onChange={(v) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({
                                                                    ...prev,
                                                                    wallet: { ...(prev.wallet || {}), balance_vnd: typeof v === "number" ? v : 0 },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                                <Col xs={24} sm={12}>
                                                    <div style={{ marginBottom: 8 }}>
                                                        <Text>Hạn mức tín dụng tối đa</Text>
                                                        <InputNumber
                                                            style={{ width: "100%" }}
                                                            min={0}
                                                            step={500000}
                                                            value={drawerHousehold.wallet?.credit_limit_vnd ?? 5000000}
                                                            onChange={(v) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({
                                                                    ...prev,
                                                                    wallet: { ...(prev.wallet || {}), credit_limit_vnd: typeof v === "number" ? v : 0 },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                                <Col xs={24} sm={12}>
                                                    <div>
                                                        <Text>Thu nhập / tháng</Text>
                                                        <InputNumber
                                                            style={{ width: "100%" }}
                                                            min={0}
                                                            step={1000000}
                                                            value={drawerHousehold.wallet?.monthly_income_vnd ?? 20000000}
                                                            onChange={(v) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({
                                                                    ...prev,
                                                                    wallet: { ...(prev.wallet || {}), monthly_income_vnd: typeof v === "number" ? v : 0 },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                                <Col xs={24} sm={12}>
                                                    <div>
                                                        <Text>Chi tiêu cố định / ngày</Text>
                                                        <InputNumber
                                                            style={{ width: "100%" }}
                                                            min={0}
                                                            step={50000}
                                                            value={drawerHousehold.wallet?.daily_expense_vnd ?? 250000}
                                                            onChange={(v) => {
                                                                setHouseholdTouched(true);
                                                                setDrawerHousehold((prev) => ({
                                                                    ...prev,
                                                                    wallet: { ...(prev.wallet || {}), daily_expense_vnd: typeof v === "number" ? v : 0 },
                                                                }));
                                                            }}
                                                        />
                                                    </div>
                                                </Col>
                                            </Row>
                                        </Card>

                                        <Card
                                            size="small"
                                            title={`Quan hệ xã hội tường minh (${(drawerHousehold.relationships || []).length})`}
                                            extra={
                                                <Button
                                                    size="small"
                                                    icon={<PlusOutlined />}
                                                    onClick={() => {
                                                        const firstOther = personas.find((x) => x.agent_id !== editing?.agent_id);
                                                        if (!firstOther) return;
                                                        setHouseholdTouched(true);
                                                        setDrawerHousehold((prev) => ({
                                                            ...prev,
                                                            relationships: [
                                                                ...(prev.relationships || []),
                                                                { target_agent_id: firstOther.agent_id, relation: "neighbor", strength: 0.7 },
                                                            ],
                                                        }));
                                                    }}
                                                >
                                                    Thêm quan hệ
                                                </Button>
                                            }
                                        >
                                            {(drawerHousehold.relationships || []).map((rel, rIdx) => (
                                                <Row gutter={8} key={rIdx} style={{ marginBottom: 6 }} align="middle">
                                                    <Col xs={12}>
                                                        <Select
                                                            size="small"
                                                            style={{ width: "100%" }}
                                                            value={rel.target_agent_id}
                                                            options={personas
                                                                .filter((x) => x.agent_id !== editing?.agent_id)
                                                                .map((x) => ({ value: x.agent_id, label: `#${x.agent_id} ${x.full_name}` }))}
                                                            onChange={(val) => {
                                                                setHouseholdTouched(true);
                                                                const next = [...(drawerHousehold.relationships || [])];
                                                                next[rIdx] = { ...rel, target_agent_id: Number(val) };
                                                                setDrawerHousehold((prev) => ({ ...prev, relationships: next }));
                                                            }}
                                                        />
                                                    </Col>
                                                    <Col xs={8}>
                                                        <Select
                                                            size="small"
                                                            style={{ width: "100%" }}
                                                            value={rel.relation}
                                                            options={[
                                                                { value: "household", label: "Cùng hộ" },
                                                                { value: "neighbor", label: "Hàng xóm" },
                                                                { value: "friend", label: "Bạn bè" },
                                                                { value: "colleague", label: "Đồng nghiệp" },
                                                            ]}
                                                            onChange={(val) => {
                                                                setHouseholdTouched(true);
                                                                const next = [...(drawerHousehold.relationships || [])];
                                                                next[rIdx] = { ...rel, relation: val };
                                                                setDrawerHousehold((prev) => ({ ...prev, relationships: next }));
                                                            }}
                                                        />
                                                    </Col>
                                                    <Col xs={4}>
                                                        <Button
                                                            size="small"
                                                            danger
                                                            icon={<DeleteOutlined />}
                                                            onClick={() => {
                                                                setHouseholdTouched(true);
                                                                const next = (drawerHousehold.relationships || []).filter((_, i) => i !== rIdx);
                                                                setDrawerHousehold((prev) => ({ ...prev, relationships: next }));
                                                            }}
                                                        />
                                                    </Col>
                                                </Row>
                                            ))}
                                            {(drawerHousehold.relationships || []).length === 0 && (
                                                <Text type="secondary" style={{ fontSize: 12 }}>
                                                    Hệ thống sẽ tự động bổ sung quan hệ hàng xóm cùng tòa và đồng nghiệp BQL khi chạy mô phỏng.
                                                </Text>
                                            )}
                                        </Card>
                                    </Space>
                                ),
                            },
                            {
                                key: "identity_iss",
                                label: "Bản sắc 3 lớp & Ngưỡng hành vi",
                                children: (
                                    <PersonaIdentityEditorTab
                                        spec={drawerIdentity}
                                        homeZone={editing?.home_zone || form.getFieldValue("home_zone") || ""}
                                        groupType={editing?.group_type || form.getFieldValue("group_type") || "BQL"}
                                        onChange={(next) => {
                                            setIdentityTouched(true);
                                            setDrawerIdentity(next);
                                        }}
                                    />
                                ),
                            },
                        ]}
                    />
                </Form>
            </Drawer>

            <PersonaGroundingModal
                open={groundingModalOpen}
                projectId={projectId}
                personas={personas}
                onClose={() => setGroundingModalOpen(false)}
                onCompleted={reloadData}
            />

            <Modal
                title="Sinh tâm lý & năng lực theo Seed"
                open={sampleModalOpen}
                onCancel={() => setSampleModalOpen(false)}
                onOk={() => void handleSamplePsych()}
                confirmLoading={samplingPsych}
                okText="Thực hiện sinh ngẫu nhiên"
                cancelText="Hủy"
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Alert
                        type="info"
                        showIcon
                        message="Cùng Seed + cùng danh sách Persona sẽ tạo ra phân bố giống hệt nhau (100% tái lập)."
                    />
                    <div>
                        <Text strong>Seed mô phỏng:</Text>
                        <InputNumber
                            min={0}
                            max={2147483647}
                            value={sampleSeed}
                            onChange={(v) => setSampleSeed(typeof v === "number" ? v : 42)}
                            style={{ width: "100%", marginTop: 6 }}
                        />
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <div>
                            <Text strong>Giữ nguyên các trường chỉnh tay (MANUAL)</Text>
                            <div>
                                <Text type="secondary" style={{ fontSize: 12 }}>
                                    Tắt tùy chọn này nếu bạn muốn ghi đè lại cả các trường đã sửa tay.
                                </Text>
                            </div>
                        </div>
                        <Switch
                            checked={!sampleOverwriteManual}
                            onChange={(keepManual) => setSampleOverwriteManual(!keepManual)}
                        />
                    </div>
                </Space>
            </Modal>

            <Modal
                title="Áp Phân phối Dân số 5 Trục Kinh tế–Hành vi (Wave H3)"
                open={priorModalOpen}
                onCancel={() => setPriorModalOpen(false)}
                onOk={() => void handleApplyPopulationPrior()}
                confirmLoading={applyingPrior}
                okText="Áp phân phối theo Seed"
                cancelText="Hủy"
            >
                <Space direction="vertical" size="middle" style={{ width: "100%" }}>
                    <Alert
                        type="info"
                        showIcon
                        message="Gieo giá trị 5 trục tâm lý–hành vi cho toàn bộ nhân vật theo seed xác định, tôn trọng khóa tay Pinned."
                    />
                    <div>
                        <Text strong>Bộ phân phối quần thể:</Text>
                        <Select
                            value={priorPreset}
                            onChange={(v) => setPriorPreset(v)}
                            style={{ width: "100%", marginTop: 6 }}
                            options={[
                                { value: "balanced_human", label: "Dân số cân bằng chuẩn (Balanced Human)" },
                                { value: "high_trust_cooperative", label: "Cộng đồng hợp tác & tin cậy cao (High Trust)" },
                                { value: "pragmatic_cautious", label: "Cộng đồng thực dụng & thận trọng (Pragmatic)" },
                            ]}
                        />
                    </div>
                    <div>
                        <Text strong>Seed lấy mẫu:</Text>
                        <InputNumber
                            min={0}
                            max={2147483647}
                            value={priorSeed}
                            onChange={(v) => setPriorSeed(typeof v === "number" ? v : 42)}
                            style={{ width: "100%", marginTop: 6 }}
                        />
                    </div>
                    <Checkbox
                        checked={priorRespectPinned}
                        onChange={(e) => setPriorRespectPinned(e.target.checked)}
                    >
                        Giữ nguyên các nhân vật đã bật Khóa tay (Pinned)
                    </Checkbox>
                </Space>
            </Modal>
        </div>
    );
}
