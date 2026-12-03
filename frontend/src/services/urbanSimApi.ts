import { fetchCustom } from "../components/fetch";

const API_BASE = "/api/v1/urban-sim";

export interface UrbanSimRun {
    id: string;
    project_id: string;
    run_number: number;
    run_dir: string;
    status: string;
    pause_reason: string | null;
    pid: number | null;
    step_count: number;
    total_steps: number;
    active_agent_count: number;
    pilot_mode: boolean;
    router_type: string;
    execution_phase?: "PRE_QUIZ" | "SIMULATING" | "POST_DEBRIEF" | "POST_QUIZ" | "DONE" | string;
    current_sim_time?: string | null;
    total_tokens: number;
    total_cost_usd: number;
    error_message: string | null;
    experiment_batch_id?: string | null;
    variant_key?: string | null;
    run_seed?: number | null;
    reproducibility_label?: string | null;
    canonical_events_hash?: string | null;
    started_at: string | null;
    paused_at: string | null;
    ended_at: string | null;
    created_at: string;
    updated_at: string;
}

export interface UrbanSimProjectStats {
    total_personas: number;
    active_personas: number;
    pilot_personas: number;
    bql_count: number;
    resident_count: number;
    bql_credentials_configured: number;
    zones_count: number;
    checkpoints_count?: number;
    atlas_key_configured: boolean;
    atlas_verified_at: string | null;
}

export type WebAppPresetKey = "generic_web_app" | "demego_qltn_pilot" | "no_web_app";

export interface WebAppProfile {
    preset_key: WebAppPresetKey;
    enabled: boolean;
    app_name: string;
    default_url: string;
    allowed_hosts: string[];
    auth_strategy: "FORM_LOGIN" | "NONE" | "STORAGE_STATE";
    discovery_mode: "AUTO_FORM" | "CUSTOM_SELECTORS";
    login_path_markers: string[];
    username_selectors: string[];
    password_selectors: string[];
    submit_selectors: string[];
    overlay_dismiss_selectors: string[];
    guardrail_mode: "READ_ONLY" | "SAFE_WRITE" | "FULL_RBAC";
    record_prefix: string;
    blocked_keywords: string[];
    locale: string;
    hover_reset_xy?: [number, number] | null;
}

export interface UrbanSimProjectSummary {
    id: string;
    slug: string;
    name: string;
    description: string;
    default_portal_url: string;
    web_app_profile?: WebAppProfile;
    router_type: "react" | "codegen";
    num_steps: number;
    tick_seconds: number;
    start_time_iso: string;
    max_react_turns: number;
    max_cost_usd_per_run: number;
    pilot_mode: boolean;
    zone_map_image_rel: string | null;
    has_zone_map_image: boolean;
    has_digital_map?: boolean;
    map_prompt?: string;
    map_width?: number | null;
    map_height?: number | null;
    map_aspect_ratio?: number;
    map_image_version?: number;
    map_image_updated_at?: string | null;
    llm_config_id?: string | null;
    behavior_llm_config_id?: string | null;
    enable_dual_model_behavior?: boolean;
    behavioral_realism_mode?: "authentic" | "strict_qa";
    enable_sociological_debrief?: boolean;
    enable_pre_shift_intention_survey?: boolean;
    enable_competency_prepost_quiz?: boolean;
    competency_rubric_json?: string | null;
    map_width_m?: number;
    map_width_m_is_default?: boolean;
    adaptive_tick_enabled?: boolean;
    fractal_drainage_steps?: number;
    humanity_mechanics_config?: HumanityMechanicsConfig;
    sim_days?: number;
    enable_emergency_skills?: boolean;
    domain_pack_key?: string | null;
    enable_physical_assets?: boolean;
    blueprint_version?: number;
    stats: UrbanSimProjectStats;
    latest_run: UrbanSimRun | null;
    created_at: string;
    updated_at: string;
}

export interface PersonaProfileTraits {
    age?: number | null;
    gender?: string;
    occupation?: string;
    personality_tags?: string[];
    communication_style?: string;
    daily_routine?: string;
    background_story?: string;
}

export interface PersonaPsychConfig {
    schema_version?: number;
    big_five: {
        openness: number;
        conscientiousness: number;
        extraversion: number;
        agreeableness: number;
        neuroticism: number;
    };
    capabilities: {
        digital_literacy: number;
        reading_literacy: number;
        language_proficiency: number;
        trust_in_bql: number;
        risk_perception: number;
    };
    info_channels: string[];
    provenance?: Record<string, "MANUAL" | "SAMPLED">;
    sample_seed?: number | null;
    calibration_label?: string;
}

export interface PersonaSocialRelationship {
    target_agent_id: number;
    relation: string;
    strength?: number;
}

export interface PersonaDependentItem {
    name: string;
    relation: string;
    age?: number | null;
}

export interface PersonaWalletConfig {
    balance_vnd?: number;
    credit_limit_vnd?: number;
    monthly_income_vnd?: number;
    daily_expense_vnd?: number;
}

export interface PersonaSocialHouseholdConfig {
    household_id?: string;
    household_role?: "HEAD" | "MEMBER" | "DEPENDENT" | string;
    dependents?: PersonaDependentItem[];
    wallet?: PersonaWalletConfig;
    relationships?: PersonaSocialRelationship[];
}

export interface IdentityContradiction {
    stated: string;
    actual_tendency: string;
    trigger?: string;
}

export interface IdentityFrictionThresholds {
    max_web_retries_before_help: number;
    stress_abandon_threshold: number;
    refusal_propensity: number;
    fatigue_disruption_threshold: number;
}

export interface BehavioralEconomicsTraits {
    reciprocity: number;
    inequity_aversion: number;
    risk_tolerance: number;
    satisficing: number;
    present_bias: number;
    pinned?: boolean;
}

export interface TraitDistributionSpec {
    mean: number;
    std: number;
}

export interface PopulationTraitPrior {
    reciprocity: TraitDistributionSpec;
    inequity_aversion: TraitDistributionSpec;
    risk_tolerance: TraitDistributionSpec;
    satisficing: TraitDistributionSpec;
    present_bias: TraitDistributionSpec;
}

export type PopulationPriorPresetKey =
    | "balanced_human"
    | "high_trust_cooperative"
    | "pragmatic_cautious"
    | "custom";

export interface HumanityMechanicsConfig {
    work_friction_stress_scale: number;
    emotional_contagion_scale: number;
    recovery_rate_scale: number;
    broken_promise_expiry_ticks: number;
    broken_promise_trust_penalty: number;
    rumor_drift_min_hop: number;
    rumor_drift_intensity: number;
    mundane_chat_affinity: number;
    fractal_hot_stress_threshold: number;
    event_tick_seconds: number;
    night_tick_seconds: number;
    population_prior_preset: PopulationPriorPresetKey;
    population_prior: PopulationTraitPrior;
    enable_iss_l2: boolean;
    enable_reflection: boolean;
    enable_epistemic_map: boolean;
    enable_3d_retrieval: boolean;
    enable_contradiction_supersession: boolean;
}

export interface IdentityL0Innate {
    core_traits: string[];
    decision_biases: string[];
    big_five_anchor: Record<string, number>;
    behavioral_economics?: BehavioralEconomicsTraits;
}

export interface IdentityL1Learned {
    life_texture: string;
    quirks: string[];
    contradictions: IdentityContradiction[];
    friction_thresholds: IdentityFrictionThresholds;
    grounding_mode: "interview_import" | "survey_anchored" | "exploratory_enriched";
    calibration_label: string;
    consent_id?: string | null;
    anonymized?: boolean;
}

export interface IdentityL2State {
    day_index: number;
    sim_date: string;
    currently: string;
    daily_outlook: string;
    active_concerns: string[];
    recent_impressions: Record<string, string>;
    evidence_step_refs: number[];
    updated_at?: string;
}

export interface EpistemicKnowledgeEntry {
    key: string;
    label: string;
    status: "unknown" | "learned" | "mastered";
    confidence: number;
    source: string;
    learned_at_step?: number | null;
    updated_at?: string;
}

export interface EpistemicSeedMap {
    spatial_zones?: Record<string, Partial<EpistemicKnowledgeEntry>>;
    web_routes?: Record<string, Partial<EpistemicKnowledgeEntry>>;
    external_channels?: Record<string, Partial<EpistemicKnowledgeEntry>>;
    procedures?: Record<string, Partial<EpistemicKnowledgeEntry>>;
}

export interface PersonIdentitySpec {
    schema_version?: number;
    l0: IdentityL0Innate;
    l1: IdentityL1Learned;
    l2: IdentityL2State;
    initial_epistemic_seed?: EpistemicSeedMap | null;
}

export interface IdentityL2HistoryEntry {
    day_index: number;
    sim_date: string;
    prev_currently: string;
    currently: string;
    daily_outlook: string;
    active_concerns: string[];
    recent_impressions?: Record<string, string>;
    evidence_step_refs: number[];
    grounding_events_summary: string;
    hallucination_guard_passed: boolean;
    hallucinated_refs_removed?: unknown[];
    source: string;
    updated_at: string;
}

export interface EpistemicHistoryEvent {
    step: number;
    sim_time: string;
    category: string;
    key: string;
    label: string;
    from_status: string;
    to_status: string;
    source: string;
    summary_vi: string;
}

export interface EpistemicMapSnapshot {
    schema_version?: number;
    spatial_zones: Record<string, EpistemicKnowledgeEntry>;
    web_routes: Record<string, EpistemicKnowledgeEntry>;
    external_channels: Record<string, EpistemicKnowledgeEntry>;
    procedures: Record<string, EpistemicKnowledgeEntry>;
    history: EpistemicHistoryEvent[];
}

export interface RoutineDisruptionEntry {
    step: number;
    sim_time: string;
    disrupted: boolean;
    trigger: string;
    original_activity: string;
    suggested_activity: string;
    reason_vi: string;
}

export interface GroundingSampleInterview {
    id: string;
    title: string;
    suggested_role_hint: string;
    raw_text: string;
}

export interface GroundingEnrichResponse {
    success: boolean;
    mode: string;
    calibration_label: string;
    updated_count?: number;
    skipped_count?: number;
    personas?: UrbanSimPersona[];
    identity_spec?: PersonIdentitySpec;
    audit?: {
        mode: string;
        consent_id?: string;
        anonymized?: boolean;
        redaction_counts?: Record<string, number>;
        redacted_preview?: string;
        calibration_label?: string;
    };
    applied?: boolean;
    persona?: UrbanSimPersona | null;
}

export interface HumanityCharterComparisonItem {
    key: string;
    title: string;
    before_label: string;
    after_label: string;
    target_label_vi: string;
    passed: boolean | null;
    summary_vi: string;
}

export interface HumanityCharterVoiceSample {
    scenario_title: string;
    g0_excerpt?: string;
    samples: Array<{
        agent_id: number;
        full_name: string;
        role_label: string;
        archetype_label?: string;
        response_text: string;
    }>;
}

export interface HumanityCharterQueryExample {
    query_id: string;
    query_text: string;
    expected_memory_text: string;
    g0_hit: boolean;
    g2_hit: boolean;
    g2_rank?: number | null;
    g2_score?: number | null;
}

export interface G3AblationStageMetric {
    metric_name?: string;
    metric?: string;
    label_vi?: string;
    full_mean: number;
    ablated_mean: number;
    delta_full_minus_ablated?: number;
    delta?: number;
    cohens_d: number;
    primary_p_value?: number;
    p_value?: number;
    statistically_significant?: boolean;
    passed?: boolean;
}

export interface G3AblationRow {
    variant_key: string;
    pillar_name_vi: string;
    suite: string;
    primary_metric: string;
    metric_label_vi?: string;
    full_mean: number;
    ablated_mean: number;
    full_label?: string;
    ablated_label?: string;
    delta_full_minus_ablated: number;
    cohens_d: number;
    cliffs_delta: number;
    primary_p_value: number;
    inv_h04_verdict: string;
    summary_vi?: string;
    manipulation_check_label_vi?: string;
    downstream_label_vi?: string;
    manipulation_check_passed?: boolean | null;
    tautology_guard_enforced?: boolean;
    manipulation_check?: G3AblationStageMetric | null;
    downstream_outcome?: G3AblationStageMetric | null;
}

export interface G3ReliabilitySuiteSummary {
    suite_id: string;
    suite_name_vi: string;
    runs_count: number;
    tvd?: number | null;
    tvd_band?: string | null;
    classification: "CONVERGENT" | "DIVERGENT" | string;
    single_run_warning?: boolean;
    summary_vi: string;
}

export interface HumanityCharterScorecard {
    success: boolean;
    charter_version: string;
    calibration_label: string;
    gates: Record<
        string,
        {
            status: "PASSED" | "PENDING" | "NEEDS_TUNING" | "UPCOMING" | string;
            spent_usd?: number;
            max_budget_usd?: number;
            generated_at?: string | null;
        }
    >;
    comparisons: HumanityCharterComparisonItem[];
    g2_comparisons?: HumanityCharterComparisonItem[];
    g3_comparisons?: HumanityCharterComparisonItem[];
    g3_ablation_rows?: G3AblationRow[];
    g3_synthetic_validation?: {
        detected_count: number;
        total_modes: number;
        false_positive_rate_pct: number;
        scipy_crosscheck_passed?: boolean;
    } | null;
    g3_reliability_suites?: G3ReliabilitySuiteSummary[];
    g4_comparisons?: HumanityCharterComparisonItem[];
    g4_cpu_gpu_summary?: Record<string, unknown> | null;
    g4_whisper_demo?: Record<string, unknown> | null;
    g4_interview_proof?: Record<string, unknown> | null;
    g4_holdout_domains?: Array<Record<string, unknown>>;
    g4_amendments?: Array<Record<string, unknown>>;
    g4_lora_pipeline_status?: Record<string, unknown> | null;
    g4_project_calibrations?: EmpiricalCalibrationResultItem[];
    h3_report?: Record<string, unknown> | null;
    h3_ablation_rows?: G3AblationRow[];
    h3_behavioral_domains?: Array<Record<string, unknown>>;
    voice_samples: HumanityCharterVoiceSample[];
    g2_query_examples?: HumanityCharterQueryExample[];
    demo_run_id: string | null;
    demo_run_number: number | null;
    g2_demo_run_id?: string | null;
    g2_demo_run_number?: number | null;
    g3_demo_run_id?: string | null;
    g3_demo_run_number?: number | null;
    g4_demo_run_id?: string | null;
    g4_demo_run_number?: number | null;
    g3_demo_batch_id?: string | null;
}

export interface WhisperRecordItem {
    whisper_id: string;
    agent_id: number;
    thought: string;
    poignancy: number;
    branch_label?: string | null;
    sim_time: string;
    step_count: number;
    episode_id?: string | null;
    created_at: string;
}

export interface AgentInterviewResponse {
    success: boolean;
    agent_id: number;
    agent_name: string;
    readonly: boolean;
    top_k_memories: number;
    llm_role_used: string;
    llm_model_used: string;
    recalled_count: number;
    recalled_memories: Array<{
        item_id: string;
        source_kind: string;
        step_index: number;
        score: number;
        text: string;
    }>;
    turns: Array<{
        question: string;
        answer: string;
        cited_ids: string[];
    }>;
    workspace_sha256_before: string;
    workspace_sha256_after: string;
    zero_mutation_verified: boolean;
    safety_notice_vi: string;
}

export interface EmpiricalPackSummary {
    pack_id: string;
    title_vi: string;
    source: string;
    domain_type: "survey" | "mobility" | "usability" | "economic_game" | string;
    human_test_retest_ceiling: number;
    sample_size: number;
    consent_id?: string | null;
}

export interface EmpiricalDistributionComparison {
    bin_labels: string[];
    sim_density: number[];
    ref_density: number[];
    sim_n: number;
    ref_n: number;
    sim_mean: number;
    sim_std: number;
    ref_mean: number;
    ref_std: number;
    ks_stat: number;
    ks_pvalue: number;
}

export interface EmpiricalQualityRubricItem {
    key: string;
    label_vi: string;
    passed: boolean;
    detail_vi: string;
}

export interface EmpiricalCalibrationResultItem {
    charter_id?: string;
    run_id: string;
    pack_id: string;
    pack_title_vi: string;
    domain_type: string;
    promoted: boolean;
    calibration_label: "CALIBRATED_EMPIRICAL" | "UNVERIFIED_EXPLORATORY" | string;
    calibration_banner_vi: string;
    holdout_tvd: number;
    tvd_band: string;
    holdout_wasserstein_1: number;
    human_test_retest_ceiling: number;
    normalized_accuracy_vs_ceiling: number;
    variance_ratio: number;
    median_distortion_score: number;
    consent_audit_passed: boolean;
    thresholds_passed: boolean;
    denial_reasons_vi: string[];
    notes_vi: string;
    attestation_sha256: string;
    evaluated_at?: string;
    distribution_comparison?: EmpiricalDistributionComparison;
    quality_rubric?: EmpiricalQualityRubricItem[];
    source_meta?: {
        source_mode?: string;
        run_id?: string;
        dashboard_id?: string;
        dashboard_name?: string;
        metric_key?: string;
        sample_n?: number;
        source_label_vi?: string;
    };
}

export interface TestRetestCeilingResult {
    n_pairs: number;
    scale_min: number;
    scale_max: number;
    test_retest_ceiling: number;
    ci95_low: number;
    ci95_high: number;
    pearson_r: number;
    pearson_p: number;
    close_agreement_rate: number;
    summary_vi: string;
}

export interface GroundingQualityScore {
    score_0_100: number;
    grade: "HIGH" | "MEDIUM" | "LOW" | string;
    pii_residual_detected: boolean;
    modules_filled: number;
    total_modules: number;
    checks: Array<{
        key: string;
        label_vi: string;
        passed: boolean;
        detail_vi: string;
    }>;
}

export interface GroundingStudioTemplatesResponse {
    guided_modules: Array<{
        key: string;
        title_vi: string;
        prompt_vi: string;
        placeholder: string;
    }>;
    sample_guided_modules: Record<string, string>;
    sample_batch_csv: string;
    sample_behavior_log_jsonl: string;
    sample_test_retest: {
        title_vi: string;
        scale_min: number;
        scale_max: number;
        wave1: number[];
        wave2: number[];
    };
}

export interface GuidedInterviewGroundingResponse {
    success: boolean;
    applied: boolean;
    persona_id: string | null;
    calibration_label: string;
    audit: {
        mode: string;
        consent_id: string;
        anonymized: boolean;
        redaction_counts: Record<string, number>;
        redacted_preview: string;
    };
    quality: GroundingQualityScore;
    identity_spec: Record<string, unknown>;
}

export interface RealHumanBatchImportItem {
    row_index: number;
    ok: boolean;
    error?: string;
    matched_persona_db_id?: string | null;
    agent_id?: number | null;
    full_name?: string;
    role_code?: string;
    consent_id?: string;
    redaction_counts?: Record<string, number>;
    redacted_preview?: string;
    holdout_score?: number | null;
    quality: GroundingQualityScore;
}

