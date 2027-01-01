/* Copilot board + Optimizer split canvas for the 2.0 workstation flow. */

import {
  $,
  STAGE_LABELS,
  api,
  esc,
  formatDate,
  formatSalary,
  jobStatusLabel,
  setWbMobilePane,
  state,
  toast,
} from "./events.js";
import { icon } from "./icons.js";
import {
  blockedGateHtml,
  deliveryGuardHtml,
  jdCoverageHtml,
  syncRailToday,
} from "./graft.js";
import {
  PROVENANCE_LABELS,
  alignProgressPercent,
  alignmentOutcomeKind,
  alignmentControls,
  diffCard,
  diffList,
  exportDock,
  formatElapsed,
  highlightSkillGapHtml,
  jdProfileSummary,
  llmFailureNotice,
  gapNoticeHtml,
  jdNoticeHtml,
  jobApplyLinkHtml,
  jobCompletenessBadge,
  renderGap,
  renderA4PaperHtml,
  renderMatchBadge,
  renderSkills,
  stageStepper,
  workbenchProgressPipelineHtml,
  workbenchGuideHtml,
  workbenchPrimaryButtonHtml,
} from "./format.js";
let activeSession = null;
let activeSessionUrl = null;
let activeJobId = null;
let activeEventAbort = null;
let activeEventTimer = 0;
let activePollTimer = 0;
let activePollJobId = null;
let fallbackPollTimer = 0;
let fallbackEtag = "";
let alignmentStartedAt = 0;
let workbenchJobs = [];
/* RA-STRATEGY-1: strategy card fetches once per job (polling must not burn
 * daily quota); "manual select" dismisses the card for this page session.
 * The response is cached per job so a full canvas re-render (analysis
 * completion / alignment updates) re-paints the card without another LLM
 * call, and concurrent renders share a single in-flight request. */
const dismissedStrategyJobs = new Set();
const strategyResults = new Map();
const strategyRequests = new Map();
/* J10（审计 2026-10-22）：工作台岗位切换器的上限。原来是 limit=200，而库里
 * 有 318 个岗位 —— 118 个岗位在下拉里根本不存在，用户想「从我已有的岗位切
 * 过去」时找不到目标，会以为岗位丢了。提到 500 覆盖当前规模；真的顶到上限
 * 时在切换器旁明确写「只载入了前 500 个」，不再假装下拉里就是全部。 */
const WORKBENCH_JOBS_LIMIT = 500;
let autoAnalyzedJd = false;
/* P1（2026-12-06）：分析重试的在途闸。按钮虽然只渲染在失败态，但同一帧内
 * 连点两次仍会在状态回写前发两次 POST；这里在第一次 await 之前上闸，第二次
 * 直接忽略，避免并发分析（后端只按 queued/running 去重，挡不住同帧竞态）。 */
let analysisRetryInFlight = false;
/* #B4: once the alignment state has been reconciled against the real job
   (terminal status, expired job, or poll terminal), late replayed SSE
   events must not flip the session back to a phantom "running" state. */
let alignmentReconciled = false;

/* Sprint 2 Live Sheet: last draft rendered into [data-live-sheet-pane].
   Used to compute an incremental patch (liveSheetPatch) so accepting a
   bullet updates only the changed lines instead of re-rendering the pane.
   Contract with format.js (agent B, already landed):
   - renderLiveSheetHtml(draft) -> full innerHTML for [data-live-sheet-pane]
     (head + a <div class="live-sheet__paper" data-live-sheet-paper> container;
     non-empty draft renders markdown via renderMarkdown).
   - liveSheetPatch(prevDraft, newDraft) -> { html, rows, addedLines }:
       * rows       —— [{ index, text, added }] non-empty lines by index;
       * addedLines —— Set<number> line indices added vs prevDraft;
       * html       —— full line-row rendering (live-sheet-line--added marks
                       added lines), ready to replace [data-live-sheet-paper].
     Applied by applyLiveSheetPatch: align existing [data-live-line] rows by
     index (add missing / drop removed / update changed text only) when the
     paper already uses the line-row structure, else replace with patch.html;
     added lines get a flash highlight + scroll into view. */
let liveSheetPrevDraft = null;
let liveSheetApiPromise = null;
/* Sprint 2 T3: skill deep-link (#/workspace/<id>?skill=X) pending focus.
   Kept until the gap list actually contains a matching item (the gap may
   arrive via SSE after the first paint). */
let pendingSkillFocus = null;
let activeAuxPane = "inspector";

/* P0-1: 对齐失败分类 —— 后端 jobs.py 已按超时/格式/空内容/限流/auth 分类产出
 * 文案，这里按文案特征再打一个简短类别徽标；横幅同时展示后端快照带来的
 * 阶段与本次耗时（analysis-status 的 stage / elapsed_seconds）。 */
const ALIGN_FAILURE_KINDS = {
  timeout: "超时",
  format: "内容格式异常",
  empty: "返回为空",
  auth: "模型配置",
  ratelimit: "服务限流",
  content_gate: "内容门禁拦截",
  expired: "任务已过期",
  canceled: "任务已取消",
  other: "任务失败",
};

function alignmentFailureKind(message, status) {
  const text = String(message || "").toLowerCase();
  if (status === "expired" || text.includes("过期")) return "expired";
  if (status === "canceled" || text.includes("取消")) return "canceled";
  if (/(timeout|timed out|超时)/.test(text)) return "timeout";
  if (/(expecting value|not a json|invalid json|schema|failed validation|格式异常|无法解析)/.test(text)) return "format";
  if (/(empty|返回为空)/.test(text)) return "empty";
  if (/(429|rate limit|限流|繁忙)/.test(text)) return "ratelimit";
  if (/(401|403|api key|unauthorized|无效或缺少权限|无效或缺失)/.test(text)) return "auth";
  /* 内容门禁（真实性评估 / 无依据内容）不是模型故障：换节点重试没有意义，
   * 应该让用户去看被拦截的建议，而不是去换模型（W5）。 */
  if (/(真实性|无依据|缺少来源|证据不足|已拦截)/.test(text)) return "content_gate";
  return "other";
}

function workbenchMatchDimensionsHtml(job) {
  const detail =
    job && job.match_score_detail && typeof job.match_score_detail === "object"
      ? job.match_score_detail
      : {};
  const dimensions = [
    ["hard_skills", "硬技能"],
    ["scenario", "场景"],
    ["expression", "表达"],
  ];
  return `<div class="wb-match-dims" data-wb-match-dims>
    ${dimensions.map(([key, label]) => {
      const raw = detail[key];
      const value =
        raw == null || raw === "" ? Number.NaN : Number(raw);
      const clamped = Number.isFinite(value)
        ? Math.max(0, Math.min(100, Math.round(value)))
        : null;
      return `<div class="wb-match-dim" data-wb-match-dimension="${key}">
        <span>${label}</span>
        <div class="wb-match-dim__track"><i style="--fill:${clamped == null ? 0 : clamped}%"></i></div>
        <b>${clamped == null ? "—" : clamped}</b>
      </div>`;
    }).join("")}
  </div>`;
}

/* P0-2 → 方案 A（2026-10-25，用户拍板）：失败/取消/过期横幅采用
 * 「1 主 + 下拉」——主 CTA = 换节点重试（model_failed/timeout 类失败的
 * 对症动作，btn-primary）；「重新运行对齐」「节点设置」收进折叠下拉
 * （默认不可见，展开才成为入口）。顶栏「重新运行对齐」仍是全局单入口
 * （workbenchPrimaryButtonHtml），两处角色不同：横幅主推对症动作。 */
function workbenchAlignmentErrorBanner(alignment) {
  const status = alignment && alignment.status;
  if (!["failed", "canceled", "expired"].includes(status)) return "";
  if (alignmentOutcomeKind(alignment) === "no_safe_rewrite") return "";
  const errorText = (alignment && alignment.error) || "对齐任务失败，请重新运行";
  const kind = alignmentFailureKind(errorText, status);
  const meta = [];
  if (alignment.stage && alignment.stage !== status) {
    meta.push(`阶段：${STAGE_LABELS[alignment.stage] || alignment.stage}`);
  }
  const elapsedSecs = Number(alignment.elapsed_seconds);
  if (Number.isFinite(elapsedSecs) && elapsedSecs > 0) {
    meta.push(`本次耗时 ${formatElapsed(Math.round(elapsedSecs * 1000))}`);
  }
  return (
    `<div class="align-error-banner" role="alert" data-align-error-banner data-align-error-kind="${esc(kind)}">` +
    `<strong>对齐失败 · ${esc(ALIGN_FAILURE_KINDS[kind] || "任务失败")}</strong>` +
    `<span>${esc(errorText)}</span>` +
    (meta.length ? `<span class="align-error-meta">${esc(meta.join(" · "))}</span>` : "") +
    /* 内容门禁失败时「换节点重试」是误诊：问题在被拦截的改写内容，不在模型
     * 节点。这里不再给付费重试入口，改用下方主区的「被拦截建议」摘要卡。 */
    /* 方案 A：内容门禁失败不给付费入口（下方「被拦截建议」摘要卡接手）；
     * 其余失败类给 1 主（换节点重试）+ 折叠下拉（重跑/节点设置）。 */
    (kind === "content_gate"
      ? ""
      : `<button class="btn btn-primary btn-sm" type="button" data-action="show-node-picker">换节点重试</button>` +
        `<details class="retry-more" data-retry-more>` +
        `<summary class="retry-more__trigger" aria-label="更多重试选项" title="更多重试选项">${icon("more-horizontal", 20)}</summary>` +
        `<div class="retry-more__menu">` +
        `<button class="btn btn-ghost btn-sm" type="button" data-action="run-alignment">重新运行对齐</button>` +
        `<a class="btn btn-ghost btn-sm" href="#/settings">节点设置</a>` +
        `</div></details>`) +
    `</div>`
  );
}

function workbenchNoSafeRewriteBanner(alignment, gap) {
  if (alignmentOutcomeKind(alignment) !== "no_safe_rewrite") return "";
  const report = (gap && gap.gap_report) || {};
  const missing = (report.missing_keywords || [])
    .map((item) => String(item || "").trim())
    .filter(Boolean);
  const rejected = (report.misaligned_emphasis || [])
    .map((item) => String(item || "").trim())
    .filter(Boolean);
  const detail = String(alignment.error || "");
  return (
    `<div class="align-error-banner align-notice-banner" role="status" data-align-no-safe-banner>` +
    `<strong>无安全改写 · 原文依据不足</strong>` +
    `<span>${esc(detail || "岗位存在缺口，但简历原文没有足够依据，系统未生成改写。")}</span>` +
    (missing.length
      ? `<span class="align-error-meta">无原文依据：${esc(missing.join("、"))}</span>`
      : "") +
    (rejected.length
      ? `<span class="align-error-meta">未改写方向：${esc(rejected.join("、"))}</span>`
      : "") +
    `<button class="btn btn-outline btn-sm" type="button" data-action="set-wb-tab-v3" data-wb-tab-v3="inspector">查看证据缺口</button>` +
    `</div>`
  );
}

/* 空结果告警（2026-08-30 诊断 P0-C）：对齐 succeeded 但 0 条建议时，
 * 此前与真正成功的渲染完全一致 —— 用户读到的是「跑完了却什么都没有」。
 * 后端 alignment.notice 命名两种空形态（门禁拦截 / 模型未产出结构化建议）。 */
function workbenchAlignmentNoticeBanner(alignment) {
  const notice = alignment && alignment.notice;
  if (!notice) return "";
  const kind = alignmentOutcomeKind(alignment);
  if (kind === "no_safe_rewrite") return "";
  const title = kind === "no_gap" ? "无需改写" : "对齐完成 · 无可用建议";
  return (
    `<div class="align-error-banner align-notice-banner" role="status" data-align-notice-banner>` +
    `<strong>${esc(title)}</strong>` +
    `<span>${esc(notice)}</span>` +
    `</div>`
  );
}


const deliverySnapshotCache = new Map();

/* The workbench job payload carries no snapshot list; hydrate the delivery
 * guard once a real application exists so its snapshot pill reflects fact. */
