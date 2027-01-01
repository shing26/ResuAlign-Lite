from typing import Any, Literal

from pydantic import BaseModel, Field, StrictBool

_JD_TEXT_MAX = 100_000
_RESUME_TEXT_MAX = 200_000
_DRAFT_MAX = 200_000
_CSV_TEXT_MAX = 2_000_000
_CUSTOM_PROMPT_MAX = 4_000
_TITLE_MAX = 200
_COMPANY_MAX = 200
_LOCATION_MAX = 100
_SALARY_TEXT_MAX = 500
_URL_MAX = 2_000
_RULE_VALUE_MAX = 2_000
_LABEL_MAX = 200
AlignmentReason = Literal[
    "no_gap",
    "no_safe_rewrite",
    "model_failed",
]


class AnalyzeRequest(BaseModel):
    resume_text: str = Field(max_length=_RESUME_TEXT_MAX)
    jd_text: str | None = Field(default=None, max_length=_JD_TEXT_MAX)
    jd_url: str | None = Field(default=None, max_length=_URL_MAX)
    run_eval: bool = False
    granularity: Literal['fine', 'medium', 'coarse'] = 'medium'
    prompt_focus: Literal['balanced', 'quantified', 'skills'] = 'balanced'

class SignupRequest(BaseModel):
    email: str
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

class MasterResumeCreateRequest(BaseModel):
    title: str = Field(max_length=_TITLE_MAX)
    content: str = Field(max_length=_RESUME_TEXT_MAX)

class MasterResumeUpdateRequest(BaseModel):
    content: str = Field(max_length=_RESUME_TEXT_MAX)

class MasterResumeRollbackRequest(BaseModel):
    version: int


class ResumeDirectionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class ResumeDirectionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    archived: bool | None = None


class ResumeDirectionOrderRequest(BaseModel):
    direction_ids: list[str] = Field(default_factory=list, max_length=200)


class ResumeDirectionMatchRequest(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)


class VariantProjectSelection(BaseModel):
    project_key: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=200)
    section: str = Field(default="", max_length=120)


class VariantProjectRule(BaseModel):
    rule_id: str | None = Field(default=None, max_length=80)
    text: str = Field(min_length=1, max_length=500)
    project_key: str | None = Field(default=None, max_length=80)


class ResumeVariantCreateRequest(BaseModel):
    direction_id: str = Field(min_length=1, max_length=80)
    source_resume_id: str = Field(default="", max_length=80)
    name: str | None = Field(default=None, max_length=200)
    selected_projects: list[VariantProjectSelection] | None = None
    project_rules: list[VariantProjectRule] | None = None
    strategy_presets: dict[str, Any] | None = None
    sync_mode: str | None = Field(default=None, max_length=16)


class ResumeVariantUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    direction_id: str | None = Field(default=None, max_length=80)
    selected_projects: list[VariantProjectSelection] | None = None
    project_rules: list[VariantProjectRule] | None = None
    strategy_presets: dict[str, Any] | None = None
    sync_mode: str | None = Field(default=None, max_length=16)


class ResumeVariantRebindRequest(BaseModel):
    source_resume_id: str = Field(default="", max_length=80)


class OptimizeRequest(BaseModel):
    jd_text: str | None = Field(default=None, max_length=_JD_TEXT_MAX)

class OptimizeApplyItem(BaseModel):
    module: str = Field(max_length=64)
    index: int = Field(ge=0)
    optimized: str = Field(max_length=_RESUME_TEXT_MAX)

class OptimizeApplyRequest(BaseModel):
    items: list[OptimizeApplyItem] = Field(default_factory=list, max_length=200)

class JobCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=_TITLE_MAX)
    jd_text: str | None = Field(default=None, max_length=_JD_TEXT_MAX)
    jd_url: str | None = Field(default=None, max_length=_URL_MAX)
    company: str | None = Field(default=None, max_length=_COMPANY_MAX)
    location: str | None = Field(default=None, max_length=_LOCATION_MAX)
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    source_type: str | None = None
    source_url: str | None = Field(default=None, max_length=_URL_MAX)
    job_function: str | None = None
    seniority: str | None = None
    tech_tags: list[str] | None = None
    status: str | None = None
    posting_date: str | None = None

class JobUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=_TITLE_MAX)
    jd_text: str | None = Field(default=None, max_length=_JD_TEXT_MAX)
    company: str | None = Field(default=None, max_length=_COMPANY_MAX)
    location: str | None = Field(default=None, max_length=_LOCATION_MAX)
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    source_type: str | None = None
    source_url: str | None = Field(default=None, max_length=_URL_MAX)
    job_function: str | None = None
    seniority: str | None = None
    tech_tags: list[str] | None = None
    status: str | None = None
    posting_date: str | None = None
    next_step_due_at: str | None = None
    interview_stage: str | None = None
    tailor_granularity: Literal['fine', 'medium', 'coarse'] | None = None
    tailor_focus: Literal['balanced', 'quantified', 'skills'] | None = None
    custom_prompt: str | None = Field(default=None, max_length=_CUSTOM_PROMPT_MAX)
    # 投递结果归因（screen_pass/ats_reject/no_response/other）；枚举校验在
    # store 层（APPLICATION_RESULTS），空串按 clear-on-empty 清除。
    application_result: str | None = None
    # 岗位截止日期（YYYY-MM-DD）；空串按 clear-on-empty 清除。
    deadline: str | None = None
    # 显式「重新打开」动作：允许从终态（offer/withdrawn）回退到非终态，
    # 终态时间戳保留（语义变为「曾经到过」）。默认 False = 普通流转，
    # 任何回退 422 拒绝。
    revive: bool = False

class JobImportRequest(BaseModel):
    jobs: list[dict[str, Any]] | None = None
    csv_text: str | None = Field(default=None, max_length=_CSV_TEXT_MAX)
    preanalyze: bool = False


class LocalIngestRequest(BaseModel):
    """Structured page fields or raw selection text from the collector script."""

    title: str | None = Field(default=None, max_length=_TITLE_MAX)
    company: str | None = Field(default=None, max_length=_COMPANY_MAX)
    location: str | None = Field(default=None, max_length=_LOCATION_MAX)
    salary_text: str | None = Field(default=None, max_length=_SALARY_TEXT_MAX)
    job_page_url: str | None = Field(default=None, max_length=_URL_MAX)
    jd_text: str = Field(max_length=_JD_TEXT_MAX)
    # agent = 浏览器端通用岗位页 Agent（collector 0.2.0 自动提取）。
    site: Literal["shixiseng", "universal", "agent"] = "universal"


class CaptureRequest(BaseModel):
    """Raw page snapshot posted by the generic capture bookmarklet."""

    title: str = ""
    url: str = ""
    text: str = ""


class CaptureConfirmRequest(BaseModel):
    """User-edited fields accepted by the capture confirmation page."""

    title: str | None = Field(default=None, max_length=_TITLE_MAX)
    company: str | None = Field(default=None, max_length=_COMPANY_MAX)
    location: str | None = Field(default=None, max_length=_LOCATION_MAX)
    salary_text: str | None = Field(default=None, max_length=_SALARY_TEXT_MAX)
    education: str | None = Field(default=None, max_length=100)
    graduation: str | None = Field(default=None, max_length=100)
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    jd_text: str | None = None
    job_function: str | None = None
    seniority: str | None = None
    force: bool = False
    signals: dict[str, Any] | None = None


_LLM_KEY_MAX = 2_000


class LLMSettingsUpdate(BaseModel):
    """Editable LLM configuration persisted per user.

    ``api_key`` is accepted only on writes; reads return a masked hint.
    Omitted keys keep their stored value; explicit ``null`` clears a field.
    """

    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=_TITLE_MAX)
    api_key: str | None = Field(default=None, max_length=_LLM_KEY_MAX)
    base_url: str | None = Field(default=None, max_length=_URL_MAX)


class ReminderSettingsUpdate(BaseModel):
    """Editable reminder delivery settings.

    De-bloat (2026-08-27): the reminder system was removed; this schema is
    kept only so legacy PUT payloads still validate instead of 422ing.
    """

    enabled: bool | None = None
    auto_followup_reminder: StrictBool | None = None
    provider: Literal["generic", "feishu", "wecom", "telegram"] | None = None
    smtp_host: str | None = Field(default=None, max_length=255)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_user: str | None = Field(default=None, max_length=255)
    smtp_from: str | None = Field(default=None, max_length=255)
    smtp_to: str | None = Field(default=None, max_length=255)