export interface RealHumanBatchImportResponse {
    success: boolean;
    applied: boolean;
    applied_count: number;
    total_rows: number;
    valid_count: number;
    error_count: number;
    mean_quality_score: number;
    total_redactions: Record<string, number>;
    holdout_distribution: number[];
    items: RealHumanBatchImportItem[];
}

export interface BehaviorLogImportResponse {
    success: boolean;
    applied: boolean;
    persona_id: string | null;
    behavior_profile: {
        total_events: number;
        error_rate: number;
        observed_abandon_rate: number;
        observed_retry_tolerance: number;
        preferred_channel: string;
        known_screens: string[];
        struggling_screens: string[];
        recommended_friction_thresholds: Record<string, number>;
        derived_quirks_vi: string[];
    };
    updated_friction_thresholds: Record<string, number>;
    updated_epistemic_seed: Record<string, unknown>;
}

export interface DistortionModeItem {
    mode_id: string;
    order: number;
    name_en: string;
    name_vi: string;
    value: number;
    secondary_value?: number | null;
    secondary_label?: string | null;
    threshold_warn: number;
    threshold_critical: number;
    threshold_rule: string;
    severity: "OK" | "WARN" | "CRITICAL" | string;
    passed: boolean;
    sample_size: number;
    interpretation_vi: string;
}

export interface DistortionAuditPayload {
    schema_version: number;
    run_id: string;
    reference_pack_id: string;
    reference_source: string;
    calibration_label: string;
    calibration_banner_vi: string;
    sample_size: number;
    overall_status: "OK" | "WARN" | "CRITICAL" | string;
    overall_distortion_score: number;
    critical_count: number;
    warn_count: number;
    modes: DistortionModeItem[];
    summary_vi: string;
}

export interface SayDoClaimActionPair {
    pair_id: string;
    agent_id: number;
    agent_name: string;
    domain: string;
    claim_source: string;
    stated_text: string;
    stated_step: number;
    stated_sim_time: string;
    revealed_source: string;
    revealed_summary: string;
    revealed_step: number;
    revealed_sim_time: string;
    status: "ADHERED" | "CONTEXTUAL_FRICTION" | "EMPTY_PROMISE" | "UNOBSERVED_WINDOW" | string;
    friction_reasons: string[];
    subjective_impulse?: string;
    subjective_emotion?: string;
    contradiction_triggered?: boolean;
    resolved_in_drainage?: boolean;
}

export interface SayDoGapPayload {
    schema_version: number;
    run_id: string;
    calibration_label: string;
    total_claims_extracted: number;
    total_actions_extracted: number;
    total_pairs_evaluated: number;
    observable_pairs_count: number;
    extraction_coverage_pct: number;
    adhered_count: number;
    contextual_friction_count: number;
    empty_promise_count: number;
    unobserved_window_count: number;
    behavioral_adherence_rate: number;
    contextual_friction_rate: number;
    empty_promise_rate: number;
    drainage_resolved_count?: number;
    agent_rows: Array<{
        agent_id: number;
        agent_name: string;
        claims_count: number;
        paired_count: number;
        adhered_count: number;
        contextual_friction_count: number;
        empty_promise_count: number;
        adherence_rate: number;
    }>;
    pairs: SayDoClaimActionPair[];
    summary_vi: string;
}

export interface RunScientificAuditResponse {
    success: boolean;
    run_id: string;
    calibration_label: string;
    calibration_disclaimer?: string;
    humanity_mechanics_config?: HumanityMechanicsConfig | null;
    distortion_audit: DistortionAuditPayload;
    say_do_gap: SayDoGapPayload;
    dual_model_routing?: {
        dual_model_active: boolean;
        default_spans: number;
        behavior_spans: number;
        react_spans_total: number;
        react_spans_on_default: number;
        cpu_react_default_pct: number;
        models_by_role: Record<string, Record<string, number>>;
        task_types_by_role: Record<string, Record<string, number>>;
    };
    whispers_summary?: {
        count: number;
        items: WhisperRecordItem[];
    };
}

export interface ReflectionNodeItem {
    id: string;
    kind: "focal_insight" | "post_chat_planning" | "post_chat_memo" | "post_tool_lesson" | string;
    depth: number;
    text: string;
    importance: number;
    evidence_refs: string[];
    evidence_steps: number[];
    target_entity?: string;
    sim_time?: string;
    step_index: number;
    reinforcement_count: number;
    superseded_by?: string | null;
    hallucination_guard_passed?: boolean;
}

export interface AttentionNarrowingEvent {
    step: number;
    sim_time?: string;
    attention_narrowed: boolean;
    stress: number;
    fatigue: number;
    kept_count: number;
    dropped_low_priority_count: number;
    reason_vi: string;
}

export interface MemoryRecallScoredItem {
    item_id: string;
    source_kind: "episode" | "reflection" | string;
    type: string;
    step_index: number;
    sim_time?: string;
    text: string;
    recency_score: number;
    relevance_score: number;
    importance_score: number;
    final_score: number;
    retrieval_mode: string;
    depth: number;
    evidence_steps: number[];
}

export interface MemoryRecallTestResponse {
    success: boolean;
    query: string;
    candidates_count: number;
    retrieval_mode: string;
    hybrid_3d_results: MemoryRecallScoredItem[];
    substring_results: MemoryRecallScoredItem[];
}

export type LifeState = "ACTIVE" | "SICK" | "INJURED" | "HOSPITALIZED" | "INCAPACITATED";

export interface HumanStateStressPoint {
    step: number;
    sim_time?: string;
    stress: number;
    mood: number;
    reason?: string;
}

export interface HumanStateSnapshot {
    energy: number;
    hunger: number;
    health: number;
    stress: number;
    mood: number;
    fatigue: number;
    social_need: number;
    life_state: LifeState;
    life_state_reason?: string;
    last_friction_reason?: string | null;
    stress_history?: HumanStateStressPoint[];
}

export interface UrbanSimSkillOption {
    skill_id: string;
    name: string;
    description: string;
    source: string;
    source_label: string;
    requires_software_access: boolean;
    recommended_group: "BQL" | "RESIDENT" | "ALL" | string;
    applies_to?: Record<string, unknown> | null;
}

export interface StandbyPersonaSpec {
    unit_key: string;
    full_name: string;
    role_code: string;
    role_title: string;
    department?: string;
    avatar_icon?: string;
    domain_knowledge_prompt?: string;
}

export interface StandbyVehicleSpec {
    vehicle_code: string;
    asset_key: string;
    name: string;
    vehicle_type?: string;
    vehicle_subtype: "fire_truck" | "ambulance" | "rescue_van" | "police_car" | "general" | string;
    icon_emoji?: string;
    speed_mps?: number;
    capacity?: number;
}

export interface StandbyResponderSpec {
    unit_key: string;
    label: string;
    category: "fire_rescue" | "medical" | "security_police" | "utility_rescue" | string;
    dispatch_trigger?: "hybrid" | "auto_alarm" | "manual_call" | string;
    min_severity?: number;
    dispatch_delay_ticks?: number;
    entry_zone?: string;
    hazard_mitigation_rate?: number;
    cooldown_ticks?: number;
    personas?: StandbyPersonaSpec[];
    vehicles?: StandbyVehicleSpec[];
}

export interface StandbySummaryInfo {
    total_standby_agents?: number;
    total_standby?: number;
    dormant_count: number;
    dispatched_count: number;
    on_scene_count: number;
    standing_down_count: number;
    units: Array<{
        agent_id: number;
        unit_key?: string;
        category?: string;
        status: string;
        target_zone?: string | null;
        vehicle_code?: string | null;
        dispatched_by?: string | null;
    }>;
}

export interface UrbanSimPersona {
    id: string;
    project_id: string;
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    department: string;
    group_type: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY";
    activation_mode?: "always_active" | "standby_reserve" | string;
    bound_event_templates?: string[];
    assigned_vehicle_key?: string | null;
    software_access_enabled: boolean;
    is_pilot_member: boolean;
    is_active: boolean;
    home_zone: string;
    avatar_icon?: string | null;
    domain_knowledge_prompt: string;
    initial_tasks: string[];
    default_activated_skill_ids?: string[] | null;
    disabled_skill_ids?: string[] | null;
    profile_traits?: PersonaProfileTraits;
    persona_psych?: PersonaPsychConfig | null;
    social_household?: PersonaSocialHouseholdConfig | null;
    identity_spec?: PersonIdentitySpec | null;
    portal_url: string | null;
    login_username: string | null;
    has_password: boolean;
    password_masked: string;
    account_configured: boolean;
    created_at: string;
    updated_at: string;
}

export type QaProtocolMode = "auto" | "sync" | "async_sse";

export interface UrbanSimAtlasConfig {
    project_id: string;
    enabled: boolean;
    atlas_api_url: string;
    has_api_key: boolean;
    api_key_masked: string;
    actor_persona: "END_USER" | "ADMIN" | "OPERATOR";
    source_mode: "FEDERATED_AUTO" | "LOCAL_ONLY" | "HYBRID";
    attach_screenshot_on_ask: boolean;
    quota_per_min: number;
    max_asks_per_tick: number;
    max_concurrency: number;
    timeout_seconds: number;
    qa_protocol_mode: QaProtocolMode;
    bypass_cache: boolean;
    guardrail_mode: "SAFE_WRITE" | "READ_ONLY" | "FULL_RBAC";
    record_prefix: string;
    blocked_keywords: string[];
    last_verified_at: string | null;
    last_verified_project_id: string | null;
    last_verified_project_name: string | null;
    last_verified_scopes: string[];
    updated_at: string | null;
}

export type ConnectorType = "REST" | "MCP" | "FEED" | "ATLAS_PRESET";
export type AuthType = "NONE" | "API_KEY_HEADER" | "BEARER" | "BASIC";
export type TrustLevel = "TRUSTED_GUIDANCE" | "UNTRUSTED";
export type CacheMode = "live" | "record" | "replay" | "frozen";

export interface ConnectorOperationSpec {
    op_name: string;
    method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    path_template: string;
    mode: "READ" | "WRITE";
    description?: string;
    headers_template?: Record<string, string>;
    query_template?: Record<string, string>;
    body_template?: unknown;
    response_mapping?: Record<string, string>;
    required_fields?: string[];
    translator_mode?: "NONE" | "TEMPLATE" | "LLM";
    translator_template?: string;
    async_dispatch_after_sec?: number;
    attach_screenshot_support?: boolean;
    wallet_amount_field?: string | null;
}

export interface ConnectorAccessSelector {
    group_types?: string[];
    role_codes?: string[];
    software_access_only?: boolean;
    agent_ids?: number[];
    write_allowlist_agent_ids?: number[];
    write_max_per_sim_hour?: number;
}

export interface ConnectorFeedConfig {
    mode: "snapshot" | "historical_series" | "live";
    snapshot_data?: Record<string, unknown> | unknown[] | null;
    historical_series?: Array<Record<string, unknown>>;
    poll_interval_sim_minutes?: number;
    info_channels?: string[];
    source_label?: string;
}

export interface UrbanSimConnector {
    id: string;
    project_id: string;
    connector_key: string;
    name: string;
    description: string;
    connector_type: ConnectorType;
    preset_id?: string | null;
    base_url: string;
    allowed_hosts: string[];
    auth_type: AuthType;
    auth_header_name: string;
    has_secret: boolean;
    secret_masked: string;
    trust_level: TrustLevel;
    cache_mode: CacheMode;
    operations: ConnectorOperationSpec[];
    access_selector: ConnectorAccessSelector;
    mcp_manifest_hash?: string | null;
    feed_config?: ConnectorFeedConfig | null;
    timeout_seconds: number;
    max_concurrency: number;
    quota_per_min: number;
    max_calls_per_sim_hour: number;
    max_response_bytes: number;
    qa_protocol_mode?: QaProtocolMode;
    bypass_cache?: boolean;
    enabled: boolean;
    created_at?: string;
    updated_at?: string;
}

export interface ConnectorPresetItem {
    preset_id: string;
    connector_key: string;
    name: string;
    description: string;
    connector_type: ConnectorType;
    base_url: string;
    allowed_hosts: string[];
    auth_type: AuthType;
    auth_header_name: string;
    trust_level: TrustLevel;
    cache_mode: CacheMode;
    operations: ConnectorOperationSpec[];
    access_selector: ConnectorAccessSelector;
    feed_config?: ConnectorFeedConfig | null;
    timeout_seconds: number;
    max_concurrency: number;
    quota_per_min: number;
    max_calls_per_sim_hour: number;
    max_response_bytes: number;
    qa_protocol_mode?: QaProtocolMode;
    bypass_cache?: boolean;
}

export interface ConnectorTestCallResponse {
    success: boolean;
    ok: boolean;
    code?: string;
    status_code?: number;
    error?: string;
    raw?: unknown;
    mapped?: Record<string, unknown> | null;
    mapping_error: boolean;
    missing_fields: string[];
    persona_voice?: string | null;
    translator_invoked: boolean;
    translator_mode_used?: string;
    numeric_preserved: boolean;
    fallback_used: boolean;
    fallback_reason?: string | null;
    as_of?: string;
    redacted: boolean;
}

export type ZoneType =
    | "LOBBY"
    | "OFFICE"
    | "TECHNICAL"
    | "SECURITY"
    | "TOWER"
    | "UTILITY"
    | "PARKING"
    | "COMMERCIAL"
    | "OTHER";

export type CheckpointCategory = "security" | "facility" | "amenity" | "service" | "general";

export type PolygonPoint = [number, number];

export interface UrbanSimZone {
    id: string;
    project_id: string;
    zone_key: string;
    name: string;
    zone_type: ZoneType;
    description: string;
    ambient_signals?: string;
    sort_order: number;
    persona_count?: number;
    center_x_pct?: number | null;
    center_y_pct?: number | null;
    polygon_points?: PolygonPoint[] | null;
    fill_color?: string | null;
    stamp_image_url?: string | null;
    stamp_angle_urls?: Record<string, string> | null;
    stamp_scale?: number;
    stamp_anchor_x?: number;
    stamp_anchor_y?: number;
    stamp_source?: string | null;
    stamp_prompt?: string | null;
    stamp_model?: string | null;
    stamp_version?: number;
    model_3d_spec?: ParametricBuilding3DSpec | null;
    model_3d_glb_url?: string | null;
    model_3d_source?: string | null;
    model_3d_model?: string | null;
    model_3d_version?: number;
}

export interface UrbanSimCheckpoint {
    id: string;
    project_id: string;
    checkpoint_key: string;
    name: string;
    x_pct: number;
    y_pct: number;
    icon_emoji: string;
    description_md: string;
    zone_key: string | null;
    category: CheckpointCategory;
    sort_order: number;
    created_at?: string;
    updated_at?: string;
    agents_here?: Array<{
        agent_id: number;
        full_name: string;
        role_title: string;
        group_type: string;
        current_activity?: string;
        movement_status?: string;
    }>;
}

export interface DigitalMapMeta {
    has_digital_map: boolean;
    map_prompt: string;
    map_width?: number | null;
    map_height?: number | null;
    map_aspect_ratio: number;
    map_width_m?: number;
    map_width_m_is_default?: boolean;
    map_image_version: number;
    has_map_image: boolean;
    image_url?: string | null;
}

export interface MovementSegment {
    polyline: Array<[number, number]>;
    depart_sim?: string | null;
    arrive_sim?: string | null;
    eta_seconds?: number | null;
    distance_m?: number | null;
    speed_mps?: number | null;
    purpose?: string | null;
    destination_zone?: string | null;
    destination_checkpoint_key?: string | null;
    destination_checkpoint_name?: string | null;
    in_transit?: boolean;
    trapped?: boolean;
}

export interface AgentMovementTrailPoint {
    seq: number;
    action: string;
    x_pct: number;
    y_pct: number;
    zone_key: string;
    checkpoint_key?: string | null;
    checkpoint_name?: string | null;
    icon_emoji?: string | null;
    activity: string;
    movement_status: string;
    sim_time?: string | null;
}

export interface RecentMovementEvent extends AgentMovementTrailPoint {
    agent_id: number;
    agent_name: string;
    role_title: string;
    from_x_pct?: number | null;
    from_y_pct?: number | null;
    from_zone?: string | null;
    summary: string;
}

export interface GeneratedMapZoneDraft {
    zone_key: string;
    name: string;
    zone_type: ZoneType;
    description: string;
    ambient_signals: string;
    fill_color: string;
    polygon_points: PolygonPoint[];
    center_x_pct: number;
    center_y_pct: number;
    sort_order?: number;
}

export interface DigitalMapGenerateResponse {
    map_prompt: string;
    aspect_ratio: number;
    zones: GeneratedMapZoneDraft[];
    used_vision: boolean;
    fallback_reason: string | null;
    llm?: { source: string; provider: string; model: string };
}

export interface ZoneFromPointResponse {
    zone: GeneratedMapZoneDraft;
    used_vision: boolean;
    fallback_reason: string | null;
}

export interface GeneratedCheckpointDraft {
    checkpoint_key: string;
    name: string;
    x_pct: number;
    y_pct: number;
    icon_emoji: string;
    category: CheckpointCategory;
    zone_key: string | null;
    description_md: string;
    sort_order?: number;
}

export interface CheckpointsGenerateResponse {
    checkpoints: GeneratedCheckpointDraft[];
    used_vision: boolean;
    fallback_reason: string | null;
}

export interface PreflightReport {
    llm_api_key_present: boolean;
    effective_llm_model?: string;
    effective_coder_model?: string;
    effective_llm_thinking?: string;
    active_selected_count: number;
    bql_selected_count: number;
    bql_credentials_ready: number;
    bql_missing_credentials: Array<{
        agent_id: number;
        full_name: string;
        role_title: string;
    }>;
    atlas_enabled: boolean;
    atlas_api_key_present: boolean;
    atlas_verified: boolean;
    ready_for_l1: boolean;
    ready_for_l2_sandbox: boolean;
    warnings: string[];
}

export interface AtlasTestResult {
    success: boolean;
    ok: boolean;
    status_code?: number;
    error?: string;
    bound_project_id?: string;
    project_name?: string;
    scopes?: string[];
    isolation_mode?: string;
    supports_async_qa?: boolean;
    qa_api_protocol?: Record<string, unknown> | null;
    verified_at?: string;
}

export interface TokenTotals {
    calls: number;
    input: number;
    cached_input: number;
    output: number;
}

export interface ModelCostBreakdown extends TokenTotals {
    cost_usd: number;
    cost_vnd: number;
    saved_by_cache_usd: number;
}

export interface LlmCostStats {
    available: boolean;
    scope?: string;
    step_count?: number;
    usd_to_vnd: number;
    cost_usd: number;
    cost_vnd: number;
    saved_by_cache_usd: number;
    saved_by_cache_vnd: number;
    cache_hit_rate: number;
    totals: TokenTotals;
    models: Record<string, ModelCostBreakdown>;
    agent_side?: { totals?: TokenTotals; models?: Record<string, TokenTotals> };
    router_side?: { totals?: TokenTotals; models?: Record<string, TokenTotals> };
    max_cost_usd_per_run?: number;
    budget_pct?: number;
}