async function hydrateDeliveryGuard(app, job, jobId) {
  if (!jobId || !job.applied_at) return;
  const mount = app.querySelector("[data-graft-delivery-guard-mount]");
  if (!mount) return;
  const key = `${jobId}:${job.final_draft_version || 0}:${job.applied_at}`;
  try {
    let snapshots = deliverySnapshotCache.get(key);
    if (!snapshots) {
      const rows = await api(`/api/jobs/${encodeURIComponent(jobId)}/snapshots`);
      snapshots = Array.isArray(rows) ? rows : [];
      deliverySnapshotCache.set(key, snapshots);
    }
    if (!mount.isConnected) return;
    mount.innerHTML = deliveryGuardHtml(job, { snapshots, jobId });
  } catch {
    /* Keep the static guard pills when snapshots cannot be fetched. */
  }
}

export function renderSplitCanvas(app, session, resumes, jobs = workbenchJobs) {
  /* A workspace render started before a route change may resolve after the
     new view is mounted; never let a stale workbench repaint another route. */
  if (!state.route || state.route.name !== "workspace") return;
  const job = (session && session.job) || {};
  const jd = (session && session.jd) || {};
  const gap = (session && session.gap) || {};
  const profile = jd.profile || {};
  const summary = jdProfileSummary(profile);
  const jobId = job.job_id || "";
  if (Array.isArray(jobs) && jobs.length) syncRailToday(jobs);
  /* Mirror the legacy workbench contract so renderFinalDraftPanel /
     record-application work identically on the live canvas. */
  const sessionDraft = (session && session.alignment && session.alignment.draft) || null;
  state.wbFinalDraft = job.final_draft
    ? {
        draft: job.final_draft,
        version: job.final_draft_version || 1,
        updated_at: job.final_draft_updated_at,
      }
    : null;
  const previous = {
    resumeId: $("[data-form='split-align'] [name='master_resume_id']")?.value,
    granularity: $("[data-form='split-align'] [name='granularity']")?.value,
    focus: $("[data-form='split-align'] [name='prompt_focus']")?.value,
  };
  /* 「定稿预览」与 Live Sheet 都跟随**当前工作草稿**（逐条采纳会即时
   * 累积到 state.wbWorkingDraft），而不是只读对齐产出的一次性 draft，
   * 否则采纳后预览看着像摆设。jobId 不匹配时回落到已保存的定稿。 */
  const liveSheetDraft =
    (state.wbWorkingDraft &&
    state.wbWorkingDraft.jobId === jobId &&
    state.wbWorkingDraft.draft
      ? state.wbWorkingDraft.draft
      : null) ||
    (state.wbFinalDraft && state.wbFinalDraft.draft) ||
    (session && session.alignment && session.alignment.draft) ||
    null;
  const alignment = (session && session.alignment) || {};
  const alignmentKind = alignmentOutcomeKind(alignment);
  const alignmentRunning =
    alignment.status === "running" || alignment.status === "queued";
  const alignmentFailed = alignment.status === "failed";
  const diffs = Array.isArray(alignment.diffs) ? alignment.diffs : [];
  if (jobId) {
    const persistedAccepted = (Array.isArray(job.diffs) ? job.diffs : [])
      .filter((diff) => diff && diff.provenance_state === "accepted")
      .map((diff) => diff.diff_id)
      .filter(Boolean);
    if (persistedAccepted.length) {
      const merged = new Set((state.wbAcceptedBullets || {})[jobId] || []);
      persistedAccepted.forEach((id) => merged.add(id));
      state.wbAcceptedBullets = {
        ...(state.wbAcceptedBullets || {}),
        [jobId]: [...merged],
      };
    }
  }
  const acceptedIds = new Set((state.wbAcceptedBullets || {})[jobId] || []);
  const acceptedCount = diffs.filter(
    (diff) =>
      acceptedIds.has(diff.diff_id) || diff.provenance_state === "accepted",
  ).length;
  /* J10：返回条数顶到 limit 时，说明列表被截断了 —— 下拉里不是全部岗位，
   * 必须明说（否则用户会以为「库里就这么多」）。没顶到就是全量，不打扰。 */
  const jobsCapped =
    Array.isArray(jobs) && jobs.length >= WORKBENCH_JOBS_LIMIT;
  /* B8-F：跳过态由后端持久化在 job.rejected_diff_ids。会话里的 job 快照可能
   * 早于本次跳过，因此优先用本次渲染拿到的新鲜岗位列表，并回写到会话快照，
   * 让 format.js 的 diffList 同步恢复跳过态。待处理计数排除跳过项。 */
  const freshRejectJob = Array.isArray(jobs)
    ? jobs.find((item) => item && item.job_id === jobId)
    : null;
  const rejectedSource =
    freshRejectJob && Array.isArray(freshRejectJob.rejected_diff_ids)
      ? freshRejectJob.rejected_diff_ids
      : Array.isArray(job.rejected_diff_ids)
        ? job.rejected_diff_ids
        : [];
  const rejectedDiffIds = [
    ...new Set(
      rejectedSource.map((id) => String(id || "").trim()).filter(Boolean),
    ),
  ];
  if (job) job.rejected_diff_ids = rejectedDiffIds;
  const rejectedIdSet = new Set(rejectedDiffIds);
  const rejectedCount = diffs.filter((diff) =>
    rejectedIdSet.has(String((diff && diff.diff_id) || "")),
  ).length;
  const pendingCount = Math.max(
    0,
    diffs.length - acceptedCount - rejectedCount,
  );
  /* invalid_diffs 混装两类条目（后端 api/services/alignment_rules.py:28-41,
   * 135-148）：真·门禁拦截项 + Phase A2 的 no-op（原文 == 建议）。
   * 头部/按钮只把前者叫「被门禁拦截」；no-op 单独表述为「原文未改动」。
   * is_noop 由后端投影下发（2026-12-03 契约），缺失字段按非 no-op 处理。 */
  const invalidDiffs = Array.isArray(alignment.invalid_diffs)
    ? alignment.invalid_diffs
    : [];
  const noopCount = invalidDiffs.filter((diff) => diff.is_noop === true).length;
  const blockedCount = invalidDiffs.length - noopCount;
  const invalidBreakdown = [
    blockedCount ? `${blockedCount} 条被门禁拦截` : "",
    noopCount ? `${noopCount} 条原文未改动` : "",
  ]
    .filter(Boolean)
    .join("、") || "模型未产出可用建议";
  /* 有 invalid_diffs 时逐条分组在下方；纯模型失败没有分组，指回上方横幅。 */
  const invalidHint = invalidDiffs.length ? "，原因见下方分组" : "，原因见上方横幅";
  const matchScore =
    (alignment.eval_score && alignment.eval_score.jd_match_score) ||
    gap.score ||
    job.match_score ||
    null;
  const requiredSkills = Array.isArray(profile.required_skills)
    ? profile.required_skills
    : [];
  const niceSkills = Array.isArray(profile.nice_to_have_skills)
    ? profile.nice_to_have_skills
    : [];
  const tagItems = [...requiredSkills.slice(0, 6), ...niceSkills.slice(0, 3)];
  const inspectorActive = activeAuxPane === "inspector" || state.wbMobilePane !== "diff";
  const livesheetActive = activeAuxPane === "livesheet" || state.wbMobilePane === "diff";
  const suggestActive = activeAuxPane === "suggest";
  const controlsActive = activeAuxPane === "controls";
  const hasGuideDraft = Boolean(job.final_draft);
  /* 默认落在「对照编辑」：定稿预览是核验态，不该默认占掉主区，
   * 更不能把用户挡在逐条采纳的操作面之外。 */
  if (state.wbViewMode !== "a4" && state.wbViewMode !== "diff") {
    state.wbViewMode = "diff";
  }
  const viewMode = state.wbViewMode === "a4" ? "a4" : "diff";
  const dutyText = String(
    (summary && summary.summary) || job.jd_text || "",
  ).trim().slice(0, 240);
  /* R5 P1-4（02-UID ③-4 + R2 合议 Q4）：移动端底栏动作条仅在「必须行动」
   * 态常驻 —— 失败/取消/过期（可重试）或 运行中；idle/succeeded 不占底栏。
   * ≤640px 时底栏接管主按钮（顶栏同款按钮隐藏，保持 P0-2 单入口）。 */
  const barActive =
    alignmentRunning ||
    ["failed", "canceled", "expired"].includes(alignment.status);
  /* W9（2026-10-23，审计 W9）：移动端失败态首屏只有一整块红字横幅，没有任何
   * 「下一步」——而本轮唯一可行动的东西（被拦截建议的逐条原因与重试）折叠在主区
   * 卡片里，窄屏要滚过整个头部才看得到。所以终态失败且有被拦截建议时，底栏换一个
   * 零成本的主 CTA：「查看被拦截建议（N）」；「重新运行对齐」从主位降为次按钮
   * （重试是花钱动作，不该是满屏红字下唯一且最显眼的入口）。
   * 判定条件：终态 failed/canceled + 无可用建议 + 有 invalid_diffs。diffList
   * 现在成败两态都会渲染 [data-wb-blocked]（契约 A2 要求如实常显），所以
   * CTA 的落点始终存在；这里只决定窄屏失败态要不要把主 CTA 换成它。 */
  const blockedPanelRendered =
    ["failed", "canceled"].includes(alignment.status) &&
    !diffs.length &&
    blockedCount > 0;
  /* 契约 A2：阶段进度要在主视图可见（queued/running/succeeded/failed 与阶段名）。
   * 右栏管线在窄屏「结果」页会被隐藏，所以主区也放一条状态行；样式复用既有
   * .status-line / .dot，不新增 CSS 规则块。 */
  const runStatusKey = alignment.status || "idle";
  const runStatusLabel = STAGE_LABELS[runStatusKey] || runStatusKey || "待开始";
  const runStageLabel =
    alignment.stage && alignment.stage !== alignment.status
      ? STAGE_LABELS[alignment.stage] || alignment.stage
      : "";
  /* 终态快照里 stage="done" 与 status="succeeded" 文案相同，别重复。 */
  const runStageVisible = runStageLabel && runStageLabel !== runStatusLabel;
  const runStatusDot = alignmentFailed
    ? "dot-muted"
    : alignmentRunning
      ? "dot-warn"
      : alignment.status === "succeeded"
        ? "dot-success"
        : "dot-neutral";
  /* W6（2026-10-23，审计 W6）：右栏第三个 tab 原来叫「面试记录」，但 pane 由
   * mountLiveSheet 填充，内容一直是「定稿 Live Sheet · 实时同步」——想找定稿的人
   * 不会点「面试记录」，想找面经的人点开看到的是简历。标签正名为「定稿预览」，
   * 与 pane 实际内容一致；data-wb-tab-v3="livesheet" 契约保持不变。 */
  app.innerHTML = `
    <div class="view view-fit workbench-view" data-surface-mode="optimizer"${barActive ? ' data-mobile-action-bar="true"' : ""}>
      <div class="wb-mobile-tabs" role="tablist" aria-label="工作台面板">
        <button type="button" class="segmented-button seg" data-action="set-wb-tab" data-wb-tab="controls" aria-selected="${state.wbMobilePane === "controls"}">调优</button>
        <button type="button" class="segmented-button seg" data-action="set-wb-tab" data-wb-tab="diff" aria-selected="${state.wbMobilePane === "diff"}">结果</button>
      </div>
      <div class="wb-context">
        <div class="wb-context-main">
          <div class="wb-context-title">
            <span class="context-kicker">目标岗位</span>
            <h2>${esc(job.title || "岗位工作台")}</h2>
            ${alignment.status === "succeeded" && diffs.length ? '<span class="pill pill-success">已对齐</span>' : alignmentKind === "no_gap" ? '<span class="badge badge-amber">无需改写</span>' : alignmentKind === "no_safe_rewrite" ? '<span class="badge badge-amber">无安全改写</span>' : ""}
          </div>
          <div class="wb-context-meta">${esc(job.company || "未知公司")} · ${esc(job.location || "未知城市")} · ${formatSalary(job)} · ${esc(jobStatusLabel(job.status))} · 匹配 ${matchScore == null ? "—" : `${esc(matchScore)} / 100`}</div>
          <div class="wb-tags">${tagItems.map((tag) => `<span class="tag">${esc(tag)}</span>`).join("")}</div>
        </div>
        <div class="wb-context-actions">
          <span class="status-line">${alignment.status === "succeeded" && diffs.length ? '<span class="dot dot-success" aria-hidden="true"></span>' : ""}${alignmentFailed ? `${esc(blockedCount)} 条建议被门禁拦截 · 0 条可用建议${noopCount ? ` · ${esc(noopCount)} 条原文未改动` : ""}` : `${esc(diffs.length)} 条改写建议${blockedCount ? ` · ${esc(blockedCount)} 条被门禁拦截` : ""}${noopCount ? ` · ${esc(noopCount)} 条原文未改动` : ""} · ${esc(acceptedCount)} 已采纳 · ${esc(pendingCount)} 待采纳${rejectedCount ? ` · ${esc(rejectedCount)} 已跳过` : ""}`}</span>
          <select class="input input-sm" data-job-switcher aria-label="切换岗位">
            ${jobs.map((item) => `<option value="${esc(item.job_id)}" ${item.job_id === jobId ? "selected" : ""}>${esc(item.title)}${item.company ? ` · ${esc(item.company)}` : ""}</option>`).join("")}
          </select>
          ${jobsCapped ? `<span class="small muted" data-job-switcher-cap>已载入前 ${WORKBENCH_JOBS_LIMIT} 个岗位，更多岗位请到职位库筛选</span>` : ""}
          <div class="row">
            ${jobApplyLinkHtml(job)}
            <button class="btn btn-secondary" type="button" data-action="record-application" data-id="${esc(jobId)}">记录投递</button>
            ${workbenchPrimaryButtonHtml(resumes, alignmentRunning, alignment)}
          </div>
        </div>
      </div>
      ${workbenchAlignmentErrorBanner(alignment)}
      ${workbenchNoSafeRewriteBanner(alignment, gap)}
      <div data-wb-node-picker></div>
      ${workbenchAlignmentNoticeBanner(alignment)}
      ${workbenchGuideHtml(job, hasGuideDraft)}
      <div class="wb-grid wb-grid--tri" data-split-layout data-wb-view-mode="${viewMode}">
        <aside class="wb-aux wb-aux--analysis ${state.wbMobilePane === "diff" ? "" : "is-active"}" data-wb-pane="controls">
          <div class="wb-aux__head">
            <div>
              <span class="context-kicker">岗位分析</span>
              <h2>JD 证据与匹配</h2>
            </div>
            <span class="badge ${alignment.status === "succeeded" ? "badge-green" : "badge-gray"}">${alignment.status === "succeeded" ? "已分析" : "待分析"}</span>
          </div>
          ${workbenchProgressPipelineHtml(session)}
          <div class="wb-tabs" role="tablist" aria-label="岗位分析面板">
            <button type="button" class="wb-tab ${inspectorActive ? "active" : ""}" data-action="set-wb-tab-v3" data-wb-tab-v3="inspector" aria-selected="${inspectorActive}">岗位分析</button>
            <button type="button" class="wb-tab ${controlsActive ? "active" : ""}" data-action="set-wb-tab-v3" data-wb-tab-v3="controls" aria-selected="${controlsActive}">优化设置</button>
          </div>
          <div class="wb-pane ${inspectorActive ? "active" : ""}" data-wb-pane="controls" data-wb-aux-pane="inspector" data-inspector-pane data-jd-canvas>
            <section class="pane-section wb-analysis-score">
              <div class="wb-analysis-score__value">
                <strong>${matchScore == null ? "—" : esc(matchScore)}</strong>
                <span>/ 100 匹配分</span>
              </div>
              ${workbenchMatchDimensionsHtml(job)}
            </section>
            <section class="pane-section">
              <h3>硬技能</h3>
              ${renderSkills(profile)}
            </section>
            <div class="wb-coverage-mount">${jdCoverageHtml(session)}</div>
            <section class="pane-section" data-jd-summary>
              <h3>岗位职责萃取</h3>
              ${jdNoticeHtml(jd) || ""}
              ${dutyText ? `<p class="workbench-duty-text">${esc(dutyText)}</p>` : `<p class="small muted">岗位职责摘要生成中。</p>`}
            </section>
            <section class="pane-section workbench-gap">
              <h3>技能缺口</h3>
              ${gapNoticeHtml(gap) || ""}
              ${pendingSkillFocus ? (highlightSkillGapHtml(gap.gap_report || gap, pendingSkillFocus) || "") : (renderGap(gap.gap_report || gap) || "")}
            </section>
            <details class="raw-jd" data-raw-jd>
              <summary>查看原始 JD</summary>
              <pre>${esc(job.jd_text || "")}</pre>
            </details>
          </div>
          <div class="wb-pane ${controlsActive ? "active" : ""}" data-wb-pane="controls-opt" data-wb-aux-pane="controls" data-controls-pane>
            <section class="pane-section pane-section--controls">
              <div class="pane-section__head"><h3>优化设置</h3><span class="small muted">主简历与对齐参数</span></div>
              <div data-strategy-card-mount data-job-id="${esc(jobId)}"></div>
              ${alignmentControls(session, resumes, jobId)}
            </section>
          </div>
        </aside>
        <section class="wb-main ${state.wbMobilePane === "diff" ? "is-active" : ""}" data-wb-pane="diff" data-diff-pane data-resume-canvas>
          <div class="wb-main-head">
            <div>
              <h2>简历精修</h2>
              <p>${viewMode === "a4" ? "定稿预览：当前工作草稿的 A4 呈现，采纳一条就刷新一次" : "逐条采纳 AI 精修建议，每条建议都可追溯来源"}</p>
            </div>
            <div class="toolbar-group">
              <div class="wb-view-toggle" role="group" aria-label="工作台显示模式">
                <button type="button" class="wb-view-toggle__btn ${viewMode === "diff" ? "active" : ""}" data-action="set-wb-view-mode" data-wb-view-mode="diff" aria-pressed="${viewMode === "diff"}">对照编辑</button>
                <button type="button" class="wb-view-toggle__btn ${viewMode === "a4" ? "active" : ""}" data-action="set-wb-view-mode" data-wb-view-mode="a4" aria-pressed="${viewMode === "a4"}">定稿预览</button>
              </div>
              ${acceptedCount ? `<button class="btn btn-primary btn-sm" type="button" data-action="apply-accepted-bullets" data-id="${esc(jobId)}">应用已采纳（${acceptedCount}）</button>` : ""}
              ${exportDock(jobId, job)}
              ${viewMode === "diff" && alignment.diffs && alignment.diffs.length ? `<button class="btn btn-ghost btn-sm" type="button" data-action="toggle-live-compare">对比视图</button>` : ""}
            </div>
          </div>
          <div class="status-line" data-align-run-status data-align-run-state="${esc(runStatusKey)}">
            <span class="dot ${runStatusDot}" aria-hidden="true"></span>
            <span>任务状态：${esc(runStatusLabel)}</span>
            ${runStageVisible ? `<span>· 阶段：${esc(runStageLabel)}</span>` : ""}
            ${blockedCount ? `<span>· ${esc(blockedCount)} 条被门禁拦截</span>` : ""}
            ${noopCount ? `<span>· ${esc(noopCount)} 条原文未改动</span>` : ""}
          </div>
          <div class="align-summary">
            <div><span class="summary-score">${matchScore == null ? "—" : esc(matchScore)}</span><span class="summary-unit">/ 100</span></div>
            ${alignmentFailed
              ? `<div class="align-metrics align-metrics--failed">
                   <span class="align-metrics__failed-note">本轮没有可用建议：${esc(invalidBreakdown)}${esc(invalidHint)}</span>
                 </div>`
              : `<div class="align-metrics">
              <div class="align-metric"><b>${esc(diffs.length)}</b><span>改写建议</span></div>
              <div class="align-metric"><b>${esc(acceptedCount)}</b><span>已采纳</span></div>
              ${rejectedCount ? `<div class="align-metric"><b>${esc(rejectedCount)}</b><span>已跳过</span></div>` : ""}
              <div class="align-metric"><b>${esc(pendingCount)}</b><span>待采纳</span></div>
              <div class="align-metric"><b>${alignment.eval_score && alignment.eval_score.hallucination_detected === false ? "通过" : alignment.eval_score && alignment.eval_score.hallucination_detected === true ? "风险" : "—"}</b><span>幻觉检测</span></div>
            </div>`}
          </div>
          <div class="wb-blocked-mount">${blockedGateHtml(session)}</div>
          ${viewMode === "a4" ? `<div class="a4-wrap" data-a4-wrap>${renderA4PaperHtml(liveSheetDraft)}</div>` : `<div class="diff-list">${diffList(session, jobId)}</div>`}
          <div class="panel panel--success final-draft-panel" data-final-draft-panel hidden></div>
        </section>
        <aside class="wb-preview" aria-label="定稿预览">
          <div class="wb-preview__head">
            <div>
              <span class="context-kicker">定稿预览 · A4</span>
              <h2>${esc(job.final_draft ? "定稿已保存" : "当前工作草稿")}</h2>
              <p>${liveSheetDraft ? "右侧实时同步，采纳一条即刷新" : "尚无草稿，完成对齐后在此预览"}</p>
            </div>
            ${viewMode === "a4" ? `<div class="wb-preview__mode"><button type="button" class="wb-tab ${suggestActive ? "active" : ""}" data-action="set-wb-tab-v3" data-wb-tab-v3="suggest" aria-selected="${suggestActive}">建议</button></div>` : ""}
          </div>
          ${viewMode === "a4" ? `<div class="wb-pane ${suggestActive ? "active" : ""}" data-wb-pane="suggest" data-wb-aux-pane="suggest" data-suggest-pane>
            <div class="suggest-pane__head"><h3>改写建议</h3><span class="small muted">采纳后将自动应用到定稿</span></div>
            ${diffList(session, jobId)}
          </div>` : ""}
          <div class="wb-pane active wb-preview__pane" data-wb-pane="livesheet" data-wb-aux-pane="livesheet" data-live-sheet-pane></div>
        </aside>
        <form data-form="wb-run" hidden aria-hidden="true">
          <input type="hidden" name="job_id" value="${jobId}">
          <input type="hidden" name="master_resume_id" value="">
          <input type="hidden" name="granularity" value="medium">
          <input type="hidden" name="prompt_focus" value="balanced">
          <input type="checkbox" name="run_eval" hidden>
        </form>
      </div>
      <div class="wb-guard-mount" data-graft-delivery-guard-mount>${deliveryGuardHtml(job, { jobId })}</div>
      ${barActive ? `<div class="wb-action-bar" data-wb-action-bar>${mobileActionBarHtml(resumes, alignmentRunning, alignment, blockedPanelRendered, blockedCount)}</div>` : ""}
    </div>`;
  const form = $("[data-form='split-align']");
  if (form) {
    const resumeItems = Array.isArray(resumes) ? resumes : [];
    const resumeSelect = form.querySelector('[name="master_resume_id"]');
    const granularity = form.querySelector('[name="granularity"]');
    const focus = form.querySelector('[name="prompt_focus"]');
    if (previous.resumeId && resumeSelect) resumeSelect.value = previous.resumeId;
    else if (resumeSelect && state.route && state.route.resumeId) {
      /* F4: 深链 #/workspace[/<jobId>]?resume=<id> 预选主简历（用户在画布
       * 上手动切换后 previous.resumeId 优先，不再覆盖用户选择）。 */
      const match = resumeItems.find(
        (item) => item.resume_id === state.route.resumeId,
      );
      if (match) resumeSelect.value = match.resume_id;
    } else if (resumeSelect) {
      const pinnedResumeId =
        (session && session.job && session.job.workbench_resume_id) || "";
      if (resumeItems.some((item) => item.resume_id === pinnedResumeId)) {
        resumeSelect.value = pinnedResumeId;
      } else {
        let preferredResumeId = "";
        try {
          preferredResumeId = String(
            localStorage.getItem("resualign.currentResumeId") || "",
          );
        } catch {
          preferredResumeId = "";
        }
        if (resumeItems.some((item) => item.resume_id === preferredResumeId)) {
          resumeSelect.value = preferredResumeId;
        }
      }
    }
    if (previous.granularity && granularity) granularity.value = previous.granularity;
    if (previous.focus && focus) focus.value = previous.focus;
  }
  const inspectorControls = $("[data-inspector-controls]");
  if (inspectorControls) {
    inspectorControls.addEventListener("toggle", () => {
      state.wbControlsOpen = inspectorControls.open;
    });
  }
  const exportDockEl = $("[data-export-dock]");
  if (exportDockEl) {
    exportDockEl.open = Boolean(state.wbExportDockOpen);
    exportDockEl.addEventListener("toggle", () => {
      state.wbExportDockOpen = exportDockEl.open;
    });
  }
  /* W9：「查看被拦截建议」按钮自带挂钩属性而不是 data-action —— 它只在这块画布
   * 里有意义，main.js 的全局 action 表里没有对应项；在这里就地绑定，保持
   * split-canvas 自包含（与上面 exportDock / inspectorControls 同一模式）。 */
  const blockedCta = app.querySelector("[data-wb-blocked-cta]");
  if (blockedCta) blockedCta.addEventListener("click", revealBlockedSuggestions);
  /* W5（2026-10-23，审计 W5）：失败态只保留一个「再来一次」的付费入口。
   * 失败后用户面对的是「要不要再花一次钱」的决定，界面上每多一个重试按钮就多一次
   * 误触机会，而每点一次都是真实的一次 LLM 调用。顶栏（窄屏底栏）已经各有一个
   * 主重试（P0-2 单入口），但 format.js::alignmentControls 在「优化设置」面板里
   * 还渲染了一个同名 submit 按钮 —— 它提交的是同一个 data-form="split-align"，
   * 和顶栏主按钮完全等价。实测 1440 下只要点开「优化设置」tab，可见 LLM 入口就从
   * 1 个变成 2 个；窄屏同样（底栏 + 面板）。
   * 所以在终态失败（failed / canceled / expired，与底栏 barActive 的终态集合一致）
   * 时把它换成一句说明，而不是留一个等价的第二入口。
   * 用 remove 而不是 hidden：表单里若仍有提交按钮，回车/隐式提交依然能触发一次
   * 对齐，只有摘掉它才真的只剩一个入口。idle/running 等状态不动 —— 那时这个面板
   * 是「设好简历/粒度 → 运行」的自然闭环，不是重试。 */
  if (["failed", "canceled", "expired"].includes(alignment.status)) {
    app.querySelectorAll("[data-controls-pane] [data-align-run]").forEach((node) => {
      const hint = document.createElement("p");
      hint.className = "small muted";
      hint.setAttribute("data-wb-rerun-hint", "");
      hint.textContent =
        "失败后重试只保留一个入口：主按钮「重新运行对齐」（窄屏在底部「重新对齐」）——避免同一件事点两次、扣两次额度。";
      node.replaceWith(hint);
    });
  }
  renderCanvasExtras();
  hydrateDeliveryGuard(app, job, jobId);
  mountStrategyCard(app, jobId);
  /* Sprint 2 T2: 每次画布重绘都同步 Live Sheet（SSE job.result / poll 终态 /
   * 采纳后整画布刷新都会走到这里）。增量 patch 只发生在已填充的 live pane
   * 上（见 syncLiveSheetDraft）；全新画布的 body 为空，这里做整栏填充。 */
  mountLiveSheet(app, liveSheetDraft);
  app.querySelectorAll("[data-diff-id]").forEach((card) => {
    if (!acceptedIds.has(card.dataset.diffId)) return;
    card.classList.add("accepted");
    const actions = card.querySelector("[data-diff-actions]");
    if (actions) {
      actions.innerHTML = '<button type="button" class="btn btn-ghost btn-sm adopted" disabled>已采纳</button>';
    }
  });
}