class JobTableSettingsUpdate(BaseModel):
    """Job-table auto-sync config (server-side paths + schedule)."""

    path: str | None = Field(default=None, max_length=2000)
    jd_dir: str | None = Field(default=None, max_length=2000)
    auto_sync: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=10080)
    preanalyze: bool | None = None


class SettingsTestConnectionRequest(BaseModel):
    """Optional in-form values used by the connectivity probe.

    Empty fields fall back to the persisted store, then .env / env vars,
    mirroring the real pipeline resolution order.
    """

    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=_TITLE_MAX)
    api_key: str | None = Field(default=None, max_length=_LLM_KEY_MAX)
    base_url: str | None = Field(default=None, max_length=_URL_MAX)


class LLMModelsRequest(BaseModel):
    """Credentials used to discover models before a node is saved."""

    node_id: str | None = Field(default=None, max_length=_TITLE_MAX)
    provider: str | None = Field(default=None, max_length=32)
    base_url: str | None = Field(default=None, max_length=_URL_MAX)
    api_key: str | None = Field(default=None, max_length=_LLM_KEY_MAX)


class LLMNodeCreateRequest(BaseModel):
    """Register a new LLM provider node for the tenant.

    The first node of a tenant becomes the active node automatically; later
    nodes stay inactive until explicitly activated.
    """

    name: str = Field(max_length=_TITLE_MAX)
    provider: str = Field(max_length=32)
    base_url: str | None = Field(default=None, max_length=_URL_MAX)
    api_key: str | None = Field(default=None, max_length=_LLM_KEY_MAX)
    model: str = Field(max_length=_TITLE_MAX)
    # Reasoning-model opt-out: send ``thinking: {type: disabled}`` so the
    # role max_tokens clamps buy ``content`` instead of ``reasoning_content``.
    disable_thinking: bool = False


class LLMNodeUpdateRequest(BaseModel):
    """Partially update a node; omitted fields keep their stored value.

    ``is_active=True`` switches the tenant's active node (all others are
    deactivated); explicit ``null`` clears a string field.
    """

    name: str | None = Field(default=None, max_length=_TITLE_MAX)
    provider: str | None = Field(default=None, max_length=32)
    base_url: str | None = Field(default=None, max_length=_URL_MAX)
    api_key: str | None = Field(default=None, max_length=_LLM_KEY_MAX)
    model: str | None = Field(default=None, max_length=_TITLE_MAX)
    is_active: bool | None = None
    disable_thinking: bool | None = None


class SettingsUpdateRequest(BaseModel):
    classification_vocabulary: dict[str, list[str]] | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    eval_default: StrictBool | None = None
    llm: LLMSettingsUpdate | None = None
    reminder: ReminderSettingsUpdate | None = None
    daily_llm_cap: int | None = Field(default=None, ge=0)
    llm_cost_per_1k_in: float | None = Field(default=None, ge=0)
    llm_cost_per_1k_out: float | None = Field(default=None, ge=0)
    job_table: JobTableSettingsUpdate | None = None

class WorkbenchRunRequest(BaseModel):
    master_resume_id: str
    granularity: Literal['fine', 'medium', 'coarse'] = 'medium'
    prompt_focus: Literal['balanced', 'quantified', 'skills'] = 'balanced'
    custom_prompt: str | None = Field(default=None, max_length=_CUSTOM_PROMPT_MAX)
    run_eval: bool | None = None

class WorkbenchAcceptRequest(BaseModel):
    job_id: str
    accepted_indices: list[int] = []


class WorkbenchRejectRequest(BaseModel):
    """Mark workbench suggestions as skipped (idempotent union)."""

    diff_ids: list[str] = Field(default_factory=list)

class FinalDraftRequest(BaseModel):
    draft: str = Field(max_length=_DRAFT_MAX)
    accepted_diff_ids: list[str] = Field(default_factory=list)