export interface UrbanIncident {
    incident_id: string;
    reporter_id: number;
    reporter_name: string;
    zone_key: string;
    title: string;
    description: string;
    priority: string;
    status: string;
    assigned_to_id: number | null;
    resolution_note: string;
    created_at: string;
    updated_at: string;
}

export interface SimClockInfo {
    current_sim_time: string | null;
    start_sim_time: string | null;
    end_sim_time: string | null;
    tick_seconds: number;
    tick_mode?: string;
    fractal_signal_reason?: string;
    drainage_steps_executed?: number;
    pending_drainage_items?: Record<string, number>;
    tick_history?: Array<{
        step: number;
        sim_time: string;
        tick_seconds: number;
        mode: string;
        reason?: string;
    }>;
    elapsed_seconds?: number;
    tick_started_at?: string | null;
    estimated_tick_wall_seconds?: number | null;
    agents_completed_in_tick?: number | null;
    active_agent_count?: number | null;
    time_band: string | null;
    time_band_label_vi: string | null;
    period_vi: string | null;
    is_daytime: boolean | null;
    day_night_label_vi: string | null;
    day_index: number;
    total_sim_days?: number;
}

export interface AgentRecalledMemoryItem {
    id: string;
    type: string;
    source?: string;
    importance?: number | null;
    score?: number | null;
    text: string;
}

export interface AgentReflectionFlash {
    id: string;
    depth: number;
    kind: string;
    text: string;
    evidence_refs?: string[];
    step_index?: number | null;
}

export interface AgentWhisperFlash {
    whisper_id: string;
    thought: string;
    branch_label?: string | null;
    poignancy?: number;
    step_count?: number;
}

export interface AgentSayDoFlag {
    pair_id: string;
    status: string;
    stated_text: string;
    revealed_summary: string;
}

export interface RunScientificTruthSummary {
    calibration_label: string;
    calibration_disclaimer: string;
    dual_model_active: boolean;
    cpu_models: string[];
    gpu_models: string[];
    default_spans: number;
    behavior_spans: number;
    distortion_score: number | null;
    distortion_critical_count: number | null;
    say_do_adherence_rate: number | null;
    say_do_gap_count: number;
    whispers_count: number;
    reflections_deep_count?: number;
}

export interface LiveCommArcItem {
    seq: number;
    stream: string;
    from_agent_id: number;
    to_agent_id: number;
    summary: string;
    sim_time?: string | null;
}

export interface AgentStatusRow {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    department: string;
    group_type: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY";
    activation_mode?: "always_active" | "standby_reserve" | string;
    lifecycle_status?: "ACTIVE" | "DORMANT_STANDBY" | "DISPATCHED" | "EN_ROUTE" | "ON_SCENE" | "STANDING_DOWN" | string;
    software_access_enabled: boolean;
    avatar_icon?: string | null;
    current_zone: string;
    current_x_pct?: number;
    current_y_pct?: number;
    current_checkpoint_key?: string | null;
    current_checkpoint_name?: string | null;
    current_activity?: string;
    movement_status?: string;
    life_state?: LifeState;
    human_state?: HumanStateSnapshot | null;
    household_id?: string | null;
    dependents_count?: number;
    wallet_balance_vnd?: number | null;
    evacuation_status?: string | null;
    active_segment?: MovementSegment | null;
    recent_trail?: AgentMovementTrailPoint[];
    current_url: string;
    web_actions_count: number;
    blocked_actions_count: number;
    atlas_asks_count: number;
    bot_session_id: string | null;
    latest_screenshot: string | null;
    latest_screenshot_status?: "READY" | "LOADING_TIMEOUT" | "LOADING_SPLASH_SUSPECTED" | "MISSING" | null;
    latest_screenshot_bytes?: number | null;
    total_actions_count?: number;
    comm_actions_count?: number;
    incident_actions_count?: number;
    web_failed_count?: number;
    atlas_failed_count?: number;
    unread_messages_count?: number;
    received_messages_count?: number;
    incidents_related_count?: number;
    incidents_open_count?: number;
    episodes_count?: number;
    todos_total?: number;
    todos_completed?: number;
    notes_count?: number;
    identity_l0_traits?: string[];
    identity_l1_summary?: string;
    inner_thought?: string | null;
    thought_source?: "gpu_stance" | "whisper" | "reflection" | "react" | "episode" | null;
    active_llm_role?: string | null;
    active_llm_model?: string | null;
    chosen_impulse?: string | null;
    emotion_tag?: string | null;
    patience_remaining?: number | null;
    contradiction_triggered?: string | null;
    behavioral_lane?: "dedicated_gpu" | "calibrated_fallback" | "disabled" | string | null;
    attention_narrowed?: boolean;
    routine_disrupted?: boolean;
    routine_disruption_reason?: string | null;
    awareness_channel?: string | null;
    awareness_summary?: string | null;
    reflection_flash?: AgentReflectionFlash | null;
    whisper_flash?: AgentWhisperFlash | null;
    say_do_flag?: AgentSayDoFlag | null;
    l2_currently?: string | null;
    l2_concerns?: string[];
    recalled_memories?: AgentRecalledMemoryItem[];
    last_action?: string | null;
    last_action_stream?: string | null;
    last_action_summary?: string | null;
    last_action_sim_time?: string | null;
    last_action_ok?: boolean | null;
}

export interface ZoneTopologyCard {
    id?: string;
    zone_key: string;
    name: string;
    zone_type: string;
    description: string;
    ambient_signals?: string;
    persona_count?: number;
    center_x_pct?: number | null;
    center_y_pct?: number | null;
    polygon_points?: PolygonPoint[] | null;
    fill_color?: string | null;
    stamp_image_url?: string | null;
    stamp_angle_urls?: Record<string, string> | null;
    stamp_scale?: number;
    stamp_anchor_x?: number;
    stamp_anchor_y?: number;
    stamp_source?: string | null;
    stamp_model?: string | null;
    stamp_version?: number;
    model_3d_spec?: ParametricBuilding3DSpec | null;
    model_3d_glb_url?: string | null;
    model_3d_source?: string | null;
    model_3d_model?: string | null;
    model_3d_version?: number;
    open_incident_count?: number;
    agents_here: Array<{
        agent_id: number;
        full_name: string;
        role_title: string;
        group_type: string;
    }>;
    open_incidents: UrbanIncident[];
}

export interface WorldZoneHazardInfo {
    zone_key: string;
    hazard_level: number;
    health_loss_per_hour: number;
    stress_gain_per_hour: number;
    fatigue_gain_per_hour: number;
    overlap_count: number;
    overlap_capped: boolean;
    block_zone: boolean;
    close_checkpoints: boolean;
    active_event_ids: string[];
    active_event_names: string[];
    sensory_cues?: string[];
}

export interface WorldEventsState {
    active_events: Array<{
        event_id: string;
        template_key: string;
        name: string;
        current_phase?: string;
        severity?: number;
        target_zones?: string[];
        target_checkpoints?: string[];
    }>;
    zone_hazards: Record<string, WorldZoneHazardInfo>;
    blocked_zones: string[];
    closed_checkpoints: string[];
    official_warnings?: Array<{
        warning_id: string;
        issuer_agent_id: number;
        target_zones: string[];
        message: string;
        issued_tick?: number;
    }>;
    overlap_capped_zones?: string[];
    pending_commands?: EventInjectCommand[];
    applied_commands?: EventInjectCommand[];
}

export interface EventPhaseSpec {
    phase_name: string;
    duration_minutes: number;
    hazard_level: number;
    health_loss_per_hour: number;
    stress_gain_per_hour: number;
    fatigue_gain_per_hour: number;
    block_zone: boolean;
    close_checkpoints: boolean;
    sensory_cue?: string;
}

export interface UrbanSimEventTemplate {
    id: string;
    project_id: string;
    template_key: string;
    name: string;
    category: string;
    description: string;
    severity_default: number;
    phases: EventPhaseSpec[];
    standby_roster?: StandbyResponderSpec[];
    is_builtin: boolean;
    created_at: string;
    updated_at: string;
}

export interface UrbanSimEventSchedule {
    id: string;
    project_id: string;
    template_key: string;
    name: string;
    trigger_mode: "SCHEDULED" | "POISSON" | "MANUAL_ONLY" | string;
    start_offset_minutes: number;
    poisson_rate_per_day: number;
    target_zones: string[];
    target_checkpoints: string[];
    severity_override: number | null;
    enabled: boolean;
    created_at: string;
    updated_at: string;
}

export interface EventDryRunResponse {
    run_seed: number;
    sim_days: number;
    total_sim_minutes: number;
    planned_events: Array<{
        occurrence_id: string;
        template_key: string;
        name: string;
        trigger_mode: string;
        start_offset_minutes: number;
        end_offset_minutes: number;
        duration_minutes: number;
        severity: number;
        target_zones: string[];
    }>;
    overlap_warnings: Array<{
        zone_key: string;
        start_offset_minutes: number;
        end_offset_minutes: number;
        event_names: string[];
        max_overlap_count: number;
        raw_sum_health_loss_per_hour: number;
        capped_health_loss_per_hour: number;
        overlap_capped: boolean;
    }>;
}

export interface EventInjectCommand {
    command_id: string;
    template_key: string;
    target_zones: string[];
    target_checkpoints: string[];
    severity?: number | null;
    note?: string;
    status: "PENDING" | "APPLIED" | string;
    applied_tick?: number | null;
    applied_sim_time?: string | null;
    created_at?: string;
}

export interface ExperimentVariantConfig {
    variant_key: string;
    label: string;
    enable_emergency_skills: boolean;
    disable_portal_env?: boolean | null;
    connector_cache_mode_override?: "live" | "record" | "replay" | "frozen" | null;
    humanity_overrides?: Record<string, unknown>;
    whisper_thought?: string | null;
    whisper_target_selector?: Record<string, unknown> | null;
    whisper_poignancy?: number;
    policy_notice?: string | null;
    auto_run_dashboard_ids?: string[];
}

export interface UrbanSimExperimentBatch {
    id: string;
    project_id: string;
    name: string;
    description: string;
    status: "CREATED" | "RUNNING" | "COMPLETED" | "CANCELLED" | "FAILED" | string;
    max_parallel_k: number;
    effective_parallel_k: number;
    admission_reason: string;
    variants: ExperimentVariantConfig[];
    seeds: number[];
    reproducibility_mode: "STATISTICAL" | "REPLAY_STRICT" | string;
    calibration_label: string;
    disable_portal_env: boolean;
    runs: UrbanSimRun[];
    created_at: string;
    updated_at: string;
    started_at: string | null;
    ended_at: string | null;
}

export interface MetricCi95Summary {
    n: number;
    mean: number | null;
    median: number | null;
    std: number | null;
    se: number | null;
    ci95_low: number | null;
    ci95_high: number | null;
}

export interface ScenarioClusterItem {
    cluster_id: number;
    label_vi: string;
    probability: number;
    run_count: number;
    run_ids: string[];
    centroid_metrics: Record<string, number>;
}

export interface BatchReliabilityPayload {
    classification: "CONVERGENT" | "DIVERGENT" | "INSUFFICIENT_RUNS" | string;
    single_run_warning: boolean;
    runs_count: number;
    inter_run_dispersion: number;
    silhouette_score: number;
    tvd?: number | null;
    tvd_band?: "STRONG" | "MODERATE" | "WEAK" | string | null;
    normalized_agreement?: {
        sim_accuracy: number;
        human_test_retest_ceiling: number | null;
        normalized_agreement: number | null;
        ceiling_source: string;
        calibration_label: string;
    };
    scenario_distribution_map: ScenarioClusterItem[];
    summary_vi: string;
}

export interface DashboardAbQuoteDiff {
    agent_id: number;
    full_name: string;
    control_happy_pct: number | null;
    treatment_happy_pct: number | null;
    control_frustration_pct: number | null;
    treatment_frustration_pct: number | null;
    control_quote: string;
    treatment_quote: string;
}

export interface DashboardAbComparisonItem {
    dashboard_id: string;
    dashboard_name: string;
    baseline_label: string;
    treatment_label: string;
    control_happy_ci95: MetricCi95Summary;
    treatment_happy_ci95: MetricCi95Summary;
    control_frustration_ci95: MetricCi95Summary;
    treatment_frustration_ci95: MetricCi95Summary;
    control_negative_mean: number | null;
    treatment_negative_mean: number | null;
    delta_happy_pct: number | null;
    delta_frustration_pct: number | null;
    cohens_d_frustration: number | null;
    p_value_frustration: number | null;
    quote_diffs: DashboardAbQuoteDiff[];
}

export interface PreReleaseVerdictPayload {
    verdict: "GO" | "CAUTION" | "NO_GO" | string;
    headline_vi: string;
    avg_delta_happy_pct: number | null;
    avg_delta_frustration_pct: number | null;
    reasons_vi: string[];
}

export interface OutputQualityRubricPayload {
    score_0_100: number;
    grade: "A" | "B" | "C" | "D" | string;
    checks: Array<{
        key: string;
        label_vi: string;
        status: "PASS" | "WARN" | "FAIL" | string;
        detail_vi: string;
    }>;
}

export interface CounterfactualRunPairComparison {
    control_run: {
        id: string;
        run_number: number;
        status: string;
        variant_key?: string | null;
        total_cost_usd?: number | null;
        metrics: Record<string, unknown>;
    };
    treatment_run: {
        id: string;
        run_number: number;
        status: string;
        variant_key?: string | null;
        total_cost_usd?: number | null;
        metrics: Record<string, unknown>;
    };
    operational_deltas: {
        delta_stress: number;
        delta_web_errors: number;
        delta_support_tickets: number;
        delta_whispers: number;
        delta_distortion_score: number | null;
    };
    dashboard_ab_comparisons: DashboardAbComparisonItem[];
    pre_release_verdict: PreReleaseVerdictPayload;
    output_quality_rubric: OutputQualityRubricPayload;
}

export interface BatchStatisticalReport {
    batch_id: string;
    project_id: string;
    name: string;
    status: string;
    reproducibility_mode: string;
    effective_parallel_k: number;
    admission_reason: string;
    calibration_label?: string;
    calibration_disclaimer: string;
    is_calibrated_against_real_data: boolean;
    reproducibility_summary: Record<string, number>;
    reliability?: BatchReliabilityPayload;
    distortion_summary?: {
        runs_audited: number;
        mean_distortion_score: number;
        total_critical_flags: number;
    };
    say_do_summary?: {
        total_pairs: number;
        mean_adherence_rate: number | null;
    };
    variants: Array<{
        variant_key: string;
        label: string;
        enable_emergency_skills: boolean;
        runs_count: number;
        completed_count: number;
        metrics: Record<string, MetricCi95Summary>;
    }>;
    comparisons: Array<{
        baseline_variant: string;
        treatment_variant: string;
        metrics: Record<
            string,
            {
                baseline_mean: number;
                treatment_mean: number;
                delta_mean: number;
                ci95_diff_low: number;
                ci95_diff_high: number;
                cohens_d: number;
            }
        >;
    }>;
    dashboard_ab_comparisons?: DashboardAbComparisonItem[];
    pre_release_verdict?: PreReleaseVerdictPayload;
    output_quality_rubric?: OutputQualityRubricPayload;
    runs: Array<Record<string, unknown>>;
}

export interface UrbanSimRunState {
    project: {
        id: string;
        name: string;
        web_app_name?: string;
        web_app_enabled?: boolean;
        has_zone_map_image: boolean;
        has_digital_map?: boolean;
        max_cost_usd_per_run: number;
    };
    digital_map?: DigitalMapMeta;
    run: UrbanSimRun;
    sim_clock?: SimClockInfo;
    cost: LlmCostStats;
    stream_counts: Record<string, number>;
    latest_seq: number;
    delta_mode?: boolean;
    delta_since_seq?: number | null;
    env_states?: Record<string, Record<string, unknown>>;
    social_summary?: {
        total_information_items: number;
        total_group_posts: number;
        total_direct_social_messages: number;
        total_households: number;
        evacuating_households: number;
        avg_trust_score?: number;
        broken_promises_total?: number;
        rumor_drift_count?: number;
        mundane_chats_count?: number;
        emotional_contagion_events?: number;
        trust_edges?: Array<{
            src_id: number;
            src_name: string;
            dst_id: number;
            dst_name: string;
            relation: string;
            trust_score: number;
            emotional_warmth: number;
            broken_promise_count: number;
            interaction_count: number;
            last_sentiment: string;
        }>;
        rumor_traces?: Array<{
            root_item_id: string;
            topic: string;
            original_content: string;
            max_hop: number;
            max_drift_score: number;
            hops: Array<{
                item_id: string;
                hop_count: number;
                channel: string;
                content: string;
                credibility: number;
                drift_score: number;
                drift_markers: string[];
            }>;
        }>;
    };
    scientific_truth?: RunScientificTruthSummary | null;
    world_events?: WorldEventsState;
    physical_assets?: PhysicalAssetsLiveSnapshot | null;
    standby_summary?: StandbySummaryInfo | null;
    zones: ZoneTopologyCard[];
    checkpoints?: UrbanSimCheckpoint[];
    recent_movements?: RecentMovementEvent[];
    recent_comm_arcs?: LiveCommArcItem[];
    incidents: UrbanIncident[];
    agent_statuses: AgentStatusRow[];
}

export interface UrbanEventItem {
    seq: number;
    stream: "COMM" | "WEB" | "ATLAS" | "INCIDENT" | "CHANNEL" | "WORLD" | "SOCIAL" | "HUMAN" | "SYSTEM" | string;
    agent_id: number | null;
    agent_name: string;
    role_title: string;
    action: string;
    summary: string;
    ok: boolean;
    sim_time: string | null;
    wall_time: string;
    screenshot_file: string | null;
    screenshot_status?: "READY" | "LOADING_TIMEOUT" | "LOADING_SPLASH_SUSPECTED" | "MISSING" | null;
    screenshot_bytes?: number | null;
    details: Record<string, unknown>;
}

export interface PersonaMemoryEpisode {
    id: string;
    step_index: number;
    time: string | null;
    type: string;
    type_label: string;
    importance: number | null;
    keywords: string[];
    text: string;
}

export interface PersonaWorkspaceAction {
    action: string;
    path: string;
    summary_vi: string;
}

export interface PersonaTechnicalTool {
    action: string;
    label_vi: string;
    ok: boolean;
    args: unknown;
    observation_preview: string;
    outcome_status?: "ok" | "pending" | "warn" | "error";
    outcome_summary_vi?: string;
    ticket_ref?: PersonaTicketRef | null;
}

export interface PersonaTicketRef {
    ticket_id?: string;
    status?: string;
    asked_step?: number | null;
    reply_step?: number | null;
    reply_seq?: number | null;
    reply_ok?: boolean | null;
}