/* W9：移动端底栏内容。默认仍是「主按钮 = 开始/重新运行对齐」（P0-2 单入口）；
 * 只有「终态失败 + 有被拦截建议」时换成主 CTA「查看被拦截建议（N）」+ 次按钮
 * 「重新对齐」。桌面上 .wb-action-bar 是 display:none（styles.css 仅在窄屏
 * 展开），所以这里的文案变化不会改变桌面视觉。
 * 「重新对齐」刻意手写而不是复用 workbenchPrimaryButtonHtml：那里给的是红实底
 * danger-solid 主按钮样式，放在这里会和「查看被拦截建议」抢主位；动作用同一个
 * run-alignment / go-resumes，不新增任何接口。 */
/* ------------------------------------------------------------------ */
/* RA-STRATEGY-1: workbench strategy card (read-only suggestions).    */
/* ------------------------------------------------------------------ */
function strategyAlternativeReason(strategy) {
  const projectCount = Number(strategy && strategy.recommended_project_count) || 2;
  const composite = strategy && strategy.complexity === "composite";
  if (projectCount === 3) {
    return composite
      ? "2 个项目各覆盖一个方向，聚焦深写，避免铺太开。"
      : "2 个项目聚焦主方向深写，证据更集中。";
  }
  return composite
    ? "3 个项目分别覆盖两个方向，展示更全面。"
    : "3 个项目可在素材充足时补充支撑，覆盖更广。";
}