class WorkbenchSessionInitRequest(BaseModel):
    """Create a workstation session from a pasted JD or a JD URL."""

    raw_jd: str | None = Field(default=None, max_length=_JD_TEXT_MAX)
    jd_url: str | None = Field(default=None, max_length=_URL_MAX)
    master_resume_id: str | None = None
    resume_text: str | None = Field(default=None, max_length=_RESUME_TEXT_MAX)
    granularity: Literal["fine", "medium", "coarse"] = "medium"
    prompt_focus: Literal["balanced", "quantified", "skills"] = "balanced"
    custom_prompt: str | None = Field(default=None, max_length=_CUSTOM_PROMPT_MAX)
    idempotency_key: str | None = None


class WorkstationJDSection(BaseModel):
    profile: dict[str, Any] | None = None
    status: Literal["queued", "ready", "failed"] = "queued"
    error: str | None = None


class WorkstationResumeSection(BaseModel):
    selected_resume_id: str | None = None
    available_resumes: list[dict[str, Any]] = Field(default_factory=list)
    content_ref: str | None = None


class WorkstationGapSection(BaseModel):
    status: Literal["queued", "running", "ready", "failed", "blocked"] = "queued"
    score: float | None = None
    gap_report: dict[str, Any] | None = None
    cache_hit: bool = False
    error: str | None = None


class WorkstationAlignmentSection(BaseModel):
    status: Literal["idle", "queued", "running", "succeeded", "failed"] = "idle"
    stage: str = ""
    reason: AlignmentReason | None = None
    error: str | None = None
    code: str | None = None
    notice: str | None = None
    message: str | None = None
    elapsed_seconds: float = 0.0
    diffs: list[dict[str, Any]] = Field(default_factory=list)
    invalid_diffs: list[dict[str, Any]] = Field(default_factory=list)
    draft: str | None = None
    eval_score: dict[str, Any] | None = None


class WorkstationMeta(BaseModel):
    etag: str = ""
    updated_at: str = ""
    event_url: str = ""


class WorkstationState(BaseModel):
    session_id: str
    status: Literal["initializing", "ready", "failed"] = "initializing"
    job: dict[str, Any] | None = None
    jd: WorkstationJDSection = Field(default_factory=WorkstationJDSection)
    resume: WorkstationResumeSection = Field(default_factory=WorkstationResumeSection)
    gap: WorkstationGapSection = Field(default_factory=WorkstationGapSection)
    alignment: WorkstationAlignmentSection = Field(
        default_factory=WorkstationAlignmentSection
    )
    meta: WorkstationMeta = Field(default_factory=WorkstationMeta)


class KanbanBulkStatusRequest(BaseModel):
    job_ids: list[str]
    status: str
    expected_status: str | None = None
    idempotency_key: str | None = None


class KanbanBulkStatusResultItem(BaseModel):
    job_id: str
    updated: bool = False
    status: Literal["updated", "not_found", "conflict", "error"] = "updated"
    job: dict[str, Any] | None = None
    error: str | None = None


class KanbanBulkStatusResponse(BaseModel):
    idempotency_key: str | None = None
    updated: int = 0
    total: int = 0
    results: list[KanbanBulkStatusResultItem] = Field(default_factory=list)


class JobPreanalyzeResponse(BaseModel):
    job_id: str
    status: Literal["ready", "failed"] = "ready"
    jd_profile: dict[str, Any] | None = None
    gap_report: dict[str, Any] | None = None
    match_score: float | None = None
    match_score_detail: dict[str, Any] | None = None
    match_reason: str | None = None
    match_reason_source: Literal["llm", "fallback"] | None = None
    match_updated_at: float | None = None
    match_stale: bool = False
    classification: dict[str, Any] | None = None
    cache_hit: bool = False
    error: str | None = None


class MatchScoreResponse(BaseModel):
    job_id: str
    status: Literal["ready", "blocked", "fallback"] = "ready"
    recomputed: bool = False
    match_score: float | None = None
    match_score_detail: dict[str, Any] | None = None
    match_reason: str | None = None
    match_reason_source: Literal["llm", "fallback"] | None = None
    match_updated_at: float | None = None
    match_stale: bool = False


class WorkbenchRewriteRequest(BaseModel):
    diff_id: str
    instruction: Literal["quantified", "high_concurrency", "concise"] = (
        "quantified"
    )


class WorkbenchRewriteResponse(BaseModel):
    diff_id: str
    original: str
    proposed: str
    reason: str = ""
    provenance_state: str = "verified"