export interface PersonaTimelineEvent extends UrbanEventItem {
    asked_step?: number | null;
    asked_sim_time?: string | null;
    arrived_after_step_finished?: boolean;
    read_in_step?: number | null;
}

export interface PersonaCausalAction {
    action: string;
    label_vi: string;
    ok: boolean;
    outcome_status: "ok" | "pending" | "warn" | "error";
    outcome_summary_vi: string;
    ticket_ref?: PersonaTicketRef | null;
    linked_events: PersonaTimelineEvent[];
}

export interface PersonaCausalTurn {
    turn: number;
    thought: string | null;
    actions: PersonaCausalAction[];
}

export interface PersonaSupportVerificationEvent {
    seq: number | null;
    step_index: number;
    ok: boolean;
    action: string;
    summary: string;
}

export interface PersonaSupportThread {
    ticket_id: string;
    bot_session_id: string;
    asked_step: number | null;
    asked_sim_time: string | null;
    question: string;
    pending_blocked_steps: number[];
    reply_step: number | null;
    reply_sim_time: string | null;
    reply_seq: number | null;
    reply_ok: boolean | null;
    reply_arrived_after_step: boolean;
    read_and_applied_step: number | null;
    saved_to_notes: boolean;
    qltn_verification_status:
        | "VERIFIED_OK"
        | "VERIFIED_FAILED"
        | "NOT_ATTEMPTED"
        | "BLOCKED_BY_CSKH_ERROR"
        | "AWAITING_REPLY"
        | string;
    verification_step: number | null;
    verification_events: PersonaSupportVerificationEvent[];
    feedback_rated: boolean;
    answer_preview: string;
    error: string;
}

export interface PersonaTechnicalTurn {
    turn: number;
    thought: string | null;
    actions: PersonaTechnicalTool[];
}

export interface PersonaTurnThought {
    turn: number;
    thought: string;
    action_labels: string[];
}

export interface PersonaTimelineStep {
    step_index: number;
    sim_time: string | null;
    zone: string | null;
    time_band: string | null;
    unread_messages: number | null;
    open_incidents_owned: number | null;
    step_summary: string;
    step_summary_matches_first_episode?: boolean;
    end_reason: string;
    thoughts: string[];
    turn_thoughts?: PersonaTurnThought[];
    episodes: PersonaMemoryEpisode[];
    workspace_actions: PersonaWorkspaceAction[];
    web_events: PersonaTimelineEvent[];
    atlas_events: PersonaTimelineEvent[];
    comm_events: PersonaTimelineEvent[];
    causal_turns?: PersonaCausalTurn[];
    post_step_events?: PersonaTimelineEvent[];
    related_incidents: UrbanIncident[];
    technical_turns: PersonaTechnicalTurn[];
    technical_turn_count: number;
    technical_tool_count: number;
    attention_narrowed?: boolean;
    attention_event?: AttentionNarrowingEvent | null;
}

export interface PersonaNoteFile {
    path: string;
    size_bytes: number;
    content: string;
}

export interface PersonaTodoItem {
    id: string;
    title: string;
    kind?: string;
    status: string;
    priority?: number;
    blocking_reason?: string | null;
    notes?: string;
}

export interface PersonaTimelineResponse {
    web_app_name?: string;
    agent: {
        agent_id: number;
        full_name: string;
        role_code: string;
        role_title: string;
        department: string;
        group_type: "BQL" | "RESIDENT";
        home_zone: string;
        software_access_enabled: boolean;
    };
    summary: {
        total_steps: number;
        thoughts_steps_count?: number;
        episodes_count: number;
        web_events_count: number;
        loading_screenshots_count?: number;
        atlas_events_count: number;
        comm_events_count: number;
        support_threads_count?: number;
        related_incidents_count: number;
        notes_count: number;
        todos_count: number;
        identity_revisions_count?: number;
        epistemic_known_count?: number;
        epistemic_learned_count?: number;
        epistemic_unknown_count?: number;
        routine_disruptions_count?: number;
        reflections_count?: number;
        max_reflection_depth?: number;
        post_tool_lessons_count?: number;
        attention_narrowed_count?: number;
    };
    steps: PersonaTimelineStep[];
    support_threads?: PersonaSupportThread[];
    memory_md: string;
    episodes?: PersonaMemoryEpisode[];
    reflections?: ReflectionNodeItem[];
    attention_events?: AttentionNarrowingEvent[];
    todos: PersonaTodoItem[];
    notes: PersonaNoteFile[];
    all_related_incidents: UrbanIncident[];
    identity_spec?: PersonIdentitySpec | null;
    identity_l2_current?: IdentityL2State | null;
    identity_l2_history?: IdentityL2HistoryEntry[];
    epistemic_map?: EpistemicMapSnapshot | null;
    routine_disruptions?: RoutineDisruptionEntry[];
    mind_pulses?: Array<{
        step: number;
        sim_time: string;
        activity_category: string;
        activity_label: string;
        emotion_tag: string;
        sentiment_valence: "positive" | "neutral" | "negative";
        satisfaction_pct: number;
        frustration_pct: number;
        inner_voice: string;
    }>;
    activity_sentiment_summary?: ResearchCategoryBreakdownItem[];
    debrief_summary?: {
        metrics?: Record<string, number>;
        incidents?: Array<Record<string, unknown>>;
        reflection?: string;
    } | null;
    research_dashboard_answers?: Array<{
        dashboard_id: string;
        dashboard_name: string;
        research_topic?: string;
        generated_at?: string;
        overall_happy_pct: number;
        overall_frustration_pct: number;
        overall_sentiment: "positive" | "mixed" | "negative";
        headline_quote: string;
        answers: Array<Record<string, unknown>>;
    }>;
}

export interface ResearchTargetSelector {
    mode: "custom_agents" | "group_type" | "role_codes" | "departments" | "software_access" | "all";
    agent_ids: number[];
    group_types: string[];
    role_codes: string[];
    departments: string[];
    software_access_only: boolean | null;
    exclude_agent_ids: number[];
}

export interface ResearchActivityCategory {
    key: string;
    label: string;
    description?: string;
}

export interface ResearchInstrumentQuestion {
    id: string;
    label: string;
    category_key: string;
    prompt: string;
    metric_type: "likert_1_7" | "percent_0_100" | "sentiment_choice" | "open_text";
    scale_min: number;
    scale_max: number;
    polarity: "positive_high" | "negative_high" | "neutral";
    options: string[];
    require_verbatim_quote: boolean;
}

export interface ResearchDashboardConfig {
    id: string;
    project_id: string;
    name: string;
    description: string;
    research_topic: string;
    enabled: boolean;
    auto_run_post_simulation: boolean;
    tone_mode: "candid_unfiltered" | "balanced_professional";
    target_selector: ResearchTargetSelector;
    activity_categories: ResearchActivityCategory[];
    questions: ResearchInstrumentQuestion[];
    sort_order: number;
    created_at?: string;
    updated_at?: string;
    matched_count?: number;
    matched_agent_ids?: number[];
    matched_preview_names?: string[];
}

export interface ResearchDashboardConfigInput {
    name: string;
    description: string;
    research_topic: string;
    enabled: boolean;
    auto_run_post_simulation: boolean;
    tone_mode: "candid_unfiltered" | "balanced_professional";
    target_selector: ResearchTargetSelector;
    activity_categories: ResearchActivityCategory[];
    questions: ResearchInstrumentQuestion[];
    sort_order?: number;
}

export interface ResearchCategoryBreakdownItem {
    category_key: string;
    category_label: string;
    responses_count?: number;
    live_pulses_count?: number;
    pulses_count?: number;
    happy_pct_mean: number;
    frustration_pct_mean: number;
    positive_pct: number;
    mixed_pct?: number;
    neutral_pct?: number;
    negative_pct: number;
    top_negative_quote?: { agent_id?: number; full_name?: string; frustration_pct?: number; quote: string } | null;
    top_positive_quote?: { agent_id?: number; full_name?: string; happy_pct?: number; quote: string } | null;
}

export interface ResearchDashboardRunResult {
    schema_version: number;
    dashboard_id: string;
    dashboard_name: string;
    research_topic: string;
    tone_mode: string;
    cohort_meta: {
        matched_n: number;
        responded_n: number;
        target_agent_ids: number[];
        target_selector: ResearchTargetSelector;
        target_summary_vi: string;
        zero_mutation_verified_all: boolean;
        model_used: string;
        llm_role: string;
        generated_at: string;
    };
    overall_kpis: {
        happy_pct_mean: number | null;
        frustration_pct_mean: number | null;
        negative_personas_count: number;
        positive_personas_count: number;
        mixed_personas_count: number;
    };
    category_breakdown: ResearchCategoryBreakdownItem[];
    question_summaries: Array<{
        question_id: string;
        label: string;
        category_key: string;
        category_label: string;
        metric_type: string;
        scale_min: number;
        scale_max: number;
        polarity: string;
        respondents_n: number;
        score_mean: number | null;
        score_median: number | null;
        score_min: number | null;
        score_max: number | null;
        happy_pct_mean: number | null;
        frustration_pct_mean: number | null;
        positive_pct: number;
        mixed_pct: number;
        negative_pct: number;
    }>;
    notable_quotes: {
        most_frustrated: Array<{
            agent_id: number;
            full_name: string;
            role_title?: string;
            happy_pct: number;
            frustration_pct: number;
            quote: string;
        }>;
        most_satisfied: Array<{
            agent_id: number;
            full_name: string;
            role_title?: string;
            happy_pct: number;
            frustration_pct: number;
            quote: string;
        }>;
    };
    persona_matrix: Array<{
        agent_id: number;
        full_name: string;
        role_code: string;
        role_title: string;
        department: string;
        overall_happy_pct: number;
        overall_frustration_pct: number;
        overall_sentiment: "positive" | "mixed" | "negative";
        headline_quote: string;
        zero_mutation_verified: boolean;
        workspace_sha256?: string;
        used_fallback?: boolean;
        answers: Array<{
            question_id: string;
            category_key: string;
            score: number | null;
            happy_pct: number;
            frustration_pct: number;
            sentiment_label: "positive" | "mixed" | "negative";
            emotion_tags: string[];
            candid_thought: string;
            cited_evidence: string[];
        }>;
    }>;
    live_activity_sentiments?: {
        total_pulses: number;
        categories: ResearchCategoryBreakdownItem[];
    };
}

export interface RunResearchDashboardEntry {
    dashboard: ResearchDashboardConfig;
    result: ResearchDashboardRunResult | null;
    live_activity_sentiments: {
        total_pulses: number;
        categories: ResearchCategoryBreakdownItem[];
    };
}

export interface NullableMetric {
    value: number | null;
    status: string;
}

export interface AxisCohortStat {
    mean: number | null;
    valid_n: number;
    eligible_bql_n: number;
}

export interface AgentFrictionTag {
    stage: string;
    label: string;
    count: number;
    sample_seqs: number[];
}

export interface AgentCompetencyRow {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    department: string;
    interaction_mode: "write_ops" | "oversight" | string;
    miller_level: "M0" | "M1" | "M2" | "M3" | "M4";
    miller_gate_reasons: string[];
    flags: string[];
    safety_violation: boolean;
    blocked_by_readonly_policy: number;
    blocked_by_unsafe_action: number;
    metrics: {
        effectiveness: NullableMetric;
        lostness_l_first: NullableMetric;
        cskh_conversion: NullableMetric;
        normalized_change_c: NullableMetric;
    };
    diagnostic_index: number | null;
    non_compensatory_warning: string | null;
    quiz: {
        pre_score_pct: number | null;
        post_score_pct: number | null;
        pre_epistemic_honesty_rate: number | null;
        partial_data: boolean;
    };
    activity: {
        login_ok: number;
        succeeded_web_ops: number;
        non_login_web_actions: number;
        failed_web_attempts: number;
        write_ops_count: number;
        unique_target_modules: string[];
        atlas_asks_total: number;
        atlas_asks_ok: number;
        atlas_converted: number;
        incident_manage_count: number;
        comm_count: number;
        thought_count: number;
    };
    retention: {
        has_retention: boolean;
        notes_files_count: number;
        notes_bytes: number;
        memory_md_bytes: number;
        episodes_count: number;
    };
    friction_tags: AgentFrictionTag[];
    debrief?: AgentDebriefData | null;
}

export interface DebriefEvidenceAnchor {
    seq: number;
    stream: string;
    action: string;
    ok: boolean;
    url: string | null;
    screenshot_path: string | null;
    summary: string;
}

export interface DebriefIncidentItem {
    incident_idx: number;
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    context_task: string;
    screen_or_url: string;
    what_happened: string;
    cskh_outcome: string;
    root_cause_category: "KNOWLEDGE_GAP" | "SOFTWARE_UX_BUG" | "WORKFLOW_FRICTION" | string;
    severity: "S1_CRITICAL" | "S2_HIGH" | "S3_MEDIUM" | string;
    suggestion: string;
    grounding_status: "VERIFIED_BY_LOG" | "UNGROUNDED_SELF_REPORT" | string;
    evidence_anchors: DebriefEvidenceAnchor[];
}

export interface AgentDebriefData {
    umux_capabilities: number | null;
    umux_ease: number | null;
    umux_lite_score: number | null;
    seq_ease: number | null;
    workload_effort: number | null;
    workload_frustration: number | null;
    workload_effort_100: number | null;
    workload_frustration_100: number | null;
    workload_subset_100: number | null;
    cskh_accuracy: number | null;
    cskh_helpfulness: number | null;
    cskh_quality: number | null;
    cskh_status: "VALID" | "NO_CSKH_ASK" | "CSKH_ALL_FAILED" | string;
    bias_flags: string[];
    incidents: DebriefIncidentItem[];
    reflection_vi: string;
    parse_failed: boolean;
}

export interface SociologicalDebriefSummary {
    available: boolean;
    status: "NOT_AVAILABLE" | "PARTIAL" | "COMPLETE" | string;
    respondents_n: number;
    eligible_bql_n: number;
    parse_failures_count: number;
    umux_lite_mean: number | null;
    seq_mean: number | null;
    workload_effort_mean_100: number | null;
    workload_frustration_mean_100: number | null;
    workload_subset_mean_100: number | null;
    cskh_quality_mean: number | null;
    cskh_valid_n: number;
    cskh_all_failed_n: number;
    bias_warnings_count: number;
    cit_total_count: number;
    cit_verified_count: number;
    actionable_backlog: {
        knowledge_gaps: DebriefIncidentItem[];
        software_ux_bugs: DebriefIncidentItem[];
        workflow_frictions: DebriefIncidentItem[];
    };
}

export interface ExcludedAgentInfo {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    group_type: string;
    exclude_reason: string;
}

export interface CompetencyReport {
    schema_version: string;
    generated_at: string;
    participant_source: string;
    guardrail_mode: string;
    latest_seq: number;
    run_models: string[];
    run_model_families: string[];
    methodology: {
        framework: string;
        references: string[];
    };
    cohort_summary: {
        eligible_bql_n: number;
        excluded_count: number;
        miller_distribution: Record<"M0" | "M1" | "M2" | "M3" | "M4", number>;
        safety_violations_count: number;
        retention_active_count: number;
        axes: {
            effectiveness: AxisCohortStat;
            lostness_l_first: AxisCohortStat;
            cskh_conversion: AxisCohortStat;
            normalized_change_c: AxisCohortStat;
        };
        quiz_summary: {
            available: boolean;
            status: string;
            assessment_mode: string;
            partial_data: boolean;
            pre_avg_pct: AxisCohortStat;
            post_avg_pct: AxisCohortStat;
            epistemic_honesty_avg: AxisCohortStat;
        };
        sociological_debrief?: SociologicalDebriefSummary;
    };
    sociological_debrief?: SociologicalDebriefSummary;
    agents: AgentCompetencyRow[];
    excluded_agents: ExcludedAgentInfo[];
}

export interface AiAuditStatusInfo {
    run_id?: string;
    status: "IDLE" | "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED" | "INTERRUPTED_ON_RESTART" | string;
    version?: number;
    latest_version?: number | null;
    result_file?: string | null;
    judge_config_id?: string;
    judge_config_name?: string;
    judge_provider?: string;
    judge_model?: string;
    judge_model_family?: string;
    run_models?: string[];
    run_model_families?: string[];
    same_family_bias_warning?: boolean;
    as_of_run_status?: string;
    as_of_step_count?: number;
    as_of_latest_seq?: number;
    agents_total?: number;
    agents_completed?: number;
    error?: string | null;
    started_at?: string;
    updated_at?: string;
    completed_at?: string;
}

export interface AiAuditCitation {
    seq: number | null;
    step_index: number | null;
    quote: string;
    verified: boolean;
    flag: string | null;
}

export interface AiAuditAgentItem {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    miller_level: string;
    parse_ok: boolean;
    scores: {
        navigation_mastery: number | null;
        procedure_accuracy: number | null;
        help_seeking_efficiency: number | null;
        closed_loop_execution: number | null;
    };
    primary_root_cause: string;
    root_causes: Array<{ category: string; title: string; detail: string }>;
    summary_vi: string;
    recommendations: string[];
    citations: AiAuditCitation[];
    unverified_citations_count: number;
    flags: string[];
}

export interface AiAuditRootCauseEntry {
    agent_id: number;
    full_name: string;
    role_title: string;
    title: string;
    detail: string;
}

export interface AiAuditResult {
    schema_version: string;
    run_id: string;
    version: number;
    completed_at: string;
    judge: {
        config_id: string;
        config_name: string;
        provider: string;
        model: string;
        model_family: string;
    };
    run_models: string[];
    run_model_families: string[];
    same_family_bias_warning: boolean;
    snapshot_boundary: {
        as_of_run_status: string;
        as_of_step_count: number;
        as_of_latest_seq: number;
    };
    judge_usage: {
        calls: number;
        input_tokens: number;
        cached_input_tokens: number;
        output_tokens: number;
        cost_usd: number;
        note: string;
    };
    unverified_citations_total: number;
    root_cause_groups: {
        ui_ux_friction: AiAuditRootCauseEntry[];
        cskh_knowledge_gap: AiAuditRootCauseEntry[];
        agent_execution_error: AiAuditRootCauseEntry[];
    };
    agent_audits: AiAuditAgentItem[];
}

export interface AiAuditStateResponse {
    status: AiAuditStatusInfo;
    versions: number[];
    latest_version: number | null;
    selected_version: number | null;
    latest_result: AiAuditResult | null;
    selected_result: AiAuditResult | null;
}

async function requestJson<T>(url: string, options: RequestInit = {}): Promise<T> {
    const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
    const headers: Record<string, string> = isFormData
        ? { ...(options.headers as Record<string, string> | undefined) }
        : { "Content-Type": "application/json", ...(options.headers as Record<string, string> | undefined) };

    const resp = await fetchCustom(url, { ...options, headers });
    const text = await resp.text();
    let parsed: Record<string, unknown> = {};
    if (text) {
        try {
            parsed = JSON.parse(text) as Record<string, unknown>;
        } catch {
            parsed = {};
        }
    }
    if (!resp.ok) {
        const msg =
            (typeof parsed.detail === "string" && parsed.detail) ||
            (typeof parsed.error === "string" && parsed.error) ||
            `HTTP ${resp.status}: Yêu cầu không thành công`;
        throw new Error(msg);
    }
    return parsed as unknown as T;
}