export function strategyCardHtml(strategy, jobId = "") {
  const s = strategy || {};
  const degraded = Boolean(s.degraded);
  const complexity =
    s.complexity === "composite" ? "复合方向" : "单一方向";
  const directions = Array.isArray(s.direction_composition)
    ? s.direction_composition
    : [];
  const projectCount = Number(s.recommended_project_count) || 2;
  const hasMaster = Boolean(s.recommended_master_resume_id);
  const masterTitle = s.recommended_master_resume_title || "";
  const masterNote = s.recommended_master_resume_note || "";
  const coverage = Array.isArray(s.project_coverage)
    ? s.project_coverage
    : [];
  const skills = Array.isArray(s.skill_order_suggestion)
    ? s.skill_order_suggestion
    : [];
  const risks = Array.isArray(s.risks) ? s.risks : [];
  const lowConfidence = s.confidence === "low" || degraded;
  const directionItems = directions
    .map((d) => {
      const label = d.weight === "primary" ? "主方向" : "次方向";
      const evidence = Array.isArray(d.evidence)
        ? d.evidence.map((phrase) => `“${esc(phrase)}”`).join("、")
        : "";
      return `<li><b>${label}：</b>${esc(d.direction)}${evidence ? `<span class="small muted"> ${evidence}</span>` : ""}</li>`;
    })
    .join("");
  const coverageItems = coverage
    .map(
      (item) =>
        `<li>${esc(item.project)}（${esc(item.direction)}）—— ${esc(item.reason || "")}</li>`,
    )
    .join("");
  return `
    <section class="strategy-card" data-strategy-card>
      <div class="strategy-card__head">
        <span class="context-kicker">岗位策略</span>
        <span class="badge ${degraded ? "badge-amber" : "badge-green"}" data-strategy-complexity>${esc(complexity)}</span>
        ${degraded ? '<span class="badge badge-amber" data-strategy-degraded>降级建议，仅供参考</span>' : ""}
      </div>
      <div class="strategy-card__body">
        ${directionItems ? `<div class="strategy-card__row"><span class="small muted">方向构成</span><ul class="strategy-card__list">${directionItems}</ul></div>` : ""}
        <div class="strategy-card__row">
          <span class="small muted">推荐底稿</span>
          ${hasMaster
            ? `<p data-strategy-master>《${esc(masterTitle)}》 · 建议 ${projectCount} 个项目${projectCount === 2 ? " 深写" : " 组织"}</p>`
            : `<p class="small muted" data-strategy-master-empty>${esc(masterNote || "暂无推荐底稿")}</p>`}
          ${coverageItems ? `<ul class="strategy-card__list">${coverageItems}</ul>` : ""}
        </div>
        ${s.intent_line_suggestion
          ? `<div class="strategy-card__row"><span class="small muted">意向行建议</span><p>${esc(s.intent_line_suggestion)}</p></div>`
          : ""}
        ${skills.length
          ? `<div class="strategy-card__row"><span class="small muted">技能顺序建议</span><p>${skills.map((name) => esc(name)).join(" → ")}</p></div>`
          : ""}
        ${s.rationale
          ? `<div class="strategy-card__row"><span class="small muted">策略理由</span><p>${esc(s.rationale)}</p></div>`
          : ""}
        ${risks.length
          ? `<div class="strategy-card__row"><span class="small muted">风险提示</span><p>${risks.map((item) => esc(item)).join("；")}</p></div>`
          : ""}
        ${lowConfidence
          ? `<div class="strategy-card__row"><span class="small muted">备选方案</span><p>${projectCount === 2 ? "3" : "2"} 个项目：${esc(strategyAlternativeReason(s))}</p></div>`
          : ""}
        <div class="strategy-card__actions">
          <button type="button" class="btn btn-primary btn-sm" data-strategy-adopt ${hasMaster ? "" : "disabled"} title="${hasMaster ? "把推荐底稿填入下方主简历选择器" : "暂无推荐底稿"}">采用推荐</button>
          <button type="button" class="btn btn-outline btn-sm" data-strategy-dismiss>手动选择</button>
          <span class="small muted" data-strategy-status></span>
        </div>
      </div>
    </section>`;
}

function wireStrategyCardActions(mount, jobId, strategy) {
  const adopt = mount.querySelector("[data-strategy-adopt]");
  const dismiss = mount.querySelector("[data-strategy-dismiss]");
  const statusEl = mount.querySelector("[data-strategy-status]");
  if (adopt) {
    adopt.addEventListener("click", () => {
      const resumeId = strategy && strategy.recommended_master_resume_id;
      if (!resumeId) return;
      const select = $("[data-form='split-align'] [name='master_resume_id']");
      if (select) {
        select.value = resumeId;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        if (statusEl) statusEl.textContent = "已采用推荐底稿；运行对齐仍由你手动触发。";
        try {
          localStorage.setItem("resualign.currentResumeId", resumeId);
        } catch {
          /* storage unavailable: the selector is already filled */
        }
      }
    });
  }
  if (dismiss) {
    dismiss.addEventListener("click", () => {
      dismissedStrategyJobs.add(jobId);
      mount.innerHTML =
        '<p class="small muted" data-strategy-dismissed>已忽略策略建议，可手动选择底稿。</p>';
    });
  }
}

function renderDismissedStrategy(mount) {
  if (mount.dataset.strategyState === "dismissed") return;
  mount.innerHTML =
    '<p class="small muted" data-strategy-dismissed>已忽略策略建议，可手动选择底稿。</p>';
  mount.dataset.strategyState = "dismissed";
}

function loadStrategyResult(jobId) {
  if (strategyResults.has(jobId)) {
    return Promise.resolve(strategyResults.get(jobId));
  }
  if (!strategyRequests.has(jobId)) {
    const request = api(
      `/api/jobs/${encodeURIComponent(jobId)}/resume-strategy`,
      { method: "POST" },
    )
      .then((strategy) => ({ ok: true, strategy }))
      .catch(() => ({ ok: false }))
      .then((result) => {
        strategyResults.set(jobId, result);
        strategyRequests.delete(jobId);
        return result;
      });
    strategyRequests.set(jobId, request);
  }
  return strategyRequests.get(jobId);
}

export async function mountStrategyCard(app, jobId = "") {
  const mount = $("[data-strategy-card-mount]", app);
  if (!mount || !jobId) return;
  if (dismissedStrategyJobs.has(jobId)) {
    renderDismissedStrategy(mount);
    return;
  }
  if (
    mount.dataset.strategyState === "done" ||
    mount.dataset.strategyState === "error"
  ) {
    return;
  }
  if (!strategyResults.has(jobId)) {
    mount.innerHTML = '<p class="small muted">策略建议生成中…</p>';
  }
  const result = await loadStrategyResult(jobId);
  /* The canvas may have re-rendered while the request was in flight; paint
     into the live mount instead of the detached one. */
  const liveMount = $("[data-strategy-card-mount]", app) || mount;
  if (dismissedStrategyJobs.has(jobId)) {
    renderDismissedStrategy(liveMount);
    return;
  }
  if (result.ok) {
    liveMount.innerHTML = strategyCardHtml(result.strategy, jobId);
    liveMount.dataset.strategyState = "done";
    wireStrategyCardActions(liveMount, jobId, result.strategy);
  } else {
    liveMount.innerHTML =
      '<p class="small muted" data-strategy-error>策略建议暂不可用，不影响手动选择底稿与运行对齐。</p>';
    liveMount.dataset.strategyState = "error";
  }
}