class ResumeProfileBasic(BaseModel):
    """网申表单的基本信息字段（与 Moka/北森等 ATS 字段清单对齐）。"""

    name: str = ""
    phone: str = ""
    email: str = ""
    gender: str = ""
    birth: str = ""
    location: str = ""
    id_number: str = ""


class ResumeProfileEducation(BaseModel):
    school: str = ""
    major: str = ""
    degree: str = ""
    start: str = ""
    end: str = ""


class ResumeProfileWork(BaseModel):
    company: str = ""
    title: str = ""
    start: str = ""
    end: str = ""
    highlights: list[str] = Field(default_factory=list)


class ResumeProfileProject(BaseModel):
    name: str = ""
    role: str = ""
    start: str = ""
    end: str = ""
    description: str = ""


class ResumeProfileData(BaseModel):
    """主简历的结构化档案——网申自动回填的数据源（#61 预研方案 A）。"""

    basic: ResumeProfileBasic = Field(default_factory=ResumeProfileBasic)
    education: list[ResumeProfileEducation] = Field(default_factory=list)
    work: list[ResumeProfileWork] = Field(default_factory=list)
    projects: list[ResumeProfileProject] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    summary: str = ""


class ResumeProfileEditRequest(BaseModel):
    """手动编辑结构化档案（PATCH 覆盖存储，model 标 manual-edit）。"""

    profile: ResumeProfileData


class DashboardKPI(BaseModel):
    """Aggregated counters for the dashboard header."""

    resumes: int = 0
    jobs: int = 0
    applied: int = 0
    interview: int = 0
    offer: int = 0
    declined: int = 0
    # B7-F: library-wide alignment counters. ``aligned`` counts succeeded
    # rows with usable_diffs>=1; ``no_gap`` counts succeeded rows whose
    # usable_diffs is 0. Both are computed over the whole tenant library,
    # independent of any list pagination.
    aligned: int = 0
    no_gap: int = 0


class SkillGapItem(BaseModel):
    """One must-have skill frequency across the tenant's job library."""

    skill: str
    count: int


class DashboardQuickContinue(BaseModel):
    """The single job suggested for continued alignment work."""

    job_id: str
    title: str
    company: str | None = None
    alignment_status: str = "idle"
    alignment_reason: AlignmentReason | None = None
    alignment_error: str | None = None
    # Module 5: failure detail for quick_continue card. Distinguishes
    # never-run / failed-with-code / in-flight. Drives the reason badge
    # on the dashboard card (frozen ticket #48).
    failure_detail: str | None = None
    updated_at: float | None = None
    # Which 「待推进」 lane this job came from. The card stays a single row;
    # this only drives the badge label and the primary button copy.
    next_action: Literal[
        "pending_draft", "unanalyzed", "unaligned", "failed", "finalized"
    ] | None = None


class AdvanceCounts(BaseModel):
    """Library-wide 「待推进」 lane counts for the jobs page lane strip.

    Counts ignore every list filter on purpose: the lane strip must show a
    stable total while the list below shows the filtered subset. Rows without
    a JD body belong to no lane, so
    ``sum(five lanes) + unclassified == kpi.jobs``.
    """

    pending_draft: int = 0
    unanalyzed: int = 0
    unaligned: int = 0
    failed: int = 0
    finalized: int = 0
    unclassified: int = 0


class AlignmentQuality(BaseModel):
    """近 7 天对齐质量聚合（采纳率 = 已采纳 diffs / 保存定稿时的 diffs 总数）。

    adoption_ratio 为 None 表示窗口内没有保存过带 diffs 的定稿——
    零分母如实呈现，不伪装成 100%。
    """

    window_days: int = 7
    runs: int = 0
    saves: int = 0
    diffs_total: int = 0
    diffs_accepted: int = 0
    adoption_ratio: float | None = None


class ReviewJobCard(BaseModel):
    """复盘行动清单里的岗位瘦卡（不携带 JD 全文）。"""

    job_id: str
    title: str
    company: str | None = None
    status: str = "draft"
    alignment_status: str = "idle"
    application_result: str | None = None
    next_step: str | None = None
    next_step_due_at: str | None = None
    deadline: str | None = None