export function getScreenshotUrl(projectId: string, runId: string, filename: string): string {
    return `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/screenshots/${encodeURIComponent(filename)}`;
}

export function getZoneMapImageUrl(projectId: string, versionKey?: string): string {
    const base = `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/map-image`;
    return versionKey ? `${base}?v=${encodeURIComponent(versionKey)}` : base;
}

export function getRunMapImageUrl(projectId: string, runId: string, versionKey?: string): string {
    const base = `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/map-image`;
    return versionKey ? `${base}?v=${encodeURIComponent(versionKey)}` : base;
}

export interface RubricRoleRule {
    role_code: string;
    label: string;
    interaction_mode: "write_ops" | "oversight";
    target_url_patterns: string[];
    expected_min_steps: number;
    min_actions_for_lostness: number;
    expected_target_modules_for_m3: number;
}

export interface RubricQuizQuestion {
    id: string;
    topic: string;
    skill_domain: string;
    prompt_stem: string;
    options: {
        OPT_A: string;
        OPT_B: string;
        OPT_C: string;
        OPT_D: string;
        [key: string]: string;
    };
    correct_choice: "OPT_A" | "OPT_B" | "OPT_C" | "OPT_D";
}

export interface CompetencyRubricData {
    version: string;
    roles: Record<string, RubricRoleRule>;
    quiz_questions: RubricQuizQuestion[];
}

export interface LlmConfigListItem {
    id: string;
    name: string;
    description?: string;
    config?: Array<{
        provider?: string;
        model?: string;
        coder_model?: string;
        thinking?: string;
        reasoning_effort?: string;
        has_api_key?: boolean;
    }>;
}

export interface StampPresetItem {
    id: string;
    label: string;
    description: string;
    zone_types: string[];
    recommended_scale: number;
    anchor_x: number;
    anchor_y: number;
    preview_svg_data_url: string;
}

export type Model3DArchetype =
    | "residential_tower"
    | "lobby_pavilion"
    | "office_block"
    | "security_gate"
    | "technical_house"
    | "utility_complex"
    | "commercial_plaza";

export type Model3DRoofStyle =
    | "flat_parapet"
    | "hip_tile"
    | "gable_tile"
    | "sloped_metal"
    | "glass_skylight"
    | "garden_terrace";

export type Model3DWindowStyle =
    | "punched_blue"
    | "curtain_glass"
    | "ribbon_horizontal"
    | "warm_residential";

export interface Model3DCustomBlock {
    shape: "box" | "cylinder" | "prism";
    x: number;
    y: number;
    z: number;
    w: number;
    h: number;
    d: number;
    color: string;
}

export interface ParametricBuilding3DSpec {
    schema_version: number;
    archetype: Model3DArchetype | string;
    footprint_ratio: { w: number; d: number };
    podium: {
        enabled: boolean;
        floors: number;
        width_scale: number;
        color: string;
        glass_lobby: boolean;
    };
    tower: {
        floors: number;
        floor_height: number;
        body_color: string;
        trim_color: string;
        accent_band_every: number;
        setback_top_floors: number;
    };
    roof: {
        style: Model3DRoofStyle | string;
        color: string;
        height: number;
        props: string[];
    };
    facade: {
        window_cols: number;
        window_style: Model3DWindowStyle | string;
        window_color: string;
        balconies: {
            enabled: boolean;
            depth: number;
            railing_color: string;
        };
        entrance_canopy: {
            enabled: boolean;
            side: "south" | "north" | "east" | "west" | string;
            color: string;
        };
    };
    custom_blocks: Model3DCustomBlock[];
    style_notes: string;
}

export interface Model3DPresetSpec {
    id: string;
    label: string;
    description: string;
    zone_types: string[];
    spec: ParametricBuilding3DSpec;
}

export interface Model3DGenerateResponse {
    success?: boolean;
    spec: ParametricBuilding3DSpec;
    model_used: string;
    provider: string;
    used_reference_image: boolean;
    vision_notes?: string | null;
    raw_warning?: string | null;
    zone?: UrbanSimZone;
}

export interface StampCatalogResponse {
    success?: boolean;
    stamp_llm_config_id: string | null;
    stamp_model_override: string | null;
    presets: StampPresetItem[];
    presets_3d?: Model3DPresetSpec[];
    providers: LlmConfigListItem[];
}

export interface StampProviderModelsResponse {
    success?: boolean;
    config_id: string | null;
    config_name: string;
    provider: string;
    base_url: string;
    default_model: string;
    live_fetched: boolean;
    fetch_error: string | null;
    image_models: string[];
    llm_svg_models: string[];
}

export interface StampGenerateResponse {
    success?: boolean;
    preview_data_url: string;
    mime_type: string;
    ext: string;
    width: number;
    height: number;
    generation_mode: "ai_raster" | "ai_svg" | "ai_raster_ref" | "ai_svg_ref" | string;
    reference_strategy_used?: string;
    vision_notes?: string | null;
    model_used: string;
    provider: string;
    prompt_used: string;
}

export interface StampReferenceAnalyzeResponse {
    success?: boolean;
    architectural_summary: string;
    model_used: string;
    provider: string;
    width: number;
    height: number;
}

export interface StampGenerate4AnglesResponse {
    success?: boolean;
    zone: UrbanSimZone;
    generated_angles: number[];
    failed_angles: Record<string, string>;
    model_used: string;
    provider: string;
}

export interface PlaybackMapMeta {
    has_digital_map: boolean;
    has_map_image: boolean;
    image_url: string | null;
    map_aspect_ratio: number;
    map_width_m: number;
}

export interface PlaybackZoneItem {
    id?: string;
    zone_key: string;
    name: string;
    zone_type: string;
    center_x_pct?: number | null;
    center_y_pct?: number | null;
    polygon_points?: PolygonPoint[] | null;
    fill_color?: string | null;
    stamp_image_url?: string | null;
    stamp_angle_urls?: Record<string, string> | null;
    stamp_scale?: number;
    stamp_anchor_x?: number;
    stamp_anchor_y?: number;
    stamp_source?: string | null;
    stamp_prompt?: string | null;
    stamp_model?: string | null;
    stamp_version?: number;
    model_3d_spec?: ParametricBuilding3DSpec | null;
    model_3d_glb_url?: string | null;
    model_3d_source?: string | null;
    model_3d_model?: string | null;
    model_3d_version?: number;
}

export interface PlaybackAgentMeta {
    agent_id: number;
    full_name: string;
    role_code: string;
    role_title: string;
    group_type: "BQL" | "RESIDENT" | "EMERGENCY_STANDBY" | string;
    activation_mode?: "always_active" | "standby_reserve" | string;
    avatar_icon: string;
    home_zone: string;
    home_x_pct: number;
    home_y_pct: number;
    identity_l0_traits?: string[];
    identity_l1_summary?: string;
}

export interface PlaybackTickAgentState {
    zone: string;
    x_pct: number;
    y_pct: number;
    checkpoint_key: string;
    activity: string;
    lifecycle_status?: string;
    unread_messages: number;
    open_incidents_owned: number;
    energy: number | null;
    stress: number | null;
    health: number | null;
    fatigue: number | null;
    mood: number | null;
    life_state: LifeState | string;
    inner_thought?: string | null;
    thought_source?: "gpu_stance" | "whisper" | "reflection" | "react" | "episode" | null;
    active_llm_role?: string | null;
    active_llm_model?: string | null;
    chosen_impulse?: string | null;
    emotion_tag?: string | null;
    patience_remaining?: number | null;
    contradiction_triggered?: string | null;
    behavioral_lane?: "dedicated_gpu" | "calibrated_fallback" | "disabled" | string | null;
    attention_narrowed?: boolean;
    routine_disrupted?: boolean;
    routine_disruption_reason?: string | null;
    awareness_channel?: string | null;
    awareness_summary?: string | null;
    reflection_flash?: AgentReflectionFlash | null;
    whisper_flash?: AgentWhisperFlash | null;
    say_do_flag?: AgentSayDoFlag | null;
    l2_currently?: string | null;
    l2_concerns?: string[];
    recalled_memories?: AgentRecalledMemoryItem[];
}

export interface PlaybackTickEnvMetrics {
    total_messages: number;
    total_incidents: number;
    open_incidents: number;
    resolved_incidents: number;
}

export interface PlaybackTickActiveEvent {
    event_id: string;
    template_key: string;
    name: string;
    current_phase?: string;
    severity?: number;
    applied_tick?: number | null;
    source?: string;
    target_zones: string[];
}

export interface PlaybackInjectedEventMarker {
    event_id: string;
    command_id?: string | null;
    name: string;
    template_key: string;
    target_zones: string[];
    severity: number;
    injection_tier?: string;
    applied_tick?: number | null;
    sim_time?: string | null;
    sim_epoch_ms: number;
    note?: string;
}

export interface PlaybackTick {
    step_index: number;
    t_ms: number;
    next_t_ms: number;
    duration_ms: number;
    env_metrics: PlaybackTickEnvMetrics;
    zone_hazards: Record<string, WorldZoneHazardInfo>;
    blocked_zones: string[];
    closed_checkpoints: string[];
    active_events: PlaybackTickActiveEvent[];
    agents: Record<string, PlaybackTickAgentState>;
}

export interface PlaybackMovementSegment {
    seq: number;
    agent_id: number;
    action: string;
    from_zone: string;
    to_zone: string;
    checkpoint_key?: string | null;
    checkpoint_name?: string | null;
    icon_emoji?: string | null;
    activity: string;
    polyline: PolygonPoint[];
    in_transit: boolean;
    depart_ms: number;
    arrive_ms: number;
    paced_depart_ms: number;
    paced_arrive_ms: number;
}

export interface PlaybackEventCue {
    seq: number;
    stream: string;
    action: string;
    agent_id: number | null;
    agent_name: string;
    recipient_id: number | null;
    recipient_name: string | null;
    zone_key: string | null;
    ok: boolean;
    summary: string;
    url: string | null;
    error_code: string | null;
    ticket_id: string | null;
    incident_id: string | null;
    screenshot_url: string | null;
    screenshot_status: "READY" | "LOADING_TIMEOUT" | "LOADING_SPLASH_SUSPECTED" | "MISSING" | "BLOCKED_UNSAFE" | string | null;
    sim_epoch_ms: number;
    paced_epoch_ms: number;
}

export interface PlaybackHotspot {
    seq: number;
    kind: string;
    label: string;
    agent_id?: number | null;
    step_index?: number | null;
    sim_epoch_ms: number;
    paced_epoch_ms: number;
}

export interface PlaybackInterval {
    start_ms: number;
    end_ms: number;
}

export interface RunPlaybackStats {
    total_ticks: number;
    total_movements: number;
    total_events_count: number;
    returned_events_count: number;
    truncated_events: boolean;
    total_screenshots: number;
}

export interface RunPlaybackMeta {
    project_id: string;
    project_name: string;
    run_id: string;
    run_status: string;
    step_count: number;
    total_steps: number;
    tick_seconds: number;
    tz_offset_minutes: number;
    start_ms: number;
    end_ms: number;
    web_app_enabled: boolean;
    web_app_name: string;
    scientific_truth?: RunScientificTruthSummary | null;
    stats: RunPlaybackStats;
}

export interface RunPlaybackPayload {
    success?: boolean;
    meta: RunPlaybackMeta;
    map: PlaybackMapMeta;
    zones: PlaybackZoneItem[];
    checkpoints: UrbanSimCheckpoint[];
    agents: PlaybackAgentMeta[];
    ticks: PlaybackTick[];
    movement_segments: PlaybackMovementSegment[];
    event_cues: PlaybackEventCue[];
    hotspots: PlaybackHotspot[];
    injected_events?: PlaybackInjectedEventMarker[];
    standby_timeline?: Array<{
        step_index: number;
        sim_epoch_ms: number;
        agents: Record<string, { status: string; target_zone?: string | null; vehicle_code?: string | null; category?: string }>;
    }>;
    physical_assets_timeline?: Array<PhysicalAssetsLiveSnapshot & { sim_epoch_ms?: number }>;
    standby_dispatches?: Array<{
        agent_id: number;
        unit_key?: string;
        category?: string;
        target_zone?: string | null;
        vehicle_code?: string | null;
        sim_epoch_ms: number;
        status: string;
    }>;
    active_intervals: {
        raw: PlaybackInterval[];
        paced: PlaybackInterval[];
    };
}