function mobileActionBarHtml(
  resumes,
  alignmentRunning,
  alignment,
  blockedPanelRendered,
  blockedCount,
) {
  if (!blockedPanelRendered) {
    return workbenchPrimaryButtonHtml(resumes, alignmentRunning, alignment);
  }
  const hasResumes = Array.isArray(resumes) && resumes.length > 0;
  return `<button class="btn btn-primary wb-mobile-cta" type="button" data-wb-blocked-cta>查看被拦截建议（${esc(blockedCount)}）</button>
    <button class="btn btn-secondary" type="button" data-action="${hasResumes ? "run-alignment" : "go-resumes"}">${hasResumes ? "重新对齐" : "先创建主简历"}</button>`;
}

/* W9：底栏 CTA 的落点 —— 把用户送到真正能逐条看/重试被拦截建议的地方：
 * 1) 先切到「结果」面板。窄屏默认可能停在「调优」（.wb-main 被 CSS display:none），
 *    直接 scrollIntoView 会滚到一个看不见的节点，点了像没反应；
 *    若当前是 a4 模式（建议列表被移到右栏 suggest pane），则切到该 tab。
 * 2) 展开 <details>（默认折叠，折叠状态下里面的逐条卡是 display:none）。
 * 3) 滚动 + 把焦点交给折叠标题，键盘/读屏用户不用从页首重新 Tab。 */
function revealBlockedSuggestions(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  const panel = $("[data-wb-blocked]");
  if (!panel) return;
  const auxPane = panel.closest("[data-wb-aux-pane]");
  if (auxPane) {
    setWbAuxPane("suggest");
    setWbMobilePane("controls");
  } else if (state.wbMobilePane !== "diff") {
    setWbMobilePane("diff");
  }
  const details = panel.querySelector("details");
  if (details && !details.open) details.open = true;
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
  const toggle = panel.querySelector("[data-wb-blocked-toggle]");
  if (toggle && typeof toggle.focus === "function") {
    toggle.focus({ preventScroll: true });
  }
}

/* ------------------------------------------------------------------ */
/* Sprint 2 Live Sheet（实时定稿预览右栏）                              */
/* ------------------------------------------------------------------ */

/* B 契约的懒加载：format.js 由并行 agent B 提供 renderLiveSheetHtml /
 * liveSheetPatch；未合入时用本地 fallback（纯 pre 预览），保证功能可用。
 * 用动态 import 而非静态 import，避免在 B 合入前 imports-check 报缺失导出。 */
function loadLiveSheetApi() {
  if (!liveSheetApiPromise) {
    liveSheetApiPromise = import("./format.js")
      .then((mod) => ({
        renderLiveSheetHtml:
          typeof mod.renderLiveSheetHtml === "function"
            ? mod.renderLiveSheetHtml
            : fallbackLiveSheetHtml,
        liveSheetPatch:
          typeof mod.liveSheetPatch === "function" ? mod.liveSheetPatch : null,
      }))
      .catch(() => ({
        renderLiveSheetHtml: fallbackLiveSheetHtml,
        liveSheetPatch: null,
      }));
  }
  return liveSheetApiPromise;
}

/* 兜底渲染（B 未提供 renderLiveSheetHtml 时）：与契约同构——pane 头部 +
 * [data-live-sheet-paper] 容器，保证 applyLiveSheetPatch 能定位 paper。 */
function fallbackLiveSheetHtml(draft) {
  if (!draft) {
    return `
      <div class="split-pane__head">
        <div>
          <div class="split-section-title">定稿 Live Sheet</div>
          <div class="small muted">实时同步</div>
        </div>
      </div>
      <div class="live-sheet__paper" data-live-sheet-paper>
        <div class="muted small">暂无定稿。运行对齐并采纳建议后，将实时预览最终简历。</div>
      </div>`;
  }
  return `
    <div class="split-pane__head">
      <div>
        <div class="split-section-title">定稿 Live Sheet</div>
        <div class="small muted">实时同步</div>
      </div>
    </div>
    <div class="live-sheet__paper" data-live-sheet-paper>
      <div class="pre draft-preview">${esc(draft)}</div>
    </div>`;
}

/* 把画布重绘后的空 live pane 填上内容。fresh paper（无行节点）→ 整栏填充；
 * 已填充的 live pane 走 syncLiveSheetDraft 的增量路径。 */
async function mountLiveSheet(app, nextDraft) {
  const pane = $("[data-live-sheet-pane]", app);
  if (!pane) return;
  const api = await loadLiveSheetApi();
  pane.innerHTML = api.renderLiveSheetHtml(nextDraft);
  liveSheetPrevDraft = nextDraft;
}

/* main.js 采纳/应用采纳后调用：对已填充的 [data-live-sheet-pane] 做 DOM
 * 增量更新（按 data-live-line 对齐行、只 patch 变化行 + 高亮新增行），
 * 不整栏重渲染。prevDraft 为 null、draft 未变化或 patch API 缺失时回退为
 * 整栏填充。B 的 liveSheetPatch 返回 { html, rows, addedLines }（见
 * applyLiveSheetPatch）。 */
export async function syncLiveSheetDraft(newDraft, prevDraft) {
  const pane = $("[data-live-sheet-pane]");
  if (!pane) return false;
  /* 未变化：不动 DOM（含首次两者都为 null 的空草稿态）。 */
  if (prevDraft === newDraft) return true;
  const api = await loadLiveSheetApi();
  if (prevDraft !== null && api.liveSheetPatch) {
    const patch = api.liveSheetPatch(prevDraft, newDraft);
    if (patch && applyLiveSheetPatch(pane, patch)) {
      liveSheetPrevDraft = newDraft;
      return true;
    }
  }
  pane.innerHTML = api.renderLiveSheetHtml(newDraft);
  liveSheetPrevDraft = newDraft;
  return true;
}

/* 当前已渲染的 Live Sheet 草稿（采纳流程用它记录 prevDraft）。 */
export function getLiveSheetDraft() {
  return liveSheetPrevDraft;
}

/* 应用 B 的 liveSheetPatch 增量结果 { html, rows, addedLines }：
 * - rows —— [{ index, text, added }]，非空行按 index 排序；
 * - addedLines —— Set<number>，相对 prevDraft 新增的行序号；
 * - html —— 完整行渲染（含 live-sheet-line--added 高亮），可直接替换
 *   [data-live-sheet-paper] 的 innerHTML（B 契约推荐做法）。
 * 策略：paper 已是行结构（data-live-line）时按 rows 序号对齐增量更新
 * （缺的追加、多的移除、文本变化只改该行）；否则（renderLiveSheetHtml
 * 输出的是 markdown 元素）用 html 替换 paper。最后对 added 行加 flash
 * 高亮并滚动到可视区。 */