class ReviewAttribution(BaseModel):
    """投递结果归因对比：对齐 vs 未对齐的过筛率。

    任一组样本 < min_sample 时对应比率为 None——小样本不展示比率，
    只展示计数（避免 1/1=100% 的误导）。
    """

    min_sample: int = 3
    aligned_total: int = 0
    aligned_pass: int = 0
    aligned_pass_rate: float | None = None
    unaligned_total: int = 0
    unaligned_pass: int = 0
    unaligned_pass_rate: float | None = None


class ReviewActions(BaseModel):
    overdue_next_steps: list[ReviewJobCard] = Field(default_factory=list)
    stale_jobs: list[ReviewJobCard] = Field(default_factory=list)
    due_soon: list[ReviewJobCard] = Field(default_factory=list)


class ReviewResponse(BaseModel):
    """Aggregated data for GET /api/review（每周投递复盘）。"""

    generated_at: str
    week_pace: list[dict[str, Any]] = Field(default_factory=list)
    stage_distribution: dict[str, int] = Field(default_factory=dict)
    actions: ReviewActions = Field(default_factory=ReviewActions)
    attribution: ReviewAttribution = Field(default_factory=ReviewAttribution)


class DashboardResponse(BaseModel):
    """Aggregated data for GET /api/dashboard."""

    kpi: DashboardKPI
    skill_gaps: list[SkillGapItem] = Field(default_factory=list)
    quick_continue: DashboardQuickContinue | None = None
    quality: AlignmentQuality | None = None
    advance: AdvanceCounts | None = None


class AutomationRuleCreateRequest(BaseModel):
    """Create one automation rule for the fetch pipeline."""

    rule_type: Literal["blacklist", "city_whitelist", "min_salary"]
    value: str = Field(max_length=_RULE_VALUE_MAX)
    label: str | None = Field(default=None, max_length=_LABEL_MAX)
    enabled: bool = True


class AutomationRuleUpdateRequest(BaseModel):
    """Partially update an automation rule (None leaves a field unchanged)."""

    value: str | None = Field(default=None, max_length=_RULE_VALUE_MAX)
    label: str | None = Field(default=None, max_length=_LABEL_MAX)
    enabled: bool | None = None


class JobExportRequest(BaseModel):
    """Request one canonical final-draft export for a library job."""

    format: Literal["markdown", "json", "pdf"] = "markdown"


class JobExportMeta(BaseModel):
    """Traceability metadata attached to every final-draft export."""

    model: str | None = None
    prompt_version: str | None = None
    generated_at: float | None = None
    final_draft_updated_at: float | None = None
    match_score: float | None = None
    # 匹配分双口径（#82）：AI 评估分与规则四维分分别透出。
    eval_match_score: float | None = None
    rule_match_score: float | None = None
    workbench_resume_id: str | None = None
    # ADR-0066：导出必须能指认「投的是哪一版」。旧数据（迁移回填）没有记录
    # sha 时为 None；导出时按当前定稿现算，保证证据可用。
    final_draft_sha256: str | None = None
    final_draft_version_id: str | None = None


class FinalDraftRollbackRequest(BaseModel):
    """ADR-0066: restore an old final-draft version as a new version."""

    version: int = Field(ge=1)


class JobApplicationCreateRequest(BaseModel):
    """ADR-0067: record an application bound to the current final draft."""

    channel: str = Field(default="", max_length=64)
    applied_at: str | None = Field(default=None, max_length=32)
    notes: str = Field(default="", max_length=2000)


class JobApplicationOutcomeRequest(BaseModel):
    """ADR-0067: record what happened after applying."""

    status: Literal["applied", "interview", "offer", "rejected", "withdrawn"]
    outcome_at: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=2000)


class JobExportResponse(BaseModel):
    """Canonical export payload derived only from persisted job fields."""

    job_id: str
    job_title: str
    format: Literal["markdown", "json", "pdf"]
    final_draft_version: int = 0
    content: str = ""
    filename: str = ""
    meta: JobExportMeta = Field(default_factory=JobExportMeta)
    accepted_diff_ids: list[str] = Field(default_factory=list)
    accepted_diffs: list[dict[str, Any]] = Field(default_factory=list)
    sections: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    render: str | None = None
    print_target: str | None = None