export const urbanSimApi = {
    listLlmConfigs: async (): Promise<LlmConfigListItem[]> => {
        const res = await requestJson<{ data?: LlmConfigListItem[] }>("/api/llm-configs");
        return res.data || [];
    },
    listProjects: async (): Promise<UrbanSimProjectSummary[]> => {
        const res = await requestJson<{ items: UrbanSimProjectSummary[] }>(`${API_BASE}/projects`);
        return res.items || [];
    },
    listWebAppPresets: async (): Promise<Record<WebAppPresetKey, WebAppProfile>> => {
        const res = await requestJson<{ presets: Record<WebAppPresetKey, WebAppProfile> }>(
            `${API_BASE}/projects/web-app-presets`
        );
        return res.presets;
    },
    getWebAppProfile: async (projectId: string): Promise<WebAppProfile> => {
        const res = await requestJson<{ web_app_profile: WebAppProfile }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/web-app-profile`
        );
        return res.web_app_profile;
    },
    updateWebAppProfile: async (
        projectId: string,
        payload: Partial<WebAppProfile>
    ): Promise<{ web_app_profile: WebAppProfile; project: UrbanSimProjectSummary }> => {
        return requestJson<{ web_app_profile: WebAppProfile; project: UrbanSimProjectSummary }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/web-app-profile`,
            {
                method: "PUT",
                body: JSON.stringify(payload),
            }
        );
    },
    createProject: async (
        payload: Partial<UrbanSimProjectSummary> & {
            slug: string;
            name: string;
            web_app_preset?: WebAppPresetKey;
            domain_pack_key?: string | null;
            enable_physical_assets?: boolean;
            seed_mulberrylane_template?: boolean;
        }
    ): Promise<UrbanSimProjectSummary> => {
        const res = await requestJson<{ project: UrbanSimProjectSummary }>(`${API_BASE}/projects`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
        return res.project;
    },
    getProject: async (projectId: string): Promise<UrbanSimProjectSummary> => {
        const res = await requestJson<{ project: UrbanSimProjectSummary }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}`);
        return res.project;
    },
    updateProject: async (
        projectId: string,
        payload: Partial<Omit<UrbanSimProjectSummary, "humanity_mechanics_config">> & {
            humanity_mechanics_config?: Partial<HumanityMechanicsConfig> | null;
        }
    ): Promise<UrbanSimProjectSummary> => {
        const res = await requestJson<{ project: UrbanSimProjectSummary }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}`, {
            method: "PATCH",
            body: JSON.stringify(payload),
        });
        return res.project;
    },
    getPreflight: async (projectId: string): Promise<PreflightReport> => {
        const res = await requestJson<{ preflight: PreflightReport }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/preflight`);
        return res.preflight;
    },
    listPersonas: async (projectId: string): Promise<UrbanSimPersona[]> => {
        const res = await requestJson<{ items: UrbanSimPersona[] }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/personas`);
        return res.items || [];
    },
    createPersona: async (projectId: string, payload: Record<string, unknown>): Promise<UrbanSimPersona> => {
        const res = await requestJson<{ persona: UrbanSimPersona }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/personas`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
        return res.persona;
    },
    updatePersona: async (projectId: string, personaId: string, payload: Record<string, unknown>): Promise<UrbanSimPersona> => {
        const res = await requestJson<{ persona: UrbanSimPersona }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/${encodeURIComponent(personaId)}`, {
            method: "PATCH",
            body: JSON.stringify(payload),
        });
        return res.persona;
    },
    deletePersona: async (projectId: string, personaId: string): Promise<void> => {
        await requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/${encodeURIComponent(personaId)}`, {
            method: "DELETE",
        });
    },
    samplePersonasPsych: async (
        projectId: string,
        payload: { seed: number; overwrite_manual?: boolean; persona_ids?: string[] }
    ): Promise<{
        seed: number;
        overwrite_manual: boolean;
        sampled_count: number;
        population_hash: string;
        personas: UrbanSimPersona[];
    }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/sample-psych`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
    },
    getAtlasConfig: async (projectId: string): Promise<UrbanSimAtlasConfig> => {
        const res = await requestJson<{ atlas: UrbanSimAtlasConfig }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/atlas`);
        return res.atlas;
    },
    updateAtlasConfig: async (projectId: string, payload: Record<string, unknown>): Promise<UrbanSimAtlasConfig> => {
        const res = await requestJson<{ atlas: UrbanSimAtlasConfig }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/atlas`, {
            method: "PUT",
            body: JSON.stringify(payload),
        });
        return res.atlas;
    },
    testAtlasConnection: async (projectId: string, payload?: { atlas_api_url?: string; atlas_api_key?: string }): Promise<AtlasTestResult> => {
        return requestJson<AtlasTestResult>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/atlas/test-connection`, {
            method: "POST",
            body: JSON.stringify(payload || {}),
        });
    },
    listAvailableSkills: async (): Promise<UrbanSimSkillOption[]> => {
        const res = await requestJson<{ items: UrbanSimSkillOption[] }>(`${API_BASE}/available-skills`);
        return res.items || [];
    },
    assignZonePersonas: async (
        projectId: string,
        zoneId: string,
        personaIds: string[],
        fallbackZoneKey?: string
    ): Promise<{
        zone: UrbanSimZone;
        assigned_persona_ids: string[];
        reassigned_out_count: number;
        fallback_zone_key?: string | null;
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/personas`,
            {
                method: "PUT",
                body: JSON.stringify({
                    persona_ids: personaIds,
                    fallback_zone_key: fallbackZoneKey || null,
                }),
            }
        );
    },
    listZones: async (
        projectId: string
    ): Promise<{
        has_zone_map_image: boolean;
        has_digital_map?: boolean;
        map_prompt?: string;
        map_width?: number | null;
        map_height?: number | null;
        map_aspect_ratio?: number;
        map_image_version?: number;
        items: UrbanSimZone[];
    }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/zones`);
    },
    createZone: async (
        projectId: string,
        payload: {
            zone_key: string;
            name: string;
            zone_type: ZoneType;
            description?: string;
            ambient_signals?: string;
            sort_order?: number;
            center_x_pct?: number;
            center_y_pct?: number;
            polygon_points?: PolygonPoint[];
            fill_color?: string;
        }
    ): Promise<UrbanSimZone> => {
        const res = await requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
        return res.zone;
    },
    updateZone: async (
        projectId: string,
        zoneId: string,
        payload: {
            zone_key?: string;
            name?: string;
            zone_type?: ZoneType;
            description?: string;
            ambient_signals?: string;
            sort_order?: number;
            center_x_pct?: number;
            center_y_pct?: number;
            polygon_points?: PolygonPoint[] | null;
            fill_color?: string;
        }
    ): Promise<UrbanSimZone> => {
        const res = await requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}`,
            {
                method: "PATCH",
                body: JSON.stringify(payload),
            }
        );
        return res.zone;
    },
    deleteZone: async (
        projectId: string,
        zoneId: string,
        reassignTo?: string,
        clearOrphanedCheckpoints = false
    ): Promise<{ deleted_id: string; reassigned_personas: number }> => {
        const params = new URLSearchParams();
        if (reassignTo) params.set("reassign_to", reassignTo);
        if (clearOrphanedCheckpoints) params.set("clear_orphaned_checkpoints", "true");
        const qs = params.toString() ? `?${params.toString()}` : "";
        return requestJson<{ deleted_id: string; reassigned_personas: number }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}${qs}`,
            {
                method: "DELETE",
            }
        );
    },
    uploadZoneMapImage: async (
        projectId: string,
        file: File
    ): Promise<{
        filename: string;
        size_bytes: number;
        map_width?: number;
        map_height?: number;
        map_aspect_ratio?: number;
        map_image_version?: number;
        aspect_ratio_changed?: boolean;
    }> => {
        const form = new FormData();
        form.append("file", file);
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/map-image`, {
            method: "POST",
            body: form,
        });
    },
    deleteZoneMapImage: async (
        projectId: string,
        clearOrphanedCheckpoints = false
    ): Promise<void> => {
        const qs = clearOrphanedCheckpoints ? "?clear_orphaned_checkpoints=true" : "";
        await requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/map-image${qs}`, {
            method: "DELETE",
        });
    },
    getStampCatalog: async (projectId: string): Promise<StampCatalogResponse> => {
        return requestJson<StampCatalogResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/stamps/catalog`
        );
    },
    getStampProviderModels: async (
        projectId: string,
        llmConfigId?: string | null
    ): Promise<StampProviderModelsResponse> => {
        const qs = llmConfigId ? `?llm_config_id=${encodeURIComponent(llmConfigId)}` : "";
        return requestJson<StampProviderModelsResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/stamps/provider-models${qs}`
        );
    },
    updateProjectStampSettings: async (
        projectId: string,
        payload: { stamp_llm_config_id?: string | null; stamp_model_override?: string | null }
    ): Promise<{ stamp_llm_config_id: string | null; stamp_model_override: string | null }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/stamps/settings`, {
            method: "PATCH",
            body: JSON.stringify(payload),
        });
    },
    analyzeZoneStampReference: async (
        projectId: string,
        zoneId: string,
        payload: {
            llm_config_id?: string | null;
            model_override?: string | null;
            reference_image_data_url: string;
        }
    ): Promise<StampReferenceAnalyzeResponse> => {
        return requestJson<StampReferenceAnalyzeResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp/analyze-reference`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    generateZoneStampPreview: async (
        projectId: string,
        zoneId: string,
        payload: {
            llm_config_id?: string | null;
            model_override?: string | null;
            generation_mode?: "auto" | "raster" | "svg";
            art_style?: "simile_pixel" | "illustrated_25d";
            custom_prompt?: string;
            reference_image_data_url?: string | null;
            reference_fidelity?: "balanced" | "strict" | "creative";
        }
    ): Promise<StampGenerateResponse> => {
        return requestJson<StampGenerateResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp/generate`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    generateZoneStamp4Angles: async (
        projectId: string,
        zoneId: string,
        payload: {
            llm_config_id?: string | null;
            model_override?: string | null;
            art_style?: "simile_pixel" | "illustrated_25d";
            angles?: Array<90 | 180 | 270>;
        }
    ): Promise<StampGenerate4AnglesResponse> => {
        return requestJson<StampGenerate4AnglesResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp/generate-4-angles`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    uploadZoneStamp: async (
        projectId: string,
        zoneId: string,
        file: Blob,
        filename: string,
        meta?: {
            angle?: 0 | 90 | 180 | 270;
            stamp_scale?: number;
            stamp_anchor_x?: number;
            stamp_anchor_y?: number;
            stamp_source?: string;
            stamp_prompt?: string;
            stamp_model?: string;
        }
    ): Promise<{ zone: UrbanSimZone }> => {
        const form = new FormData();
        form.append("file", file, filename);
        if (meta?.angle !== undefined) form.append("angle", String(meta.angle));
        if (meta?.stamp_scale !== undefined) form.append("stamp_scale", String(meta.stamp_scale));
        if (meta?.stamp_anchor_x !== undefined) form.append("stamp_anchor_x", String(meta.stamp_anchor_x));
        if (meta?.stamp_anchor_y !== undefined) form.append("stamp_anchor_y", String(meta.stamp_anchor_y));
        if (meta?.stamp_source) form.append("stamp_source", meta.stamp_source);
        if (meta?.stamp_prompt) form.append("stamp_prompt", meta.stamp_prompt);
        if (meta?.stamp_model) form.append("stamp_model", meta.stamp_model);
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp/upload`,
            {
                method: "POST",
                body: form,
            }
        );
    },
    applyZoneStampPreset: async (
        projectId: string,
        zoneId: string,
        payload: {
            preset_id: string;
            stamp_scale?: number;
            stamp_anchor_x?: number;
            stamp_anchor_y?: number;
        }
    ): Promise<{ zone: UrbanSimZone }> => {
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp/preset`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    updateZoneStampTransform: async (
        projectId: string,
        zoneId: string,
        payload: { stamp_scale?: number; stamp_anchor_x?: number; stamp_anchor_y?: number }
    ): Promise<{ zone: UrbanSimZone }> => {
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp`,
            {
                method: "PATCH",
                body: JSON.stringify(payload),
            }
        );
    },
    deleteZoneStamp: async (projectId: string, zoneId: string): Promise<{ zone: UrbanSimZone }> => {
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/stamp`,
            {
                method: "DELETE",
            }
        );
    },
    generateZone3DBlueprint: async (
        projectId: string,
        zoneId: string,
        payload: {
            prompt?: string;
            llm_config_id?: string | null;
            model?: string | null;
            reference_image_base64?: string | null;
            use_existing_stamp_as_reference?: boolean;
            auto_save?: boolean;
        }
    ): Promise<Model3DGenerateResponse> => {
        return requestJson<Model3DGenerateResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/model-3d/generate`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    saveZone3DSpec: async (
        projectId: string,
        zoneId: string,
        payload: {
            spec?: ParametricBuilding3DSpec;
            preset_id?: string;
            model_3d_source?: string;
            model_3d_model?: string;
        }
    ): Promise<{ zone: UrbanSimZone; spec?: ParametricBuilding3DSpec }> => {
        return requestJson<{ zone: UrbanSimZone; spec?: ParametricBuilding3DSpec }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/model-3d/spec`,
            {
                method: "PUT",
                body: JSON.stringify(payload),
            }
        );
    },
    uploadZone3DGlb: async (
        projectId: string,
        zoneId: string,
        file: File | Blob,
        filename = "model.glb"
    ): Promise<{ zone: UrbanSimZone }> => {
        const form = new FormData();
        form.append("file", file, filename);
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/model-3d/upload-glb`,
            {
                method: "POST",
                body: form,
            }
        );
    },
    deleteZone3DModel: async (projectId: string, zoneId: string): Promise<{ zone: UrbanSimZone }> => {
        return requestJson<{ zone: UrbanSimZone }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/${encodeURIComponent(zoneId)}/model-3d`,
            {
                method: "DELETE",
            }
        );
    },
    updateDigitalMapMeta: async (
        projectId: string,
        payload: { map_prompt?: string; map_aspect_ratio?: number }
    ): Promise<UrbanSimProjectSummary> => {
        const res = await requestJson<{ project: UrbanSimProjectSummary }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/digital-map`,
            {
                method: "PATCH",
                body: JSON.stringify(payload),
            }
        );
        return res.project;
    },
    exportDigitalMapGeoJson: async (projectId: string): Promise<Record<string, unknown>> => {
        return requestJson<Record<string, unknown>>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/digital-map/geojson`
        );
    },
    generateDigitalMap: async (
        projectId: string,
        payload: { map_prompt: string; use_image?: boolean; max_zones?: number }
    ): Promise<DigitalMapGenerateResponse> => {
        return requestJson<DigitalMapGenerateResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/digital-map/generate`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    applyDigitalMap: async (
        projectId: string,
        payload: {
            mode: "MERGE" | "REPLACE";
            map_prompt?: string;
            aspect_ratio?: number;
            zones: GeneratedMapZoneDraft[];
        }
    ): Promise<{ has_digital_map: boolean; zones: UrbanSimZone[] }> => {
        return requestJson<{ has_digital_map: boolean; zones: UrbanSimZone[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/digital-map/apply`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    saveZonesLayout: async (
        projectId: string,
        zones: Array<{
            id: string;
            polygon_points?: PolygonPoint[] | null;
            center_x_pct?: number;
            center_y_pct?: number;
            fill_color?: string;
        }>
    ): Promise<{ updated_count: number }> => {
        return requestJson<{ updated_count: number }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/layout`,
            {
                method: "PUT",
                body: JSON.stringify({ zones }),
            }
        );
    },
    generateZoneFromPoint: async (
        projectId: string,
        payload: { center_x_pct: number; center_y_pct: number; prompt: string }
    ): Promise<ZoneFromPointResponse> => {
        return requestJson<ZoneFromPointResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/zones/generate-from-point`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    listCheckpoints: async (
        projectId: string
    ): Promise<{ has_digital_map: boolean; items: UrbanSimCheckpoint[] }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints`
        );
    },
    createCheckpoint: async (
        projectId: string,
        payload: {
            checkpoint_key?: string;
            name: string;
            x_pct: number;
            y_pct: number;
            icon_emoji?: string;
            description_md?: string;
            category?: CheckpointCategory;
            sort_order?: number;
        }
    ): Promise<UrbanSimCheckpoint> => {
        const res = await requestJson<{ checkpoint: UrbanSimCheckpoint }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
        return res.checkpoint;
    },
    updateCheckpoint: async (
        projectId: string,
        checkpointId: string,
        payload: {
            checkpoint_key?: string;
            name?: string;
            x_pct?: number;
            y_pct?: number;
            icon_emoji?: string;
            description_md?: string;
            category?: CheckpointCategory;
            sort_order?: number;
        }
    ): Promise<UrbanSimCheckpoint> => {
        const res = await requestJson<{ checkpoint: UrbanSimCheckpoint }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints/${encodeURIComponent(checkpointId)}`,
            {
                method: "PATCH",
                body: JSON.stringify(payload),
            }
        );
        return res.checkpoint;
    },
    deleteCheckpoint: async (projectId: string, checkpointId: string): Promise<void> => {
        await requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints/${encodeURIComponent(checkpointId)}`,
            { method: "DELETE" }
        );
    },
    saveCheckpointsLayout: async (
        projectId: string,
        checkpoints: Array<{ id: string; x_pct: number; y_pct: number }>
    ): Promise<{ updated_count: number }> => {
        return requestJson<{ updated_count: number }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints/layout`,
            {
                method: "PUT",
                body: JSON.stringify({ checkpoints }),
            }
        );
    },
    generateCheckpoints: async (
        projectId: string,
        payload: { prompt: string; max_checkpoints?: number }
    ): Promise<CheckpointsGenerateResponse> => {
        return requestJson<CheckpointsGenerateResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints/generate`,
            {
                method: "POST",
                body: JSON.stringify(payload),
            }
        );
    },
    applyCheckpointsBatch: async (
        projectId: string,
        checkpoints: Array<{
            checkpoint_key: string;
            name: string;
            x_pct: number;
            y_pct: number;
            icon_emoji?: string;
            description_md?: string;
            category?: CheckpointCategory;
            sort_order?: number;
        }>
    ): Promise<{ items: UrbanSimCheckpoint[] }> => {
        return requestJson<{ items: UrbanSimCheckpoint[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/checkpoints/apply-batch`,
            {
                method: "POST",
                body: JSON.stringify({ checkpoints }),
            }
        );
    },
    listRuns: async (projectId: string): Promise<UrbanSimRun[]> => {
        const res = await requestJson<{ items: UrbanSimRun[] }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs`);
        return res.items || [];
    },
    startRun: async (projectId: string): Promise<UrbanSimRun> => {
        const res = await requestJson<{ run: UrbanSimRun }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/start`, {
            method: "POST",
        });
        return res.run;
    },
    pauseRun: async (projectId: string, runId: string): Promise<UrbanSimRun> => {
        const res = await requestJson<{ run: UrbanSimRun }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/pause`, {
            method: "POST",
        });
        return res.run;
    },
    resumeRun: async (projectId: string, runId: string): Promise<UrbanSimRun> => {
        const res = await requestJson<{ run: UrbanSimRun }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/resume`, {
            method: "POST",
        });
        return res.run;
    },
    restartRun: async (projectId: string): Promise<UrbanSimRun> => {
        const res = await requestJson<{ run: UrbanSimRun }>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/restart`, {
            method: "POST",
        });
        return res.run;
    },
    deleteRun: async (projectId: string, runId: string): Promise<void> => {
        await requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`, {
            method: "DELETE",
        });
    },
    getRunState: async (projectId: string, runId: string, sinceSeq?: number): Promise<UrbanSimRunState> => {
        const qs = sinceSeq !== undefined ? `?since_seq=${encodeURIComponent(String(sinceSeq))}` : "";
        return requestJson<UrbanSimRunState>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/state${qs}`);
    },
    getRunEvents: async (
        projectId: string,
        runId: string,
        params: { since_seq?: number; limit?: number; stream?: string; agent_id?: number | null } = {}
    ): Promise<{ items: UrbanEventItem[]; latest_seq: number; has_more: boolean }> => {
        const qs = new URLSearchParams();
        if (params.since_seq !== undefined) qs.set("since_seq", String(params.since_seq));
        if (params.limit !== undefined) qs.set("limit", String(params.limit));
        if (params.stream) qs.set("stream", params.stream);
        if (params.agent_id !== undefined && params.agent_id !== null) qs.set("agent_id", String(params.agent_id));
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/events?${qs.toString()}`);
    },
    getRunLlmStats: async (projectId: string, runId: string): Promise<LlmCostStats> => {
        return requestJson<LlmCostStats>(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/llm-stats`);
    },
    getAgentTimeline: async (
        projectId: string,
        runId: string,
        agentId: number
    ): Promise<PersonaTimelineResponse> => {
        return requestJson<PersonaTimelineResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/agents/${encodeURIComponent(String(agentId))}/timeline`
        );
    },
    sendSupportFeedback: async (
        projectId: string,
        runId: string,
        payload: { message_id: string; session_id?: string; vote: "LIKE" | "DISLIKE" | "NEUTRAL"; reason?: string }
    ): Promise<void> => {
        await requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/support-feedback`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
    },
    exportAtlasQa: async (
        projectId: string,
        runId: string,
        format: "markdown" | "json",
        agentId?: number | null
    ): Promise<{ blob: Blob; filename: string }> => {
        const qs = new URLSearchParams({ format });
        if (agentId !== undefined && agentId !== null) {
            qs.set("agent_id", String(agentId));
        }
        const url = `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/atlas-qa/export?${qs.toString()}`;
        const resp = await fetchCustom(url);
        if (!resp.ok) {
            const text = await resp.text();
            let detail = `HTTP ${resp.status}: Xuất dữ liệu CSKH thất bại`;
            if (text) {
                try {
                    const parsed = JSON.parse(text) as { detail?: string; error?: string };
                    detail = parsed.detail || parsed.error || detail;
                } catch {
                    // ignore non-JSON body
                }
            }
            throw new Error(detail);
        }
        const disposition = resp.headers.get("content-disposition") || "";
        const match = disposition.match(/filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i);
        const ext = format === "markdown" ? "md" : "json";
        const filename = match?.[1] ? decodeURIComponent(match[1]) : `cskh-qa-${runId}.${ext}`;
        const blob = await resp.blob();
        return { blob, filename };
    },
    getRunCompetency: async (projectId: string, runId: string): Promise<CompetencyReport> => {
        const res = await requestJson<{ data: CompetencyReport }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/competency`
        );
        return res.data;
    },
    triggerCompetencyAiAudit: async (
        projectId: string,
        runId: string,
        judgeLlmConfigId: string
    ): Promise<AiAuditStatusInfo> => {
        const res = await requestJson<{ data: AiAuditStatusInfo }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/competency/ai-audit`,
            {
                method: "POST",
                body: JSON.stringify({ judge_llm_config_id: judgeLlmConfigId }),
            }
        );
        return res.data;
    },
    getCompetencyAiAudit: async (
        projectId: string,
        runId: string,
        version?: number
    ): Promise<AiAuditStateResponse> => {
        const qs = version !== undefined ? `?version=${encodeURIComponent(String(version))}` : "";
        const res = await requestJson<{ data: AiAuditStateResponse }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/competency/ai-audit${qs}`
        );
        return res.data;
    },
    exportRunCompetency: async (
        projectId: string,
        runId: string,
        format: "markdown" | "json",
        auditVersion?: number
    ): Promise<{ blob: Blob; filename: string }> => {
        const qs = new URLSearchParams({ format });
        if (auditVersion !== undefined) {
            qs.set("audit_version", String(auditVersion));
        }
        const url = `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/competency/export?${qs.toString()}`;
        const resp = await fetchCustom(url);
        if (!resp.ok) {
            const text = await resp.text();
            let detail = `HTTP ${resp.status}: Xuất báo cáo năng lực thất bại`;
            if (text) {
                try {
                    const parsed = JSON.parse(text) as { detail?: string; error?: string };
                    detail = parsed.detail || parsed.error || detail;
                } catch {
                    // ignore non-JSON body
                }
            }
            throw new Error(detail);
        }
        const disposition = resp.headers.get("content-disposition") || "";
        const match = disposition.match(/filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i);
        const ext = format === "markdown" ? "md" : "json";
        const filename = match?.[1] ? decodeURIComponent(match[1]) : `competency-${runId}.${ext}`;
        const blob = await resp.blob();
        return { blob, filename };
    },
    getDefaultRubric: async (): Promise<CompetencyRubricData> => {
        const res = await requestJson<{ rubric: CompetencyRubricData }>(`${API_BASE}/rubric-default`);
        return res.rubric;
    },
    getScenarioBriefTemplate: async (): Promise<string> => {
        const res = await requestJson<{ template: string }>(`${API_BASE}/scenario-brief-template`);
        return res.template || "";
    },
    syncAccountingPersona: async (
        projectId: string
    ): Promise<{ created: boolean; persona: UrbanSimPersona }> => {
        return requestJson<{ created: boolean; persona: UrbanSimPersona }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/sync-accounting-persona`,
            { method: "POST" }
        );
    },
    listConnectorPresets: async (projectId: string): Promise<ConnectorPresetItem[]> => {
        const res = await requestJson<{ presets: ConnectorPresetItem[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors/presets`
        );
        return res.presets || [];
    },
    listConnectors: async (projectId: string): Promise<UrbanSimConnector[]> => {
        const res = await requestJson<{ items: UrbanSimConnector[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors`
        );
        return res.items || [];
    },
    createConnector: async (
        projectId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimConnector> => {
        const res = await requestJson<{ connector: UrbanSimConnector }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors`,
            { method: "POST", body: JSON.stringify(payload) }
        );
        return res.connector;
    },
    updateConnector: async (
        projectId: string,
        connectorId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimConnector> => {
        const res = await requestJson<{ connector: UrbanSimConnector }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors/${encodeURIComponent(connectorId)}`,
            { method: "PATCH", body: JSON.stringify(payload) }
        );
        return res.connector;
    },
    deleteConnector: async (projectId: string, connectorId: string): Promise<void> => {
        await requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors/${encodeURIComponent(connectorId)}`,
            { method: "DELETE" }
        );
    },
    migrateAtlasToConnector: async (projectId: string): Promise<UrbanSimConnector> => {
        const res = await requestJson<{ connector: UrbanSimConnector }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors/migrate-atlas`,
            { method: "POST" }
        );
        return res.connector;
    },
    testCallConnector: async (
        projectId: string,
        connectorId: string,
        payload: {
            operation_name?: string;
            args?: Record<string, unknown>;
            persona_profile?: Record<string, unknown>;
            mock_raw_response?: unknown;
            sim_time_iso?: string;
        }
    ): Promise<ConnectorTestCallResponse> => {
        return requestJson<ConnectorTestCallResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/connectors/${encodeURIComponent(connectorId)}/test-call`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    listEventTemplates: async (projectId: string): Promise<UrbanSimEventTemplate[]> => {
        const res = await requestJson<{ templates: UrbanSimEventTemplate[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-templates`
        );
        return res.templates || [];
    },
    createEventTemplate: async (
        projectId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimEventTemplate> => {
        const res = await requestJson<{ template: UrbanSimEventTemplate }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-templates`,
            { method: "POST", body: JSON.stringify(payload) }
        );
        return res.template;
    },
    updateEventTemplate: async (
        projectId: string,
        templateId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimEventTemplate> => {
        const res = await requestJson<{ template: UrbanSimEventTemplate }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-templates/${encodeURIComponent(templateId)}`,
            { method: "PUT", body: JSON.stringify(payload) }
        );
        return res.template;
    },
    deleteEventTemplate: async (projectId: string, templateId: string): Promise<void> => {
        await requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-templates/${encodeURIComponent(templateId)}`,
            { method: "DELETE" }
        );
    },
    syncEventTemplateStandby: async (
        projectId: string,
        templateId: string
    ): Promise<{
        synced: boolean;
        created_personas: number;
        updated_personas: number;
        created_vehicles: number;
        updated_vehicles: number;
        total_standby_personas: number;
        total_standby_vehicles: number;
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-templates/${encodeURIComponent(templateId)}/sync-standby`,
            { method: "POST" }
        );
    },
    listEventSchedules: async (projectId: string): Promise<UrbanSimEventSchedule[]> => {
        const res = await requestJson<{ schedules: UrbanSimEventSchedule[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-schedules`
        );
        return res.schedules || [];
    },
    createEventSchedule: async (
        projectId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimEventSchedule> => {
        const res = await requestJson<{ schedule: UrbanSimEventSchedule }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-schedules`,
            { method: "POST", body: JSON.stringify(payload) }
        );
        return res.schedule;
    },
    updateEventSchedule: async (
        projectId: string,
        scheduleId: string,
        payload: Record<string, unknown>
    ): Promise<UrbanSimEventSchedule> => {
        const res = await requestJson<{ schedule: UrbanSimEventSchedule }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-schedules/${encodeURIComponent(scheduleId)}`,
            { method: "PUT", body: JSON.stringify(payload) }
        );
        return res.schedule;
    },
    deleteEventSchedule: async (projectId: string, scheduleId: string): Promise<void> => {
        await requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/event-schedules/${encodeURIComponent(scheduleId)}`,
            { method: "DELETE" }
        );
    },
    dryRunEventSchedules: async (
        projectId: string,
        payload: { run_seed?: number; sim_days?: number }
    ): Promise<EventDryRunResponse> => {
        return requestJson<EventDryRunResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/events/dry-run`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    injectWorldEvent: async (
        projectId: string,
        runId: string,
        payload: {
            command_id?: string;
            injection_tier?: "zone" | "point_asset" | "agent_group" | "domino";
            template_key: string;
            target_zones?: string[];
            target_checkpoints?: string[];
            target_x_pct?: number;
            target_y_pct?: number;
            target_floor?: number;
            target_asset_code?: string;
            target_vehicle_code?: string;
            asset_damage_delta?: number;
            asset_force_status?: string;
            target_agent_ids?: number[];
            target_predicate?: Record<string, unknown>;
            whisper_thought?: string;
            sensory_profile?: {
                sight_radius_pct?: number;
                hearing_radius_pct?: number;
                smell_radius_pct?: number;
                digital_broadcast?: boolean;
                same_floor_only_sight?: boolean;
            };
            domino_rules?: Array<Record<string, unknown>>;
            severity?: number;
            note?: string;
        }
    ): Promise<{ duplicate: boolean; command: EventInjectCommand }> => {
        return requestJson<{ duplicate: boolean; command: EventInjectCommand }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/events/inject`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    listRunEventCommands: async (
        projectId: string,
        runId: string
    ): Promise<EventInjectCommand[]> => {
        const res = await requestJson<{ commands: EventInjectCommand[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/events/commands`
        );
        return res.commands || [];
    },
    getRunReproducibility: async (
        projectId: string,
        runId: string
    ): Promise<{
        run_id: string;
        reproducible: boolean;
        label: string;
        reproducibility_mode: string;
        reasons: string[];
        canonical_events_hash: string;
        event_count: number;
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/reproducibility`
        );
    },
    listExperimentBatches: async (projectId: string): Promise<UrbanSimExperimentBatch[]> => {
        const res = await requestJson<{ batches: UrbanSimExperimentBatch[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/experiment-batches`
        );
        return res.batches || [];
    },
    createExperimentBatch: async (
        projectId: string,
        payload: {
            name: string;
            description?: string;
            max_parallel_k?: number;
            seeds?: number[];
            variants: ExperimentVariantConfig[];
            reproducibility_mode?: "STATISTICAL" | "REPLAY_STRICT";
            disable_portal_env?: boolean;
            portal_account_pools?: Array<Record<string, unknown>>;
        }
    ): Promise<{ admission: Record<string, unknown>; batch: UrbanSimExperimentBatch }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/experiment-batches`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    startExperimentBatch: async (
        projectId: string,
        batchId: string
    ): Promise<UrbanSimExperimentBatch> => {
        const res = await requestJson<{ batch: UrbanSimExperimentBatch }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/experiment-batches/${encodeURIComponent(batchId)}/start`,
            { method: "POST" }
        );
        return res.batch;
    },
    cancelExperimentBatch: async (
        projectId: string,
        batchId: string
    ): Promise<UrbanSimExperimentBatch> => {
        const res = await requestJson<{ batch: UrbanSimExperimentBatch }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/experiment-batches/${encodeURIComponent(batchId)}/cancel`,
            { method: "POST" }
        );
        return res.batch;
    },
    getExperimentBatchReport: async (
        projectId: string,
        batchId: string
    ): Promise<BatchStatisticalReport> => {
        const res = await requestJson<{ report: BatchStatisticalReport }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/experiment-batches/${encodeURIComponent(batchId)}/report`
        );
        return res.report;
    },
    getRunPlayback: async (
        projectId: string,
        runId: string,
        options?: { max_events?: number; signal?: AbortSignal }
    ): Promise<RunPlaybackPayload> => {
        const params = new URLSearchParams();
        if (options?.max_events !== undefined) {
            params.set("max_events", String(options.max_events));
        }
        const qs = params.toString() ? `?${params.toString()}` : "";
        return requestJson<RunPlaybackPayload>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/playback${qs}`,
            options?.signal ? { signal: options.signal } : {}
        );
    },
    getGroundingSamples: async (projectId: string): Promise<GroundingSampleInterview[]> => {
        const res = await requestJson<{ items: GroundingSampleInterview[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/grounding-samples`
        );
        return res.items || [];
    },
    groundingEnrichPersonas: async (
        projectId: string,
        payload: {
            mode: "exploratory_enriched" | "survey_anchored" | "interview_import";
            seed?: number;
            overwrite_existing?: boolean;
            persona_id?: string;
            persona_ids?: string[];
            raw_interview_text?: string;
            consent_id?: string;
            apply_immediately?: boolean;
        }
    ): Promise<GroundingEnrichResponse> => {
        return requestJson<GroundingEnrichResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/grounding-enrich`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    getHumanityCharterScorecard: async (projectId: string): Promise<HumanityCharterScorecard> => {
        return requestJson<HumanityCharterScorecard>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/humanity-charter/scorecard`
        );
    },
    getHumanityPresets: async (): Promise<{
        success: boolean;
        presets: Record<string, { label_vi: string; description_vi: string; prior: PopulationTraitPrior }>;
        defaults: HumanityMechanicsConfig;
    }> => {
        return requestJson(`${API_BASE}/humanity-presets`);
    },
    applyPopulationPrior: async (
        projectId: string,
        payload: {
            preset?: PopulationPriorPresetKey;
            population_prior?: Partial<PopulationTraitPrior>;
            seed?: number;
            respect_pinned?: boolean;
            also_save_project_prior?: boolean;
            persona_ids?: string[];
        }
    ): Promise<{
        success: boolean;
        seed: number;
        preset: string;
        respect_pinned: boolean;
        updated_count: number;
        skipped_pinned_count: number;
        personas: UrbanSimPersona[];
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/personas/apply-population-prior`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    testAgentMemoryRecall: async (
        projectId: string,
        runId: string,
        agentId: number,
        payload: { query: string; mode?: "hybrid_3d" | "compare_both"; limit?: number }
    ): Promise<MemoryRecallTestResponse> => {
        return requestJson<MemoryRecallTestResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/agents/${agentId}/memory-recall-test`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    getRunScientificAudit: async (
        projectId: string,
        runId: string,
        refresh = false
    ): Promise<RunScientificAuditResponse> => {
        const qs = refresh ? "?refresh=true" : "";
        return requestJson<RunScientificAuditResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/scientific-audit${qs}`
        );
    },
    getRunScientificAuditHtmlUrl: (projectId: string, runId: string): string =>
        `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/scientific-audit/report.html`,
    getG3ReportHtmlUrl: (projectId: string): string =>
        `${API_BASE}/projects/${encodeURIComponent(projectId)}/humanity-charter/g3-report.html`,
    getG4ReportHtmlUrl: (projectId: string): string =>
        `${API_BASE}/projects/${encodeURIComponent(projectId)}/humanity-charter/g4-report.html`,
    sendRunWhisper: async (
        projectId: string,
        runId: string,
        payload: {
            thought: string;
            target_agent_ids?: number[] | null;
            poignancy?: number;
            branch_label?: string | null;
        }
    ): Promise<{
        success: boolean;
        thought: string;
        poignancy: number;
        branch_label?: string | null;
        target_agent_ids: number[];
        records: WhisperRecordItem[];
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/whisper`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    listRunWhispers: async (
        projectId: string,
        runId: string
    ): Promise<WhisperRecordItem[]> => {
        const res = await requestJson<{ whispers: WhisperRecordItem[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/whispers`
        );
        return res.whispers || [];
    },
    interviewRunAgent: async (
        projectId: string,
        runId: string,
        agentId: number,
        payload: { questions: string[]; top_k_memories?: number }
    ): Promise<AgentInterviewResponse> => {
        return requestJson<AgentInterviewResponse>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/agents/${agentId}/interview`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    listEmpiricalPacks: async (
        projectId: string
    ): Promise<{
        packs: EmpiricalPackSummary[];
        history: EmpiricalCalibrationResultItem[];
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/empirical-calibration/packs`
        );
    },
    evaluateEmpiricalCalibration: async (
        projectId: string,
        payload: {
            run_id?: string | null;
            pack_id?: string | null;
            custom_pack?: Record<string, unknown> | null;
            sim_values?: number[] | null;
            source_mode?: "manual" | "run_research_dashboard" | "run_scientific_features";
            dashboard_id?: string | null;
            metric_key?: string;
        }
    ): Promise<{ success: boolean; result: EmpiricalCalibrationResultItem }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/empirical-calibration/evaluate`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    getGroundingStudioTemplates: async (
        projectId: string
    ): Promise<GroundingStudioTemplatesResponse> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/grounding-studio/templates`
        );
    },
    runGuidedInterviewGrounding: async (
        projectId: string,
        payload: {
            persona_id?: string | null;
            consent_id: string;
            modules: Record<string, string>;
            scrub_apartment_codes?: boolean;
            has_holdout_answers?: boolean;
            apply_immediately?: boolean;
        }
    ): Promise<GuidedInterviewGroundingResponse> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/grounding-studio/guided-interview`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    runBatchRealHumanImport: async (
        projectId: string,
        payload: {
            format: "csv" | "jsonl";
            raw_content: string;
            default_consent_id?: string | null;
            scrub_apartment_codes?: boolean;
            apply_immediately?: boolean;
            seed?: number;
        }
    ): Promise<RealHumanBatchImportResponse> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/grounding-studio/batch-import`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    runBehaviorLogImport: async (
        projectId: string,
        payload: {
            persona_id?: string | null;
            raw_jsonl: string;
            apply_immediately?: boolean;
        }
    ): Promise<BehaviorLogImportResponse> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/grounding-studio/behavior-log-import`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    computeTestRetestCeiling: async (
        projectId: string,
        payload: {
            wave1: number[];
            wave2: number[];
            scale_min?: number;
            scale_max?: number;
            seed?: number;
        }
    ): Promise<{ success: boolean; result: TestRetestCeilingResult }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/empirical-calibration/test-retest-ceiling`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    compareRunsCounterfactual: async (
        projectId: string,
        controlRunId: string,
        treatmentRunId: string
    ): Promise<{ success: boolean; comparison: CounterfactualRunPairComparison }> => {
        const qs = new URLSearchParams({
            control_run_id: controlRunId,
            treatment_run_id: treatmentRunId,
        });
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/counterfactual/compare-runs?${qs.toString()}`
        );
    },
    getResearchDashboardTemplates: async (): Promise<
        Array<Omit<ResearchDashboardConfigInput, "enabled" | "auto_run_post_simulation"> & { template_id: string }>
    > => {
        const res = await requestJson<{
            templates: Array<Omit<ResearchDashboardConfigInput, "enabled" | "auto_run_post_simulation"> & { template_id: string }>;
        }>(`${API_BASE}/research-dashboard-templates`);
        return res.templates || [];
    },
    listResearchDashboards: async (
        projectId: string
    ): Promise<{ dashboards: ResearchDashboardConfig[]; total_active_personas: number }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/research-dashboards`
        );
    },
    createResearchDashboard: async (
        projectId: string,
        payload: ResearchDashboardConfigInput
    ): Promise<{ success: boolean; dashboard: ResearchDashboardConfig }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/research-dashboards`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    updateResearchDashboard: async (
        projectId: string,
        dashboardId: string,
        payload: ResearchDashboardConfigInput
    ): Promise<{ success: boolean; dashboard: ResearchDashboardConfig }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/research-dashboards/${encodeURIComponent(dashboardId)}`,
            { method: "PUT", body: JSON.stringify(payload) }
        );
    },
    deleteResearchDashboard: async (
        projectId: string,
        dashboardId: string
    ): Promise<{ success: boolean; deleted_id: string }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/research-dashboards/${encodeURIComponent(dashboardId)}`,
            { method: "DELETE" }
        );
    },
    getRunResearchDashboards: async (
        projectId: string,
        runId: string
    ): Promise<{ dashboards: RunResearchDashboardEntry[] }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/research-dashboards`
        );
    },
    runResearchDashboard: async (
        projectId: string,
        runId: string,
        dashboardId: string
    ): Promise<{ success: boolean; result: ResearchDashboardRunResult }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/research-dashboards/${encodeURIComponent(dashboardId)}/run`,
            { method: "POST" }
        );
    },
    getResearchDashboardExportUrl: (
        projectId: string,
        runId: string,
        dashboardId: string,
        format: "csv" | "json" = "csv"
    ): string =>
        `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/research-dashboards/${encodeURIComponent(dashboardId)}/export?format=${format}`,

    // ==================== PHASE 1: DOMAIN PACKS, PHYSICAL ASSETS & VEHICLE FLEET ====================
    listDomainPacks: async (): Promise<DomainPackSummary[]> => {
        const res = await requestJson<{ success: boolean; items: DomainPackSummary[] }>(
            `${API_BASE}/domain-packs`
        );
        return res.items || [];
    },
    applyDomainPack: async (
        projectId: string,
        packKey: string,
        replaceExisting = false
    ): Promise<{
        success: boolean;
        result: {
            pack_key: string;
            pack_name: string;
            added_assets: number;
            added_vehicles: number;
            total_assets: number;
            total_vehicles: number;
            blueprint_version: number;
        };
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/domain-pack/apply`,
            {
                method: "POST",
                body: JSON.stringify({ pack_key: packKey, replace_existing: replaceExisting }),
            }
        );
    },
    listProjectAssets: async (projectId: string): Promise<UrbanSimPlacedAsset[]> => {
        const res = await requestJson<{ success: boolean; items: UrbanSimPlacedAsset[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/assets`
        );
        return res.items || [];
    },
    createProjectAsset: async (
        projectId: string,
        payload: {
            asset_code?: string;
            asset_key: string;
            name: string;
            category: AssetCategory;
            icon_emoji?: string;
            zone_key: string;
            x_pct: number;
            y_pct: number;
            floor?: number;
            status?: string;
            durability?: number;
            queue_capacity?: number;
            properties?: Record<string, unknown>;
        }
    ): Promise<{ success: boolean; asset: UrbanSimPlacedAsset }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/assets`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    updateProjectAsset: async (
        projectId: string,
        assetId: string,
        payload: {
            name?: string;
            zone_key?: string;
            x_pct?: number;
            y_pct?: number;
            floor?: number;
            status?: string;
            durability?: number;
            queue_capacity?: number;
            properties?: Record<string, unknown>;
        }
    ): Promise<{ success: boolean; asset: UrbanSimPlacedAsset }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}`,
            { method: "PUT", body: JSON.stringify(payload) }
        );
    },
    deleteProjectAsset: async (
        projectId: string,
        assetId: string
    ): Promise<{ success: boolean; deleted_id: string }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}`,
            { method: "DELETE" }
        );
    },
    listProjectVehicles: async (projectId: string): Promise<UrbanSimVehicle[]> => {
        const res = await requestJson<{ success: boolean; items: UrbanSimVehicle[] }>(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/vehicles`
        );
        return res.items || [];
    },
    createProjectVehicle: async (
        projectId: string,
        payload: {
            vehicle_code?: string;
            asset_key: string;
            name: string;
            vehicle_type: VehicleType;
            icon_emoji?: string;
            zone_key: string;
            x_pct: number;
            y_pct: number;
            floor?: number;
            speed_mps?: number;
            capacity?: number;
            fuel_or_battery_pct?: number;
            status?: string;
            properties?: Record<string, unknown>;
        }
    ): Promise<{ success: boolean; vehicle: UrbanSimVehicle }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/vehicles`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    updateProjectVehicle: async (
        projectId: string,
        vehicleId: string,
        payload: {
            name?: string;
            zone_key?: string;
            x_pct?: number;
            y_pct?: number;
            floor?: number;
            speed_mps?: number;
            capacity?: number;
            fuel_or_battery_pct?: number;
            status?: string;
            properties?: Record<string, unknown>;
        }
    ): Promise<{ success: boolean; vehicle: UrbanSimVehicle }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/vehicles/${encodeURIComponent(vehicleId)}`,
            { method: "PUT", body: JSON.stringify(payload) }
        );
    },
    deleteProjectVehicle: async (
        projectId: string,
        vehicleId: string
    ): Promise<{ success: boolean; deleted_id: string }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/vehicles/${encodeURIComponent(vehicleId)}`,
            { method: "DELETE" }
        );
    },

    // ==================== PHASE 2: 5-GATE SHOCK VERIFICATION & PROGRESSIVE LAB MEMORY ====================
    verifyRunShock: async (
        projectId: string,
        runId: string,
        payload?: {
            baseline_run_id?: string | null;
            inject_step?: number;
            k_bootstrap?: number;
        }
    ): Promise<{ success: boolean; report: ShockVerificationReport }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/verify-shock`,
            { method: "POST", body: JSON.stringify(payload || {}) }
        );
    },
    listLabMemory: async (projectId: string, limit = 100): Promise<LabMemoryListResponse> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/lab-memory?limit=${limit}`
        );
    },
    ingestLabMemory: async (
        projectId: string,
        payload: {
            content: string;
            source_type?: "ai_synthetic" | "run_extraction" | "user_note";
            persona_agent_id?: number;
            role_code?: string;
            topic?: string;
        }
    ): Promise<{ success: boolean; record: LabMemoryRecord; evicted_count: number }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/lab-memory/ingest`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    generateLabMemory: async (
        projectId: string,
        payload?: { seed?: number; count?: number }
    ): Promise<{
        success: boolean;
        created_count: number;
        evicted_count: number;
        calibration_label: string;
        records: LabMemoryRecord[];
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/lab-memory/generate`,
            { method: "POST", body: JSON.stringify(payload || { seed: 42, count: 6 }) }
        );
    },
    extractLabMemoryFromRun: async (
        projectId: string,
        runId: string
    ): Promise<{ success: boolean; extracted_count: number; evicted_count: number; records: LabMemoryRecord[] }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/lab-memory/extract-run/${encodeURIComponent(runId)}`,
            { method: "POST" }
        );
    },
    deleteLabMemory: async (
        projectId: string,
        recordId: string
    ): Promise<{ success: boolean; deleted_id: string }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/lab-memory/${encodeURIComponent(recordId)}`,
            { method: "DELETE" }
        );
    },
    getProjectBlueprint: async (
        projectId: string
    ): Promise<{
        success: boolean;
        blueprint_version: number;
        blueprint: ScenarioBlueprintV2;
        snapshots: BlueprintSnapshotItem[];
    }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/blueprint`);
    },
    getBlueprintExportUrl: (projectId: string): string =>
        `${API_BASE}/projects/${encodeURIComponent(projectId)}/blueprint/export`,
    importBlueprintZip: async (
        projectId: string,
        file: File,
        options?: { expected_version?: number; merge_mode?: "replace" | "merge" }
    ): Promise<{
        success: boolean;
        blueprint_version: number;
        previous_version: number;
        snapshot_id: string;
        verified_sha256: string;
        diff_summary: BlueprintDiffSummary;
        blueprint: ScenarioBlueprintV2;
    }> => {
        const fd = new FormData();
        fd.append("file", file);
        const qs = new URLSearchParams();
        if (options?.expected_version !== undefined) qs.set("expected_version", String(options.expected_version));
        if (options?.merge_mode) qs.set("merge_mode", options.merge_mode);
        const url = `${API_BASE}/projects/${encodeURIComponent(projectId)}/blueprint/import${qs.toString() ? `?${qs.toString()}` : ""}`;
        const res = await fetch(url, { method: "POST", body: fd });
        const text = await res.text();
        let data: Record<string, unknown>;
        try {
            data = JSON.parse(text);
        } catch {
            data = { detail: text };
        }
        if (!res.ok) {
            throw new Error(String(data.detail || `Import thất bại (HTTP ${res.status})`));
        }
        return data as {
            success: boolean;
            blueprint_version: number;
            previous_version: number;
            snapshot_id: string;
            verified_sha256: string;
            diff_summary: BlueprintDiffSummary;
            blueprint: ScenarioBlueprintV2;
        };
    },
    generateStudioAiDraft: async (
        projectId: string,
        payload: {
            prompt: string;
            image_base64?: string | null;
            image_filename?: string | null;
            csv_text?: string | null;
            csv_filename?: string | null;
            extra_filenames?: string[];
            target_scopes?: string[];
        }
    ): Promise<AiMultimodalDraftResponse> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/studio/ai-draft`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
    },
    applyStudioDiff: async (
        projectId: string,
        payload: {
            expected_version: number;
            draft_blueprint: ScenarioBlueprintV2;
            reason?: string;
            merge_mode?: "replace" | "merge";
        }
    ): Promise<{
        success: boolean;
        blueprint_version: number;
        previous_version: number;
        snapshot_id: string;
        diff_summary: BlueprintDiffSummary;
        blueprint: ScenarioBlueprintV2;
    }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/studio/apply-diff`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
    },
    listStudioSnapshots: async (
        projectId: string
    ): Promise<{ success: boolean; items: BlueprintSnapshotItem[] }> => {
        return requestJson(`${API_BASE}/projects/${encodeURIComponent(projectId)}/studio/snapshots`);
    },
    undoStudioSnapshot: async (
        projectId: string,
        snapshotId: string,
        expectedVersion?: number
    ): Promise<{
        success: boolean;
        blueprint_version: number;
        restored_from_snapshot_id: string;
        restored_from_version: number;
        blueprint: ScenarioBlueprintV2;
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/studio/undo/${encodeURIComponent(snapshotId)}`,
            {
                method: "POST",
                body: JSON.stringify(expectedVersion !== undefined ? { expected_version: expectedVersion } : {}),
            }
        );
    },
    // Phase 4 (WI-10): Simulation State Stream WebSocket & Ephemeral Pairing Tokens (FND-04)
    buildRunStateStreamWsUrl: (
        projectId: string,
        runId: string,
        options?: { token?: string; hz?: number }
    ): string => {
        const proto = typeof window !== "undefined" && window.location.protocol === "https:" ? "wss:" : "ws:";
        const host = typeof window !== "undefined" ? window.location.host : "127.0.0.1:5173";
        const qs = new URLSearchParams();
        if (options?.token) qs.set("token", options.token);
        if (options?.hz) qs.set("hz", String(options.hz));
        const suffix = qs.toString() ? `?${qs.toString()}` : "";
        return `${proto}//${host}${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream${suffix}`;
    },
    issuePairingToken: async (
        projectId: string,
        runId: string,
        payload: { role: "kiosk_readonly" | "presenter_remote"; ttl_seconds?: number; label?: string }
    ): Promise<{ success: boolean; pairing: PairingTokenInfo & { token: string } }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream/pairing-tokens`,
            { method: "POST", body: JSON.stringify(payload) }
        );
    },
    listPairingTokens: async (
        projectId: string,
        runId: string
    ): Promise<{ success: boolean; items: PairingTokenInfo[] }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream/pairing-tokens`
        );
    },
    lockPairingToken: async (
        projectId: string,
        runId: string,
        tokenId: string,
        locked = true
    ): Promise<{ success: boolean; pairing: PairingTokenInfo }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream/pairing-tokens/${encodeURIComponent(tokenId)}/lock`,
            { method: "POST", body: JSON.stringify({ locked }) }
        );
    },
    revokePairingToken: async (
        projectId: string,
        runId: string,
        tokenId: string
    ): Promise<{ success: boolean; pairing: PairingTokenInfo }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream/pairing-tokens/${encodeURIComponent(tokenId)}/revoke`,
            { method: "POST" }
        );
    },
    // Phase 5 (WI-11): Showroom Pre-Baked Branching, Hybrid Live-Shock (<1.5s) & Pairing Code Exchange
    exchangePairingCode: async (
        projectId: string,
        runId: string,
        pairingCode: string
    ): Promise<{ success: boolean; pairing: PairingTokenInfo & { token: string } }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/stream/pairing-tokens/exchange`,
            { method: "POST", body: JSON.stringify({ pairing_code: pairingCode }) }
        );
    },
    listShowroomBranches: async (
        projectId: string,
        runId: string
    ): Promise<{
        success: boolean;
        branches: ShowroomBranchItem[];
        max_quota: number;
        active_overlay: ShowroomOverlayState | null;
        calibration_label: string;
    }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/showroom/branches`
        );
    },
    activateShowroomBranch: async (
        projectId: string,
        runId: string,
        branchId: string,
        token: string
    ): Promise<{ success: boolean; overlay: ShowroomOverlayState }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/showroom/branches/${encodeURIComponent(branchId)}/activate`,
            {
                method: "POST",
                headers: { "X-Showroom-Token": token },
                body: JSON.stringify({ token }),
            }
        );
    },
    triggerShowroomLiveShock: async (
        projectId: string,
        runId: string,
        token: string,
        payload: {
            shock_kind: "flood" | "fire" | "power_water_outage" | "broken_asset";
            label: string;
            target_zone: string;
            severity?: number;
            asset_code?: string;
        }
    ): Promise<{ success: boolean; overlay: ShowroomOverlayState }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/showroom/live-shock`,
            {
                method: "POST",
                headers: { "X-Showroom-Token": token },
                body: JSON.stringify({ ...payload, token }),
            }
        );
    },
    resetShowroomOverlay: async (
        projectId: string,
        runId: string,
        token: string
    ): Promise<{ success: boolean; reset: boolean; kiosks_notified: number }> => {
        return requestJson(
            `${API_BASE}/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/showroom/reset`,
            {
                method: "POST",
                headers: { "X-Showroom-Token": token },
                body: JSON.stringify({ token }),
            }
        );
    },
};