function applyLiveSheetPatch(pane, patch) {
  const paper = pane.querySelector("[data-live-sheet-paper]");
  if (!paper || !patch) return false;
  const rows = Array.isArray(patch.rows) ? patch.rows : null;
  const html = typeof patch.html === "string" ? patch.html : "";
  const added =
    patch.addedLines instanceof Set ? patch.addedLines : new Set();
  const hasLineRows = paper.querySelector("[data-live-line]") != null;
  if (rows && hasLineRows) {
    const byIndex = new Map(rows.map((row) => [row.index, row]));
    const existing = new Map();
    paper.querySelectorAll("[data-live-line]").forEach((el) => {
      existing.set(Number(el.dataset.liveLine), el);
    });
    /* 移除已不存在的行 */
    for (const [index, el] of existing) {
      if (!byIndex.has(index)) el.remove();
    }
    /* 倒序 upsert：确保新行按 index 顺序插入正确位置 */
    let anchor = null;
    for (let i = rows.length - 1; i >= 0; i--) {
      const row = rows[i];
      let el = existing.get(row.index);
      if (!el) {
        el = document.createElement("div");
        el.className = "live-sheet-line";
        el.setAttribute("data-live-line", String(row.index));
        paper.insertBefore(el, anchor);
      } else if (el.textContent !== row.text) {
        el.textContent = row.text;
      }
      el.classList.toggle("live-sheet-line--added", Boolean(row.added));
      anchor = el;
    }
  } else if (html) {
    paper.innerHTML = html;
  } else {
    return false;
  }
  flashLiveSheetLines(paper);
  if (added.size) {
    const firstAdded = Math.min(...added);
    const el = paper.querySelector(`[data-live-line="${firstAdded}"]`);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  return true;
}

/* 新增/变化行加短暂 flash 高亮（3s 后移除；持久高亮 live-sheet-line--added
 * 由 B 在 styles.css 提供）。 */
function flashLiveSheetLines(paper) {
  if (!paper) return;
  paper.querySelectorAll(".live-sheet-line--added").forEach((el) => {
    el.classList.add("live-sheet-line--flash");
  });
  window.setTimeout(() => {
    paper.querySelectorAll(".live-sheet-line--flash").forEach((el) =>
      el.classList.remove("live-sheet-line--flash"),
    );
  }, 3000);
}

/* ------------------------------------------------------------------ */
/* Sprint 2 T3: ?skill= 深链 → Inspector 差距区高亮定位                  */
/* ------------------------------------------------------------------ */

/* 解析 #/workspace/<jobId>?skill=X 的 skill 参数（本地解析，不依赖
 * format.js 的 parseHashValue 是否扩展——参考 state.route.resumeId 的
 * 解析方式，但 skill 由本模块直接读取 location.hash）。 */
function parseSkillFromHash(hash) {
  const value = String(hash || "").replace(/^#\/?/, "");
  const [, queryPart] = value.split("?");
  const query = new URLSearchParams(queryPart || "");
  return query.get("skill") || null;
}

/* 在 Inspector 的差距区定位含该技能的缺口项：模板渲染时已通过 B 的
 * highlightSkillGapHtml 打了 data-match-skill / is-skill-match 标记（当
 * pendingSkillFocus 存在时）；此处做 scrollIntoView + 短暂 flash，并兜底
 * 直接扫 .gap-tag 补标记（幂等）。未命中（gap 尚未就绪）时保持 pending，
 * 随画布重绘重试（renderCanvasExtras）。 */
function tryFocusSkill() {
  if (!pendingSkillFocus) return;
  const skill = pendingSkillFocus;
  const pane = $("[data-inspector-pane]");
  if (!pane) return;
  let matched = pane.querySelector("[data-match-skill]") != null;
  if (!matched) {
    const skillLower = skill.toLowerCase();
    pane.querySelectorAll(".gap-tag").forEach((node) => {
      const text = String(node.textContent || "").trim().toLowerCase();
      if (text === skillLower || text.includes(skillLower)) {
        node.setAttribute("data-match-skill", skill);
        node.classList.add("is-skill-match");
        matched = true;
      }
    });
  }
  if (!matched) return;
  const first = pane.querySelector("[data-match-skill]");
  if (first) {
    first.scrollIntoView({ behavior: "smooth", block: "center" });
    /* Phase 3：闪高亮走 .is-skill-flash 类（outline/background 在 styles.css，
     * 颜色由 --warn 派生），不再写行内样式、不再手动保存/恢复。 */
    first.classList.add("is-skill-flash");
    window.setTimeout(() => {
      first.classList.remove("is-skill-flash");
    }, 4000);
  }
  pendingSkillFocus = null;
}

/* Re-render the final-draft panel after every canvas repaint (SSE events
 * replace #app.innerHTML wholesale, so the panel would otherwise fall back
 * to its placeholder state). */
function renderCanvasExtras() {
  const app = $("#app-router-view");
  if (!app) return;
  renderFinalDraftPanel(app);
  /* T3: 每次画布重绘都尝试 ?skill= 深链定位；gap 未就绪时保持 pending。 */
  tryFocusSkill();
}

/* 定稿面板（与遗留 renderWorkspaceView 的 renderFinalDraftPanel 同构）。
 * 记录投递/导出等按钮复用 main.js 的 document 级 data-action 委托，
 * 无需在 live 画布内重复绑定（B5）。 */
function renderFinalDraftPanel(app) {
  const panel = $("[data-final-draft-panel]");
  if (!panel) return;
  const draft = state.wbFinalDraft;
  const job = state.wbJob || {};
  if (!draft || !draft.draft || state.wbViewMode === "a4") {
    panel.hidden = true;
    panel.innerHTML = "";
    return;
  }
  panel.hidden = false;
  const acceptedDiffCount = (Array.isArray(job.diffs) ? job.diffs : []).filter(
    (diff) => diff && diff.provenance_state === "accepted",
  ).length;
  const metaRows = [
    job.model ? `模型 ${esc(job.model)}` : "",
    job.prompt_version ? `Prompt ${esc(job.prompt_version)}` : "",
    draft.updated_at ? `保存 ${formatDate(draft.updated_at)}` : "",
    acceptedDiffCount ? `采纳 ${acceptedDiffCount} 条` : "",
  ].filter(Boolean).map((item) => `<span>${item}</span>`).join("");
  panel.innerHTML = `
    <div class="final-draft-head">
      <div>
        <h3>定稿简历</h3>
        <div class="draft-meta">
          <span class="badge badge-green" data-final-version>已定稿 v${draft.version}</span>
          <span class="small muted">第 ${draft.version} 版</span>
          <span class="final-draft-meta" data-final-draft-meta>${metaRows}</span>
        </div>
      </div>
    </div>
    <div class="pre draft-preview">${esc(draft.draft)}</div>
    <div class="draft-versions" data-draft-versions hidden></div>
    <div class="row final-draft-actions">
      ${jobApplyLinkHtml(job)}
      <button class="btn btn-primary btn-sm" data-action="record-application" data-id="${esc(job.job_id || "")}">记录投递</button>
      <button class="btn btn-secondary btn-sm" data-action="export-final-draft">导出 PDF</button>
      <button class="btn btn-secondary btn-sm" data-action="export-final-draft-md">导出 Markdown</button>
      <button class="btn btn-secondary btn-sm" data-action="export-final-draft-json">导出 JSON</button>
      <button class="btn btn-secondary btn-sm" data-action="save-as-new-resume">另存为新主简历</button>
      <button class="btn btn-ghost btn-sm" data-action="show-draft-versions">修订历史</button>
      <button class="btn btn-ghost btn-sm" data-action="show-job-timeline">时间线</button>
      ${(job.workbench_resume_id || "").trim() ? '<button class="btn btn-secondary btn-sm" data-action="update-master-resume">更新到主简历</button>' : ""}
    </div>`;
}

/* Rehydrate a minimal three-pane session from a persisted library job
   (no live workbench session exists for API/import-created jobs). */
export function buildSessionFromJob(job) {
  const profile = job.jd_profile || null;
  const persistedStatus = job.alignment_status || "idle";
  const alignmentStatus =
    persistedStatus === "succeeded"
      ? "succeeded"
      : persistedStatus === "failed"
        ? "failed"
        : "idle";
  const alignmentReason = job.alignment_reason || null;
  const alignmentError = job.alignment_error || null;
  return {
    job,
    jd: {
      status: profile ? "ready" : "idle",
      profile,
      summary: job.jd_summary || null,
      error: null,
    },
    gap: job.gap_report || {},
    alignment: {
      status: alignmentStatus,
      stage: alignmentStatus === "succeeded" ? "done" : "",
      reason: alignmentReason,
      error:
        alignmentStatus === "failed" ? alignmentError || null : null,
      notice:
        alignmentReason === "no_gap"
          ? "当前岗位没有需要补足的明确缺口，简历无需改写。"
          : null,
      diffs: job.diffs || [],
      invalid_diffs: job.invalid_diffs || [],
      draft: job.draft || job.final_draft || null,
      eval_score: job.eval_score || null,
    },
    meta: {},
  };
}

export function applyJobResultToSession(session, data) {
  if (!session || !data) return session;
  if (data.job_id) {
    session.job = { ...(session.job || {}), job_id: data.job_id };
  }
  const terminal = data.alignment && typeof data.alignment === "object"
    ? data.alignment
    : null;
  if (terminal) {
    session.alignment = {
      ...(session.alignment || {}),
      ...terminal,
      status: terminal.status || data.status || "failed",
      reason: terminal.reason || null,
      error: terminal.error || null,
      notice: terminal.notice || null,
      diffs: terminal.diffs || (data.result && data.result.diffs) || [],
      invalid_diffs:
        terminal.invalid_diffs ||
        (data.result && data.result.invalid_diffs) ||
        [],
      draft:
        terminal.draft ??
        (data.result && data.result.draft) ??
        session.alignment?.draft ??
        null,
      eval_score:
        terminal.eval_score ??
        (data.result && data.result.eval_score) ??
        null,
    };
  } else if (data.result) {
    session.alignment = {
      ...(session.alignment || {}),
      status: data.status || "succeeded",
      stage: "done",
      reason: data.reason || null,
      error: data.error || null,
      notice: data.notice || null,
      diffs: data.result.diffs || [],
      invalid_diffs: data.result.invalid_diffs || [],
      draft: data.result.draft || session.alignment?.draft || null,
      eval_score: data.result.eval_score || null,
    };
  }
  return session;
}

async function reconcileAlignmentFailure(session) {
  const job = (session && session.job) || {};
  if (!job || job.alignment_status === "succeeded") return session;
  if (job.alignment_status === "failed" && session.alignment?.reason) {
    return session;
  }
  const workbenchJobId = job.workbench_job_id;
  if (!workbenchJobId) return session;
  try {
    const snapshot = await api(
      `/api/jobs/${encodeURIComponent(workbenchJobId)}/analysis-status`,
    );
    const terminalStatus =
      snapshot.status === "expired" ? "failed" : snapshot.status;
    if (terminalStatus === "failed" || terminalStatus === "canceled") {
      const detail =
        snapshot.error ||
        (snapshot.status === "expired"
          ? "上次对齐任务已过期（服务重启或任务清理），结果未保留，请重新生成"
          : "对齐任务失败，请重试");
      session.alignment = {
        ...(session.alignment || {}),
        status: terminalStatus,
        stage: snapshot.status === "expired" ? "" : snapshot.stage || "",
        error: detail,
      };
      /* Bug-09: 失败绝不静默——toast 立即提示，随后的 render 会带持久错误条。 */
      toast(String(detail).slice(0, 300), "error");
    }
  } catch {
    session.alignment = {
      ...(session.alignment || {}),
      status: "failed",
      stage: "",
      error: "上次对齐任务已过期（服务重启或任务清理），结果未保留，请重新生成",
    };
  }
  return session;
}

export async function renderOptimizerCanvas(app, jobId) {
  stopOptimizerStreams();
  /* T3: 解析 #/workspace/<jobId>?skill=X 深链；renderSplitCanvas 重绘后由
   * tryFocusSkill 在 Inspector 差距区高亮定位。 */
  pendingSkillFocus = parseSkillFromHash(window.location.hash);
  autoAnalyzedJd = false;
  workbenchJobs = await api(`/api/jobs?limit=${WORKBENCH_JOBS_LIMIT}`);
  if (!jobId) {    if (workbenchJobs.length) {
      const targetId = workbenchJobs[0].job_id;
      const resumeId = state.route && state.route.resumeId;
      state.route = { name: "workspace", jobId: targetId, resumeId };
      window.history.replaceState(
        null,
        "",
        resumeId
          ? `#/workspace/${encodeURIComponent(targetId)}?resume=${encodeURIComponent(resumeId)}`
          : `#/workspace/${encodeURIComponent(targetId)}`,
      );
      toast("已自动打开最近岗位，可在工作台右上角切换", "info");
      return renderOptimizerCanvas(app, targetId);
    }
    const resumes = await api("/api/master-resumes?include_variants=true");
    state.wbResumes = resumes;
    app.innerHTML = `
      <div class="page-header page-header--workspace"><div><h2>单岗位工作台</h2>
        <div class="sub">从职位库选择岗位，或使用顶部万能输入直接创建新岗位</div></div></div>
      <div class="panel panel-card">
        <div class="field"><label>选择岗位</label>
          <select data-wb-job-select>
            <option value="">${workbenchJobs.length ? "选择岗位..." : "职位库为空，先粘贴一个 JD 吧"}</option>
            ${workbenchJobs.map((item) => `<option value="${esc(item.job_id)}">${esc(item.title)} · ${esc(item.company || "")}</option>`).join("")}
          </select></div>
        <div class="row mt-3">
          ${workbenchJobs.length ? '<button class="btn btn-primary" data-action="goto-selected-job">进入工作台</button>' : '<button class="btn btn-primary" data-action="open-command-panel">粘贴 JD / 链接</button>'}
        </div>
      </div>
    `;
    return;
  }
  const existing = workbenchJobs.find((item) => item.job_id === jobId);
  if (!existing) {
    /* A genuinely stale/removed job id: go back to the Dashboard instead of
       probing session routes that can only 404 for a missing job. */
    toast("岗位不存在，已返回驾驶舱", "info");
    window.location.hash = "#/dashboard";
    return;
  }
  let session = await loadSession(jobId);
  if (!session) {
    /* The job exists but has no workbench session (e.g. created via the
     * API / import). Rehydrate the three-pane canvas from the persisted
     * analysis product (jd_profile / gap_report / diffs) instead of
     * bouncing the user back to the Dashboard. */
    session = buildSessionFromJob(existing);
  }
  /* #B5: the session job snapshot can be stale (created before the last
     final-draft save); refresh the draft fields from the fresh job list
     so the live canvas renders the current 定稿 + 记录投递 button. */
  const freshJob = workbenchJobs.find((item) => item.job_id === jobId);
  if (freshJob && session.job) {
    session.job = {
      ...session.job,
      source_url: freshJob.source_url,
      jd_url: freshJob.jd_url,
      status: freshJob.status,
      applied_at: freshJob.applied_at,
      offer_at: freshJob.offer_at,
      rejected_at: freshJob.rejected_at,
      next_step: freshJob.next_step,
      next_step_due_at: freshJob.next_step_due_at,
      interview_stage: freshJob.interview_stage,
      final_draft: freshJob.final_draft,
      final_draft_version: freshJob.final_draft_version,
      final_draft_updated_at: freshJob.final_draft_updated_at,
      workbench_job_id: freshJob.workbench_job_id,
      diffs: freshJob.diffs,
      invalid_diffs: freshJob.invalid_diffs,
      draft: freshJob.draft,
    };
  }
  session = await reconcileAlignmentFailure(session);
  activeSession = session;
  activeSessionUrl = session.meta && session.meta.event_url;
  activeJobId = (session.job && session.job.job_id) || jobId;
  state.wbJob = session.job || state.wbJob;
  const resumes = await api("/api/master-resumes?include_variants=true");
  state.wbResumes = resumes;
  renderSplitCanvas(app, session, resumes, workbenchJobs);
  const terminalAlignment = isTerminalAlignment(session);
  if (terminalAlignment) {
    stopWorkbenchLiveChannels();
  } else {
    startPollingFallback(session);
    startEventStream(session);
    resumeAlignmentProgress();
    autoAnalyzeJd(session);
  }
}

/* 自动分析只在「还没有画像、也没在跑、也没失败过」时触发：失败态如果每次
 * 进工作台都自动重跑，用户会为同一个坏节点反复付费，且页面一刷新就再烧一
 * 次。失败态改由 JD 失败提示里的「重试 JD 分析」手动触发，二者走同一条
 * retryWorkbenchAnalysis 路径（同一接口、同一状态更新），只是触发时机不同。 */
async function autoAnalyzeJd(session) {
  if (autoAnalyzedJd || !session || !session.session_id) return;
  const jd = session.jd || {};
  const job = session.job || {};
  if (
    jd.profile ||
    jd.status === "queued" ||
    jd.status === "running" ||
    jd.status === "failed" ||
    !(job.jd_text || "").trim()
  ) {
    return;
  }
  autoAnalyzedJd = true;
  try {
    await retryWorkbenchAnalysis(session);
  } catch {
    /* keep the manual "重试 JD 分析" entry available for retry */
  }
}

async function loadSession(jobId) {
  try {
    return await api(`/api/workspace/session/${encodeURIComponent(jobId)}`);
  } catch {
    return null;
  }
}

function startEventStream(session) {
  if (!session || !session.meta || !session.meta.event_url) return;
  if (isTerminalAlignment(session)) {
    stopEventStream();
    return;
  }
  stopEventStream();
  const controller = new AbortController();
  activeEventAbort = controller;
  const url = session.meta.event_url.startsWith("http")
    ? session.meta.event_url
    : `${window.location.origin}${session.meta.event_url}`;
  const headers = state.token ? { Authorization: `Bearer ${state.token}` } : {};
  fetch(url, { headers, signal: controller.signal })
    .then(async (response) => {
      if (!response.ok || !response.body) return;
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let eventName = "message";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";
        for (const block of blocks) {
          let data = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            if (line.startsWith("data:")) data += line.slice(5).trim();
          }
          if (data) {
            try {
              handleEvent(eventName, JSON.parse(data));
            } catch {
              /* skip malformed event */
            }
            eventName = "message";
          }
        }
      }
    })
    .catch((error) => {
      if (error.name !== "AbortError" && activeEventAbort === controller) {
        scheduleReconnect();
      }
    });
}

function startPollingFallback(session) {
  stopPollingFallback();
  if (!session || !session.session_id) return;
  if (isTerminalAlignment(session)) {
    return;
  }
  fallbackEtag = (session.meta && session.meta.etag) || "";
  fallbackPollTimer = window.setInterval(() => pollSessionFallback(session.session_id), 2500);
  pollSessionFallback(session.session_id);
}

function stopPollingFallback() {
  if (fallbackPollTimer) {
    window.clearInterval(fallbackPollTimer);
    fallbackPollTimer = 0;
  }
  fallbackEtag = "";
}

function isTerminalAlignment(session) {
  return ["failed", "canceled", "succeeded"].includes(
    session && session.alignment && session.alignment.status,
  );
}

function stopWorkbenchLiveChannels() {
  stopAlignmentPoll();
  stopPollingFallback();
  stopEventStream();
}

async function pollSessionFallback(sessionId) {
  if (!fallbackPollTimer || !activeSession) return;
  try {
    const headers = state.token
      ? { Authorization: `Bearer ${state.token}` }
      : {};
    if (fallbackEtag) headers["If-None-Match"] = fallbackEtag;
    const response = await fetch(
      `/api/workbench/session/${encodeURIComponent(sessionId)}`,
      { headers },
    );
    /* Route changes stop the poller while a request is in flight; a stale
       response must not repaint the new route with the workbench canvas. */
    if (!fallbackPollTimer || !activeSession) return;
    if (response.status === 304) return;
    if (!response.ok) return;
    const updated = await response.json();
    if (!fallbackPollTimer || !activeSession) return;
    const nextEtag = updated.meta && updated.meta.etag;
    if (nextEtag === fallbackEtag) return;
    fallbackEtag = nextEtag || "";
    /* #B4: the store session never mirrors frontend event interpretation
       of alignment (its alignment stays idle), and any session update
       (e.g. autoAnalyzeJd) bumps the etag. A poll must therefore not let
       a stale "idle" alignment resurrect a locally reconciled terminal
       task (failed/canceled/succeeded). */
    if (
      activeSession &&
      activeSession.alignment &&
      ["failed", "canceled", "succeeded"].includes(
        activeSession.alignment.status,
      ) &&
      updated.alignment &&
      !["failed", "canceled", "succeeded"].includes(updated.alignment.status)
    ) {
      updated.alignment = { ...updated.alignment, ...activeSession.alignment };
    }
    activeSession = updated;
    const app = $("#app-router-view");
    if (app && activeSession.session_id === sessionId) {
      const resumes = await api("/api/master-resumes?include_variants=true");
      renderSplitCanvas(app, activeSession, resumes, workbenchJobs);
    }
  } catch {
    /* keep the timer running; the next tick retries */
  }
}

function scheduleReconnect() {
  if (activeEventTimer) window.clearTimeout(activeEventTimer);
  activeEventTimer = window.setTimeout(() => {
    activeEventTimer = 0;
    if (activeSession && activeSession.meta && activeSession.meta.event_url) {
      startEventStream(activeSession);
    }
  }, 2500);
}

function stopEventStream() {
  if (activeEventAbort) activeEventAbort.abort();
  activeEventAbort = null;
  if (activeEventTimer) {
    window.clearTimeout(activeEventTimer);
    activeEventTimer = 0;
  }
}

function handleEvent(eventName, data) {
  if (!activeSession) return;
  if (eventName === "heartbeat") return;
  if (eventName === "job.stage") {
    if (data.job_id && (!activeSession.job || !activeSession.job.job_id)) {
      activeSession.job = { ...(activeSession.job || {}), job_id: data.job_id };
    }
    if (data.workbench) {
      if (alignmentReconciled) return;
      activeSession.alignment = {
        ...(activeSession.alignment || {}),
        status: "running",
        stage: data.stage || "",
        message: data.message || "",
      };
    } else {
      activeSession.jd = {
        ...(activeSession.jd || {}),
        status: "queued",
        error: null,
        code: null,
      };
      activeSession.gap = {
        ...(activeSession.gap || {}),
        status: "queued",
        error: null,
        code: null,
      };
      /* 新一轮开始：上一轮的失败态作废，否则错误横幅会挂在一次成功的运行上。 */
      activeSession.status = "running";
      activeSession.error = null;
      activeSession.errorCode = null;
      activeSession.errorAction = null;
      activeSession.errorStage = null;
    }
  } else if (eventName === "job.gap_ready") {
    if (data.job_id) {
      activeSession.job = { ...(activeSession.job || {}), job_id: data.job_id };
    }
    /* gap 降级也意味着画像已经拿到：JD 侧无论如何都是 ready，顺手清掉上一轮
     * 遗留的错，别让两张面板同时报错（连坐显示）。 */
    activeSession.jd = {
      profile: data.jd_profile || null,
      status: "ready",
      error: null,
      code: null,
    };
    activeSession.gap = {
      status: data.status === "blocked" ? "blocked" : "ready",
      score: data.gap_report ? null : null,
      gap_report: data.gap_report || null,
      cache_hit: Boolean(data.cache_hit),
      error: data.error || null,
      code: data.code || null,
    };
    if (data.gap_report) {
      const missing = (data.gap_report.missing_keywords || []).length;
      activeSession.gap.score = missing ? Math.max(30, 100 - missing * 15) : 90;
    }
  } else if (eventName === "job.error") {
    activeSession.status = "failed";
    activeSession.error = data.error;
    activeSession.errorCode = data.code || null;
    activeSession.errorStage = data.stage || null;
    const notice = llmFailureNotice(
      data.code,
      data.error || "分析失败，请重试",
    );
    activeSession.errorAction = notice.action;
    /* 有码就用「标签 + 行动」，没码退回后端人话；都要不着才用兜底。 */
    toast(
      data.code ? `${notice.label}：${notice.action}` : notice.label,
      "error",
    );
  } else if (eventName === "job.result") {
    applyJobResultToSession(activeSession, data);
  }
  const app = $("#app-router-view");
  if (app) {
    api("/api/master-resumes?include_variants=true")
      .then((resumes) =>
        renderSplitCanvas(app, activeSession, resumes, workbenchJobs),
      )
      .catch(() =>
        renderSplitCanvas(app, activeSession, [], workbenchJobs),
      );
  }
}

function stopOptimizerStreams() {
  stopEventStream();
  stopPollingFallback();
  if (activePollTimer) {
    window.clearInterval(activePollTimer);
    activePollTimer = 0;
  }
  activePollJobId = null;
  alignmentStartedAt = 0;
  alignmentReconciled = false;
  activeSession = null;
  activeSessionUrl = null;
  activeJobId = null;
  autoAnalyzedJd = false;
  pendingSkillFocus = null;
  liveSheetPrevDraft = null;
}

async function resumeAlignmentProgress() {
  const session = activeSession;
  const job = session && session.job;
  const analysisId = job && job.workbench_job_id;
  if (
    !analysisId ||
    (session &&
      typeof session.session_id === "string" &&
      session.session_id.startsWith("job:"))
  ) {
    return;
  }
  if (
    activeSession.alignment &&
    activeSession.alignment.status === "succeeded"
  ) {
    return;
  }
  let snapshot;
  try {
    snapshot = await api(
      `/api/jobs/${encodeURIComponent(analysisId)}/analysis-status`,
    );
  } catch {
    /* The pinned analysis job was cleaned up (TTL). Keep the canvas open
     * with the persisted data and let the user rerun alignment; never
     * bounce a valid job's workspace back to the Dashboard. */
    stopAlignmentPoll();
    return;
  }
  if (snapshot.status === "expired") {
    setAlignmentTerminal({
      status: "failed",
      error: "上次对齐任务已过期（服务重启或任务清理），结果未保留，请重新生成",
    });
    return;
  }
  if (snapshot.status === "failed" || snapshot.status === "canceled") {
    /* Terminal job: surface the failure instead of replaying "running". */
    setAlignmentTerminal(snapshot);
    return;
  }
  if (["queued", "running"].includes(snapshot.status)) {
    activePollJobId = analysisId;
    alignmentStartedAt = Date.now();
    if (activePollTimer) window.clearInterval(activePollTimer);
    activePollTimer = window.setInterval(() => pollAlignmentJob(), 1000);
    pollAlignmentJob();
  }
}

/* Reset the alignment state to a terminal status (failed/canceled) and
 * repaint, so the run button becomes usable again ("重新运行对齐"). */
function setAlignmentTerminal(snapshot) {
  stopWorkbenchLiveChannels();
  alignmentReconciled = true;
  if (!activeSession) return;
  const status = snapshot.status === "canceled" ? "canceled" : "failed";
  activeSession.alignment = {
    ...(activeSession.alignment || {}),
    status,
    stage: snapshot.stage || status,
    error:
      snapshot.error ||
      (status === "canceled" ? "对齐任务已取消" : "对齐任务失败，请重新运行"),
    elapsed_seconds: Number(snapshot.elapsed_seconds) || 0,
    diffs: (snapshot.result && snapshot.result.diffs) || [],
    invalid_diffs: (snapshot.result && snapshot.result.invalid_diffs) || [],
    draft: (snapshot.result && snapshot.result.draft) || activeSession.alignment?.draft || null,
    eval_score: (snapshot.result && snapshot.result.eval_score) || null,
  };
  rerenderActiveCanvas();
  toast(
    status === "canceled"
      ? "对齐任务已取消"
      : "对齐任务失败或已过期，可重新运行",
    status === "canceled" ? "info" : "error",
  );
}

async function rerenderActiveCanvas() {
  if (!activeSession) return;
  const app = $("#app-router-view");
  if (!app) return;
  let resumes = [];
  try {
    resumes = await api("/api/master-resumes?include_variants=true");
  } catch {
    /* keep the empty list; the canvas still renders */
  }
  renderSplitCanvas(app, activeSession, resumes, workbenchJobs);
}

/* Cancel the active alignment task. Backend cancel only applies to queued
 * jobs; for running jobs we stop the local wait and release the form so
 * the user can retry (#B4). */
export async function cancelActiveAlignment() {
  const jobId = activePollJobId;
  if (!jobId) {
    toast("当前没有可取消的对齐任务", "error");
    return;
  }
  let snapshot;
  try {
    snapshot = await api(
      `/api/jobs/${encodeURIComponent(jobId)}/analysis-status`,
    );
  } catch {
    stopAlignmentPoll();
    window.location.hash = "#/dashboard";
    return;
  }
  if (snapshot.status === "expired") {
    setAlignmentTerminal({
      status: "failed",
      error: "上次对齐任务已过期（服务重启或任务清理），结果未保留，请重新生成",
    });
    return;
  }
  if (!["queued", "running"].includes(snapshot.status)) {
    toast("当前没有可取消的对齐任务", "error");
    return;
  }
  if (snapshot.status === "queued") {
    try {
      await api(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
      });
      setAlignmentTerminal({ status: "canceled", error: null });
      toast("对齐任务已取消", "success");
    } catch (error) {
      toast(error.message, "error");
    }
    return;
  }
  /* running: cancel is a no-op server-side; stop local waiting and reset
     to idle so the workspace is not stuck with a disabled run button. The
     task still finishes in the background and its result is persisted. */
  stopAlignmentPoll();
  alignmentReconciled = false;
  if (activeSession) {
    activeSession.alignment = {
      ...(activeSession.alignment || {}),
      status: "idle",
      stage: "",
      error: null,
    };
    rerenderActiveCanvas();
  }
  toast("任务将继续在后台完成，结果仍会保存；已停止本地等待", "info");
}