export interface ShowroomFastReaction {
    agent_id: number;
    full_name: string;
    role_code: string;
    zone_key: string;
    distance_pct: number;
    emotion_tag: string;
    chosen_impulse: string;
    speech: string;
    lane: string;
}

export interface ShowroomBranchItem {
    branch_id: string;
    title: string;
    subtitle: string;
    shock_kind: string;
    target_zone: string;
    severity: number;
    world_events: WorldEventsState;
    asset_overrides: Record<string, Record<string, unknown>>;
    vfx_hints: Array<Record<string, unknown>>;
    first_reactions: ShowroomFastReaction[];
    calibration_label: string;
}

export interface ShowroomOverlayState {
    mode: "prebaked_branch" | "hybrid_live_shock";
    branch_id?: string | null;
    title: string;
    shock_kind: string;
    target_zone: string;
    severity?: number;
    world_events: WorldEventsState;
    asset_overrides: Record<string, Record<string, unknown>>;
    vfx_hints: Array<Record<string, unknown>>;
    first_reactions: ShowroomFastReaction[];
    unaffected_count?: number;
    zero_telepathy_enforced?: boolean;
    vfx_ms: number;
    reaction_ms: number;
    calibration_label: string;
    activated_at_ms: number;
    kiosks_notified?: number;
}