export async function startAlignmentRun(jobId, resumeId, granularity, focus, runEval) {
  if (!jobId) {
    throw new Error("岗位上下文尚未就绪，请刷新后重试");
  }
  /* A fresh run must not compare against the previous run's original text,
     accepted indices, or accumulated draft. */
  state.wbOriginalContent = null;
  state.wbAcceptedIndices = null;
  if (state.wbWorkingDraft && state.wbWorkingDraft.jobId === jobId) {
    state.wbWorkingDraft = null;
  }
  if (state.wbAcceptedBullets) delete state.wbAcceptedBullets[jobId];
  const payload = {
    master_resume_id: resumeId,
    granularity: granularity || "medium",
    prompt_focus: focus || "balanced",
  };
  /* F1: per-run 评估开关，勾选传 true，不勾选不传（None 回退全局默认）。 */
  if (runEval !== undefined) payload.run_eval = runEval;
  const result = await api(`/api/jobs/${encodeURIComponent(jobId)}/workbench`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  alignmentReconciled = false;
  if (activeSession) {
    activeSession.alignment = {
      ...(activeSession.alignment || {}),
      status: "queued",
      stage: "queued",
      error: null,
    };
    const app = $("#app-router-view");
    if (app) {
      const resumes = await api("/api/master-resumes?include_variants=true");
      renderSplitCanvas(app, activeSession, resumes, workbenchJobs);
    }
  }
  activePollJobId = result.job_id;
  alignmentStartedAt = Date.now();
  if (activePollTimer) window.clearInterval(activePollTimer);
  activePollTimer = window.setInterval(() => pollAlignmentJob(), 1000);
  pollAlignmentJob();
  return result;
}

/* B4（2026-09-06 走查 #81）：排队被预检拦截（422，如 402 欠费）时，把
 * 拦截原因落成对齐失败终态并重渲染——三阶段清单显示「任务失败：原因」，
 * 不再停在 pending 样式让用户分不清该等还是该去设置。 */
export async function markAlignmentBlocked(message) {
  if (!activeSession) return;
  activeSession.alignment = {
    ...(activeSession.alignment || {}),
    status: "failed",
    stage: "failed",
    error: message,
  };
  const app = $("#app-router-view");
  if (app) {
    try {
      const resumes = await api("/api/master-resumes?include_variants=true");
      renderSplitCanvas(app, activeSession, resumes, workbenchJobs);
    } catch {
      /* 渲染失败不影响 toast 提示本身 */
    }
  }
}

/* P1（2026-12-06）：分析重试的统一判定。
 * - pending：JD/差距任一阶段 queued/running，禁止再发请求；
 * - complete：画像与缺口报告都在，没有可重跑的东西；
 * - null：JD 失败（无画像）或差距失败（有画像、无报告），可重试。
 * 后端 analyze 端点本身只对「gap 阶段未落定」放行（workspace.py
 * session_gap_stage_pending），这里的前端判定与之对齐，不额外扩大范围。 */
export function workbenchAnalysisRetryBlocked(session) {
  const target = session || null;
  if (!target || !target.session_id) return "no-session";
  const jd = target.jd || {};
  const gap = target.gap || {};
  if (
    jd.status === "queued" ||
    jd.status === "running" ||
    gap.status === "queued" ||
    gap.status === "running"
  ) {
    return "pending";
  }
  if (jd.profile && gap.gap_report) return "complete";
  return null;
}

/* P1（2026-12-06）：重整 JD 画像 / 差距分析。``retry-gap-stage`` 与
 * ``analyze-jd`` 两个入口都走这里，保证「自动、手动、重试」共用同一个接口与
 * 同一套状态回写；``options.request`` 仅用于测试注入。 */
export async function retryWorkbenchAnalysis(session = activeSession, options = {}) {
  const target = session;
  const request = options.request || api;
  const button = options.button || null;
  const blocked = workbenchAnalysisRetryBlocked(target);
  if (blocked) return { started: false, reason: blocked };
  if (analysisRetryInFlight) return { started: false, reason: "in-flight" };
  analysisRetryInFlight = true;
  if (button) {
    button.disabled = true;
    button.classList.add("is-loading");
  }
  try {
    await request(
      `/api/workbench/session/${encodeURIComponent(target.session_id)}/analyze`,
      { method: "POST" },
    );
    target.jd = {
      ...(target.jd || {}),
      status: "queued",
      error: null,
      code: null,
    };
    target.gap = {
      ...(target.gap || {}),
      status: "queued",
      error: null,
      code: null,
    };
    if (target === activeSession) {
      const app = $("#app-router-view");
      if (app) {
        try {
          const resumes = await api("/api/master-resumes?include_variants=true");
          renderSplitCanvas(app, target, resumes, workbenchJobs);
        } catch {
          /* 状态已回写为 queued；SSE/轮询会继续把失败横幅换掉 */
        }
      }
    }
    return { started: true };
  } catch (error) {
    if (button) {
      button.disabled = false;
      button.classList.remove("is-loading");
    }
    throw error;
  } finally {
    analysisRetryInFlight = false;
  }
}

export async function analyzeActiveJd(options = {}) {
  const session = activeSession;
  if (!session || !session.session_id) {
    return { started: false, reason: "no-session" };
  }
  const jd = session.jd || {};
  if (jd.status === "queued" || jd.status === "running") {
    return { started: false, reason: "pending" };
  }
  if (jd.profile) return { started: false, reason: "complete" };
  return retryWorkbenchAnalysis(session, options);
}

async function pollAlignmentJob() {
  const jobId = activePollJobId;
  if (!jobId) return;
  try {
    const snapshot = await api(
      `/api/jobs/${encodeURIComponent(jobId)}/analysis-status`,
    );
    const app = $("#app-router-view");
    if (activeSession && app) {
      const resolvedStatus =
        snapshot.status === "expired" ? "failed" : snapshot.status;
      activeSession.alignment = {
        status: resolvedStatus === "succeeded" ? "succeeded" : resolvedStatus === "failed" ? "failed" : "running",
        stage: snapshot.stage || snapshot.status || "",
        error:
          snapshot.error ||
          (snapshot.status === "expired"
            ? "上次对齐任务已过期（服务重启或任务清理），结果未保留，请重新生成"
            : null),
        elapsed_seconds: Number(snapshot.elapsed_seconds) || 0,
        diffs: (snapshot.result && snapshot.result.diffs) || [],
        invalid_diffs: (snapshot.result && snapshot.result.invalid_diffs) || [],
        draft: (snapshot.result && snapshot.result.draft) || activeSession.alignment?.draft || null,
        eval_score: (snapshot.result && snapshot.result.eval_score) || null,
      };
      if (
        ["succeeded", "failed", "canceled", "expired"].includes(
          snapshot.status,
        )
      ) {
        stopWorkbenchLiveChannels();
        alignmentReconciled = true;
        if (resolvedStatus === "succeeded") {
          const reloadTarget =
            activeJobId ||
            activeSession.session_id ||
            (activeSession.job && activeSession.job.job_id);
          const session = await loadSession(reloadTarget);
          if (session) activeSession = session;
          activeJobId = (session.job && session.job.job_id) || activeJobId;
          const resumes = await api("/api/master-resumes?include_variants=true");
          renderSplitCanvas(app, activeSession, resumes, workbenchJobs);
          toast("对齐分析完成", "success");
        } else {
          renderSplitCanvas(
            app,
            activeSession,
            await api("/api/master-resumes?include_variants=true"),
            workbenchJobs,
          );
          toast(
            activeSession.alignment.error ||
              `对齐任务：${resolvedStatus}`,
            resolvedStatus === "failed" ? "error" : "info",
          );
        }
        return;
      }
      const statusNode = $("[data-align-status]");
      const stageKey = snapshot.stage || snapshot.status || "";
      if (statusNode) {
        statusNode.textContent = `正在生成：${
          STAGE_LABELS[stageKey] || stageKey || "..."
        }`;
      }
      const stageNode = $("[data-align-stage]");
      if (stageNode) {
        stageNode.textContent = STAGE_LABELS[stageKey] || stageKey || "正在生成";
      }
      const fill = $(".align-progress__fill");
      /* Phase 3：宽度经 --fill 注入 */
      if (fill) fill.style.setProperty("--fill", `${alignProgressPercent(stageKey)}%`);
      const elapsed = $("[data-align-elapsed]");
      if (elapsed) {
        elapsed.textContent = formatElapsed(
          alignmentStartedAt ? Date.now() - alignmentStartedAt : 0,
        );
      }
      const runButton = $("[data-align-run]");
      if (runButton) runButton.disabled = true;
    }
  } catch {
    /* #B4: a poll failure mid-flight must not leave the workspace stuck
     * in "running" with no recovery path. */
    stopAlignmentPoll();
    alignmentReconciled = true;
    if (activeSession) {
      activeSession.alignment = {
        ...(activeSession.alignment || {}),
        status: "failed",
        stage: "failed",
        error: "对齐任务查询失败，请重试",
      };
      rerenderActiveCanvas();
    }
    toast("对齐任务查询失败，请重试", "error");
  }
}

function stopAlignmentPoll() {
  if (activePollTimer) {
    window.clearInterval(activePollTimer);
    activePollTimer = 0;
  }
  activePollJobId = null;
  alignmentStartedAt = 0;
}

const WB_AUX_PANES = ["suggest", "inspector", "livesheet", "controls"];

export function setWbAuxPane(pane) {
  if (!WB_AUX_PANES.includes(pane)) return;
  activeAuxPane = pane;
  const app = $("#app-router-view");
  if (!app) return;
  app.querySelectorAll("[data-wb-tab-v3]").forEach((tab) => {
    const active = tab.dataset.wbTabV3 === pane;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  app.querySelectorAll("[data-wb-aux-pane]").forEach((node) => {
    node.classList.toggle("active", node.dataset.wbAuxPane === pane);
  });
}

/* 工作台主区显示模式：diff=对照编辑（diff list 在 main），
 * a4=A4 纸预览（diff list 移入右栏「建议」tab，避免 DOM 重复）。 */
export function setWbViewMode(mode) {
  if (mode !== "diff" && mode !== "a4") return;
  state.wbViewMode = mode;
  const app = $("#app-router-view");
  if (!app || !state.route || state.route.name !== "workspace") return;
  /* 已有活跃会话且简历列表已加载时只重排现有画布：renderOptimizerCanvas 会
   * 整画布重挂载并经 stopOptimizerStreams 杀掉在跑对齐的轮询/SSE，再以
   * session store 的旧终态重绘——对齐进行中切视图会让画布永远停在旧结果
   * （2026-08-27 CI mobile 冒烟复现）。wbResumes 未就绪时退回整挂载，
   * 避免 workbenchPrimaryButtonHtml 拿到空列表渲染出错误的「无简历」态。 */
  if (activeSession && state.wbResumes && state.wbResumes.length) {
    renderSplitCanvas(app, activeSession, state.wbResumes, workbenchJobs);
    return;
  }
  renderOptimizerCanvas(app, activeJobId || (state.route && state.route.jobId) || "");
}

export function closeSplitCanvas() {
  stopOptimizerStreams();
}

export function activeSessionForExport() {
  return activeSession;
}


export function copyAlignMarkdown(jobId, session) {
  const alignment = (session && session.alignment) || {};
  const job = (session && session.job) || {};
  const diffs = alignment.diffs || [];
  const lines = [
    `# ${job.title || "对齐简历"}`,
    "",
    `> 匹配度：${alignment.eval_score && alignment.eval_score.jd_match_score != null ? alignment.eval_score.jd_match_score : session && session.gap && session.gap.score != null ? session.gap.score : "-"}/100`,
    "",
    "## 对齐内容",
    "",
    alignment.draft || "（尚未生成定稿）",
    "",
    "## 修改建议",
    "",
    ...diffs.map(
      (diff, index) =>
        `${index + 1}. [${diff.type || "modify"}] ${diff.reason || ""}${diff.provenance_state ? `（${PROVENANCE_LABELS[diff.provenance_state] || diff.provenance_state}）` : ""}`,
    ),
  ];
  const text = lines.join("\n");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(
      () => toast("Markdown 已复制", "success"),
      () => fallbackCopy(text),
    );
  } else {
    fallbackCopy(text);
  }
}

function fallbackCopy(text) {
  const node = document.createElement("textarea");
  node.value = text;
  node.className = "copy-helper"; /* Phase 3：固定+不可见走类 */
  document.body.append(node);
  node.select();
  try {
    document.execCommand("copy");
    toast("Markdown 已复制", "success");
  } catch {
    toast("复制失败，请手动选择", "error");
  }
  node.remove();
}