export interface PairingTokenInfo {
    token_id: string;
    project_id: string;
    run_id: string;
    role: "kiosk_readonly" | "presenter_remote";
    pairing_code: string;
    label: string;
    created_at: string;
    expires_at: string;
    ttl_remaining_seconds: number;
    locked: boolean;
    revoked: boolean;
    expired: boolean;
}

export interface ShockVerificationGate {
    gate: string;
    title_vi: string;
    status: "PASS" | "FAIL" | "NOT_RUN" | "INCONCLUSIVE" | string;
    passed: boolean;
    summary_vi: string;
    [key: string]: unknown;
}

export interface ShockVerificationReport {
    schema_version: number;
    run_id: string;
    calibration_label: string;
    readonly_verified: boolean;
    overall_status: "PASS" | "NEEDS_REVIEW" | string;
    gates: ShockVerificationGate[];
}

export interface LabMemoryRecord {
    id: string;
    project_id: string;
    source_type: "ai_synthetic" | "run_extraction" | "user_note" | string;
    persona_agent_id?: number | null;
    role_code?: string | null;
    topic: string;
    content: string;
    calibration_label: string;
    pii_redactions: Record<string, number>;
    metadata: Record<string, unknown>;
    created_at: string;
}

export interface LabMemoryListResponse {
    success?: boolean;
    items: LabMemoryRecord[];
    total_count: number;
    max_quota: number;
    calibration_label: string;
}

export type AssetCategory = "portable_tool" | "infrastructure" | "vehicle" | "cosmetic_prop";
export type VehicleType = "motorbike" | "car" | "service_ev" | "emergency" | "utility";

export interface AssetDefinitionItem {
    id: string;
    pack_key: string;
    asset_key: string;
    name: string;
    category: AssetCategory;
    icon_emoji: string;
    description: string;
    portable: boolean;
    required_roles: string[];
    queue_capacity: number;
    service_duration_s: number;
    travel_mode?: string | null;
    speed_mps?: number | null;
    max_durability: number;
    properties: Record<string, unknown>;
}

export interface DomainPackSummary {
    id: string;
    pack_key: string;
    name: string;
    industry: string;
    version: string;
    description: string;
    is_builtin: boolean;
    total_definitions: number;
    category_counts: Record<string, number>;
    assets: AssetDefinitionItem[];
    created_at: string;
    updated_at: string;
}

export interface UrbanSimPlacedAsset {
    id: string;
    project_id: string;
    asset_code: string;
    asset_key: string;
    name: string;
    category: AssetCategory;
    icon_emoji: string;
    zone_key: string;
    x_pct: number;
    y_pct: number;
    floor: number;
    status: string;
    durability: number;
    queue_capacity: number;
    holder_agent_id?: number | null;
    properties: Record<string, unknown>;
    created_at?: string;
    updated_at?: string;
}

export interface UrbanSimVehicle {
    id: string;
    project_id: string;
    vehicle_code: string;
    asset_key: string;
    name: string;
    vehicle_type: VehicleType;
    vehicle_subtype?: "fire_truck" | "ambulance" | "rescue_van" | "police_car" | "general" | string;
    standby_only?: boolean;
    bound_event_templates?: string[];
    icon_emoji: string;
    zone_key: string;
    x_pct: number;
    y_pct: number;
    floor: number;
    speed_mps: number;
    capacity: number;
    fuel_or_battery_pct: number;
    status: string;
    driver_agent_id?: number | null;
    properties: Record<string, unknown>;
    created_at?: string;
    updated_at?: string;
}

export interface PhysicalAssetsLiveSnapshot {
    step_idx: number;
    sim_time?: string | null;
    assets: Record<
        string,
        {
            asset_code: string;
            asset_key: string;
            name: string;
            category: string;
            icon_emoji?: string;
            zone_key: string;
            x_pct: number;
            y_pct: number;
            floor: number;
            status: string;
            durability: number;
            holder_agent_id?: number | null;
            queue?: number[];
            queue_capacity?: number;
        }
    >;
    vehicles: Record<
        string,
        {
            vehicle_code: string;
            name: string;
            vehicle_type: string;
            vehicle_subtype?: string;
            standby_only?: boolean;
            lifecycle_status?: string;
            siren_active?: boolean;
            icon_emoji?: string;
            zone_key: string;
            x_pct: number;
            y_pct: number;
            floor: number;
            speed_mps: number;
            status: string;
            driver_agent_id?: number | null;
            fuel_or_battery_pct: number;
        }
    >;
    agent_inventory: Record<string, string[]>;
    agent_vehicles: Record<
        string,
        {
            vehicle_code: string;
            vehicle_type: string;
            travel_mode: string;
            speed_mps: number;
        }
    >;
    agent_queue_waits: Record<
        string,
        {
            asset_code: string;
            wait_ticks: number;
            queue_position: number;
        }
    >;
}

export interface ScenarioBlueprintV2 {
    schema_version: string;
    blueprint_version: number;
    calibration_label: string;
    exported_at?: string;
    project: Record<string, unknown>;
    zones: Array<Record<string, unknown>>;
    checkpoints: Array<Record<string, unknown>>;
    personas: Array<Record<string, unknown>>;
    placed_assets: Array<Record<string, unknown>>;
    vehicles: Array<Record<string, unknown>>;
    event_templates: Array<Record<string, unknown>>;
    event_schedules: Array<Record<string, unknown>>;
    connectors?: Array<Record<string, unknown>>;
    atlas_config?: Record<string, unknown> | null;
}

export interface BlueprintEntityDiff {
    added: Array<{ key: string; label: string; after: Record<string, unknown> }>;
    modified: Array<{
        key: string;
        label: string;
        changed_fields: string[];
        before: Record<string, unknown>;
        after: Record<string, unknown>;
    }>;
    removed: Array<{ key: string; label: string; before: Record<string, unknown> }>;
}

export interface BlueprintDiffSummary {
    total_added: number;
    total_modified: number;
    total_removed: number;
    has_changes: boolean;
}

export interface BlueprintDiff {
    entities: Record<string, BlueprintEntityDiff>;
    summary: BlueprintDiffSummary;
}

export interface BlueprintSnapshotItem {
    id: string;
    project_id: string;
    blueprint_version: number;
    reason: string;
    created_at: string;
    counts: {
        zones: number;
        personas: number;
        placed_assets: number;
        vehicles: number;
        event_templates: number;
    };
}

export interface AiMultimodalDraftResponse {
    success: boolean;
    base_blueprint_version: number;
    calibration_label: string;
    synthesis_mode: string;
    supported_modalities: string[];
    input_summary: {
        has_prompt: boolean;
        has_image: boolean;
        image_meta?: { filename: string; width: number; height: number; aspect_ratio: number; bytes: number } | null;
        has_csv: boolean;
        csv_filename?: string | null;
    };
    pii_redactions: Record<string, number>;
    lanes_preview: Array<{ lane_id: string; from_zone: string; to_zone: string; mode: string }>;
    diff: BlueprintDiff;
    draft_blueprint: ScenarioBlueprintV2;
}
