import {
  $,
  $$,
  api,
  applyPendingStatusTransition,
  buildDiagnosisMarkdown,
  cancelPendingStatusTransition,
  canonicalJobStatus,
  closeModal,
  confirmBackwardStatus,
  confirmTerminalStatus,
  download,
  esc,
  formatDate,
  isBackwardJobStatus,
  jobStatusLabel,
  jobStatusRank,
  normalizeVocabulary,
  openLoginModal,
  renderBatchResults,
  refreshOptimizePanel,
  renderDiagnosisError,
  renderDiagnosisProgress,
  renderOptimizeError,
  renderOptimizeProgress,
  setWbMobilePane,
  showModal,
  startBatchPolling,
  startDiagnosisPolling,
  startOptimizePolling,
  state,
  stopAllPolling,
  stopBatchPolling,
  stopDiagnosisPolling,
  stopOptimizePolling,
  toast,
  vocabularyList,
} from "./events.js";
import { getThemeMode, initTheme, setThemeMode, toggleTheme } from "./theme.js";
import {
  balanceTierHtml,
  deliveryGuardHtml,
  localDataCardHtml,
  railTotalsFromKpi,
  settingsAuthCardHtml,
  settingsGuardrailHtml,
  syncRailToday,
  syncRailTodayTotals,
  themePanelHtml,
} from "./graft.js";
import { renderDashboard } from "./dashboard-view.js";
import { renderReviewView } from "./review-view.js";
import {
  openResumeCreator,
  openResumeEditor,
  profileEditFormHtml,
  renderResumeCenter,
} from "./resume-center.js";
import {
  resumeLibraryAction,
  resumeLibrarySourceChanged,
  submitResumeLibraryDirection,
  submitResumeLibraryVariant,
} from "./resume-library.js";
import {
  closeCommandPanel,
  confirmCommandPanel,
  initializeCommandPanel,
  openCommandPanel,
  runQuickEval,
} from "./command-panel.js";
import {
  analyzeActiveJd,
  activeSessionForExport,
  cancelActiveAlignment,
  closeSplitCanvas,
  copyAlignMarkdown,
  getLiveSheetDraft,
  renderOptimizerCanvas,
  setWbAuxPane,
  setWbViewMode,
  markAlignmentBlocked,
  retryWorkbenchAnalysis,
  startAlignmentRun,
  syncLiveSheetDraft,
} from "./split-canvas.js";
import {
  setCanvasRenderHook,
} from "./kanban.js";
import { renderJobHall, syncJobHallFromHash } from "./job-hall.js";
import { renderCaptureView } from "./capture-view.js";
import {
  applyAcceptedDiffsToDraft,
  applyDiffToDraft,
  backupRestoreGuide,
  batchPanelHtml,
  batchRowsToCsv,
  buildJobsBackup,
  collectAcceptedOptimizeItems,
  buildLiveCompareHtml,
  isJdUrl,
  jobApplyLinkHtml,
  jobEditFormHtml,
  jobFollowupFormHtml,
  jobSelectOptionsHtml,
  jobTimelineFormHtml,
  jobsToCsv,
  LLM_ROLE_LABELS,
  llmNodeCardHtml,
  llmNodeFormHtml,
  nodeTestResultHtml,
  offerCelebrationHtml,
  onboardingSteps,
  parseHashValue,
  preanalyzeResultHtml,
  RESUME_LIST_SENTINEL,
  renderMarkdown,
  renderOnboardingCard,
  ruleFormHtml,
  roleBindingsPanelHtml,
  ruleListHtml,
  runEvalFromForm,
  settingsBentoHtml,
  settingsModeSwitchHtml,
  simpleLlmSetupHtml,
  draftDiffHtml,
  draftVersionsHtml,
  applicationSummaryHtml,
  jobTimelineHtml,
  recordApplicationFormHtml,
  snapshotDrawerHtml,
} from "./format.js";
import { icon } from "./icons.js";
import {
  classifySkipMessages,
  renderSkipDetail,
} from "./skip-detail.js";

/* render() wipes #app-router-view and then rebuilds it across an await, so the
 * import form (and the job-table section inside it) is a *new* node by the time
 * it settles. Any status line, result detail, or half-filled path written
 * before that point is silently discarded — which is why the "同步完成：新建 N"
 * line never actually stayed on screen, and why the CSV path the user just
 * typed vanished the moment a sync finished. Snapshot the form, await the
 * render, then put it all back. */
function snapshotImportForm(form) {
  if (!form) return null;
  const values = {};
  form.querySelectorAll("input[name], textarea[name], select[name]")
    .forEach((node) => {
      if (node.type === "file") return;
      if (node.type === "checkbox") values[node.name] = !!node.checked;
      else values[node.name] = node.value;
    });
  return { open: !form.hidden, values };
}

function restoreImportForm(snapshot, statusSelector, statusText, errors, collapse) {
  if (!snapshot) return;
  const form = document.querySelector('[data-form="job-import"]');
  if (!form) return;
  /* collapse = 任务已完成、产物在别处。粘贴 CSV 的产物就是看板上的岗位，
   * 继续把一个填满视口的大表单留在屏幕上，等于让用户导入完盯着自己刚贴的
   * 那段 CSV，看板被顶到折叠线以下。此时状态文案也不再写回表单 —— 它已经
   * hidden，而 toast 里有同一句摘要，两处都留着会让「完成：新建 N」在 DOM
   * 里匹配到隐藏节点。岗位表同步不传 collapse：它的产物就是表单里的未入库
   * 明细，收起等于把结果藏起来。 */
  form.hidden = collapse ? true : !snapshot.open;
  Object.entries(snapshot.values).forEach(([name, value]) => {
    const node = form.querySelector(`[name="${name}"]`);
    if (!node) return;
    if (node.type === "checkbox") node.checked = value;
    else node.value = value;
  });
  const status = form.querySelector(statusSelector);
  if (status && statusText) status.textContent = collapse ? "" : statusText;
  const detail = form.querySelector(
    statusSelector === "[data-import-status]"
      ? "[data-import-detail]"
      : "[data-job-table-detail]",
  );
  renderSkipDetail(detail, errors);
}
import {
  buildAutomationRulePayload,
  buildLlmNodePayload,
  evalDefaultFromForm,
  validateAutomationRule,
  validateLlmNodePayload,
} from "./settings-form.js";

function isTerminalJobStatus(status) {
  const canonical = canonicalJobStatus(status);
  return canonical === "offer" || canonical === "withdrawn";
}

function celebrateOffer(job) {
  const html = offerCelebrationHtml(job);
  if (!html) return;
  const holder = document.createElement("div");
  holder.innerHTML = html;
  const overlay = holder.firstElementChild;
  if (!overlay) return;
  document.body.append(overlay);
  setTimeout(() => overlay.remove(), 2800);
}

const ROUTE_LABELS = {
  resume: "简历中心",
  jobs: "职位",
  capture: "页面捕获",
  workspace: "对齐工作台",
  settings: "系统设置",
  dashboard: "驾驶舱",
  review: "投递复盘",
};

/* v3 shell: 顶栏标题/副标题随路由联动。 */
const PAGE_META = {
  dashboard: ["驾驶舱", "从粘贴 JD 到定稿投递的进度总览"],
  review: ["投递复盘", "每周投递节奏、停滞预警与归因对比"],
  workspace: ["对齐工作台", "看岗位、审改写建议、保存定稿"],
  jobs: ["职位", "粘贴 JD、筛选岗位与记录投递"],
  capture: ["页面捕获", "核对捕获字段后确认入库"],
  resume: ["简历中心", "管理简历版本与体检结果"],
  settings: ["系统设置", "捕获岗位、连接 AI 助手与自动化规则"],
};

function parseHash() {
  return parseHashValue(window.location.hash);
}

function navigate(name, id = null) {
  if (name === "workspace" && id) {
    window.location.hash = `#/workspace/${encodeURIComponent(id)}`;
  } else if (name === "resume" && id) {
    window.location.hash = `#/resume/${encodeURIComponent(id)}`;
  } else {
    window.location.hash = `#/${name}`;
  }
}

function setActiveTab() {
  $$(".tabs button").forEach((button) => {
    const selected = button.dataset.route === state.route.name;
    button.setAttribute("aria-selected", String(selected));
    button.classList.toggle("active", selected);
  });
}

function mountShellIcons() {
  const brandIcon = $("[data-brand-icon]");
  if (brandIcon) {
    brandIcon.innerHTML = icon(brandIcon.dataset.brandIcon || "crosshair", 16);
  }
  $$("[data-nav-icon]").forEach((mount) => {
    mount.innerHTML = icon(mount.dataset.navIcon, 20);
  });
}

function refreshHeaderMeta() {
  const route = (state.route && state.route.name) || "dashboard";
  const [title, subtitle] = PAGE_META[route] || PAGE_META.dashboard;
  const titleNode = $("#page-title");
  const subtitleNode = $("#page-subtitle");
  if (titleNode) titleNode.textContent = title;
  if (subtitleNode) subtitleNode.textContent = subtitle;
}

/* 认证模式（RESUALIGN_PERSONAL_MODE=0）的顶栏登入/登出入口。
 * index.html 不属于本票允许改动范围，因此控件由 main.js 注入顶栏右侧：
 * - 有 token：显示当前账号 + 登出；
 * - 无 token 且 state.personal=false（部署要求登录）：显示登录；
 * - 个人模式（state.personal=true、无 token）：不渲染任何控件，匿名体验不变。 */
let currentUser = null;

function syncAuthControls() {
  const host = $(".topbar-actions__right");
  if (!host) return;
  let slot = host.querySelector("[data-auth-controls]");
  if (!slot) {
    slot = document.createElement("span");
    slot.className = "row";
    slot.dataset.authControls = "";
    host.prepend(slot);
  }
  const loggedIn = Boolean(state.token);
  const show = loggedIn || state.personal === false;
  slot.hidden = !show;
  if (!show) {
    slot.innerHTML = "";
    return;
  }
  const email = currentUser && currentUser.email ? String(currentUser.email) : "";
  slot.innerHTML = `
    ${email ? `<span class="small muted truncate" title="${esc(email)}">${esc(email)}</span>` : ""}
    <button class="btn btn-ghost btn-sm" type="button" data-action="${loggedIn ? "logout" : "open-login"}">${loggedIn ? "登出" : "登录"}</button>`;
}

/* J10（审计 2026-10-22）：侧栏「岗位库」徽标此前写的是「这一次列表请求返回了
 * 几行」。列表接口按 limit 截断（header 选择器只拉前 100 条），库里 318 条时
 * 徽标显示 100，而同一屏的驾驶舱/看板写 318 —— 两个数字互相矛盾，用户会以为
 * 岗位丢了。徽标的语义必须是「库里有几个岗位」，不是「这次拿到几行」。 */
const JOBS_RAIL_TOTAL_CAP = 500;

function refreshJobsRailCount(count) {
  const badge = $("[data-jobs-rail-count]");
  if (!badge) return;
  const total = Math.max(0, Number(count) || 0);
  badge.hidden = total === 0;
  /* ≥500 只报「500+」：到了这个量级，精确到个位的数字对导航没有价值；而且
   * 岗位库/看板本身也只拉前 500 条（审计 J7），徽标再大就会和列表对不上，
   * 反而制造新的口径矛盾。 */
  badge.textContent =
    total >= JOBS_RAIL_TOTAL_CAP ? `${JOBS_RAIL_TOTAL_CAP}+` : String(total);
  badge.title = `职位库共 ${total} 个岗位`;
}

/* 每次路由渲染只需要一份 /api/dashboard：顶栏岗位总数与侧栏「今日投递」
 * 全库计数共用同一个在飞请求，避免重复拉取拖慢看板延迟重绘。 */
let dashboardFetch = null;

function fetchDashboard() {
  if (dashboardFetch) return dashboardFetch;
  dashboardFetch = api("/api/dashboard")
    .catch(() => null)
    .finally(() => {
      dashboardFetch = null;
    });
  return dashboardFetch;
}

/* J10：总数的唯一来源 = /api/dashboard 的 kpi.jobs（后端对整库计数，一次只读
 * 请求）。刻意不为了这个数字把 header 选择器的列表拉到 500 条：那会让每次路由
 * 切换都多下载约 5 倍 JSON，而选择器只需要「最近 100 个岗位」就够用。
 * 拿不到总数时退回列表长度 —— 宁可显示一个下限，也不要显示一个看起来精确的
 * 错数；请求失败不弹 toast：侧栏数字不该在别的页面上抢错误提示的位置。 */
function refreshJobsRailTotal(fallbackCount) {
  void fetchDashboard().then((data) => {
    const total = Number(data && data.kpi && data.kpi.jobs);
    refreshJobsRailCount(Number.isFinite(total) ? total : fallbackCount);
  });
}

/* 侧栏「今日投递」卡在六个页面都要显示真实统计。各业务视图拿到岗位列表后
 * 会自己调用 syncRailToday；简历中心 / 系统设置不拉岗位列表，这里补一次
 * summary 请求（同一接口，不新增后端字段），避免显示假 0。 */
let railTodayFetch = null;

/* 侧栏计数以全库口径为准：/api/dashboard.kpi 的 jobs/applied 等字段，
 * 不再用 `/api/jobs?limit=500` 的截断列表推算。 */
function refreshRailTotals() {
  return fetchDashboard().then((data) => {
    const totals = railTotalsFromKpi(data && data.kpi);
    if (totals) syncRailTodayTotals(totals);
    return totals;
  });
}

function refreshRailToday() {
  void refreshRailTotals();
  if (Array.isArray(state.jobs) && state.jobs.length) {
    syncRailToday(state.jobs);
    return;
  }
  if (railTodayFetch) return railTodayFetch;
  railTodayFetch = api("/api/jobs?view=summary&limit=500")
    .then((rows) => {
      const jobs = Array.isArray(rows) ? rows : [];
      state.jobs = jobs;
      syncRailToday(jobs);
    })
    .catch(() => {})
    .finally(() => {
      railTodayFetch = null;
    });
  return railTodayFetch;
}

/* 蓝图路由收口：hash → 视图分发的唯一入口。route 名直接来自 hash
 *（resumes 复数、workspace 带 job_id/id/skill query），视图实现由
 * 各子模块负责。workbench 是 workspace 的旧别名，一并归一。 */
async function handleRoute(app) {
  const hash = window.location.hash || "#/dashboard";
  const [rawRoute, queryString] = hash.replace("#/", "").split("?");
  /* route 取第一段：#/workspace/<jobId> → "workspace"，
   * #/workspace?job_id=X → "workspace"，#/resumes → "resumes" */
  const route = (rawRoute || "dashboard").split("/")[0] || "dashboard";
  const params = new URLSearchParams(queryString || "");

  /* B3（2026-12-06）：URL 是职位库筛选的唯一来源。每次从 hash 应用查询都先
   * 整份重置再按出现的键覆盖；缺席键必须清空，不能继承上一轮全局状态——
   * 否则从 #/jobs?status=applied 切到 #/jobs 时，列表会永远停在「已投递」。 */
  const applyJobsQuery = () => {
    state.filters = {
      job_function: "",
      seniority: "",
      status: "",
      search: "",
      sort: "match_score_desc",
      audience: "all",
      city: "",
      salary: "",
      matchMin: 0,
      savedOnly: false,
      recentOnly: false,
      work_status: "all",
    };
    const sort = params.get("sort");
    if (
      sort &&
      [
        "updated_at_desc",
        "match_score_desc",
        "match_score_asc",
        "salary_desc",
        "deadline_asc",
      ].includes(sort)
    ) {
      state.filters.sort = sort;
    }
    const status = params.get("status");
    if (
      status &&
      ["draft", "applied", "interview", "offer", "withdrawn"].includes(status)
    ) {
      state.filters.status = status;
    }
    for (const [param, key] of [
      ["search", "search"],
      ["job_function", "job_function"],
      ["seniority", "seniority"],
      ["city", "city"],
    ]) {
      if (params.has(param)) state.filters[key] = params.get(param) || "";
    }
    const audience = params.get("audience");
    if (audience && ["all", "campus", "experienced"].includes(audience)) {
      state.filters.audience = audience;
    }
  };

  switch (route) {
    case "dashboard":
      await renderDashboard(app);
      break;
    case "workspace":
    case "workbench": {
      /* 兼容两种 deep-link：#/workspace/<jobId>（path 段，已由
       * parseHashValue 解析）与 #/workspace?job_id=X&skill=Y（蓝图
       * 显式契约）。?skill= 深链由 split-canvas 内部自解析。 */
      const jobId =
        state.route.jobId || params.get("job_id") || params.get("id") || null;
      await renderOptimizerCanvas(app, jobId);
      break;
    }
    case "jobs": {
      applyJobsQuery();
      await renderJobHall(app, {
        jobId: state.route.jobId || null,
        view: params.get("view"),
      });
      break;
    }
    case "capture":
      await renderCaptureView(app, state.route.jobId);
      break;
    case "job-hall": {
      /* #/job-hall 是合并前的入口，只做重定向别名；不保留第二套页面。 */
      applyJobsQuery();
      const next = new URLSearchParams(params);
      if (state.route.jobId) next.set("job", state.route.jobId);
      window.history.replaceState(
        null,
        "",
        `#/jobs${next.toString() ? `?${next.toString()}` : ""}`,
      );
      await renderJobHall(app, {
        jobId: state.route.jobId || null,
        view: params.get("view"),
      });
      break;
    }
    case "review":
      await renderReviewView(app);
      break;
    case "resumes":
    case "resume":
      await renderResumeCenter(app, {
        resumeId:
          state.route.resumeId === RESUME_LIST_SENTINEL
            ? null
            : state.route.resumeId,
        showList: state.route.resumeId === RESUME_LIST_SENTINEL,
      });
      void refreshRailToday();
      break;
    case "settings":
      await renderSettingsView(app);
      void refreshRailToday();
      break;
    case "today":
      /* v3 移除了今日待办，但这个 hash 仍可能来自书签、旧文档或分享。
       * 显式重定向并把 URL 一起纠正 —— 停在 #/today 却显示驾驶舱，
       * 比直接跳走更容易让人以为自己在另一个页面（#152）。 */
      window.history.replaceState(null, "", "#/dashboard");
      await renderDashboard(app);
      break;
    default:
      await renderDashboard(app);
      break;
  }
}

async function rerenderJobsView() {
  const params = new URLSearchParams(
    String(window.location.hash || "").split("?")[1] || "",
  );
  await renderJobHall($("#app-router-view"), {
    jobId: state.route.jobId || null,
    view: params.get("view"),
  });
}

async function render() {
  state.route = parseHash();
  closeSplitCanvas();
  setActiveTab();
  refreshHeaderMeta();
  stopAllPolling();
  void refreshRailTotals();
  const app = $("#app-router-view");
  const printNode = $("#print-root");
  if (printNode) printNode.innerHTML = "";
  /* SH-10（2026-10-23）：加载态从一句「加载中...」改为版式骨架——标题条 +
     三张卡，用与真实页面接近的高度和位置，避免切页时整块空白再突然跳变。 */
  app.innerHTML = `<div class="view-skeleton" data-view-skeleton aria-busy="true" aria-label="正在加载页面">
    <div class="skeleton is-shimmer view-skeleton__bar"></div>
    <div class="view-skeleton__row">
      <div class="skeleton is-shimmer view-skeleton__card"></div>
      <div class="skeleton is-shimmer view-skeleton__card"></div>
      <div class="skeleton is-shimmer view-skeleton__card"></div>
    </div>
    <p class="view-skeleton__hint">正在加载…</p>
  </div>`;
  /* T2: 每次路由渲染同步 Header 岗位快速选择器（异步填充 + 立即同步值）。 */
  refreshHeaderJobSelect();
  syncHeaderJobSelect();
  try {
    await handleRoute(app);
    /* 视图重建会换掉预分析按钮节点；批次还在跑就把它重新画成进度态，
     * 否则新按钮顶着「一键预分析」的样子、点下去却是取消。 */
    paintPreanalyzeButton();
  } catch (error) {
    console.error("render error:", error && error.message, "route:", state.route && state.route.name);
    if (isApiKeyUnconfigured(error)) {
      renderApiKeyGuide(app);
      return;
    }
    /* S6-fix: a stale/removed workspace job id should fall back to the
       Dashboard instead of a dead-end error panel. */
    if (
      state.route.name === "workspace" &&
      /not found|404|已过期|不存在/i.test(String(error.message))
    ) {
      navigate("dashboard");
      return;
    }
    /* SH-10（2026-10-23）：错误态不再是一块英文 message panel——中文标题 + 原因
       + 顶层 request_id（后端 #100 契约，排查时可直接检索日志）+ 重试 / 返回驾驶舱。
       文案只描述「页面没加载出来」，不臆测原因；具体原因原样展示，便于定位。 */
    const requestId =
      (error && (error.requestId || (error.data && error.data.request_id))) || "";
    const rawMessage = error && error.message ? String(error.message) : "未知错误";
    /* 浏览器原生网络错误是英文（Failed to fetch / NetworkError），对本地工具来说
       最可能的真实原因是「服务没起来」，直接换成可照做的中文说明。 */
    const reason = /Failed to fetch|NetworkError|Load failed/i.test(rawMessage)
      ? "网络请求失败：确认本地服务仍运行在 127.0.0.1:8000，然后点「重试」；若刚启动服务，等几秒再试。"
      : rawMessage;
    app.innerHTML = `<div class="view-error" data-view-error role="alert">
      <div class="view-error__icon" aria-hidden="true">!</div>
      <div class="view-error__body">
        <h2>这个页面没能加载</h2>
        <p>${esc(reason)}</p>
        ${requestId ? `<details class="view-error__meta raw-jd"><summary class="btn btn-ghost btn-sm">展开：排查信息（请求 ID）· ${esc(requestId.slice(0, 8))}…</summary><p class="small muted">请求 ID：<code>${esc(requestId)}</code>（排查日志时使用）</p></details>` : ""}
        <div class="row">
          <button class="btn btn-primary btn-sm" type="button" data-action="reload">重试</button>
          <a class="btn btn-ghost btn-sm" href="#/dashboard">返回驾驶舱</a>
        </div>
      </div>
    </div>`;
  }
}

/* ------------------------------------------------------------------ */
/* API-key guidance empty state                                       */
/* ------------------------------------------------------------------ */

function isApiKeyUnconfigured(error) {
  return (
    error &&
    error.status === 503 &&
    /LLM 町配置|API key not configured/i.test(error.message || "")
  );
}

function renderApiKeyGuide(app) {
  app.innerHTML = `
    <div class="page-header page-header--workspace"><div><h2>单岗位工作台</h2>
      <div class="sub">先配置 LLM，再开始对齐分析</div></div></div>
    <div class="panel panel-card empty-state">
      <div class="big">LLM 尚未配置</div>
      <div>工作台的分析、对齐与改写需要调用大模型 API。到设置页填入 Key 并保存后即可开始。</div>
      <div class="actions">
        <a href="#/settings" class="btn btn-primary">去设置页配置 LLM</a>
      </div>
    </div>`;
}

/* T2: Header 岗位快速选择器。每次 render() 异步刷新（fetch 去重），
 * 成功后回填 option 并保持当前工作台岗位选中；非 workspace 页也显示，
 * change 事件直接跳 #/workspace/<job_id>。 */

let headerJobsCache = null;
let headerJobsFetch = null;
/* header 岗位快速选择器只保留「最近 100 个」，不跟着 J10 一起拉 500 条：
 * 这是导航辅助，不是岗位库列表。 */
const HEADER_JOBS_LIMIT = 100;

function refreshHeaderJobSelect() {
  if (headerJobsFetch) return;
  /* The header only needs id/title/company. Ask for the summary projection so
   * every page boot does not drag the JD bodies of the latest 100 jobs. */
  headerJobsFetch = api(`/api/jobs?view=summary&limit=${HEADER_JOBS_LIMIT}`)
    .then((jobs) => {
      headerJobsCache = Array.isArray(jobs) ? jobs : [];
      populateHeaderJobSelect(headerJobsCache);
      /* J10：只有「这次没被 limit 截断」时，列表长度才等于真总数，可以立刻
       * 上屏（小库/新库不会先闪一个错数）；被截断时不用它冒充总数，交给
       * refreshJobsRailTotal 从 kpi.jobs 取真值，避免出现「100」再跳「318」。 */
      if (headerJobsCache.length < HEADER_JOBS_LIMIT) {
        refreshJobsRailCount(headerJobsCache.length);
      }
      refreshJobsRailTotal(headerJobsCache.length);
      return headerJobsCache;
    })
    .catch(() => {
      headerJobsCache = headerJobsCache || [];
      /* 列表拉失败也别让徽标停在旧值：总数接口是另一条路径，拿得到就先用它。 */
      refreshJobsRailTotal(headerJobsCache.length);
      return headerJobsCache;
    })
    .finally(() => {
      headerJobsFetch = null;
    });
}

function populateHeaderJobSelect(jobs) {
  const select = $("[data-header-job-select]");
  if (!select) return;
  const selectedId =
    state.route && state.route.name === "workspace" ? state.route.jobId : "";
  select.innerHTML = jobSelectOptionsHtml(jobs, selectedId);
}

function syncHeaderJobSelect() {
  const select = $("[data-header-job-select]");
  if (!select) return;
  select.value =
    state.route && state.route.name === "workspace" && state.route.jobId
      ? state.route.jobId
      : "";
}


/* ------------------------------------------------------------------ */
/* Job Library                                                         */
/* ------------------------------------------------------------------ */

function hasFullJob(job) {
  if (!job || typeof job !== "object") return false;
  return (
    typeof job.jd_text === "string" ||
    Array.isArray(job.diffs) ||
    Object.prototype.hasOwnProperty.call(job, "final_draft")
  );
}

/* The jobs hall now keeps a summary projection in state.jobs. Entry points
 * that render/edit the full record must fetch it before opening, otherwise
 * the JD textarea and draft sections silently render empty. */
async function loadFullJob(jobId, candidate) {
  if (hasFullJob(candidate)) return candidate;
  if (!jobId) throw new Error("岗位不存在");
  return api(`/api/jobs/${encodeURIComponent(jobId)}`);
}

async function openJobEditor(job) {
  const full = await loadFullJob(job && job.job_id, job);
  showModal(
    `编辑「${full.title}」`,
    jobEditFormHtml(full, {
      statuses: vocabularyList("statuses"),
      job_functions: vocabularyList("job_functions"),
      seniorities: vocabularyList("seniorities"),
    }),
  );
}

/* ------------------------------------------------------------------ */
/* Workspace                                                           */
/* ------------------------------------------------------------------ */

const JOB_CREATE_FORM_HTML = `
    <form class="panel panel-card" data-form="job-create" hidden>
      <h3>添加岗位</h3>
      <p class="small muted mb-3">岗位链接请用浏览器油猴插件一键入库，或用「粘贴 JD」方式录入（后端已不再抓取 JD 链接）</p>
      <div class="form-grid mt-3">
        <div class="field"><label>标题</label><input type="text" name="title" placeholder="留空则从 JD 首行提取"></div>
        <div class="field"><label>公司</label><input type="text" name="company"></div>
        <div class="field"><label>城市</label><input type="text" name="location"></div>
        <div class="field"><label>来源链接</label><input type="url" name="source_url"></div>
        <div class="field"><label>最低薪资（月，元）</label><input type="number" name="salary_min" min="0" step="100"></div>
        <div class="field"><label>最高薪资（月，元）</label><input type="number" name="salary_max" min="0" step="100"></div>
        <div class="field"><label>薪资币种</label><input type="text" name="salary_currency" placeholder="CNY"></div>
        <div class="field wide"><label>JD 文本</label><textarea name="jd_text" rows="8"></textarea></div>
      </div>
      <div class="row"><button class="btn btn-primary" type="submit">保存岗位</button>
        <button class="btn btn-ghost" type="button" data-action="cancel-add-job">取消</button></div>
    </form>`;

const JOB_IMPORT_FORM_HTML = `
    <form class="panel panel-card" data-form="job-import" hidden>
      <h3>批量导入</h3>
      <div class="field"><label>粘贴 CSV 或 JSON 数组（字段含 title / jd_text / company / location；jd_url 需同时提供 jd_text，否则该行会被跳过）</label>
        <textarea name="import_text" rows="6" placeholder='title,jd_text,location&#10;后端工程师,要求 Python 和 FastAPI,上海'></textarea></div>
      <div class="field"><label>或选择文件（.csv / .json）</label><input type="file" name="import_file" accept=".csv,.json,text/csv,application/json"></div>
      <label class="eval-option">
        <input type="checkbox" name="preanalyze" checked>
        <span>导入后自动 AI 预分析（分类 + 岗位画像 + 差距）</span>
      </label>
      <div class="small muted hint-tight">每条都会调用 LLM，导入会明显变慢；不勾选则只入库，之后可在岗位详情手动「AI 预分析」。重复岗位会直接跳过，不会重复入库。</div>
      <div class="row"><button class="btn btn-primary" type="submit">开始导入</button>
        <button class="btn btn-ghost" type="button" data-action="cancel-import">取消</button>
        <span class="small muted" data-import-status></span></div>
      <div data-import-detail></div>
      <h3>岗位表自动同步</h3>
      <div class="field wide"><label>岗位表 CSV 路径（每天追加的那张表）</label>
        <input type="text" name="job_table_path" placeholder="C:\\Users\\...\\job-radar\\岗位总表.csv"></div>
      <div class="field wide"><label>JD 文件夹（可选：表里只写 JD 文件名时，从这里读取正文）</label>
        <input type="text" name="job_table_jd_dir" placeholder="C:\\Users\\...\\job-radar\\JD库"></div>
      <label class="eval-option">
        <input type="checkbox" name="job_table_auto_sync">
        <span>后台自动同步（按下面的间隔重读岗位表，只补没导入过的行）</span>
      </label>
      <label class="eval-option">
        <input type="checkbox" name="job_table_preanalyze">
        <span>同步后 AI 预分析</span>
      </label>
      <div class="field"><label>同步间隔</label>
        <select name="job_table_interval_minutes">
          <option value="30">每 30 分钟</option>
          <option value="60" selected>每小时</option>
          <option value="360">每 6 小时</option>
          <option value="1440">每天</option>
        </select></div>
      <div class="row"><button class="btn btn-secondary" type="button" data-action="sync-job-table">同步岗位表</button>
        <span class="small muted" data-job-table-status></span></div>
      <div data-job-table-detail></div>
    </form>`;

async function openJobDetail(job) {
  let snapshots = [];
  try {
    snapshots = await api(
      `/api/jobs/${encodeURIComponent(job.job_id)}/snapshots`,
    );
  } catch {
    snapshots = [];
  }
  state.applicationSnapshots = {
    ...(state.applicationSnapshots || {}),
    [job.job_id]: {
      jobId: job.job_id,
      job,
      snapshots: Array.isArray(snapshots) ? snapshots : [],
      legacyDraft: job.final_draft || null,
    },
  };
  showModal(
    `岗位详情 · ${job.title}`,
    jobTimelineFormHtml(job, snapshots),
  );
}

async function showDuplicateJobGuide(payload) {
  const matches = await api("/api/jobs?limit=100");
  const haystack = matches || [];
  const dup = haystack.find(
    (item) =>
      (payload.title && item.title === payload.title) ||
      (payload.jd_text &&
        (payload.jd_text || "").trim() &&
        item.jd_text === payload.jd_text.trim()) ||
      (payload.source_url && item.source_url === payload.source_url),
  );
  showModal(
    "检测到相同岗位",
    `<div class="drawer">
      <p>职位库中已存在相同岗位${
        dup
          ? `：「${esc(dup.title)}」${dup.company ? ` · ${esc(dup.company)}` : ""}（${esc(dup.status || "未投递")}）`
          : ""
      }，无法重复添加。</p>
      <div class="actions">
        <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
        ${
          dup
            ? `<button class="btn btn-primary" type="button" data-action="open-workspace" data-id="${dup.job_id}">打开已有岗位</button>`
            : ""
        }
      </div>
    </div>`,
  );
}

async function refreshOptimizerFromJob(jobId) {
  await renderOptimizerCanvas($("#app-router-view"), jobId);
}

async function refreshWbCanvas() {
  const job = state.wbJob;
  if (!job || !job.job_id) return;
  await refreshOptimizerFromJob(job.job_id);
}

/* T4: 岗位切换（Header select / 画布内 switcher 共用）。已在 workspace 页时
 * 直接复用 renderOptimizerCanvas 刷新 Diff 画布：用 history.pushState 更新 URL
 *（不触发 hashchange 整页路由，且保留 Back 后退语义），再同步 header select
 * 回显；非 workspace（无 context）时走 navigate 路由跳转并回显。 */
async function switchWorkspaceJob(jobId) {
  if (!jobId) return;
  try {
    if (!(state.route && state.route.name === "workspace")) {
      navigate("workspace", jobId);
      return;
    }
    if (state.route.jobId === jobId) {
      syncHeaderJobSelect();
      return;
    }
    state.route = {
      name: "workspace",
      jobId,
      resumeId: (state.route && state.route.resumeId) || null,
    };
    window.history.pushState(
      null,
      "",
      `#/workspace/${encodeURIComponent(jobId)}`,
    );
    syncHeaderJobSelect();
    await refreshOptimizerFromJob(jobId);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ------------------------------------------------------------------ */
/* Settings                                                            */
/* ------------------------------------------------------------------ */
/* Sprint 5 T1: 用纯函数 settingsBentoHtml 重渲染 Bento 概览（节点测试后
 * 刷新延迟卡）。state.llmNodeTests 由 renderSettingsView 与
 * llm-node-test action 维护。 */

/* 新手体验：设置页「简单/专家」双模式。选择持久化在 localStorage；
 * 无任何节点时强制简单模式（专家面板对新手毫无意义）。 */
const SETTINGS_MODE_KEY = "resualign.settingsMode";

function readSettingsMode() {
  try {
    return localStorage.getItem(SETTINGS_MODE_KEY) === "expert"
      ? "expert"
      : "simple";
  } catch {
    return "simple";
  }
}

function writeSettingsMode(mode) {
  try {
    localStorage.setItem(SETTINGS_MODE_KEY, mode);
  } catch {
    /* storage unavailable: mode stays for this session only */
  }
}

/* S1：简单模式「更多设置」三行各自对应专家模式里的哪个面板。用固定映射
 * 而不是把选择器写进模板的 data 属性——模板只负责说「看哪一格」，DOM 结构
 * 变了只改这里。 */
const SETTINGS_MORE_TARGETS = {
  automation: "[data-automation-panel]",
  "local-ingest": "[data-local-ingest-panel]",
  "role-bindings": "[data-role-bindings-panel]",
};

/* 「查看」被点击时目标面板还不存在（简单模式不渲染专家面板），所以先把
 * 选择器暂存，等 renderSettingsView 重建完 DOM 再消费。 */
let pendingSettingsPanel = null;

function scrollToPendingSettingsPanel(app) {
  const selector = pendingSettingsPanel;
  if (!selector) return;
  pendingSettingsPanel = null;
  const target = app && app.querySelector(selector);
  if (!target) return;
  /* .settings-view 自己是滚动容器（styles.css .settings-view overflow-y:auto），
     block:"start" 让面板标题落在容器顶部；topbar 在另一 grid 行不会遮挡。 */
  target.scrollIntoView({ block: "start", behavior: "smooth" });
}

/* S3：延迟格的数据来源。优先本会话刚测的结果；没有就退回后端落库的最近一次
 * 成功测试（last_test_status/last_test_latency_ms）——删掉进页面自动探针后，
 * 这里不能再为了填一格而真实调一次 LLM，但刷新页面也不该永远显示「—」。 */
function settingsLatency(node, lastTest) {
  if (lastTest && lastTest.ok && lastTest.latency_ms != null) {
    return lastTest.latency_ms;
  }
  if (node && node.last_test_status === "ok") {
    const persisted = Number(node.last_test_latency_ms);
    if (Number.isFinite(persisted) && persisted >= 0) return persisted;
  }
  return null;
}

/* S4：设置页头部状态行统一读 state.settingsStatus（请求失败时是
 * {_degraded:true}）。抽成函数，让降级条的「重试」能就地刷新这一行，
 * 而不必重渲染整页（避免冲掉用户还没保存的表单输入）。 */
function settingsStatusLineHtml() {
  const configured = Boolean(
    state.settingsStatus && state.settingsStatus.api_key_configured,
  );
  return `<span class="dot ${configured ? "dot-success" : "dot-warn"}" aria-hidden="true"></span>${configured ? "LLM 已配置" : "LLM 未配置"}`;
}

/* S1：简单模式只有「连接 AI 助手」一张卡，而顶栏副标题承诺了「自动化规则 /
 * 本地摄入 Token」，用户在这一页找不到任何入口（审计 S1）。补三行摘要 +
 * 「查看」：数据全部来自 renderSettingsView 已经取回的 state，不再发请求；
 * 点击切专家模式并滚到对应面板（settings-more-open → 上面的 pending 锚点）。
 * 每行都给出「当前状态」，让用户不进专家模式也能判断要不要进去。 */
function settingsMoreListHtml(settingsLoadFailed) {
  const rules = Array.isArray(state.automationRules)
    ? state.automationRules
    : [];
  const enabledRules = rules.filter((rule) => rule && rule.enabled).length;
  const rulesText = rules.length
    ? `已配置 ${rules.length} 条拦截规则${
        enabledRules === rules.length
          ? "（全部启用）"
          : enabledRules
            ? `（${enabledRules} 条启用）`
            : "（全部停用）"
      }`
    : "还没有规则，可按公司 / 最低薪资拦截不适合的岗位";

  const token = state.settings && state.settings.local_ingest_token;
  const tokenText = settingsLoadFailed
    ? "设置读取失败，暂时看不到 Token 状态"
    : token
      ? "已生成，油猴脚本可自动配对捕获"
      : "尚未生成，打开工作台时自动创建";

  const roles =
    state.roleBindings && Array.isArray(state.roleBindings.roles)
      ? state.roleBindings.roles
      : [];
  const bindings =
    state.roleBindings && state.roleBindings.bindings
      ? state.roleBindings.bindings
      : {};
  const boundRoles = roles.filter((role) => bindings[role]).length;
  const bindingsText = !state.roleBindings
    ? "分工状态加载失败，可进专家模式重试"
    : boundRoles
      ? `${boundRoles} / ${roles.length} 个角色绑定了独立节点，其余跟随主节点`
      : "全部角色跟随主节点";

  const row = (panel, title, text, ariaLabel) => `
      <div class="settings-more__row">
        <div class="settings-more__row-main">
          <strong>${title}</strong>
          <p>${text}</p>
        </div>
        <button class="btn btn-outline btn-sm" type="button" data-action="settings-more-open" data-panel="${panel}" aria-label="${ariaLabel}">查看</button>
      </div>`;
  return `
    <div class="settings-more" data-settings-more>
      <p class="small muted">维护者工具：默认收起，只有需要时才展开；不改变求职流程。</p>
      ${row("automation", "自动化规则", rulesText, "查看自动化规则")}
      ${row("local-ingest", "本地摄入 Token", tokenText, "查看本地摄入 Token")}
      ${row("role-bindings", "节点分工", bindingsText, "查看节点分工")}
    </div>`;
}

const CAPTURE_BOOKMARKLET_PATH = "/static/capture-bookmarklet.js?v=85";

function captureBookmarkletHref(source, token) {
  if (!source || !token) return "";
  const origin =
    window.location && /^https?:/i.test(window.location.protocol || "")
      ? window.location.origin
      : "";
  if (!origin) return "";
  const filled = String(source)
    .replace(/__RESUALIGN_SERVER__/g, origin)
    .replace(/__RESUALIGN_TOKEN__/g, String(token));
  return `javascript:${encodeURIComponent(filled)}`;
}

function syncCaptureBookmarklet() {
  const token = state.settings && state.settings.local_ingest_token;
  const source = state.captureBookmarkletSource || "";
  const href = captureBookmarkletHref(source, token);
  $$("[data-capture-bookmarklet]").forEach((anchor) => {
    if (href) {
      anchor.setAttribute("href", href);
      anchor.classList.remove("is-disabled");
      anchor.setAttribute("aria-disabled", "false");
    } else {
      anchor.removeAttribute("href");
      anchor.classList.add("is-disabled");
      anchor.setAttribute("aria-disabled", "true");
    }
  });
}

function captureUserscriptCardHtml(token, settingsLoadFailed) {
  const ready = !settingsLoadFailed && Boolean(token);
  const origin =
    window.location && /^https?:/i.test(window.location.protocol || "")
      ? window.location.origin
      : "http://127.0.0.1:8000";
  const status = settingsLoadFailed
    ? "设置读取失败，暂时无法确认配对状态；请刷新后重试。"
    : !token
      ? "本地摄入 Token 尚未生成；打开工作台后会自动创建，脚本随后可自动配对。"
      : "本地摄入 Token 已生成；安装脚本后会自动获取并配对，无需手动复制。";
  return `<section class="panel capture-bookmarklet-card" data-capture-userscript-panel>
    <div class="panel-head">
      <div>
        <h2>油猴捕获岗位</h2>
        <p>主入口 · 任意招聘 / 企业官网页面 · 装脚本 → 自动配对 → 捕获</p>
      </div>
      <span class="badge ${ready ? "badge-green" : "badge-amber"}" data-capture-pair-badge>${ready ? "已自动配对就绪" : "待配对"}</span>
    </div>
    <div class="panel-body">
      <p class="capture-bookmarklet__lead">装好油猴脚本后自动获取本地摄入 Token（无需复制），任意岗位页一键带到确认页，核对后才入库。</p>
      <div class="capture-bookmarklet__status small" data-capture-token-status>
        <span class="badge ${ready ? "badge-green" : "badge-amber"}">${ready ? "Token 已生成 · 可复制" : "Token 待生成"}</span>
        <span class="muted">${esc(status)}</span>
      </div>
      <div class="capture-bookmarklet__actions">
        <button class="btn btn-primary btn-sm" type="button" data-action="copy-local-ingest-token" ${
          ready ? "" : "disabled"
        }>复制本地摄入 Token</button>
        <span class="capture-bookmarklet__drag-hint small muted">脚本会自动配对，通常无需手动复制；此按钮作兜底，重置 Token 后脚本会在下次捕获时自动刷新。</span>
      </div>
      <div class="capture-bookmarklet__walkthrough" data-userscript-walkthrough>
        <p class="capture-bookmarklet__section-title">装脚本 → 自动配对（无需复制 Token）→ 捕获</p>
        <div class="capture-bookmarklet__flow">
          <div class="capture-bookmarklet__flow-step"><strong>装脚本</strong><span>安装 Tampermonkey 并导入 .user.js</span></div>
          <div class="capture-bookmarklet__flow-arrow" aria-hidden="true">→</div>
          <div class="capture-bookmarklet__flow-step"><strong>自动配对</strong><span>无需复制 Token</span></div>
          <div class="capture-bookmarklet__flow-arrow" aria-hidden="true">→</div>
          <div class="capture-bookmarklet__flow-step"><strong>捕获</strong><span>任意岗位页一键去确认页</span></div>
        </div>
      </div>
      <ol class="capture-bookmarklet__steps">
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>安装 Tampermonkey</strong>
            <span>Chrome / Edge / Firefox 均可；装好后打开油猴管理面板。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>粘贴 / 导入 resualign-collector.user.js</strong>
            <span>新建脚本后粘贴 ResuAlign 根目录的脚本全文并保存，或从文件导入该 <code>.user.js</code>。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>自动配对（无需复制 Token）</strong>
            <span>首次打开任意页面会弹出配置框并自动获取本地摄入 Token；只需确认服务地址（从工作台打开会自动用当前地址 <code>${esc(origin)}</code>，否则用默认 / 上次保存值）。自动获取失败时可点「从工作台自动获取 Token」重试，或手动粘贴 + 连接自检兜底。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>划词 / 一键捕获</strong>
            <span>在岗位页点「一键捕获岗位」，或划选 JD 后点「捕获选区 JD」。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>回确认页核对入库</strong>
            <span>脚本给出「去确认页」链接；核对字段、低置信高亮与去重提示，确认后才建岗位。</span>
          </span>
        </li>
      </ol>
      <div class="capture-bookmarklet__fallback small">
        <strong>书签备选：</strong>不装油猴时可用下方「书签捕获岗位（备选）」，原功能全部保留。
      </div>
      <details class="capture-bookmarklet__faq">
        <summary>说明 / FAQ（自动配对、Token、解析与去重）</summary>
        <ul>
          <li><strong>只读与安全：</strong>油猴脚本只读取当前页面标题、URL 与可见正文（优先选中文本），不读 Cookie、localStorage 或登录态；不新增站点专用 DOM 选择器，也不绕过登录墙或验证码。</li>
          <li><strong>自动配对与 Token：</strong>脚本通过本机 <code>/api/settings</code> 自动读取并保存本地摄入 Token（存于油猴 <code>GM_setValue</code>），首次配置与手动打开配置框都会自动尝试；服务端重置 Token 后，下次捕获遇到 401 会自动重新拉取并重试。自动获取被拒绝时，可点「从工作台自动获取 Token」或手动粘贴兜底。内容只提交到本机回环地址 <code>127.0.0.1</code> 的 <code>/api/capture</code>，Token 不会写进日志或仓库。</li>
          <li><strong>解析与降级：</strong>工作台先暂存原文快照，再用 AI 解析岗位、公司、城市、薪资、学历、届别、职责与要求；同一份原文最多调用 1 次模型并走缓存，计入现有每日额度。模型不可用、超时或额度用尽时会降级为手填，仍可修改后确认入库。</li>
          <li><strong>重复提示：</strong>同 URL 或同公司 + 同一岗位名只提示疑似重复，可「打开已有」或「仍新建」，不会自动合并或覆盖已有岗位。</li>
          <li><strong>权限排查：</strong>若首次请求本机服务被浏览器拦截，请允许当前站点访问「本地网络」并允许油猴访问 <code>127.0.0.1</code>；脚本内「设置 / 连接自检」会显示具体原因。</li>
        </ul>
      </details>
    </div>
  </section>`;
}

function captureBookmarkletCardHtml(source, token, settingsLoadFailed) {
  const ready = Boolean(source && token);
  const href = captureBookmarkletHref(source, token);
  const status = settingsLoadFailed
    ? "设置读取失败，暂时无法生成书签；请刷新后重试。"
    : !token
      ? "书签准备中：稍后再拖到书签栏。"
      : !source
        ? "书签脚本加载失败；请确认本地服务已启动后刷新。"
        : "书签已就绪，拖到书签栏即可使用。";
  return `<section class="panel capture-bookmarklet-card" data-capture-bookmarklet-panel>
    <div class="panel-head">
      <div>
        <h2>书签捕获岗位（备选）</h2>
        <p>备选入口 · 不装油猴时使用 · 任意页面只读标题、URL 与可见正文</p>
      </div>
      <span class="badge ${ready ? "badge-gray" : "badge-amber"}">${ready ? "备选" : "未就绪"}</span>
    </div>
    <div class="panel-body">
      <p class="capture-bookmarklet__lead">不装油猴时，点一下书签也能把招聘页 JD 带到确认页。</p>
      ${ready ? "" : `<p class="capture-bookmarklet__status small muted">${esc(status)}</p>`}
      <div class="capture-bookmarklet__actions">
        <a class="btn btn-primary${ready ? "" : " is-disabled"}" data-capture-bookmarklet draggable="true" ${
          href ? `href="${esc(href)}"` : 'aria-disabled="true"'
        } title="按住拖到书签栏；在岗位页选中 JD 正文后点击">${icon("bookmark", 16)} 拖到书签栏</a>
        <button class="btn btn-outline btn-sm" type="button" data-action="copy-capture-bookmarklet" ${
          ready ? "" : "disabled"
        } title="书签栏不可见时：复制代码后在书签管理器新建书签并粘贴到网址栏">复制代码</button>
        <span class="capture-bookmarklet__drag-hint small muted">按住按钮拖到浏览器书签栏，松开即安装</span>
      </div>
      <ol class="capture-bookmarklet__steps">
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>拖书签到书签栏</strong>
            <span>按住上面的按钮拖进书签栏；书签栏不可见时用下方「复制代码」备选。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>打开岗位页选中 JD 文本</strong>
            <span>在招聘页划选 JD 正文；不选也可以，会抓取整页可见正文。</span>
          </span>
        </li>
        <li>
          <span class="capture-bookmarklet__step-body">
            <strong>点书签回确认页核对入库</strong>
            <span>核对字段，琥珀色为低置信；点「确认入库」才建岗位，取消不产生岗位。</span>
          </span>
        </li>
      </ol>
      <div class="capture-bookmarklet__fallback small">
        <strong>书签栏没显示？</strong>点「复制代码」，打开浏览器书签管理器（Chrome / Edge：Ctrl+Shift+O）→ 新建书签 → 名称填「ResuAlign 捕获」，把复制的代码粘贴到「网址 / URL」栏即可。
      </div>
      <div class="capture-bookmarklet__walkthrough" data-capture-walkthrough>
        <p class="capture-bookmarklet__section-title">第一次用会看到什么（岗位页 → 捕获 → 确认页）</p>
        <div class="capture-bookmarklet__flow">
          <div class="capture-bookmarklet__flow-step">
            <strong>岗位页</strong>
            <span>在招聘页选中 JD 正文（不选会抓整页可见正文）。</span>
          </div>
          <span class="capture-bookmarklet__flow-arrow" aria-hidden="true">→</span>
          <div class="capture-bookmarklet__flow-step">
            <strong>点书签捕获</strong>
            <span>读取标题、网址和选中文本，自动打开确认页。</span>
          </div>
          <span class="capture-bookmarklet__flow-arrow" aria-hidden="true">→</span>
          <div class="capture-bookmarklet__flow-step">
            <strong>确认页核对入库</strong>
            <span>预填字段可改可删；琥珀色为低置信，确认后才建岗位。</span>
          </div>
        </div>
        <p class="small muted capture-bookmarklet__flow-note">入库后在职位列表看到「页面捕获」标记，点开岗位详情可回看捕获 URL 与原始快照。</p>
      </div>
      <details class="capture-bookmarklet__faq">
        <summary>说明 / FAQ（本机地址、Token、解析与去重）</summary>
        <ul>
          <li><strong>只读与安全：</strong>书签只读取当前页面标题、URL 与可见正文（优先选中文本），不读 Cookie、localStorage 或登录态，也不含任何站点专用 DOM 选择器。</li>
          <li><strong>Token 与本机地址：</strong>内容只提交到本机回环地址 <code>127.0.0.1</code> 的 <code>/api/capture</code>，并携带工作台生成的本地摄入 Token；缺少或错误 Token 会被拒绝并给出可读原因，Token 不会写进日志或仓库。重置 Token 后请重新拖一次书签（或重新复制代码更新书签）。</li>
          <li><strong>解析与降级：</strong>同一份原文最多调用 1 次 AI 并走缓存，计入现有每日额度；模型不可用、超时或额度用尽时会降级为手填，仍可修改后确认入库。</li>
          <li><strong>重复提示：</strong>同 URL 或同公司 + 同岗位名只提示疑似重复，可「打开已有」或「仍新建」，不会自动合并或覆盖已有岗位。</li>
          <li><strong>入口关系：</strong>油猴脚本是上方主入口，书签是本卡片备选；两者共用 <code>/api/capture</code> 暂存与确认页，入库岗位与粘贴/导入岗位同表同状态机。</li>
        </ul>
      </details>
    </div>
  </section>`;
}

async function renderSettingsView(app) {
  const [settings, status, nodes, rules, roleBindings, bookmarkletSource] = await Promise.all([
    api("/api/settings").catch(() => null),
    api("/api/settings/status").catch((error) => ({
      _degraded: true,
      _http_status: Number(error && error.status) || null,
    })),
    api("/api/llm/nodes").catch(() => []),
    api("/api/automation/rules").catch(() => []),
    api("/api/settings/role-bindings").catch(() => null),
    fetch(CAPTURE_BOOKMARKLET_PATH)
      .then((response) => (response && response.ok ? response.text() : ""))
      .then((text) =>
        typeof text === "string" && text.includes("__RESUALIGN_TOKEN__")
          ? text
          : "",
      )
      .catch(() => ""),
  ]);
  /* Module 7: partition degradation. If /api/settings/status fails, the
   * main body still renders (node list derives status); the bento shows
   * an error bar with retry.
   *
   * S4：这两个请求失败时返回 null，原实现随后 `settings.classification_vocabulary`
   * 与 `status.api_key_configured` 直接解引用 → TypeError，整页停在「加载中」，
   * 与上面「主体仍渲染」的承诺相反。请求处先归一化成对象：
   * - settings 失败 → {}，主体表单按空白默认值渲染；
   * - status 失败 → {_degraded:true}，bento 走已有的「加载失败 + 重试」分支。
   * 模板里的状态一律读 state.settingsStatus，避免两套兜底口径再次分叉。 */
  const settingsLoadFailed = !(settings && typeof settings === "object");
  state.settings = settingsLoadFailed ? {} : settings;
  state.captureBookmarkletSource = bookmarkletSource || "";
  state.settingsStatus =
    status && typeof status === "object" ? status : { _degraded: true };
  const settingsAuthCard = settingsAuthCardHtml({
    status: state.settingsStatus._http_status === 401 ? 401 : null,
    degraded: Boolean(state.settingsStatus._degraded),
    authenticated: Boolean(state.token),
    personalMode:
      state.personal !== false && state.settingsStatus.personal_mode !== false,
    email: currentUser && currentUser.email ? currentUser.email : "",
  });
  state.llmNodes = Array.isArray(nodes) ? nodes : [];
  state.automationRules = Array.isArray(rules) ? rules : [];
  state.roleBindings =
    roleBindings && typeof roleBindings === "object" ? roleBindings : null;
  const vocabulary = state.settings.classification_vocabulary;
  state.vocabulary = normalizeVocabulary(vocabulary);
  const activeNode = state.llmNodes.find((node) => node.is_active) || null;
  const activeLastTest = activeNode
    ? (state.llmNodeTests || {})[activeNode.node_id]
    : null;
  const latency = settingsLatency(activeNode, activeLastTest);
  const nodeCards = state.llmNodes
    .map((node) => llmNodeCardHtml(node, (state.llmNodeTests || {})[node.node_id]))
    .join("");
  /* 模式解析：无节点默认简单模式；「专家」是显式选择后即生效（否则
   * 备用节点/Token 面板对想进阶的用户无处可达——E2E settings 流曾在此
   * 死锁）。 */
  const settingsMode = readSettingsMode();
  const modeSwitchHtml = settingsModeSwitchHtml(settingsMode);
  const simpleSetupNode = activeNode || state.llmNodes[0] || null;
  /* S4：/api/settings 失败时 Token 面板不能继续显示「生成中…」（会一直等），
   * 如实说明读取失败。 */
  const localIngestTokenText = settingsLoadFailed
    ? "读取失败，请刷新重试"
    : state.settings.local_ingest_token || "生成中…";
  const ingestTokenReady =
    !settingsLoadFailed && Boolean(state.settings.local_ingest_token);
  const expertPanelsHtml = `
      ${settingsBentoHtml(activeNode, latency, state.settingsStatus)}
      <section class="panel console-main" data-llm-nodes-panel>
        <div class="panel-head">
          <div>
            <h2>LLM 节点</h2>
            <p>主节点与备用节点</p>
          </div>
          <div class="row">
            <button class="btn btn-outline btn-sm" type="button" data-action="llm-nodes-test-all">测试全部节点</button>
            <button class="btn btn-primary btn-sm" type="button" data-action="llm-node-add">新增节点</button>
          </div>
        </div>
        <div class="panel-body">
          <div class="llm-node-grid node-grid" data-llm-node-grid>
            ${nodeCards || `<div class="muted small" data-llm-node-empty>还没有配置节点，点击「新增节点」创建第一个。</div>`}
          </div>
          <form data-form="settings-eval-default" class="llm-eval-default">
            <label class="check-line">
              <input type="checkbox" name="eval_default" ${state.settings.eval_default ? "checked" : ""}>
              运行对齐时默认开启评估（幻觉检测 / AI 对齐匹配分）
            </label>
            <div class="small muted">每任务额外一次 LLM 调用；工作台可按次覆盖。</div>
            <div class="row mt-3">
              <button class="btn btn-outline btn-sm" type="submit">保存评估开关</button>
            </div>
          </form>
        </div>
      </section>`;
  const expertFoldHtml = `
    <section class="panel settings-expert" data-settings-expert>
      <details class="settings-expert__details" ${settingsMode === "expert" ? "open" : ""}>
        <summary class="settings-expert__summary">
          <span class="settings-expert__summary-main">
            <strong>专家模式</strong>
            <span class="small muted">自动化规则、本地摄入 Token、扩展配对与节点分工</span>
          </span>
          <span class="badge ${settingsMode === "expert" ? "badge-green" : "badge-gray"}">${settingsMode === "expert" ? "已展开" : "默认收起"}</span>
        </summary>
        <div class="settings-expert__body">
          <section class="settings-subpanel" data-automation-panel>
            <div class="panel-head">
              <div>
                <h2>自动化规则</h2>
                <p>导入前置拦截</p>
              </div>
              <button class="btn btn-outline btn-sm" type="button" data-action="automation-rule-add">新增规则</button>
            </div>
            <div data-automation-rules-panel>${ruleListHtml(state.automationRules)}</div>
          </section>
          <section class="settings-subpanel" data-local-ingest-panel>
            <div class="panel-head">
              <div>
                <h2>本地摄入 Token</h2>
                <p>油猴脚本自动获取；手动复制仅作兜底</p>
              </div>
              <button class="btn btn-outline btn-sm" type="button" data-action="reset-local-ingest-token">重置</button>
            </div>
            <div class="panel-body">
              <div class="token-row">
                <code class="token-value" data-local-ingest-token>${esc(localIngestTokenText)}</code>
                <button class="btn btn-secondary btn-sm" type="button" data-action="copy-local-ingest-token">复制</button>
              </div>
              <p class="small muted">首次启动自动生成；油猴脚本会在配置框和下次捕获遇到 401 时自动刷新，书签备选重置后仍需重新拖入。</p>
            </div>
          </section>
          <section class="settings-subpanel" data-extension-status-panel>
            <div class="panel-head">
              <div>
                <h2>扩展配对状态</h2>
                <p>油猴脚本 / 书签通过本地摄入 Token 配对捕获</p>
              </div>
              <span class="badge ${ingestTokenReady ? "badge-green" : "badge-gray"}">${ingestTokenReady ? "Token 已生成" : "Token 未生成"}</span>
            </div>
            <div class="panel-body">
              <p class="small muted">${ingestTokenReady ? "本地摄入 Token 已生成，油猴脚本与书签可携带该 Token 调用 /api/capture 暂存原文；旧的 /api/jobs/local-ingest 接口仍保留。" : "尚未生成本地摄入 Token，捕获暂无可用的配对凭证。"}</p>
            </div>
          </section>
          ${roleBindingsPanelHtml(
            (state.roleBindings && state.roleBindings.roles) || [],
            state.llmNodes,
            (state.roleBindings && state.roleBindings.bindings) || {},
          )}
        </div>
      </details>
    </section>`;
  app.innerHTML = `
    <div class="view view-scroll settings-view">
      <div class="settings-head">
        <div>
          <p>捕获岗位、连接 AI 助手与自动化规则</p>
        </div>
        <div class="settings-head-actions">
          <span class="status-line" data-settings-status-line>${settingsStatusLineHtml()}</span>
          ${modeSwitchHtml}
          <button class="btn btn-ghost btn-sm" type="button" data-action="reset-settings" title="把 AI 连接配置与分类词表恢复为默认值（不会动 LLM 节点与本地摄入 Token）">恢复默认设置</button>
        </div>
      </div>
      <div class="settings-columns">
        <div class="settings-col settings-col--left">
          ${captureUserscriptCardHtml(
            state.settings.local_ingest_token,
            settingsLoadFailed,
          )}
          ${captureBookmarkletCardHtml(
            state.captureBookmarkletSource,
            state.settings.local_ingest_token,
            settingsLoadFailed,
          )}
          ${settingsMode === "expert" ? expertPanelsHtml : simpleLlmSetupHtml(simpleSetupNode, simpleSetupNode ? (state.llmNodeTests || {})[simpleSetupNode.node_id] : null)}
          ${balanceTierHtml(state.settingsStatus)}
          ${localDataCardHtml(state.settingsStatus, state.settings)}
          ${themePanelHtml(getThemeMode())}
        </div>
        <div class="settings-col settings-col--right">
          ${settingsAuthCard}
          ${expertFoldHtml}
          ${settingsGuardrailHtml()}
        </div>
      </div>
    </div>`;

  /* S3：原来这里会在进设置页时自动 POST /api/llm/nodes/{id}/test 给「API 延迟」
   * 格补数据——每次进页面都对真实 provider 发一次最小请求（最长约 10s，结果还
   * 落库），用户既没同意也看不见。延迟改由用户点节点卡「测试连通性」
   * （llm-node-test → updateSettingsBento）或用下面 settingsLatency 读的持久化
   * last_test_* 结果来填。
   *
   * S1 的跳转锚点也只能在这里补：目标面板仅专家模式渲染，所以「查看」先切模式
   * 再重渲染，滚动必须等新 DOM 落地后执行。 */
  scrollToPendingSettingsPanel(app);
}

function updateSettingsBento(app = $("#app-router-view")) {
  if (!app) return;
  const mount = app.querySelector("[data-settings-bento]");
  if (!mount) return;
  const activeNode = (state.llmNodes || []).find((node) => node.is_active) || null;
  const lastTest = activeNode
    ? (state.llmNodeTests || {})[activeNode.node_id]
    : null;
  const latency = settingsLatency(activeNode, lastTest);
  mount.outerHTML = settingsBentoHtml(activeNode, latency, state.settingsStatus);
}

/* ------------------------------------------------------------------ */
/* Event delegation                                                    */
/* ------------------------------------------------------------------ */

/* setWbMobilePane 实现在 events.js（F5：controls / diff 双面板）。 */

async function printTarget(kind, options = {}) {
  const printNode = $("#print-root");
  if (!printNode) return;
  let title = "ResuAlign";
  let body = "";
  if (kind === "resume") {
    const resumeId = state.route && state.route.resumeId;
    let resume = null;
    if (resumeId) {
      try {
        resume = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`);
      } catch {
        /* keep empty resume */
      }
    }
    title = resume ? resume.title : "简历";
    body =
      `<h1>${esc(title)}</h1>` +
      `<div class="print-meta">${resume ? `更新于 ${formatDate(resume.updated_at)} · 当前版本 v${resume.current_version}` : ""}</div>` +
      `<div class="resume-doc">${renderMarkdown(resume ? resume.content : "")}</div>`;
  } else if (kind === "final-draft") {
    const draft = state.wbFinalDraft;
    const job = state.wbJob || {};
    title = job.title || "定稿简历";
    body =
      `<h1>${esc(title)}</h1>` +
      `<div class="print-meta">${draft ? `保存于 ${formatDate(draft.updated_at)} · 第 ${draft.version} 版` : ""}</div>` +
      `<div class="resume-doc" data-final-draft-panel>${renderMarkdown(draft ? draft.draft : "")}</div>`;
  } else if (kind === "workbench") {
    const job = state.wbJob || {};
    const session = activeSessionForExport() || {};
    const result = state.wbResult || {};
    const sections = (result.tailored_resume && result.tailored_resume.sections) || {};
    const aligned = Object.values(sections).join("\n\n");
    const fallbackDraft =
      state.wbFinalDraft && state.wbFinalDraft.draft
        ? state.wbFinalDraft.draft
        : (session.alignment && session.alignment.draft) || "";
    const matchScore =
      (result.eval_score && result.eval_score.jd_match_score) ||
      result.score ||
      (session.gap && session.gap.score) ||
      "-";
    title = `${job.title || (session.job && session.job.title) || "工作台"} - AI 对齐稿`;
    body =
      `<h1>${esc(title)}</h1>` +
      `<div class="print-meta">匹配度 ${matchScore}/100</div>` +
      `<div class="resume-doc">${renderMarkdown(aligned || fallbackDraft)}</div>`;
  } else if (kind === "snapshot") {
    const snapshot = options || {};
    const job = state.wbJob || {};
    title = `${snapshot.job_title || job.title || "投递快照"} · 第 ${snapshot.version_index || 1} 版`;
    body =
      `<h1>${esc(title)}</h1>` +
      `<div class="print-meta">投递于 ${esc(snapshot.applied_at || formatDate(snapshot.created_at))}${snapshot.match_score != null ? ` · 匹配度 ${Math.round(snapshot.match_score)}` : " · 匹配度 —"}</div>` +
      `<div class="resume-doc">${renderMarkdown(snapshot.final_draft || "")}</div>`;
  } else if (kind === "diagnosis") {
    const resumeId = state.diagnosisResumeId || (state.route && state.route.resumeId);
    let content = "";
    if (resumeId) {
      try {
        const resume = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`);
        content = resume.content || "";
      } catch {
        /* keep diagnosis-only export */
      }
    }
    title = "简历诊断";
    body =
      `<h1>${esc(title)}</h1>` +
      `<div class="resume-doc">${renderMarkdown(buildDiagnosisMarkdown(content))}</div>`;
  }
  printNode.innerHTML = body;
  /* 黄金核心 2：A4 打印单页收敛——内容超一页时分级压缩字号/行高/间距，
   * 保证 Ctrl+P 导出的 PDF 收敛在 1 页，杜绝多出空白第二页。 */
  const resumeDoc = printNode.querySelector(".resume-doc");
  const textLen = resumeDoc ? resumeDoc.textContent.length : 0;
  printNode.classList.remove(
    "print-compact",
    "print-compact--tight",
    "print-compact--ultra",
  );
  if (textLen > 2400) {
    printNode.classList.add("print-compact--ultra");
  } else if (textLen > 1700) {
    printNode.classList.add("print-compact--tight");
  } else if (textLen > 1100) {
    printNode.classList.add("print-compact");
  }
  document.body.classList.add("is-printing");
  try {
    window.print();
  } finally {
    document.body.classList.remove("is-printing");
  }
}

/* Sprint 4 T3: 复制 Markdown 到剪贴板（navigator.clipboard + textarea 兜底，
 * 复用 split-canvas.js fallbackCopy 的既有模式）。 */
function copyMarkdownToClipboard(text) {
  const onOk = () => toast("简历 Markdown 已复制", "success");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(onOk, () => fallbackCopyMarkdown(text));
  } else {
    fallbackCopyMarkdown(text);
  }
}

function fallbackCopyMarkdown(text) {
  const node = document.createElement("textarea");
  node.value = text;
  node.className = "copy-helper"; /* Phase 3：固定+不可见走类 */
  document.body.append(node);
  node.select();
  try {
    document.execCommand("copy");
    toast("简历 Markdown 已复制", "success");
  } catch {
    toast("复制失败，请手动选择", "error");
  }
  node.remove();
}

function copyTextToClipboard(text, successMessage = "已复制") {
  const onOk = () => toast(successMessage, "success");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(onOk, () => fallbackCopyText(text, successMessage));
  } else {
    fallbackCopyText(text, successMessage);
  }
}

function fallbackCopyText(text, successMessage) {
  const node = document.createElement("textarea");
  node.value = text;
  node.className = "copy-helper"; /* Phase 3：固定+不可见走类 */
  document.body.append(node);
  node.select();
  try {
    document.execCommand("copy");
    toast(successMessage, "success");
  } catch {
    toast("复制失败，请手动选择", "error");
  }
  node.remove();
}

function todayDateString() {
  const today = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`;
}

async function persistApplicationRecord(job, appliedAt, button, message) {
  await api(`/api/jobs/${encodeURIComponent(job.job_id)}`, {
    method: "PATCH",
    body: JSON.stringify({ status: "applied", applied_at: appliedAt }),
  });
  toast(message, "success");
  if (button && button.closest(".modal-backdrop")) closeModal();
  await render();
}

function findApplicationSnapshot(snapshotId) {
  const entries = state.applicationSnapshots || {};
  for (const jobId of Object.keys(entries)) {
    const found = (entries[jobId].snapshots || []).find(
      (snapshot) => String(snapshot.snapshot_id) === String(snapshotId),
    );
    if (found) return found;
  }
  return null;
}

function findApplicationEntry(jobId) {
  const entries = state.applicationSnapshots || {};
  return entries[jobId] || null;
}

/* MVP-09: 定稿导出统一走 POST /api/jobs/{job_id}/exports。PDF 响应把
 * print-html 写入 #print-root 后触发打印；Markdown/JSON 用响应里的
 * canonical 内容与文件名下载，不再从 transient session 拼装。 */
/* #80: [待人工确认：…] 占位符是「AI 编指标未遂」的半成品标注，采纳后
 * 会原样进入定稿。导出前扫描并阻断式确认，不允许静默通过。 */
function countMetricPlaceholders(text) {
  const matches = (text || "").match(/\[待人工确认[^\]]*\]/g);
  return matches ? matches.length : 0;
}

async function draftPlaceholderCount(jobId) {
  let draft =
    (state.wbWorkingDraft && state.wbWorkingDraft.jobId === jobId
      ? state.wbWorkingDraft.draft
      : null) ||
    (state.wbJob && state.wbJob.job_id === jobId
      ? state.wbJob.final_draft
      : "") ||
    "";
  if (!draft) {
    try {
      const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
      draft = job.final_draft || "";
    } catch {
      return 0;
    }
  }
  return countMetricPlaceholders(draft);
}

function confirmPlaceholderExport(count, onProceed) {
  showModal(
    "定稿包含待确认占位符",
    `<p>定稿中有 <b>${count}</b> 处「[待人工确认：…]」占位指标（如“请将 X% 换成你的真实数据”）。这些是尚未核实的内容，导出后会原样出现在 HR 看到的简历里。</p>
     <p class="small muted">建议先在工作台中补齐真实数据或删除这些占位符，再导出。</p>
     <div class="actions">
       <button class="btn btn-ghost" type="button" data-placeholder-cancel>回去修改</button>
       <button class="btn btn-primary" type="button" data-placeholder-proceed>我已知晓，仍要导出</button>
     </div>`,
  );
  const backdrop = document.querySelector(".modal-backdrop");
  if (!backdrop) {
    onProceed();
    return;
  }
  const cancel = backdrop.querySelector("[data-placeholder-cancel]");
  const proceed = backdrop.querySelector("[data-placeholder-proceed]");
  if (cancel) {
    cancel.addEventListener("click", () => closeModal());
  }
  if (proceed) {
    proceed.addEventListener("click", () => {
      closeModal();
      onProceed();
    });
  }
}

function currentDraftJobId() {
  return (state.wbJob && state.wbJob.job_id) || (state.route && state.route.jobId) || "";
}

async function toggleDraftVersions() {
  const box = $("[data-draft-versions]");
  if (!box) return;
  if (!box.hidden) {
    box.hidden = true;
    return;
  }
  const jobId = currentDraftJobId();
  if (!jobId) return;
  box.hidden = false;
    box.innerHTML = '<p class="small muted">正在加载修订历史…</p>';
  try {
    const payload = await api(
      "/api/jobs/" + encodeURIComponent(jobId) + "/final-draft/versions",
    );
    box.innerHTML = draftVersionsHtml(payload);
  } catch (error) {
    console.error("draft versions failed:", error);
    box.innerHTML = '<p class="small muted">修订历史加载失败。</p>';
  }
}

async function showDraftDiff(version, against) {
  const jobId = currentDraftJobId();
  if (!jobId) return;
  try {
    const payload = await api(
      "/api/jobs/" + encodeURIComponent(jobId) + "/final-draft/versions/"
        + version + "/diff?against=" + against,
    );
    showModal(
      "定稿对比 v" + against + " → v" + version,
      draftDiffHtml(payload),
      { closeBtn: true },
    );
  } catch (error) {
    console.error("draft diff failed:", error);
    toast("对比加载失败", "error");
  }
}

async function rollbackDraftVersion(version) {
  const jobId = currentDraftJobId();
  if (!jobId) return;
  try {
    const saved = await api(
      "/api/jobs/" + encodeURIComponent(jobId) + "/final-draft/rollback",
      { method: "POST", body: JSON.stringify({ version: version }) },
    );
    toast("已回滚到 v" + version + "（新版本 v" + saved.version + "）", "success");
    window.setTimeout(function () {
      window.location.reload();
    }, 600);
  } catch (error) {
    toast(error.message || "回滚失败", "error");
  }
}

async function exportFinalDraft(format, options = {}) {
  const jobId = (state.wbJob && state.wbJob.job_id) || (state.route && state.route.jobId);
  if (!jobId) {
    toast("当前没有可导出的岗位", "error");
    return;
  }
  if (!options.confirmedPlaceholders) {
    const placeholders = await draftPlaceholderCount(jobId);
    if (placeholders > 0) {
      confirmPlaceholderExport(placeholders, () =>
        exportFinalDraft(format, { confirmedPlaceholders: true }),
      );
      return;
    }
  }
  let body;
  try {
    body = await api(`/api/jobs/${encodeURIComponent(jobId)}/exports`, {
      method: "POST",
      body: JSON.stringify({ format }),
    });
  } catch (error) {
    toast(error.message || "导出失败", "error");
    return;
  }
  if (format === "pdf") {
    const printNode = $("#print-root");
    if (!printNode) return;
    printNode.innerHTML = body.render === "print-html"
      ? (body.content || "")
      : `<h1>${esc(body.job_title || "定稿简历")}</h1><div class="resume-doc">${renderMarkdown(body.content || "")}</div>`;
    window.print();
    printNode.innerHTML = "";
    toast("已生成打印预览", "success");
    return;
  }
  const ext = format === "json" ? "json" : "md";
  /* Bug-03: JSON 导出下载整个结构化响应（meta/sections/skills/diffs），
   * 而不是把 Markdown 字符串当 JSON 写出。 */
  const payload =
    format === "json" ? JSON.stringify(body, null, 2) : body.content || "";
  download(
    body.filename || `resualign-${body.job_title || "job"}.${ext}`,
    payload,
    format === "json"
      ? "application/json;charset=utf-8"
      : "text/markdown;charset=utf-8",
  );
  toast(`已导出 ${body.filename || "定稿"}`, "success");
}

/* 进行中的批量预分析批次（#150）。非 null 时「一键预分析」按钮变成
 * 停止入口 —— 120 个岗位按实测 ~3.5s/岗位要跑 7 分钟，不能只有干等。
 *
 * 状态放模块级、而不是挂在按钮上：data-action 是 document 上冒泡分发的，
 * 按钮自己挂监听器会先触发、再冒泡到 document 又排一个新批次。
 * 反过来也绝不能持有按钮引用 —— render()/导航会换掉这个节点，持有旧
 * 引用会让新按钮顶着「一键预分析」的样子却执行取消。所以每次画都重新
 * 按选择器取当前真正在文档里的那个。 */
let activePreanalyze = null;
/* 批量对齐的提交闸门：确认按钮随弹窗销毁只能挡住连点弹窗，挡不住「弹窗关掉、
 * POST 还在路上时再点一次工具栏」——那会排两批、花两遍钱。 */
let batchAlignSubmitting = false;

const PREANALYZE_SELECTOR = '[data-action="preanalyze-pending"]';
const BATCH_ALIGN_SELECTOR =
  '[data-action="batch-align-pending"][data-batch-align]';

function paintPreanalyzeButton() {
  const button = document.querySelector(PREANALYZE_SELECTOR);
  if (!button || !activePreanalyze) return;
  button.title = "点击中止本次预分析";
  button.classList.add("btn-danger");
  if (activePreanalyze.canceling) {
    button.disabled = true;
    button.textContent = "正在停止…";
    return;
  }
  button.disabled = false;
  button.textContent =
    `预分析中 ${activePreanalyze.analyzed}/${activePreanalyze.total}`;
}

function resetPreanalyzeButton() {
  const label = activePreanalyze ? activePreanalyze.label : null;
  activePreanalyze = null;
  const button = document.querySelector(PREANALYZE_SELECTOR);
  if (!button) return;
  button.classList.remove("btn-danger");
  button.title = "";
  button.disabled = false;
  if (label) button.textContent = label;
}

/* J5（审计 2026-10-22）：「一键预分析 / 批量对齐」点下去就是一长串真实的
 * 模型调用，可按钮上只有动作名，没有数量、时长、花费 —— 用户要么不敢点，
 * 要么点完才发现搞大了。后端没有「先问价」的接口，所以这里用岗位库当前
 * 已加载的列表（renderKanban 拉的 /api/jobs?limit=500，与看板同源）做前端
 * 估算，弹窗与按钮文案都必须写明「按当前列表估算」。
 *
 * 预分析成本常量来自代码注释与实测（每个岗位 2 次串行 LLM 调用、约 3.5s/岗）：
 * 87 个岗位 ≈ 174 次调用、5 分钟以上。改这里之前先重跑一次实测。 */
const PREANALYZE_SECONDS_PER_JOB = 3.5;
const PREANALYZE_CALLS_PER_JOB = 2;

/* 复刻后端 job_needs_preanalyze：有 JD 正文 ∧（分类待定 ∨ 还没 JD 画像）。
 * 列表已改用 view=summary，没有 jd_text/jd_profile，必须读摘要字段
 * jd_excerpt/has_jd_profile；漏掉摘要回退会让按钮永远估算为 0（ADR-0070）。
 * has_jd_profile 由后端按 JD 画像真值计算，与 job_needs_preanalyze 同义。 */
function estimatePreanalyzePending() {
  return (state.jobs || []).filter(
    (job) =>
      (job.jd_text || job.jd_excerpt || "").trim() &&
      (job.has_jd_profile === undefined
        ? !job.jd_profile
        : !job.has_jd_profile || Boolean(job.classification_pending)),
  ).length;
}

/* 复刻后端 _pending_library_jobs 的前端下限：idle / failed 一律进队；queued
 * 只在「注册任务已终态」时补跑，而前端拿不到注册表状态，所以这里不计入，
 * 弹窗里说明是估算。当前真实数据：idle 87 + failed 209 = 296。 */
function estimateBatchAlignPending() {
  return (state.jobs || []).filter((job) =>
    ["idle", "failed"].includes(job.alignment_status || "idle"),
  ).length;
}

function estimateBatchMinutes(seconds) {
  /* 不足 1 分钟也要说「约 1 分钟」：写 0 分钟等于没给预期。 */
  return Math.max(1, Math.round(seconds / 60));
}

/* J5 第二步（预分析）：确认弹窗点「开始预分析」后才真正发请求。
 * 按钮节点可能已被 render() 换掉，所以按选择器重新取，绝不持有旧引用
 * （见 activePreanalyze 的注释）。逻辑与原 handler 完全一致，只是多了一层
 * 「先讲代价」的前置确认。 */
async function startPreanalyzeBatch() {
  const button = document.querySelector(PREANALYZE_SELECTOR);
  if (!button || activePreanalyze) return;
  const label = button.textContent;
  button.disabled = true;
  try {
    const start = await api("/api/jobs/preanalyze-pending", { method: "POST" });
    if (!start.queued) {
      button.disabled = false;
      toast("没有待预分析的岗位", "success");
      return;
    }
    /* 预分析是每岗位两次串行 LLM 调用（实测 ~3.5s/岗位），120 个岗位
     * 约 7 分钟。按钮置灰等于让用户干等，所以改成进度按钮 + 「停止」：
     * 已分析的结果保留，剩下的不再排队。 */
    activePreanalyze = {
      batchId: start.batch_id,
      canceling: false,
      label,
      total: start.total,
      analyzed: 0,
    };
    paintPreanalyzeButton();
    const timer = window.setInterval(async () => {
      try {
        const status = await api(
          `/api/jobs/preanalyze-pending/${start.batch_id}`,
        );
        if (activePreanalyze) {
          activePreanalyze.analyzed = status.analyzed;
          if (!activePreanalyze.canceling) paintPreanalyzeButton();
        }
        if (!status.queued) {
          window.clearInterval(timer);
          resetPreanalyzeButton();
          const failed = (status.errors || []).length;
          if (status.canceled) {
            toast(
              `已停止：已分析 ${status.analyzed}，剩余 ${status.total - status.analyzed - status.skipped} 个未处理`,
              "info",
            );
          } else if (status.stopped && failed) {
            /* 定义性阻断（欠费/鉴权）会让整批在首行停下：把后端给的
             * 可执行原因直接透出，而不是只报「失败 1」。 */
            toast(status.errors[0], "error");
          } else {
            toast(
              `预分析完成：已分析 ${status.analyzed}，跳过 ${status.skipped}` +
                (failed ? `，失败 ${failed}` : ""),
              status.analyzed ? "success" : "error",
            );
          }
          render();
        }
      } catch (error) {
        window.clearInterval(timer);
        resetPreanalyzeButton();
        toast(error.message, "error");
      }
    }, 1500);
  } catch (error) {
    button.disabled = false;
    button.textContent = label;
    toast(error.message, "error");
  }
}

const actions = {
  reload: () => render(),
  /* v2.0: 新建主简历走模态框（主视图无内联 textarea）。 */
  "new-resume": () => openResumeCreator(),
  "cancel-new-resume": () => closeModal(),
  "upload-resume": () => {
    const input = $("#resume-upload-input");
    if (input) input.click();
  },
    "resume-import-skip": () => {
      const form = $('[data-form="resume-import-assign"]');
      if (!form) return;
      form.querySelectorAll("[data-import-direction]").forEach((checkbox) => {
        checkbox.checked = false;
      });
      const newDirection = form.querySelector('[name="new_direction_name"]');
      if (newDirection) newDirection.value = "";
      form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    },
  "open-resume-archive": (button) => navigate("resume", button.dataset.id),
  "set-current-resume": (button) => {
    const resumeId = button.dataset.id;
    if (!resumeId) return;
    try {
      localStorage.setItem("resualign.currentResumeId", resumeId);
    } catch {
      /* storage unavailable: current marker stays in this render only */
    }
    toast("已设为当前主简历", "success");
    render();
  },
  "back-resume-center": () => {
    window.location.hash = "#/resume/list";
  },
  "print-resume": () => printTarget("resume"),
  "print-workbench": () => printTarget("workbench"),
  /* Sprint 4 T3: 复制简历 Markdown（data-action=copy-resume-md，data-id=resume_id） */
  "copy-resume-md": async (button) => {
    const resumeId = button.dataset.id || (state.route && state.route.resumeId);
    if (!resumeId) return;
    try {
      const resume = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`);
      copyMarkdownToClipboard(resume.content || "");
    } catch (error) {
      toast(error.message || "简历加载失败，无法复制", "error");
    }
  },
  /* Sprint 4 T3: 版本时间线预览 —— 切换主 Sheet 为所选版本内容。 */
  "preview-version": (button) => {
    const version = Number(button.dataset.version);
    const target = (state.resumeVersions || []).find(
      (item) => Number(item.version) === version,
    );
    if (!target) {
      toast("未找到该版本", "error");
      return;
    }
    const sheet = $("[data-resume-sheet-doc]");
    const bar = $("[data-resume-preview-bar]");
    const label = $("[data-preview-version]");
    if (sheet) sheet.innerHTML = renderMarkdown(target.content);
    if (bar) bar.hidden = false;
    if (label) label.textContent = `v${version}`;
    $$("[data-version-item]").forEach((item) => {
      item.classList.toggle("is-active", Number(item.dataset.version) === version);
    });
    toast(`正在预览 v${version}`, "info");
  },
  "restore-current-preview": () => {
    const sheet = $("[data-resume-sheet-doc]");
    const bar = $("[data-resume-preview-bar]");
    if (sheet) sheet.innerHTML = renderMarkdown(state.resumeCurrentContent || "");
    if (bar) bar.hidden = true;
    $$("[data-version-item]").forEach((item) => item.classList.remove("is-active"));
    toast("已返回当前版本", "info");
  },
  /* v2.0 双态编辑：全景渲染 View ↔ 隐藏 Textarea 零缝切换（保留模态框编辑）。
   * 保存走 data-form="resume-edit" 的既有 handleForm 提交，本 action 只负责
   * 切换两个面板的可见性。 */
  "toggle-resume-inline-edit": (button) => {
    const sheet = button && button.closest("[data-resume-sheet]");
    const doc = $("[data-resume-sheet-doc]", sheet);
    const form = $("[data-resume-inline-edit]", sheet);
    if (!doc || !form) return;
    const entering = form.hidden;
    form.hidden = !entering;
    doc.hidden = entering;
    if (entering) {
      const textarea = form.querySelector("textarea[name='content']");
      if (textarea) textarea.focus();
    }
    document.body.classList.toggle("resume-inline-editing", entering);
  },
  "cancel-resume-inline-edit": (button) => {
    const sheet = button && button.closest("[data-resume-sheet]");
    const doc = $("[data-resume-sheet-doc]", sheet);
    const form = $("[data-resume-inline-edit]", sheet);
    if (!doc || !form) return;
    /* 放弃未保存改动：重置 textarea 为当前已渲染内容 */
    const textarea = form.querySelector("textarea[name='content']");
    if (textarea) textarea.value = state.resumeCurrentContent || "";
    form.hidden = true;
    doc.hidden = false;
    document.body.classList.remove("resume-inline-editing");
  },
  "export-diagnosis": () => printTarget("diagnosis"),
  "export-diagnosis-md": async () => {
    const resumeId =
      state.diagnosisResumeId || (state.route && state.route.resumeId);
    let content = "";
    if (resumeId) {
      try {
        const resume = await api(
          `/api/master-resumes/${encodeURIComponent(resumeId)}`,
        );
        content = resume.content || "";
      } catch {
        /* keep the diagnosis-only export */
      }
    }
    download(
      `resume-diagnosis.md`,
      buildDiagnosisMarkdown(content),
      "text/markdown;charset=utf-8",
    );
  },
  "diagnose-resume": async (button) => {
    const resumeId = button.dataset.id || state.diagnosisResumeId;
    if (!resumeId) return;
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "诊断中...";
    renderDiagnosisProgress({
      status: "queued",
      stage: "",
      message: "排队中...",
      elapsed_seconds: 0,
    });
    try {
      const response = await api(
        `/api/master-resumes/${encodeURIComponent(resumeId)}/diagnose`,
        { method: "POST" },
      );
      state.diagnosis = { job_id: response.job_id, ...response };
      state.diagnosisResumeId = resumeId;
      startDiagnosisPolling(response.job_id, resumeId);
      toast("诊断任务已排队，正在运行", "success");
    } catch (error) {
      button.disabled = false;
      button.textContent = originalText;
      button.classList.remove("is-loading");
      renderDiagnosisError({ status: "failed", error: error.message });
    }
  },
  "rerun-diagnosis": (button) => {
    const diagnoseBtn = $("[data-action='diagnose-resume']");
    if (diagnoseBtn && !diagnoseBtn.disabled) {
      diagnoseBtn.click();
    } else if (button.dataset.id) {
      actions["diagnose-resume"](button);
    }
  },
  "cancel-diagnosis": async () => {
    const snapshot = state.diagnosis;
    if (!snapshot || !snapshot.job_id) return;
    if (snapshot.status === "queued") {
      await api(
        `/api/jobs/${encodeURIComponent(snapshot.job_id)}/cancel`,
        { method: "POST" },
      );
      stopDiagnosisPolling();
      renderDiagnosisError({
        status: "canceled",
        error: "Canceled by user",
      });
      toast("诊断任务已取消", "success");
    } else {
      stopDiagnosisPolling();
      toast("任务将继续在后台完成，结果仍会保存；已停止本地等待", "info");
    }
  },
  /* AI 优化（xzjobs 式模块化润色）：运行 → 轮询 → 逐条采纳/忽略 →
   * 全部采纳 → 应用已采纳为新版本。 */
  "optimize-resume": async (button) => {
    const resumeId =
      button.dataset.id ||
      state.optimizeResumeId ||
      (state.route && state.route.resumeId);
    if (!resumeId) return;
    const panel = button.closest("[data-optimize-panel]");
    const jdInput = panel && panel.querySelector("[data-optimize-jd]");
    const jdText = jdInput ? jdInput.value.trim() : (state.optimizeJdText || "");
    stopOptimizePolling();
    state.optimizeResumeId = resumeId;
    state.optimizeJobResumeId = resumeId;
    state.optimizeJdText = jdText;
    state.optimizeAccepted = {};
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "排队中...";
    renderOptimizeProgress({
      status: "queued",
      stage: "",
      message: "排队中...",
      elapsed_seconds: 0,
    });
    try {
      const response = await api(
        `/api/master-resumes/${encodeURIComponent(resumeId)}/optimize`,
        { method: "POST", body: JSON.stringify({ jd_text: jdText || null }) },
      );
      state.optimizeJob = { job_id: response.job_id, status: "queued", result: null };
      startOptimizePolling(response.job_id, resumeId);
      toast("优化任务已排队：先出整体分析，再逐条润色项目经历", "success");
    } catch (error) {
      button.disabled = false;
      button.textContent = originalText;
      button.classList.remove("is-loading");
      renderOptimizeError({ status: "failed", error: error.message });
    }
  },
  "optimize-rerun": (button) => {
    const runBtn = $("[data-optimize-panel] [data-action='optimize-resume']");
    if (runBtn && !runBtn.disabled) {
      runBtn.click();
    } else if (button.dataset.id) {
      actions["optimize-resume"](button);
    }
  },
  "cancel-optimize": async () => {
    const job = state.optimizeJob;
    if (!job || !state.optimizePolling) return;
    if (job.status === "queued") {
      await api(
        `/api/jobs/${encodeURIComponent(job.job_id)}/cancel`,
        { method: "POST" },
      );
      stopOptimizePolling();
      renderOptimizeError({ status: "canceled", error: "Canceled by user" });
      toast("优化任务已取消", "success");
    } else {
      stopOptimizePolling();
      toast("任务将继续在后台完成，结果仍会保存；已停止本地等待", "info");
    }
  },
  "optimize-accept-item": (button) => {
    const key = button.dataset.optimizeKey;
    if (key == null) return;
    state.optimizeAccepted = { ...(state.optimizeAccepted || {}) };
    state.optimizeAccepted[key] = true;
    refreshOptimizePanel();
  },
  "optimize-reject-item": (button) => {
    const key = button.dataset.optimizeKey;
    if (key == null) return;
    state.optimizeAccepted = { ...(state.optimizeAccepted || {}) };
    state.optimizeAccepted[key] = false;
    refreshOptimizePanel();
  },
  "optimize-accept-all": () => {
    const modules = state.optimizeModules || [];
    const next = {};
    let okCount = 0;
    modules.forEach((item, key) => {
      if (item && item.status === "ok") {
        next[String(key)] = true;
        okCount += 1;
      }
    });
    state.optimizeAccepted = next;
    refreshOptimizePanel();
    toast(`已全部采纳 ${okCount} 条优化`, "success");
  },
  "optimize-apply-accepted": async () => {
    const resumeId =
      state.optimizeResumeId || (state.route && state.route.resumeId);
    if (!resumeId) return;
    const items = collectAcceptedOptimizeItems(
      state.optimizeModules || [],
      state.optimizeAccepted || {},
    );
    if (!items.length) {
      toast("请先采纳至少一条优化", "error");
      return;
    }
    const btn = $("[data-action='optimize-apply-accepted']");
    if (btn) btn.disabled = true;
    try {
      const body = await api(
        `/api/master-resumes/${encodeURIComponent(resumeId)}/optimize/apply`,
        { method: "POST", body: JSON.stringify({ items }) },
      );
      toast(`已应用 ${(body && body.applied_count) || items.length} 条优化为新版本`, "success");
      render();
    } catch (error) {
      const again = $("[data-action='optimize-apply-accepted']");
      if (again) again.disabled = false;
      toast(error.message, "error");
    }
  },
  "export-resume-md": async (button) => {
    const resume = await api(
      `/api/master-resumes/${encodeURIComponent(button.dataset.id)}`,
    );
    download(`resume-${resume.title}.md`, resume.content || "", "text/markdown;charset=utf-8");
  },
  "edit-resume": (button) => openResumeEditor(button.dataset.id),
  "delete-resume": async (button) => {
    if (!window.confirm("确定删除这份主简历及全部版本？")) return;
    await api(`/api/master-resumes/${encodeURIComponent(button.dataset.id)}`, { method: "DELETE" });
    toast("主简历已删除", "success");
    if (state.route.resumeId === button.dataset.id) navigate("resume");
    else render();
  },
  "rollback-resume": async (button) => {
    await api(`/api/master-resumes/${encodeURIComponent(button.dataset.id)}/rollback`, {
      method: "POST",
      body: JSON.stringify({ version: Number(button.dataset.version) }),
    });
    toast(`已回滚到 v${button.dataset.version}`, "success");
    render();
  },
  "show-add-job": () => {
    const form = $('[data-form="job-create"]');
    if (form) {
      form.hidden = false;
      const importForm = $('[data-form="job-import"]');
      if (importForm) importForm.hidden = true;
      form.scrollIntoView({ block: "center" });
      return;
    }
    /* 非职位页没有挂载 `data-jobs-forms-mount`：直接在弹窗里复用同一份既有
     * 创建表单（同 submit/cancel 事件委托，不新造后端），顶部 `+` 立即有响应。 */
    showModal(
      "添加岗位",
      JOB_CREATE_FORM_HTML.trim().replace(/\shidden(?=[\s>])/, ""),
      { className: "modal--job-create" },
    );
  },
  "cancel-add-job": () => {
    const form = $('[data-form="job-create"]');
    if (form && form.closest(".modal-backdrop")) {
      closeModal();
      return;
    }
    if (form) form.hidden = true;
  },
  /* 后端已移除 JD 链接抓取（crawler 下线）：表单不再提供 JD 链接模式，
   * 保留该动作仅作兜底提示，防止历史遗留按钮误触。 */
  "parse-jd-link": () => {
    toast(
      "后端已不再抓取 JD 链接：请用油猴插件一键抓取，或粘贴 JD 文本",
      "info",
    );
  },
  "show-import": async () => {
    const form = $('[data-form="job-import"]');
    if (!form) {
      toast("导入表单尚未就绪，请稍后重试", "error");
      return;
    }
    form.hidden = false;
    $('[data-form="job-create"]').hidden = true;
    await fillJobTableForm(form);
  },
  "cancel-import": () => {
    $('[data-form="job-import"]').hidden = true;
  },
  "sync-job-table": async (button) => {
    const form = button.closest("form");
    const statusNode = form && form.querySelector("[data-job-table-status]");
    const value = (name) => {
      const node = form && form.querySelector(`[name="${name}"]`);
      return node ? String(node.value || "").trim() : "";
    };
    const checked = (name) => {
      const node = form && form.querySelector(`[name="${name}"]`);
      return !!(node && node.checked);
    };
    const path = value("job_table_path");
    if (!path) {
      toast("请先填写岗位表 CSV 路径", "error");
      return;
    }
    button.disabled = true;
    if (statusNode) statusNode.textContent = "正在保存配置...";
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          job_table: {
            path,
            jd_dir: value("job_table_jd_dir") || null,
            auto_sync: checked("job_table_auto_sync"),
            preanalyze: checked("job_table_preanalyze"),
            interval_minutes: Number(value("job_table_interval_minutes") || 60),
          },
        }),
      });
      if (statusNode) statusNode.textContent = "正在读取岗位表...";
      const start = await api("/api/jobs/job-table/sync", { method: "POST" });
      if (!start.queued) {
        button.disabled = false;
        const detail = (start.errors && start.errors[0]) || "没有可导入的行";
        if (statusNode) statusNode.textContent = detail;
        renderSkipDetail(
          document.querySelector("[data-job-table-detail]"),
          start.errors,
        );
        toast(detail, "info");
        return;
      }
      if (statusNode) statusNode.textContent = `已提交 ${start.total} 行，正在导入...`;
      const timer = window.setInterval(async () => {
        try {
          const status = await api(`/api/jobs/import/${start.import_id}`);
          if (statusNode) {
            statusNode.textContent = `同步中：新建 ${status.created}，跳过 ${status.skipped}`;
          }
          if (status.errors && status.errors.length) {
            renderSkipDetail(
              document.querySelector("[data-job-table-detail]"),
              status.errors,
            );
          }
          if (!status.queued) {
            window.clearInterval(timer);
            button.disabled = false;
            const skippedDetail = classifySkipMessages(status.errors);
            toast(
              `岗位表同步完成：新建 ${status.created}，跳过 ${status.skipped}` +
                (skippedDetail.notable.length
                  ? `，${skippedDetail.notable.length} 条未入库（见下方明细）`
                  : ""),
              status.created ? "success" : "info",
            );
            const snapshot = snapshotImportForm(form);
            await render();
            restoreImportForm(
              snapshot,
              "[data-job-table-status]",
              `同步完成：新建 ${status.created}，跳过 ${status.skipped}`,
              status.errors,
            );
          }
        } catch (error) {
          window.clearInterval(timer);
          button.disabled = false;
          // 进度节点可能已随 render() 脱离文档，写进去用户看不见；
          // 不落日志的话这类失败会彻底静默。
          console.error("岗位表同步进度回调失败:", error);
          if (statusNode) statusNode.textContent = `同步失败：${error.message}`;
        }
      }, 800);
    } catch (error) {
      button.disabled = false;
      if (statusNode) statusNode.textContent = `同步失败：${error.message}`;
      toast(error.message, "error");
    }
  },
  /* J5（审计 2026-10-22）：原来点一下就直接 POST —— 一次点击 = 87 个岗位 x
   * 2 次模型调用、5 分钟以上，而按钮文案里没有任何数量与代价。改成两步：
   * 先按当前列表估算并弹窗讲清「处理多少 / 多久 / 几次调用 / 可停止」，
   * 用户点「开始预分析」才真正排队；取消只关弹窗、不发任何请求。
   * 「取消」排在动作区第一个，回车/空格不会顺手把这一批钱花掉。 */
  "preanalyze-pending": async (button) => {
    /* 正在跑的时候，同一个按钮就是「停止」。 */
    if (activePreanalyze) {
      if (activePreanalyze.canceling) return;
      activePreanalyze.canceling = true;
      paintPreanalyzeButton();
      try {
        await api(
          `/api/jobs/preanalyze-pending/${activePreanalyze.batchId}/cancel`,
          { method: "POST" },
        );
      } catch (error) {
        /* 停止失败不该中断轮询：批次仍会自己跑完，最终态照常汇报 */
        activePreanalyze.canceling = false;
        /* 批次可能已经自己跑完（409）。这时必须把状态清掉，否则按钮会
         * 永远停在「停止」语义上，再点就是死路。 */
        if (error.status === 409) resetPreanalyzeButton();
        else paintPreanalyzeButton();
        toast(error.message, "error");
      }
      return;
    }
    const pending = estimatePreanalyzePending();
    if (!pending) {
      /* 列表可能被筛选成 0 条，但后端全库仍有待分析岗位。这里不短路，
       * 让后端扫描给真值；无岗位时接口直接返回 queued:false，不产生调用。 */
      await startPreanalyzeBatch();
      return;
    }
    const calls = pending * PREANALYZE_CALLS_PER_JOB;
    const minutes = estimateBatchMinutes(
      pending * PREANALYZE_SECONDS_PER_JOB,
    );
    showModal(
      "确认一键预分析",
      `<p>将处理 <b>${pending}</b> 个待分析岗位（按当前列表估算）。</p>
       <ul class="small muted">
         <li>每个岗位约 ${PREANALYZE_CALLS_PER_JOB} 次模型调用（分类 + JD 画像提取），合计约 <b>${calls}</b> 次</li>
         <li>串行执行，约 ${PREANALYZE_SECONDS_PER_JOB} 秒/岗，预计 <b>约 ${minutes} 分钟</b></li>
         <li>开始后按钮会变成进度入口，可随时点它停止；已分析的结果保留</li>
       </ul>
       <p class="small muted">实际数量以后端扫描全库为准：当前筛选可能让估算偏低。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-primary" type="button" data-action="confirm-preanalyze-pending">开始预分析</button>
       </div>`,
    );
  },
  /* J5 第二步（预分析）：确认后才真正 POST。先关弹窗 —— 确认按钮节点随
   * 弹窗销毁，天然挡住连点（连点会排两个批次、花两遍钱）。 */
  "confirm-preanalyze-pending": async () => {
    closeModal();
    await startPreanalyzeBatch();
  },
  "clear-filters": () => {
    state.filters = {
      ...state.filters,
      job_function: "",
      seniority: "",
      status: "",
      search: "",
      sort: "match_score_desc",
      audience: "all",
      city: "",
      salary: "",
      matchMin: 0,
      savedOnly: false,
      recentOnly: false,
      work_status: "all",
    };
    state.offset = 0;
    render();
  },
  "prev-page": () => {
    state.offset = Math.max(0, state.offset - state.limit);
    render();
  },
  "next-page": () => {
    state.offset += state.limit;
    render();
  },
  "edit-job": async (button) => {
    const job = (state.jobs || []).find(
      (item) => item.job_id === button.dataset.id,
    );
    try {
      const full = await loadFullJob(button.dataset.id, job);
      await openJobEditor(full);
    } catch (error) {
      toast(error.message || "岗位不存在", "error");
    }
  },
  "open-job-timeline": async (button) => {
    let job = (state.jobs || []).find(
      (item) => item.job_id === button.dataset.id,
    );
    try {
      job = await loadFullJob(button.dataset.id, job);
    } catch (error) {
      toast(error.message || "岗位不存在", "error");
      return;
    }
    if (job) openJobDetail(job);
  },
  "open-job-followup": async (button) => {
    let job = (state.jobs || []).find(
      (item) => item.job_id === button.dataset.id,
    );
    if (!job) {
      try {
        job = await api(`/api/jobs/${encodeURIComponent(button.dataset.id)}`);
      } catch (error) {
        toast(error.message || "岗位不存在", "error");
        return;
      }
    }
    if (job) {
      showModal(
        `安排跟进 · ${job.title || "该岗位"}`,
        jobFollowupFormHtml(job),
      );
    }
  },
  "record-application": async (button) => {
    const jobId = button.dataset.id || (state.wbJob && state.wbJob.job_id);
    if (!jobId) return;
    let job = state.wbJob && state.wbJob.job_id === jobId ? state.wbJob : null;
    if (!job) {
      try {
        job = await api("/api/jobs/" + encodeURIComponent(jobId));
      } catch (error) {
        toast(error.message || "岗位不存在", "error");
        return;
      }
    }
    showModal(
      "记录投递 · " + (job.title || "该岗位"),
      recordApplicationFormHtml(job),
    );
  },
  "graft-job-detail": async (button) => {
    const jobId = button.dataset.id;
    if (!jobId) return;
    let job = (state.jobs || []).find((item) => item && item.job_id === jobId);
    try {
      job = job || await api(`/api/jobs/${encodeURIComponent(jobId)}`);
      const snapshots = await api(`/api/jobs/${encodeURIComponent(jobId)}/snapshots`);
      showModal(
        `快捷卡片 · ${job.title || "岗位"}`,
        deliveryGuardHtml(job, { snapshots, jobId })
        + jobTimelineFormHtml(job, Array.isArray(snapshots) ? snapshots : []),
      );
    } catch (error) {
      toast(error.message || "岗位详情加载失败", "error");
    }
  },
  "application-outcome": async (button) => {
    const jobId = button.dataset.id;
    const status = button.dataset.status;
    if (!jobId || !status) return;
    try {
      await api(
        "/api/jobs/" + encodeURIComponent(jobId) + "/application",
        {
          method: "PATCH",
          body: JSON.stringify({ status: status }),
        },
      );
      toast("已回填投递结果：" + status, "success");
      await render();
    } catch (error) {
      toast(error.message || "回填失败", "error");
    }
  },
  "show-job-timeline": async (button) => {
    const jobId = button.dataset.id || (state.wbJob && state.wbJob.job_id);
    if (!jobId) return;
    try {
      const payload = await api(
        "/api/jobs/" + encodeURIComponent(jobId) + "/timeline",
      );
      showModal("岗位时间线", jobTimelineHtml(payload), { closeBtn: true });
    } catch (error) {
      toast(error.message || "时间线加载失败", "error");
    }
  },
  "confirm-append-application": async (button) => {
    const jobId = button.dataset.id;
    if (!jobId) return;
    let job = (state.jobs || []).find((item) => item.job_id === jobId);
    try {
      job = await loadFullJob(jobId, job);
    } catch (error) {
      toast(error.message || "岗位不存在", "error");
      return;
    }
    await persistApplicationRecord(
      job,
      todayDateString(),
      button,
      "已追加投递快照",
    );
  },
  "toggle-batch-panel": (button) => {
    const wrap = button.parentElement && button.parentElement.querySelector("[data-batch-wrap]");
    const panel = wrap || document.querySelector("[data-batch-wrap]");
    if (!panel) return;
    if (panel.hidden) openBatchPanel();
    else {
      panel.hidden = true;
      updateBatchSelection();
    }
  },
  /* 岗位卡详情改为显式展开：hover 展开会让卡片高度变化，把同列下方所有卡片
   * 整体下推（实测 187px），鼠标在卡片间移动时目标在指针下跳动，多选复选框
   * 频繁点不中（点击落到卡片本体）。高度不再随 hover 变化后，指针目标稳定。 */
  "toggle-card-reveal": (button) => {
    const card = button.closest(".board-card");
    if (!card) return;
    const next = card.getAttribute("data-revealed") !== "true";
    card.setAttribute("data-revealed", next ? "true" : "false");
    button.setAttribute("aria-expanded", next ? "true" : "false");
    button.setAttribute("aria-label", next ? "收起详情" : "展开详情");
    button.setAttribute("title", next ? "收起详情" : "展开详情");
  },
  /* 面板内的显式返回入口。toggle 按钮在 FAB 上，而 FAB 只在「已选 >0」时
   * 显示（updateBatchSelection）—— 用户取消勾选或批次跑完后 FAB 消失，
   * 面板就再也关不掉了（实测：面板仍可见、FAB 已 hidden）。关闭入口必须
   * 挂在面板自身，不依赖选择状态。 */
  "close-batch-panel": () => {
    const panel = document.querySelector("[data-batch-wrap]");
    if (panel) panel.hidden = true;
    /* 关闭后按当前选择恢复 FAB；否则取消勾选过的话它再也不出现。 */
    updateBatchSelection();
  },
  "delete-job": (button) => {
    /* #U9: replace window.confirm with the in-app modal. The confirm
       button reuses the document-level action delegation via a custom
       data-action so modal content needs no extra wiring. */
    const job = (state.jobs || []).find(
      (item) => item.job_id === button.dataset.id,
    );
    const title = job && job.title ? job.title : "该岗位";
    showModal(
      "删除岗位",
      `<p>确定删除「${esc(title)}」？此操作不可恢复。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-danger" type="button" data-action="confirm-delete-job" data-id="${esc(button.dataset.id)}">确认删除</button>
       </div>`,
    );
  },
  "confirm-delete-job": async (button) => {
    const jobId = button.dataset.id;
    if (!jobId) return;
    closeModal();
    await api(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
    toast("岗位已删除", "success");
    render();
  },
  "reclassify-job": async (button) => {
    const job = state.jobs.find((item) => item.job_id === button.dataset.id);
    const hasManualFields =
      job &&
      Boolean(
        (job.job_function || "").trim() ||
          (job.seniority || "").trim() ||
          (job.tech_tags || []).length,
      );
    if (
      hasManualFields &&
      !window.confirm(
        "重新分类会用 LLM 结果覆盖当前职能、级别和标签，是否继续？",
      )
    ) {
      return;
    }
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "分类中...";
    button.classList.add("is-loading");
    try {
      const updated = await api(
        `/api/jobs/${encodeURIComponent(button.dataset.id)}/reclassify`,
        { method: "POST" },
      );
      toast(
        `分类成功：${updated.job_function || "未分类"} · ${updated.seniority || "未知"} · ${(updated.tech_tags || []).join("/") || "无标签"}`,
        "success",
      );
      render();
    } catch (error) {
      toast(
        `重新分类失败：${error.message}，岗位仍为分类待定，可稍后重试`,
        "error",
      );
    } finally {
      button.disabled = false;
      button.textContent = originalText;
      button.classList.remove("is-loading");
    }
  },
  "recompute-match": async (button) => {
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "评分中...";
    button.classList.add("is-loading");
    try {
      const updated = await api(
        `/api/jobs/${encodeURIComponent(button.dataset.id)}/match`,
        { method: "POST" },
      );
      toast(
        updated.match_reason || `规则匹配分已更新：${updated.match_score ?? "—"}`,
        "success",
      );
      void rerenderJobsView();
    } catch (error) {
      toast(error.message, "error");
      button.disabled = false;
      button.textContent = originalText;
      button.classList.remove("is-loading");
    }
  },
  "open-workspace": (button) => navigate("workspace", button.dataset.id),
  /* Sprint 1 T3: 技能缺口热力条点击 → 跳到最近一个含该技能的岗位工作台；
   * 无匹配岗位时回退到职位库并设置搜索关键词（职位页读取
   * state.filters 回填搜索框）。 */
  "goto-skill": async (button) => {
    const skill = String(button.dataset.skill || "").trim();
    if (!skill) return;
    let jobs = state.jobs;
    if (!Array.isArray(jobs) || jobs.length === 0) {
      try {
        jobs = await api("/api/jobs?limit=200");
      } catch {
        jobs = [];
      }
    }
    const skillLower = skill.toLowerCase();
    const match = (jobs || []).find((job) => {
      const profile = job && job.jd_profile;
      const skills = [
        ...(Array.isArray(job && job.profile_skills)
          ? job.profile_skills
          : []),
        ...(profile && Array.isArray(profile.must_have_skills)
          ? profile.must_have_skills
          : []),
        ...(Array.isArray(job && job.tech_tags) ? job.tech_tags : []),
      ];
      return skills.some((item) => {
        const s = String(item || "").toLowerCase();
        /* Dashboard gap labels can be longer than a bare skill keyword;
           accept substring matches either way (mirrors highlightSkillGap). */
        return s === skillLower || s.includes(skillLower) || skillLower.includes(s);
      });
    });
    if (match && match.job_id) {
      window.location.hash = `#/workspace/${encodeURIComponent(match.job_id)}?skill=${encodeURIComponent(skill)}`;
      return;
    }
    /* B3：筛选只认 URL（见 handleRoute 的 applyJobsQuery），关键字必须进
     * hash，不能只写 state.filters，否则路由应用查询时会被整份重置清掉。 */
    window.location.hash = `#/jobs?search=${encodeURIComponent(skill)}`;
    toast(`未找到要求「${skill}」的岗位，已在职位库带关键词搜索`, "info");
  },
  "open-job-detail": async (button) => {
    let job = (state.jobs || []).find(
      (item) => item.job_id === button.dataset.id,
    );
    try {
      job = await loadFullJob(button.dataset.id, job);
    } catch (error) {
      toast(error.message || "岗位不存在", "error");
      return;
    }
    if (job) openJobDetail(job);
  },
  "open-source-url": (button) => {
    const url = String(button.dataset.url || "").trim();
    if (!url) return;
    if (!isJdUrl(url)) {
      toast("链接不是有效的 http(s) 地址", "error");
      return;
    }
    window.open(url, "_blank", "noopener,noreferrer");
  },
  /* preanalyze 接线：详情抽屉「AI 预分析」。结果只落在抽屉的结果块里，
   * 不整页 render（保留用户未保存的表单输入）；重复点击走后端缓存。 */
  "job-preanalyze": async (button) => {
    const jobId = button.dataset.id;
    if (!jobId) return;
    const mount = button.closest("form")?.querySelector("[data-preanalyze-result]");
    button.disabled = true;
    if (mount) mount.innerHTML = '<div class="form-success" role="status">预分析中…（分类 + JD 画像）</div>';
    try {
      const data = await api(
        `/api/jobs/${encodeURIComponent(jobId)}/preanalyze`,
        { method: "POST" },
      );
      if (mount) mount.innerHTML = preanalyzeResultHtml(data);
      /* 分类结果落库后岗位卡徽章会变，静默刷新后台数据（不重渲染抽屉） */
      try {
        const list = await api("/api/jobs?view=summary&limit=500");
        state.jobs = Array.isArray(list) ? list : state.jobs;
      } catch {
        /* keep stale list */
      }
    } catch (error) {
      if (mount) {
        mount.innerHTML = `<div class="form-error" role="alert">${esc(
          error.message || "预分析失败",
        )}</div>`;
      } else {
        toast(error.message || "预分析失败", "error");
      }
    } finally {
      button.disabled = false;
    }
  },
  "bulk-move-status": async () => {    const selected = $$("[data-board-check]:checked").map(
      (input) => input.value,
    );
    const status = $("[data-board-bulk-status]").value;
    if (!selected.length || !status) {
      toast("请先选择岗位和目标状态", "error");
      return;
    }
    /* 收口到 kanban bulk-status（幂等 + 去重 + 行数上限），替换已废弃的
     * /api/jobs/bulk-status 旧端点。 */
    const body = await api("/api/kanban/bulk-status", {
      method: "POST",
      body: JSON.stringify({
        job_ids: selected,
        status,
        idempotency_key: `fe-bulk-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      }),
    });
    toast(
      `批量移动完成：${body.updated} / ${body.total} 条`,
      body.updated === body.total ? "success" : "error",
    );
    render();
  },
  "goto-selected-job": () => {
    const select = $("[data-wb-job-select]");
    if (select && select.value) navigate("workspace", select.value);
  },
  "back-workspace": () => navigate("workspace"),
  "toggle-raw-jd": () => {
    state.wbRawJdOpen = !state.wbRawJdOpen;
    render();
  },
  "open-command-panel": () => openCommandPanel(),
  "close-command-panel": () => closeCommandPanel(),
  "back-to-jobs": () => navigate("jobs"),
  "go-resumes": () => navigate("resume"),
  "go-jobs": () => navigate("jobs"),
  /* S5：「恢复默认设置」原来点一下就直接 POST，误触即丢 AI 连接配置与分类词表；
   * 而且用户会误以为 LLM 节点也一起被清空（后端只 update_settings(default_settings())，
   * 保留 local_ingest_token，从不碰 llm_nodes）。改成二次确认，正文列清会/不会
   * 重置的范围；确认按钮用 danger，取消是默认 ghost。 */
  "reset-settings": () => {
    showModal(
      "恢复默认设置",
      `<p>这会把以下设置还原为出厂默认：</p>
       <ul class="small muted">
         <li>AI 连接配置（服务商 / 模型 / API Key / Base URL）</li>
         <li>分类词表（岗位状态、职能、级别）</li>
         <li>评估默认开关、提醒与岗位表自动同步配置</li>
       </ul>
       <p class="small muted">不会重置：LLM 节点列表、本地摄入 Token。已导入的岗位、简历与投递记录也不受影响。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-danger" type="button" data-action="confirm-reset-settings">确认恢复</button>
       </div>`,
    );
  },
  "confirm-reset-settings": async () => {
    closeModal();
    await api("/api/settings/reset", { method: "POST" });
    /* 成功 toast 写明影响项，避免把「恢复默认」当成全部清空。 */
    toast(
      "已恢复默认：AI 连接配置与分类词表回到默认值（LLM 节点与本地摄入 Token 未改动）",
      "success",
    );
    render();
  },
  /* S1：简单模式「更多设置」行 → 切专家模式并滚到对应面板。render() 会整页
   * 重建，锚点用 pendingSettingsPanel 传递（见 scrollToPendingSettingsPanel）。 */
  "settings-more-open": async (button) => {
    const selector = SETTINGS_MORE_TARGETS[button.dataset.panel];
    if (typeof selector !== "string") return;
    writeSettingsMode("expert");
    pendingSettingsPanel = selector;
    await render();
  },
  /* S4：bento 降级条上的「重试」此前没有 handler（点了没反应）。只重取
   * /api/settings/status 并就地刷新头部状态行 + bento，失败则保留降级条。 */
  "retry-settings-status": async () => {
    let next;
    try {
      next = await api("/api/settings/status");
    } catch (error) {
      state.settingsStatus = {
        _degraded: true,
        _http_status: Number(error && error.status) || null,
      };
      updateSettingsBento($("#app-router-view"));
      toast("系统状态仍不可用，请稍后重试", "error");
      return;
    }
    state.settingsStatus =
      next && typeof next === "object" ? next : { _degraded: true };
    const statusLine = $("[data-settings-status-line]");
    if (statusLine) statusLine.innerHTML = settingsStatusLineHtml();
    updateSettingsBento($("#app-router-view"));
    toast("系统状态已更新", "success");
  },
  "copy-local-ingest-token": () => {
    const token = state.settings && state.settings.local_ingest_token;
    if (!token) {
      toast("本地摄入 Token 尚未生成", "error");
      return;
    }
    copyTextToClipboard(token, "本地摄入 Token 已复制");
  },
  "copy-capture-bookmarklet": () => {
    const token = state.settings && state.settings.local_ingest_token;
    const href = captureBookmarkletHref(
      state.captureBookmarkletSource || "",
      token,
    );
    if (!href) {
      toast("书签尚未就绪，请刷新后重试", "error");
      return;
    }
    copyTextToClipboard(href, "书签代码已复制；到书签管理器新建书签，把代码粘贴到网址栏");
  },
  "reset-local-ingest-token": async () => {
    const body = await api("/api/settings/local-ingest-token/reset", {
      method: "POST",
    });
    if (state.settings) {
      state.settings.local_ingest_token = body.local_ingest_token;
    }
    const node = $("[data-local-ingest-token]");
    if (node) node.textContent = body.local_ingest_token;
    syncCaptureBookmarklet();
    toast("本地摄入 Token 已重置；油猴脚本会在下次捕获时自动刷新，书签备选需重新拖入", "success");
  },
  /* Sprint 5 T2: LLM 节点管理（新增 / 编辑 / 测试 / 激活 / 删除）。 */
  "llm-node-add": () => {
    showModal("新增 LLM 节点", llmNodeFormHtml(null));
  },
  /* Base URL 自动识别服务商 + 拉取模型列表（POST /api/llm/models）。
   * 编辑态可复用后端已存 Key；Ollama 本地服务无需 Key。 */
  "llm-fetch-models": async (button) => {
    const form = button.closest("form");
    if (!form) return;
    const data = Object.fromEntries(new FormData(form).entries());
    const nodeId = String(data.node_id || "").trim();
    const providerSelect = form.querySelector('select[name="node_provider"]');
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "获取中...";
    try {
      const body = await api("/api/llm/models", {
        method: "POST",
        body: JSON.stringify({
          node_id: nodeId || null,
          provider: String(data.node_provider || "").trim() || null,
          base_url: String(data.node_base_url || "").trim() || null,
          api_key: String(data.node_api_key || "").trim() || null,
        }),
      });
      const models = Array.isArray(body.models) ? body.models : [];
      const list = form.querySelector("[data-llm-model-list]");
      if (list) {
        list.innerHTML = models
          .map((model) => `<option value="${esc(model)}"></option>`)
          .join("");
      }
      const input = form.querySelector("[data-llm-model-input]");
      const picked = String((input && input.value) || "").trim();
      if (input && !picked && models.length) {
        input.value = models[0];
      }
      /* 原生 datalist 只在「聚焦 + 输入过滤」时才可见，按钮点完看不到
       * 结果等于没用；这里同时渲染一份可点的模型清单，点一下即回填。 */
      const picker = form.querySelector("[data-llm-model-picker]");
      if (picker) {
        const active = String((input && input.value) || "").trim();
        picker.hidden = models.length === 0;
        picker.innerHTML = models
          .map(
            (model) =>
              `<button type="button" class="llm-model-chip${model === active ? " is-active" : ""}" data-action="llm-pick-model" data-model="${esc(model)}" title="${esc(model)}">${esc(model)}</button>`,
          )
          .join("");
      }
      if (providerSelect && body.provider) {
        providerSelect.value = body.provider;
      }
      toast(
        models.length ? `已获取 ${models.length} 个模型` : "服务未返回模型",
        models.length ? "success" : "error",
      );
    } catch (error) {
      toast(error.message || "获取模型失败", "error");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  },
  /* 点击「获取模型」列出的模型 → 回填模型名输入框并标记选中项。 */
  "llm-pick-model": (button) => {
    const form = button.closest("form");
    if (!form) return;
    const input = form.querySelector("[data-llm-model-input]");
    if (input) input.value = button.dataset.model || "";
    form.querySelectorAll(".llm-model-chip").forEach((chip) => {
      chip.classList.toggle("is-active", chip === button);
    });
  },
  /* 新手体验：设置页简单/专家模式切换（无节点时强制简单，见 renderSettingsView）。 */
  "settings-mode-simple": () => {
    writeSettingsMode("simple");
    render();
  },
  "settings-mode-expert": () => {
    writeSettingsMode("expert");
    render();
  },
  /* 角色绑定一键预设（unified/hybrid/local）。后端条件不满足时返回
   * {status:"skipped", message}，如实透出给用户。 */
  "role-preset": async (button) => {
    const preset = button.dataset.preset;
    if (!preset) return;
    button.disabled = true;
    try {
      const body = await api("/api/settings/role-bindings/presets", {
        method: "POST",
        body: JSON.stringify({ preset }),
      });
      if (body.status === "skipped") {
        toast(body.message || "该预设当前不可用", "info");
      } else {
        toast("预设已应用，下一条任务即生效", "success");
      }
      render();
    } finally {
      button.disabled = false;
    }
  },
  "llm-node-edit": (button) => {
    const node = (state.llmNodes || []).find(
      (item) => item.node_id === button.dataset.id,
    );
    if (!node) {
      toast("节点不存在或已删除", "error");
      return;
    }
    showModal(`编辑节点「${node.name || "未命名"}」`, llmNodeFormHtml(node));
  },
  "llm-node-test": async (button) => {
    const nodeId = button.dataset.id;
    if (!nodeId) return;
    const card = button.closest("[data-llm-node-card]");
    const resultNode = card && card.querySelector("[data-llm-node-test-result]");
    const originalText = button.textContent;
    if (resultNode) {
      resultNode.innerHTML =
        '<div class="form-success" role="status">正在测试连通性…</div>';
    }
    button.disabled = true;
    button.textContent = "测试中...";
    button.classList.add("is-loading");
    try {
      const result = await api(
        `/api/llm/nodes/${encodeURIComponent(nodeId)}/test`,
        { method: "POST" },
      );
      state.llmNodeTests = { ...(state.llmNodeTests || {}), [nodeId]: result };
      if (resultNode) resultNode.innerHTML = nodeTestResultHtml(result);
      updateSettingsBento($("#app-router-view"));
      toast(
        result.ok ? "节点连通正常" : "节点测试失败，请检查配置",
        result.ok ? "success" : "error",
      );
    } catch (error) {
      if (resultNode) {
        resultNode.innerHTML = `<div class="form-error" role="alert">${esc(error.message)}</div>`;
      }
      toast(error.message, "error");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
      button.classList.remove("is-loading");
    }
  },
  "llm-node-activate": async (button) => {
    const nodeId = button.dataset.id;
    if (!nodeId) return;
    await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}/activate`, {
      method: "POST",
    });
    toast("已切换为当前生效节点", "success");
    render();
  },
  /* 逐个探测全部节点并持久化结果：节点卡健康徽标的数据源。串行走
   * test-all 端点（每节点 10s 上限），期间禁用按钮防重复触发。 */
  "llm-nodes-test-all": async (button) => {
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "探测中...";
    try {
      const body = await api("/api/llm/nodes/test-all", { method: "POST" });
      const results = body.results || [];
      state.llmNodes = (state.llmNodes || []).map((node) => {
        const hit = results.find((r) => r.node_id === node.node_id);
        if (!hit) return node;
        return {
          ...node,
          last_test_status: hit.status,
          last_test_latency_ms: hit.latency_ms,
          last_test_at: Date.now() / 1000,
        };
      });
      render();
      const okCount = results.filter((r) => r.ok).length;
      toast(
        `探测完成：${okCount}/${results.length} 个节点连通`,
        okCount ? "success" : "error",
      );
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  },
  "llm-node-delete": (button) => {
    const node = (state.llmNodes || []).find(
      (item) => item.node_id === button.dataset.id,
    );
    const name = node && node.name ? node.name : "该节点";
    showModal(
      "删除 LLM 节点",
      `<p>确定删除「${esc(name)}」？删除后该节点配置将不可恢复。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-danger" type="button" data-action="confirm-delete-llm-node" data-id="${esc(button.dataset.id)}">确认删除</button>
       </div>`,
    );
  },
  "confirm-delete-llm-node": async (button) => {
    const nodeId = button.dataset.id;
    if (!nodeId) return;
    closeModal();
    await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}`, {
      method: "DELETE",
    });
    toast("节点已删除", "success");
    render();
  },
  /* Sprint 5 T4: 自动化规则（新增 Modal / 删除；开关走 change 委托）。 */
  "automation-rule-add": () => {
    showModal("新增自动化规则", ruleFormHtml());
  },
  "automation-rule-delete": async (button) => {
    const ruleId = button.dataset.id;
    if (!ruleId) return;
    await api(`/api/automation/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
    });
    toast("规则已删除", "success");
    render();
  },
  "analyze-jd": async (button) => {
    try {
      const result = await analyzeActiveJd({ button });
      if (result && result.started === false) {
        if (result.reason === "pending" || result.reason === "in-flight") {
          toast("JD 分析正在进行中，请稍候", "info");
        } else if (result.reason === "complete") {
          toast("JD 分析已完成，无需重复解析", "info");
        }
        return;
      }
      toast("已开始解析 JD", "success");
  } catch (error) {
    if (isApiKeyUnconfigured(error)) {
        renderApiKeyGuide($("#app-router-view"));
      } else {
        toast(error.message || "JD 解析失败", "error");
      }
    }
  },
  /* P1（2026-12-06）：format.js 的失败提示里一直有 data-action="retry-gap-stage"，
   * 但 actions 分发表没有对应处理器，点击完全无反应。这里接到与 analyze-jd
   * 同一条分析重跑路径；成功/失败/在途的区分交给 split-canvas 判定，
   * 进行中重复点击只提示、不再发请求。 */
  "retry-gap-stage": async (button) => {
    try {
      const result = await retryWorkbenchAnalysis(undefined, { button });
      if (result && result.started === false) {
        if (result.reason === "pending" || result.reason === "in-flight") {
          toast("分析正在进行中，请稍候", "info");
        } else if (result.reason === "complete") {
          toast("分析已完成，无需重试", "info");
        } else {
          toast("请先打开岗位工作台再重试", "info");
        }
        return;
      }
      toast("已重新开始差距分析", "success");
    } catch (error) {
      if (isApiKeyUnconfigured(error)) {
        renderApiKeyGuide($("#app-router-view"));
      } else {
        toast(error.message || "重试差距分析失败", "error");
      }
    }
  },
  "run-alignment": () => {
    const form = $("[data-form='split-align']");
    if (!form) {
      toast("请先在右侧「优化设置」中配置主简历", "error");
      return;
    }
    /* #79: 未选主简历时原生 required 校验会静默拦截 requestSubmit——
     * 主 CTA 看起来完全无反应。这里预检并给出 toast + 面板高亮。 */
    const select = form.querySelector("[name='master_resume_id']");
    if (select && !select.value) {
      flagMissingMasterResume(form, select);
      return;
    }
    if (typeof form.requestSubmit === "function") {
      form.requestSubmit();
    } else {
      form.dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    }
  },
  "open-optimizer": (button) => navigate("workspace", button.dataset.id),
  /* Phase E: 看板卡片单岗对齐。idle/failed/零 diff succeeded 由卡片按钮触发，
   * 使用最近创建的主简历 + medium 粒度，与工作台默认一致。
   *
   * J4（审计 2026-10-22）：这一步原来点下去就直接 POST —— 一次真实的 LLM 调用
   * （1–3 分钟、按次计费）就这么花掉了，而「开始对齐」恰恰是新手在卡片上最
   * 容易点到的那个按钮，用的还是系统替他挑的「最近一份简历」。所以拆成两步：
   * 先弹确认，写清「用哪份简历 / 什么粒度 / 大概多久 / 会花一次模型调用」；
   * 用户点「开始对齐」才真正排队，点「取消」只关弹窗、不发任何请求。
   * 「取消」刻意排在动作区第一个：showModal 的 focusInitial 聚焦第一个可
   * 聚焦元素，回车/空格不会顺手把钱花掉。
   * 这是额度与信任问题，不是样式问题：误触必须零成本。 */
  "align-job": async (button) => {
    const jobId = button && button.dataset.id;
    if (!jobId) return;
    const resumes = await api("/api/master-resumes?limit=1");
    const resume = (resumes && resumes[0]) || null;
    if (!resume) {
      toast("请先创建一份主简历，再开始对齐", "error");
      return;
    }
    const resumeId = resume.resume_id || resume.id;
    const resumeTitle = esc(resume.title || "主简历");
    const resumeVersion = resume.current_version == null ? "—" : esc(resume.current_version);
    showModal(
      "确认开始对齐",
      `<p>将用「<b>${resumeTitle}</b>」（v${resumeVersion}）对这个岗位运行一次对齐：</p>
       <ul class="small muted">
         <li>粒度：重构（medium）——在事实范围内调整措辞与结构</li>
         <li>预计耗时：1–3 分钟（后台排队，完成后回到职位库刷新即可）</li>
         <li>成本：会消耗一次模型调用</li>
       </ul>
       <p class="small muted">想换另一份简历，请到工作台右侧「优化设置」里选择后再运行。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-primary" type="button" data-action="confirm-align-job" data-id="${esc(jobId)}" data-resume-id="${esc(resumeId)}">开始对齐</button>
       </div>`,
    );
  },
  /* J4 第二步：确认后才真正排队。先关弹窗再发请求 —— 按钮节点随弹窗销毁，
   * 天然挡住连点（连点会花两次钱）。 */
  "confirm-align-job": async (button) => {
    const jobId = button && button.dataset.id;
    const resumeId = button && button.dataset.resumeId;
    if (!jobId || !resumeId) return;
    closeModal();
    try {
      await api(`/api/jobs/${encodeURIComponent(jobId)}/workbench`, {
        method: "POST",
        body: JSON.stringify({
          master_resume_id: resumeId,
          granularity: "medium",
        }),
      });
      toast("已排队对齐，完成后可刷新查看", "success");
    } catch (error) {
      toast(error.message || "对齐排队失败", "error");
    } finally {
      setTimeout(() => {
        void rerenderJobsView();
      }, 1200);
    }
  },
  /* #17: live 工作台「对比视图」——复用 buildLiveCompareHtml 的文档润色
   * 内联建议流，只读弹窗展示，不动卡片的逐条采纳交互。 */
  "toggle-live-compare": async () => {
    const session = activeSessionForExport();
    if (!session) {
      toast("暂无对齐会话，请先运行一次对齐", "error");
      return;
    }
    const alignment = session.alignment || {};
    if (!(alignment.diffs || []).length) {
      toast("暂无修改项可对比", "info");
      return;
    }
    let originalContent = "";
    const resumeId =
      (session.resume && session.resume.selected_resume_id) || null;
    if (resumeId) {
      try {
        const resume = await api(
          `/api/master-resumes/${encodeURIComponent(resumeId)}`,
        );
        originalContent = resume.content || "";
      } catch {
        originalContent = "";
      }
    }
    showModal(
      "对比视图 · 原版 vs 优化版",
      `${buildLiveCompareHtml(session, originalContent)}<div class="actions"><button class="btn btn-secondary btn-sm" type="button" data-action="close-modal">关闭</button></div>`,
    );
    const modal = $(".modal-backdrop .modal");
    if (modal) modal.classList.add("modal--wide");
  },
  /* F4: 简历诊断结果 → 用这份简历去对齐。跳到最近一个岗位的工作台并带上
   * ?resume= 深链参数（split-canvas 会预选该主简历）；岗位库为空时跳到
   * #/workspace?resume=<id>，工作台空态让用户先建/选岗位。 */
  "diagnosis-to-align": async (button) => {
    const resumeId = button.dataset.id;
    if (!resumeId) {
      toast("缺少简历信息，请重试诊断", "error");
      return;
    }
    let target = "";
    try {
      const jobs = await api("/api/jobs?limit=1");
      if (Array.isArray(jobs) && jobs.length) target = jobs[0].job_id;
    } catch {
      /* fall through to the job-less route */
    }
    window.location.hash = target
      ? `#/workspace/${encodeURIComponent(target)}?resume=${encodeURIComponent(resumeId)}`
      : `#/workspace?resume=${encodeURIComponent(resumeId)}`;
  },
  "accept-bullet": async (button) => {
    const jobId = button.dataset.id;
    const diffId = button.dataset.diffId;
    /* T2: 采纳前记录当前 Live Sheet 草稿，便于采纳成功后做增量 patch。 */
    const prevDraft = getLiveSheetDraft();
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    const resumeId = job.workbench_resume_id;
    if (!resumeId) {
      toast("请先运行一次对齐以固定主简历", "error");
      return;
    }
    const diffs = job.diffs || [];
    let diff = diffs.find((item) => item.diff_id === diffId);
    if (!diff) {
      toast("该条建议不在当前对齐结果中", "error");
      return;
    }
    /* 黄金核心 1：原地编辑采纳——若卡片处于编辑态且用户改写了建议文本，
     * 采纳时使用编辑后的文本而非 AI 原稿（补全量化数字等就地落稿）。 */
    const diffCardNode = $(
      `[data-diff-id="${CSS.escape(diffId)}"]`,
      $("#app-router-view"),
    );
    const bulletEditor = diffCardNode
      ? diffCardNode.querySelector("[data-bullet-editor]")
      : null;
    const editedText = bulletEditor ? bulletEditor.value.trim() : "";
    if (bulletEditor && !editedText) {
      toast("编辑后的建议文本不能为空", "error");
      return;
    }
    if (editedText && editedText !== diff.proposed) {
      diff = { ...diff, proposed: editedText };
    }
    /* U7: 每条采纳都在当前工作草稿上增量合并，不再从原始简历重建，
     * 连续采纳多条时前一条不会丢失。 */
    const currentAccepted = new Set(
      (state.wbAcceptedBullets || {})[jobId] || [],
    );
    if (currentAccepted.has(diffId)) {
      toast("该条已采纳过", "info");
      return;
    }
    const resume = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`);
    const base =
      (state.wbWorkingDraft && state.wbWorkingDraft.jobId === jobId
        ? state.wbWorkingDraft.draft
        : null) ||
      job.final_draft ||
      resume.content ||
      "";
    const draft = applyDiffToDraft(base, diff);
    state.wbWorkingDraft = { jobId, draft };
    const acceptedIds = [...currentAccepted, diffId];
    state.wbAcceptedBullets = {
      ...state.wbAcceptedBullets,
      [jobId]: acceptedIds,
    };
    await api(`/api/jobs/${encodeURIComponent(jobId)}/final-draft`, {
      method: "POST",
      body: JSON.stringify({ draft, accepted_diff_ids: acceptedIds }),
    });
    /* T2: 采纳成功后先做 Live Sheet 毫秒级增量更新（liveSheetPatch 只 patch
     * 变化行 + 高亮新增行），不等整画布刷新；整画布刷新后再同步一次，让
     * 高亮在新 DOM 上保留（patch 幂等，纯行级 diff，成本可忽略）。 */
    await syncLiveSheetDraft(draft, prevDraft);
    toast("已采纳该条优化", "success");
    await refreshOptimizerFromJob(jobId);
    await syncLiveSheetDraft(draft, prevDraft);
  },
  "reject-bullet": async (button) => {
    const jobId = button.dataset.id;
    const diffId = button.dataset.diffId;
    if (!jobId || !diffId) return;
    const app = $("#app-router-view");
    const card = $(`[data-diff-id="${CSS.escape(diffId)}"]`, app);
    /* B8-F：跳过必须落库，刷新/重进工作台后才不会复活。成功前不改卡片，
     * 失败时保留全部操作入口；成功后交给工作台按 job.rejected_diff_ids 重绘。 */
    button.disabled = true;
    let result;
    try {
      result = await api(
        `/api/jobs/${encodeURIComponent(jobId)}/workbench/reject`,
        {
          method: "POST",
          body: JSON.stringify({ diff_ids: [diffId] }),
        },
      );
    } catch (error) {
      button.disabled = false;
      toast(error.message, "error");
      return;
    }
    const rejected = Array.isArray(result && result.rejected_diff_ids)
      ? result.rejected_diff_ids
      : [];
    if (!rejected.includes(diffId)) {
      /* 未知 id 被后端忽略（不在当前 diffs 中）：不要假装已跳过。 */
      button.disabled = false;
      toast("该条建议不在当前对齐结果中", "error");
      return;
    }
    if (card) {
      card.classList.add("is-rejected");
      const actions = card.querySelector("[data-diff-actions]");
      if (actions) actions.hidden = true;
    }
    toast("已跳过该条建议", "info");
    try {
      await refreshOptimizerFromJob(jobId);
    } catch {
      /* 重绘失败不影响已落库的跳过态，下次进入工作台会恢复。 */
    }
  },
  "polish-bullet": async (button) => {
    const jobId = button.dataset.id;
    const diffId = button.dataset.diffId;
    const instruction = button.dataset.instruction || "quantified";
    button.disabled = true;
    button.textContent = "润色中...";
    try {
      const rewritten = await api(
        `/api/jobs/${encodeURIComponent(jobId)}/workbench/rewrite`,
        {
          method: "POST",
          body: JSON.stringify({ diff_id: diffId, instruction }),
        },
      );
      await refreshOptimizerFromJob(jobId);
      toast("该条已重新润色", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      button.disabled = false;
      button.textContent = "AI 润色";
    }
  },
  "toggle-bullet-edit": (button) => {
    const diffId = button.dataset.diffId;
    const card = button.closest("[data-diff-id]");
    if (!card) return;
    const proposedNode = card.querySelector("[data-diff-proposed]");
    if (!proposedNode) return;
    const isEditing = card.classList.contains("is-editing");
    if (isEditing) {
      /* 退出编辑：还原高亮 HTML，移除编辑器。 */
      const savedHtml = card.dataset.originalProposedHtml || "";
      proposedNode.innerHTML = savedHtml;
      card.classList.remove("is-editing");
      button.innerHTML = `${icon("pencil", 16)} 编辑`;
      return;
    }
    /* 进入编辑：保存高亮 HTML，替换为可编辑 textarea（纯文本）。 */
    card.dataset.originalProposedHtml = proposedNode.innerHTML;
    const plainText = proposedNode.textContent || "";
    const textarea = document.createElement("textarea");
    textarea.className = "bullet-editor";
    textarea.dataset.bulletEditor = "";
    textarea.rows = 3;
    textarea.value = plainText;
    proposedNode.replaceChildren(textarea);
    card.classList.add("is-editing");
    button.textContent = "完成编辑";
    textarea.focus();
  },
  "apply-accepted-bullets": async (button) => {
    const jobId = button.dataset.id;
    /* T2: 应用采纳前记录当前 Live Sheet 草稿。 */
    const prevDraft = getLiveSheetDraft();
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    const resumeId = job.workbench_resume_id;
    const diffs = job.diffs || [];
    if (!resumeId || !diffs.length) {
      toast("没有可应用的对齐结果", "error");
      return;
    }
    /* U7: 只应用被采纳（accepted）的 diff 集合，而非全量 diff。 */
    const acceptedIds = state.wbAcceptedBullets[jobId] || [];
    if (!acceptedIds.length) {
      toast("还没有已采纳的建议，先逐条点「采纳」", "error");
      return;
    }
    const resume = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`);
    const base =
      (state.wbWorkingDraft && state.wbWorkingDraft.jobId === jobId
        ? state.wbWorkingDraft.draft
        : null) ||
      job.final_draft ||
      resume.content ||
      "";
    const draft = applyAcceptedDiffsToDraft(base, diffs, acceptedIds);
    state.wbWorkingDraft = { jobId, draft };
    await api(`/api/jobs/${encodeURIComponent(jobId)}/final-draft`, {
      method: "POST",
      body: JSON.stringify({ draft, accepted_diff_ids: acceptedIds }),
    });
    /* T2: 同 accept-bullet——先毫秒级增量 patch Live Sheet，再整画布刷新后
     * 重放高亮。 */
    await syncLiveSheetDraft(draft, prevDraft);
    toast("已应用已采纳建议", "success");
    await refreshOptimizerFromJob(jobId);
    await syncLiveSheetDraft(draft, prevDraft);
  },
  "copy-align-markdown": () => copyAlignMarkdown(
    state.route.jobId,
    activeSessionForExport(),
  ),
  "export-align-markdown": () => exportFinalDraft("markdown"),
  "export-align-pdf": () => printTarget("workbench"),
  "export-align-json": () => exportFinalDraft("json"),
  "export-jobs-csv": () => {
    if (!state.jobs.length) {
      toast("职位库为空，暂无可导出的岗位", "error");
      return;
    }
    download("resualign-jobs.csv", jobsToCsv(state.jobs), "text/csv;charset=utf-8");
    toast(`已导出 ${state.jobs.length} 条岗位`, "success");
  },
  "export-jobs-backup": async () => {
    const jobs = await api("/api/jobs?limit=500");
    if (!jobs.length) {
      toast("职位库为空，暂无可备份的岗位", "error");
      return;
    }
    download(
      `resualign-jobs-backup-${new Date().toISOString().slice(0, 10)}.json`,
      JSON.stringify(buildJobsBackup(jobs), null, 2),
      "application/json",
    );
    toast(`已备份 ${jobs.length} 条岗位`, "success");
  },
  "show-backup-guide": () => {
    showModal(
      "整库备份与还原",
      /* Phase 3：.pre 基础规则本就 white-space: pre-wrap，内联是冗余 */
      `<pre class="pre small">${esc(backupRestoreGuide())}</pre>`,
    );
  },
  /* 维护卡「重建推荐索引」：复用现有 /api/jobs/embeddings/rebuild（只重算
   * 向量索引，不删岗位/简历）；未启用时如实提示，不假装成功。 */
  "rebuild-embeddings": async (button) => {
    if (button) button.disabled = true;
    try {
      const body = await api("/api/jobs/embeddings/rebuild", { method: "POST" });
      if (body && body.enabled === false) {
        toast("推荐索引未启用：请先在节点设置中配置嵌入模型", "info");
      } else if (body && body.started === false) {
        toast("推荐索引正在重建中，请稍后查看", "info");
      } else {
        toast("已开始重建推荐索引", "success");
      }
    } catch (error) {
      toast(error.message || "重建推荐索引失败", "error");
    } finally {
      if (button) button.disabled = false;
    }
  },
  "export-batch-csv": () => {
    if (!state.batchAlign) {
      toast("暂无批量对比结果", "error");
      return;
    }
    download(
      "resualign-batch-compare.csv",
      batchRowsToCsv(state.batchAlign),
      "text/csv;charset=utf-8",
    );
    toast("对比 CSV 已导出", "success");
  },
  "show-last-batch": () => {
    if (!state.batchAlign) {
      toast("当前会话暂无历史批次", "error");
      return;
    }
    renderBatchResults(state.batchAlign);
    openBatchPanel();
    toast("已恢复最近一次批次结果", "success");
  },
  /* 一键分析全部待处理岗位（idle/failed/卡死的 queued），后端 selector=pending 选岗。
   * 主简历/粒度复用批量面板当前选择，主简历未选时后端回退到最近更新的主简历。
   *
   * J5（审计 2026-10-22）：原来点一下就直接排队 —— 用户看到「已排队 N 个」
   * 时钱已经花出去了，而 N 可能接近全库（当前 296 个）。先讲清「多少个 /
   * 每个多久 / 几次模型调用 / 怎么停」，确认后才 POST。
   * 注意：真正的 POST 放在紧随其后的 confirm-batch-align-pending 里 ——
   * phase-e.test.mjs 从本键起切片断言 /api/batch-align 与 selector=pending，
   * 两者必须保持「确认键在前面、POST 键在后面」这个源码顺序。 */
  "batch-align-pending": async () => {
    const pending = estimateBatchAlignPending();
    if (!pending) {
      toast("没有待对齐的岗位", "info");
      return;
    }
    showModal(
      "确认批量对齐",
      `<p>将排队 <b>${pending}</b> 个岗位（按当前列表估算）。</p>
       <ul class="small muted">
         <li>每个岗位约 1–3 分钟，排队后由工作线程逐个执行</li>
         <li>消耗 <b>${pending}</b> 次模型调用（每岗一次对齐）</li>
         <li>排队后可在批量面板里点「取消排队」，停掉还没开始的任务</li>
       </ul>
       <p class="small muted">实际数量以后端扫描全库为准：当前筛选可能让估算偏低；卡在「排队中」的残留任务不计入。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-primary" type="button" data-action="confirm-batch-align-pending">开始排队</button>
       </div>`,
    );
  },
  /* J5 第二步（批量对齐）：确认后才真正 POST。先关弹窗 —— 确认按钮节点随
   * 弹窗销毁，天然挡住连点；batchAlignSubmitting 再兜住「弹窗关掉、POST 还
   * 在路上时又点一次工具栏」的窗口（那会排两批、花两遍钱）。 */
  "confirm-batch-align-pending": async () => {
    closeModal();
    if (batchAlignSubmitting) return;
    batchAlignSubmitting = true;
    try {
      const form = $('[data-form="batch-align"]');
      const data = form
        ? Object.fromEntries(new FormData(form).entries())
        : {};
      const result = await api("/api/batch-align", {
        method: "POST",
        body: JSON.stringify({
          selector: "pending",
          master_resume_id: data.master_resume_id || "",
          job_ids: [],
          granularity: data.granularity || "fine",
          prompt_focus: "balanced",
          custom_prompt: data.custom_prompt || null,
        }),
      });
      state.batchAlign = result;
      openBatchPanel();
      const cancel = $("[data-batch-cancel]");
      if (cancel) cancel.hidden = false;
      renderBatchResults(result);
      startBatchPolling(result.batch_id);
      toast(`已排队 ${result.queued} 个待处理岗位`, "success");
    } catch (error) {
      toast(error.message || "批量对齐排队失败", "error");
    } finally {
      batchAlignSubmitting = false;
    }
  },
  "open-login": () => openLoginModal(),
  /* 认证模式登出：先尽力吊销服务端 token（失败也清本地，避免卡在「看似
   * 已登录」的状态），再重新探测当前部署是否匿名开放，最后重绘当前路由。
   * 认证模式会落「未登录」错误态并弹登录框；个人模式则照常加载。 */
  logout: async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      /* 吊销失败不回滚本地登出。 */
    }
    state.token = "";
    currentUser = null;
    localStorage.removeItem("resualign_token");
    try {
      await api("/api/auth/me");
      state.personal = true;
    } catch {
      state.personal = false;
    }
    toast("已退出登录", "success");
    syncAuthControls();
    await render();
  },
  "toggle-theme": () => toggleTheme(),
  "set-theme-mode": (button) => {
    const mode = button && button.dataset ? button.dataset.themeMode : "";
    if (mode !== "light" && mode !== "dark" && mode !== "system") return;
    setThemeMode(mode);
    render();
  },
  /* 网申结构化档案：生成 / 编辑（简历中心档案页侧栏卡）。 */
  "profile-extract": async (button) => {
    const resumeId = button.dataset.id;
    button.disabled = true;
    button.textContent = "抽取中...";
    try {
      await api(`/api/master-resumes/${encodeURIComponent(resumeId)}/profile/extract`, {
        method: "POST",
      });
      toast("档案已生成", "success");
      render();
    } finally {
      button.disabled = false;
    }
  },
  "profile-edit": (button) => {
    const resumeId = button.dataset.id;
    const resume = (state.resumes || []).find((r) => r.resume_id === resumeId);
    const profile = resume && resume.profile;
    showModal("编辑网申档案", profileEditFormHtml(resumeId, profile));
  },
  /* Ctrl+K 快速评估：规则打分渲染在 palette preview 区（command-panel.js）。 */
  "quick-eval": () => runQuickEval(),
  /* 评估结果 CTA：入库（JD 已在评估时查过重）+ 用评估所选主简历直接排队对齐。 */
  "quick-eval-adopt": async () => {
    const quick = state.quickEval;
    if (!quick || !quick.jd_text) {
      toast("请先运行快速评估", "error");
      return;
    }
    const title =
      quick.jd_text.split("\n").map((l) => l.trim()).find(Boolean) ||
      "快速录入岗位";
    let job;
    try {
      job = await api("/api/jobs", {
        method: "POST",
        body: JSON.stringify({
          title: title.slice(0, 80),
          jd_text: quick.jd_text,
          source_type: "paste",
        }),
      });
    } catch (error) {
      if (String(error.message).includes("Duplicate")) {
        toast("该岗位已在库中，去职位库查看", "info");
        closeCommandPanel();
        return;
      }
      throw error;
    }
    const jobId = job.job_id;
    if (quick.master_resume_id) {
      try {
        await api(`/api/jobs/${encodeURIComponent(jobId)}/workbench`, {
          method: "POST",
          body: JSON.stringify({ master_resume_id: quick.master_resume_id }),
        });
        toast("已入库并排队对齐", "success");
      } catch {
        toast("已入库；对齐排队失败，可在工作台手动运行", "info");
      }
    } else {
      toast("已入库（未选主简历，可在工作台补选后对齐）", "info");
    }
    state.quickEval = null;
    closeCommandPanel();
    navigate("workspace", jobId);
  },
  /* 失败横幅的节点状态条：点「换节点重试」展开——逐个探测全部节点，
   * 通过的节点给「用此节点重试」按钮（active 节点除外）。 */
  "show-node-picker": async (button) => {
    const mount = $("[data-wb-node-picker]");
    if (!mount) return;
    button.disabled = true;
    mount.innerHTML =
      '<div class="align-error-banner align-notice-banner" role="status">正在探测各节点连通性…</div>';
    try {
      const body = await api("/api/llm/nodes/test-all", { method: "POST" });
      const results = body.results || [];
      if (!results.length) {
        mount.innerHTML =
          '<div class="align-error-banner align-notice-banner" role="status">尚无已配置节点，请先到设置页添加。</div>';
        return;
      }
      const rows = results
        .map((node) => {
          const health = node.ok
            ? '<span class="badge badge-green">连通正常</span>'
            : `<span class="badge badge-red" title="${esc(node.message || "")}">异常</span>`;
          const switchable =
            node.ok && !node.is_active
              ? `<button class="btn btn-outline btn-sm" type="button" data-action="rerun-with-node" data-node-id="${esc(node.node_id)}">用此节点重试</button>`
              : "";
          return `<div class="row row--tight"><strong>${esc(node.name)}</strong>${health}<span class="small muted">${esc(node.model || "")}</span>${switchable}</div>`;
        })
        .join("");
      mount.innerHTML = `<div class="align-error-banner align-notice-banner" role="status"><strong>节点状态</strong>${rows}</div>`;
    } finally {
      button.disabled = false;
    }
  },
  "set-wb-tab": (button) => setWbMobilePane(button.dataset.wbTab),
  "set-wb-tab-v3": (button) => setWbAuxPane(button.dataset.wbTabV3),
  "set-wb-view-mode": (button) => setWbViewMode(button.dataset.wbViewMode),
  "cancel-workbench": () => cancelActiveAlignment(),
  /* 失败横幅「换节点重试」：activate 目标节点（热切换）后立即重跑当前
   * 岗位对齐。节点健康来自 test-all 的持久化结果，按钮只在探测通过的
   * 非 active 节点上渲染。 */
  "rerun-with-node": async (button) => {
    const nodeId = button.dataset.nodeId;
    if (!nodeId) return;
    button.disabled = true;
    button.textContent = "切换中...";
    try {
      await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}/activate`, {
        method: "POST",
      });
      toast("已切换节点，正在重新排队对齐…", "success");
      const form = $('[data-form="split-align"]') || $('[data-form="wb-run"]');
      if (!form) {
        toast("当前工作台无法重新运行", "error");
        return;
      }
      form.dispatchEvent(new Event("submit", { cancelable: true }));
    } finally {
      button.disabled = false;
      button.textContent = "用此节点重试";
    }
  },
  "retry-workbench": () => {
    const form = $('[data-form="split-align"]') || $('[data-form="wb-run"]');
    if (form) form.dispatchEvent(new Event("submit", { cancelable: true }));
  },
  /* F1: Eval 折叠块里的「重新运行（开启评估）」——先勾选 per-run 开关再提交。 */
  "retry-workbench-eval": () => {
    const form = $('[data-form="split-align"]') || $('[data-form="wb-run"]');
    if (!form) {
      toast("当前工作台无法重新运行", "error");
      return;
    }
    const check = form.querySelector('[name="run_eval"]');
    if (check) check.checked = true;
    form.dispatchEvent(new Event("submit", { cancelable: true }));
  },
  "cancel-align-job": () => cancelActiveAlignment(),
  "export-final-draft": () => exportFinalDraft("pdf"),
  "show-draft-versions": () => toggleDraftVersions(),
  "draft-version-diff": (button) =>
    showDraftDiff(Number(button.dataset.version), Number(button.dataset.against)),
  "draft-version-rollback": (button) =>
    rollbackDraftVersion(Number(button.dataset.version)),
  "open-snapshot": (button) => {
    const snapshot = findApplicationSnapshot(button.dataset.id);
    if (!snapshot) {
      toast("投递快照不存在", "error");
      return;
    }
    const entry =
      (snapshot.job_id && findApplicationEntry(snapshot.job_id)) || {};
    showModal(
      `投递快照 · 第 ${snapshot.version_index} 版`,
      snapshotDrawerHtml(snapshot, entry),
      { className: "modal--drawer", closeBtn: true },
    );
  },
  "export-snapshot-md": (button) => {
    const snapshot = findApplicationSnapshot(button.dataset.id);
    if (!snapshot) return;
    download(
      `resualign-snapshot-v${snapshot.version_index}.md`,
      snapshot.final_draft || "",
      "text/markdown;charset=utf-8",
    );
  },
  "export-snapshot-pdf": (button) => {
    const snapshot = findApplicationSnapshot(button.dataset.id);
    if (snapshot) printTarget("snapshot", snapshot);
  },
  "view-legacy-draft": (button) => {
    const entry = findApplicationEntry(button.dataset.id);
    if (!entry || !entry.legacyDraft) {
      toast("当前岗位没有定稿", "error");
      return;
    }
    showModal(
      "早期投递版本（未生成不可篡改快照）",
      snapshotDrawerHtml(null, entry),
      { className: "modal--drawer", closeBtn: true },
    );
  },
  "export-legacy-draft-md": (button) => {
    const entry = findApplicationEntry(button.dataset.id);
    if (!entry || !entry.legacyDraft) return;
    download(
      "resualign-legacy-applied-draft.md",
      entry.legacyDraft,
      "text/markdown;charset=utf-8",
    );
  },
  "export-legacy-draft-pdf": (button) => {
    const entry = findApplicationEntry(button.dataset.id);
    if (!entry || !entry.legacyDraft) return;
    printTarget("snapshot", {
      version_index: 0,
      final_draft: entry.legacyDraft,
      applied_at: "",
      match_score: null,
    });
  },
  "export-final-draft-md": () => exportFinalDraft("markdown"),
  "export-final-draft-json": () => exportFinalDraft("json"),
  "save-as-new-resume": () => {
    const draft = state.wbFinalDraft && state.wbFinalDraft.draft;
    if (!draft) {
      toast("请先保存定稿", "error");
      return;
    }
    showModal(
      "另存为新主简历",
      `<p class="muted">将当前定稿创建为一份新的主简历，不会改动当前主简历。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-primary" type="button" data-action="confirm-save-as">确认另存</button>
       </div>`,
    );
  },
  /* 原地反哺（PM 评审提议，#61 期一配套）：把当前定稿写入 pinned 主简历
   * 的下一个版本（resume_versions +1，版本历史可回滚）。与「另存为」
   * （新建一份、不改原简历）互补：确信这版比原主简历好时用这个。 */
  "update-master-resume": () => {
    const draft = state.wbFinalDraft && state.wbFinalDraft.draft;
    const job = state.wbJob || {};
    const resumeId = job.workbench_resume_id || "";
    if (!draft) {
      toast("请先保存定稿", "error");
      return;
    }
    if (!resumeId) {
      toast("当前岗位未绑定主简历，请用「另存为新主简历」", "info");
      return;
    }
    const baseResume = (state.wbResumes || []).find(
      (resume) => resume.resume_id === resumeId,
    );
    const nextVersion = (baseResume ? baseResume.current_version : 0) + 1;
    showModal(
      "更新到主简历",
      `<p>将当前定稿写入「${esc(baseResume ? baseResume.title : "主简历")}」的 v${nextVersion}。</p>
      <p class="muted small">原版本保留在修订历史中，可随时回滚；诊断缓存将失效（建议更新后重新诊断）。</p>
       <div class="actions">
         <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
         <button class="btn btn-primary" type="button" data-action="confirm-update-master">确认更新</button>
       </div>`,
    );
  },
  "confirm-update-master": async () => {
    const draft = state.wbFinalDraft && state.wbFinalDraft.draft;
    const job = state.wbJob || {};
    const resumeId = job.workbench_resume_id || "";
    closeModal();
    if (!draft || !resumeId) {
      toast("请先保存定稿", "error");
      return;
    }
    const updated = await api(`/api/master-resumes/${encodeURIComponent(resumeId)}`, {
      method: "PATCH",
      body: JSON.stringify({ content: draft }),
    });
    toast(`已更新主简历到 v${updated.current_version}，可在修订历史回滚`, "success");
    navigate("resume", resumeId);
  },
  "confirm-save-as": async () => {
    const draft = state.wbFinalDraft && state.wbFinalDraft.draft;
    const job = state.wbJob || {};
    closeModal();
    if (!draft) {
      toast("请先保存定稿", "error");
      return;
    }
    const now = new Date();
    const suffix = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(now.getDate()).padStart(2, "0")}`;
    const baseResume = (state.wbResumes || []).find(
      (resume) => resume.resume_id === job.workbench_resume_id,
    );
    const title = `${baseResume ? baseResume.title : "主简历"}-${job.title || "岗位"}-${suffix}`;
    const created = await api("/api/master-resumes", {
      method: "POST",
      body: JSON.stringify({ title, content: draft }),
    });
    toast(`已创建新主简历：${created.title}`, "success");
    navigate("resume", created.resume_id);
  },
  "export-markdown": () => {
    const job = state.wbJob;
    const result = state.wbResult || {};
    const sections = (result.tailored_resume || {}).sections || {};
    const content = [
      `# ${job ? job.title : "对齐简历"}`,
      "",
      `> 诊断分：${result.score ?? "—"} · 模型：${result.model || ""}`,
      "",
      "## 优化后内容",
      "",
      Object.values(sections).join("\n\n"),
      "",
      "## 修改项",
      "",
      ...(result.diffs || []).map((diff, index) => `${index + 1}. [${diff.type}] ${diff.reason || ""}`),
    ].join("\n");
    download(`resualign-${job ? job.title : "resume"}.md`, content, "text/markdown;charset=utf-8");
  },
  "export-json": () => {
    const job = state.wbJob;
    download(
      `resualign-${job ? job.title : "resume"}.json`,
      JSON.stringify({ job, result: state.wbResult }, null, 2),
      "application/json",
    );
  },
  "update-job-status": async (button) => {
    const select = $("[data-job-status]");
    await api(`/api/jobs/${encodeURIComponent(button.dataset.id)}`, {
      method: "PATCH",
      body: JSON.stringify({ status: select.value }),
    });
    toast("岗位状态已保存", "success");
    await refreshWbCanvas();
  },
  "cancel-batch-align": async () => {
    if (!state.batchAlign) return;
    const batchId = state.batchAlign.batch_id;
    const result = await api(
      `/api/batch-align/${encodeURIComponent(batchId)}/cancel`,
      { method: "POST" },
    );
    stopBatchPolling();
    const batch = await api(`/api/batch-align/${encodeURIComponent(batchId)}`);
    state.batchAlign = batch;
    renderBatchResults(batch);
    const cancel = $("[data-batch-cancel]");
    if (cancel) cancel.hidden = true;
    if (result.canceled === 0) {
      toast("任务已开始运行，无法取消", "error");
    } else {
      toast(`已取消 ${result.canceled} 个排队任务`, "success");
    }
  },
  "close-modal": closeModal,
  "confirm-status-back": () => applyPendingStatusTransition(),
  "cancel-status-back": () => cancelPendingStatusTransition(),
  "skip-onboarding-step": (button) => {
    const step = button.dataset.step;
    if (!step) return;
    const skipped = readOnboardingSkipped();
    if (!skipped.includes(step)) {
      skipped.push(step);
      try {
        localStorage.setItem(ONBOARDING_SKIPPED_KEY, JSON.stringify(skipped));
      } catch {
        /* storage unavailable: keep the in-page removal only */
      }
    }
    const card = $("[data-onboarding-card]");
    if (card) {
      const item = card.querySelector(`[data-step="${CSS.escape(step)}"]`);
      if (item) item.remove();
      if (!card.querySelector(".onboarding-step")) card.remove();
    }
    toast("已跳过该步骤，之后不再提示", "info");
  },
};

function setSegmented(selector, active) {
  $$(selector).forEach((button) =>
    button.setAttribute("aria-pressed", String(button === active)),
  );
}

document.addEventListener("click", async (event) => {
  const badge = event.target.closest(".opt-badge");
  if (badge) {
    const bubble = badge.nextElementSibling;
    if (bubble && bubble.classList.contains("opt-bubble")) {
      bubble.hidden = !bubble.hidden;
    }
  }
  const granularityButton = event.target.closest("[data-granularity]");
  if (granularityButton) setSegmented("[data-granularity]", granularityButton);
  const focusButton = event.target.closest("[data-focus]");
  if (focusButton) setSegmented("[data-focus]", focusButton);
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  if (String(button.dataset.action || "").startsWith("resume-library-")) {
    try {
      const changed = await resumeLibraryAction(button, button.dataset.action);
      if (changed) render();
    } catch (error) {
      toast(error.message || "版本库操作失败", "error");
    }
    return;
  }
  const action = actions[button.dataset.action];
  if (!action) return;
  /* B6 fix（2026-10-23）：看板 kebab 菜单里点完动作就收起菜单。否则 <details>
     长期保持 open，卡片会为了菜单层级一直保持更高的层叠上下文
     （.board-card:has(.board-more[open])），盖住下一张卡的 kebab，后续点击
     被拦截（E2E 实测：同一页连开第二张卡的菜单会失败）。 */
  const menu = button.closest("details.board-more");
  if (menu) menu.open = false;
  try {
    await action(button, event);
  } catch (error) {
    if (isApiKeyUnconfigured(error)) {
      renderApiKeyGuide($("#app-router-view"));
    } else {
      toast(error.message, "error");
    }
  }
});

function updateBatchSelection() {
  const count = $$("[data-board-check]:checked").length;
  const label = $("[data-board-selected-count]");
  if (label) label.textContent = `已选 ${count}`;
  const fab = $("[data-batch-fab]");
  /* 面板打开时 FAB 会叠在面板底部（实测重叠 9898px²），且它的作用已被
     面板本身接管：面板可见就收起 FAB，关闭时按选择数恢复。 */
  const panel = $("[data-batch-wrap]");
  const panelOpen = Boolean(panel && !panel.hidden);
  if (fab) fab.hidden = count === 0 || panelOpen;
}

/* 看板勾选是用户看得见的「选择」（FAB 上的「已选 N」），但表单真正读取的是
 * 面板自己的 `data-batch-check`。两套状态不同步时，勾了 2 个岗位、FAB 写着
 * 「已选 2」、点「开始批量对齐」却报「请选择 2-5 个岗位」。打开面板时把看板
 * 选择镜像进列表；看板没勾选时不动列表，避免抹掉用户在面板里的选择。 */
function syncBatchPanelFromBoard() {
  const selected = new Set(
    $$("[data-board-check]:checked").map((input) => input.value),
  );
  if (selected.size === 0) return;
  $$("[data-batch-check]").forEach((input) => {
    input.checked = selected.has(input.value);
  });
}

function openBatchPanel() {
  const panel = $("[data-batch-wrap]");
  if (!panel) return;
  syncBatchPanelFromBoard();
  panel.hidden = false;
  const fab = $("[data-batch-fab]");
  if (fab) fab.hidden = true;
}

document.addEventListener("change", (event) => {
  const target = event.target;
  if (target.matches("[data-resume-library-source]")) {
    resumeLibrarySourceChanged(target).catch((error) => {
      toast(error.message || "项目列表加载失败", "error");
    });
    return;
  }
  if (target.matches("[data-granularity]")) {
    setSegmented("[data-granularity]", target);
  }
  if (target.matches("[data-focus]")) {
    setSegmented("[data-focus]", target);
  }
  if (target.matches("[data-board-select-all]")) {
    $$("[data-board-check]").forEach(
      (input) => (input.checked = target.checked),
    );
    updateBatchSelection();
  }
  if (target.matches("[data-board-check]")) {
    updateBatchSelection();
  }
  if (target.matches("[data-board-status]")) {
    const job = (state.jobs || []).find(
      (item) => item.job_id === target.dataset.id,
    );
    const targetStatus = canonicalJobStatus(target.value);
    const resetStatus = () => {
      target.value = job ? canonicalJobStatus(job.status) : "";
    };
    const applyStatus = () => {
      api("/api/kanban/bulk-status", {
        method: "POST",
        body: JSON.stringify({
          job_ids: [target.dataset.id],
          status: targetStatus,
          idempotency_key: `fe-select-${target.dataset.id}-${targetStatus}`,
        }),
      })
        .then(() => {
          toast("岗位状态已更新", "success");
          render();
        })
        .catch((error) => toast(error.message, "error"));
    };
    if (job && isBackwardJobStatus(job.status, targetStatus)) {
      confirmBackwardStatus(job, targetStatus, applyStatus, resetStatus);
    } else if (job && isTerminalJobStatus(targetStatus)) {
      confirmTerminalStatus(job, targetStatus, async (payload) => {
        await api(`/api/jobs/${encodeURIComponent(job.job_id)}`, {
          method: "PATCH",
          body: JSON.stringify({
            status: targetStatus,
            ...(payload.offer_at ? { offer_at: payload.offer_at } : {}),
            ...(payload.rejected_at
              ? { rejected_at: payload.rejected_at }
              : {}),
            ...(payload.notes ? { notes: payload.notes } : {}),
          }),
        });
        toast("岗位状态已更新", "success");
        render();
      }, resetStatus);
    } else {
      applyStatus();
    }
  }
  if (target.matches("[data-job-switcher]") && target.value) {
    switchWorkspaceJob(target.value);
  }
  /* T2: Header 岗位快速选择器——选择后直接跳工作台（无 Context 也显示）。
   * T4: 已在 workspace 时复用 renderOptimizerCanvas 刷新 Diff 画布，避免
   * 整页路由重渲染；非 workspace 时 navigate 跳转。 */
  if (target.matches("[data-header-job-select]") && target.value) {
    switchWorkspaceJob(target.value);
  }
  /* Sprint 5 T4: 自动化规则 enabled 开关（checkbox change -> PUT）。 */
  if (target.matches("[data-rule-toggle]")) {
    const ruleId = target.dataset.id;
    if (!ruleId) return;
    const enabled = target.checked;
    api(`/api/automation/rules/${encodeURIComponent(ruleId)}`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    })
      .then(() => {
        toast(enabled ? "规则已启用" : "规则已停用", "success");
        render();
      })
      .catch((error) => {
        target.checked = !enabled;
        toast(error.message, "error");
      });
  }
});

/* #79: 主 CTA 静默失败修复——校验失败时 toast + 高亮主简历选择面板 +
 * 滚动聚焦，选择后自动撤销高亮。 */
function flagMissingMasterResume(form, select) {
  toast("请先选择主简历，再开始对齐", "error");
  if (!select) return;
  const field = select.closest(".field") || select;
  field.classList.add("field--missing");
  select.addEventListener(
    "change",
    () => field.classList.remove("field--missing"),
    { once: true },
  );
  try {
    select.scrollIntoView({ block: "center", behavior: "smooth" });
  } catch {
    select.scrollIntoView();
  }
  try {
    select.focus({ preventScroll: true });
  } catch {
    select.focus();
  }
}

document.addEventListener("submit", async (event) => {  const form = event.target;
  const formName = form.dataset.form;
  if (!formName) return;
  event.preventDefault();
  const submitBtn = form.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.classList.add("is-loading");
  try {
    const data = Object.fromEntries(new FormData(form).entries());
    await handleForm(formName, data, form);
  } catch (error) {
    if (isApiKeyUnconfigured(error)) {
      renderApiKeyGuide($("#app-router-view"));
    } else {
      toast(error.message, "error");
    }
  } finally {
    if (submitBtn) submitBtn.classList.remove("is-loading");
  }
});

async function handleForm(formName, data, form) {
  switch (formName) {
    case "command-panel": {
      const session = await confirmCommandPanel();
      if (session && session.job && session.job.job_id) {
        navigate("workspace", session.job.job_id);
      } else if (session && session.session_id) {
        navigate("workspace", session.session_id);
      }
      break;
    }
    case "copilot-filter":
      state.filters = {
        job_function: data.job_function || "",
        seniority: data.seniority || "",
        status: data.status || "",
        search: data.search || "",
        sort: state.filters.sort || "updated_at_desc",
      };
      state.offset = 0;
      render();
      break;
    case "split-align": {
      const jobId = data.job_id;
      if (!data.master_resume_id) {
        /* #79: novalidate 后提交事件总能到达这里——除 toast 外同时
         * 高亮主简历选择面板，避免「点了没反应」。 */
        const select = form && form.querySelector("[name='master_resume_id']");
        flagMissingMasterResume(form, select);
        return;
      }
      const result = await (async () => {
        try {
          const queued = await startAlignmentRun(
            jobId,
            data.master_resume_id,
            data.granularity || "medium",
            data.prompt_focus || "balanced",
            runEvalFromForm(data),
          );
          toast(`对齐任务已排队：${queued.job_id}`, "success");
        } catch (error) {
          /* B4（#81）：排队被预检拦截（如 402 欠费）时落失败终态，
           * 三阶段清单显示「任务失败：原因」，不再停在 pending。 */
          const message = error.message || "对齐排队失败";
          toast(message, "error");
          await markAlignmentBlocked(message);
        }
      })();
      break;
    }
    case "resume-library-direction":
      if (await submitResumeLibraryDirection(data)) render();
      break;
    case "resume-library-variant":
      if (await submitResumeLibraryVariant(form, data)) render();
      break;
    case "resume-import-assign": {
      if (!pendingResumeImport) {
        throw new Error("导入内容已失效，请重新上传");
      }
      const checked = Array.from(
        form.querySelectorAll("[data-import-direction]:checked"),
      ).map((checkbox) => checkbox.value);
      let directionIds = Array.from(new Set(checked));
      const newName = String(data.new_direction_name || "").trim();
      if (newName) {
        const existing = await api("/api/resume-directions");
        const match = (existing.directions || []).find(
          (item) =>
            String(item.name || "").trim().toLowerCase() ===
            newName.toLowerCase(),
        );
        if (match) {
          directionIds = Array.from(new Set([...directionIds, match.direction_id]));
        } else {
          const created = await api("/api/resume-directions", {
            method: "POST",
            body: JSON.stringify({ name: newName, description: "" }),
          });
          directionIds = [...directionIds, created.direction_id];
        }
      }
      const master = await api("/api/master-resumes", {
        method: "POST",
        body: JSON.stringify({
          title: pendingResumeImport.title,
          content: pendingResumeImport.content,
        }),
      });
      let failed = 0;
      for (const directionId of directionIds) {
        try {
          await api("/api/resume-variants", {
            method: "POST",
            body: JSON.stringify({
              direction_id: directionId,
              source_resume_id: master.resume_id,
              sync_mode: "auto",
            }),
          });
        } catch {
          failed += 1;
        }
      }
      pendingResumeImport = null;
      closeModal();
      if (!directionIds.length) {
        toast("已保存为未分类简历", "success");
      } else if (failed) {
        toast(`已保存；${directionIds.length - failed} 个方向归属成功，${failed} 个需稍后补配`, "info");
      } else {
        toast(`已保存并归属到 ${directionIds.length} 个方向版本`, "success");
      }
      render();
      break;
    }
    case "resume-create":
      await api("/api/master-resumes", {
        method: "POST",
        body: JSON.stringify({ title: data.title, content: data.content }),
      });
      toast("主简历已创建", "success");
      closeModal();
      render();
      break;
    case "resume-edit":
      await api(`/api/master-resumes/${encodeURIComponent(data.resume_id)}`, {
        method: "PATCH",
        body: JSON.stringify({ content: data.content }),
      });
      toast("新版本已保存", "success");
      closeModal();
      render();
      break;
    case "job-create": {
      /* #U8: submitting runs the job through classification (~2 min);
         disable the button and show progress instead of a silent wait. */
      const submitBtn = form && form.querySelector('button[type="submit"]');
      const originalText = submitBtn ? submitBtn.textContent : "";
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "保存并分类中...";
        submitBtn.classList.add("is-loading");
      }
      try {
        const payload = {
          title: data.title || null,
          jd_text: data.jd_text || null,
          jd_url: data.jd_url || null,
          company: data.company || null,
          location: data.location || null,
          salary_min: data.salary_min ? Number(data.salary_min) : null,
          salary_max: data.salary_max ? Number(data.salary_max) : null,
          salary_currency: data.salary_currency || null,
          source_url: data.source_url || null,
        };
        try {
          await api("/api/jobs", { method: "POST", body: JSON.stringify(payload) });
          toast("岗位已添加", "success");
          const inModal = Boolean(form && form.closest(".modal-backdrop"));
          render();
          if (inModal) closeModal();
        } catch (error) {
          if (error.status === 409) {
            await showDuplicateJobGuide(payload);
          } else {
            throw error;
          }
        }
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = originalText;
          submitBtn.classList.remove("is-loading");
        }
      }
      break;
    }
    case "job-edit": {
      const payload = {
        title: data.title,
        jd_text: data.jd_text,
        company: data.company || null,
        location: data.location || null,
        salary_min: data.salary_min ? Number(data.salary_min) : null,
        salary_max: data.salary_max ? Number(data.salary_max) : null,
        status: data.status,
        job_function: data.job_function || null,
        seniority: data.seniority || null,
        tech_tags: (data.tech_tags || "").split(",").map((tag) => tag.trim()).filter(Boolean),
      };
      let job = (state.jobs || []).find(
        (item) => item.job_id === data.job_id,
      );
      try {
        job = await loadFullJob(data.job_id, job);
      } catch (error) {
        toast(error.message || "岗位不存在", "error");
        return;
      }
      const targetStatus = canonicalJobStatus(data.status);
      const saveJob = async (extra = {}) => {
        const body = {
          ...payload,
          ...(extra.status
            ? { status: canonicalJobStatus(extra.status) }
            : {}),
          ...(extra.offer_at !== undefined
            ? { offer_at: extra.offer_at || null }
            : {}),
          ...(extra.rejected_at !== undefined
            ? { rejected_at: extra.rejected_at || null }
            : {}),
          ...(extra.notes !== undefined
            ? { notes: extra.notes || null }
            : {}),
        };
        await api(`/api/jobs/${encodeURIComponent(data.job_id)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        toast("岗位已更新", "success");
        closeModal();
        render();
      };
      const reopenJobEditor = () => {
        showModal(
          `编辑「${job.title}」`,
          jobEditFormHtml(
            {
              ...job,
              title: data.title,
              jd_text: data.jd_text,
              company: data.company || job.company || "",
              location: data.location || job.location || "",
              status: data.status,
              job_function: data.job_function || job.job_function || "",
              seniority: data.seniority || job.seniority || "",
              salary_min: data.salary_min
                ? Number(data.salary_min)
                : job.salary_min,
              salary_max: data.salary_max
                ? Number(data.salary_max)
                : job.salary_max,
              tech_tags: (data.tech_tags || "")
                .split(",")
                .map((tag) => tag.trim())
                .filter(Boolean),
            },
            {
              statuses: vocabularyList("statuses"),
              job_functions: vocabularyList("job_functions"),
              seniorities: vocabularyList("seniorities"),
            },
          ),
        );
      };
      if (job && isTerminalJobStatus(targetStatus)) {
        confirmTerminalStatus(
          job,
          targetStatus,
          saveJob,
          reopenJobEditor,
        );
        return;
      }
      if (job && isBackwardJobStatus(job.status, targetStatus)) {
        confirmBackwardStatus(job, targetStatus, saveJob, reopenJobEditor);
        return;
      }
      await saveJob();
      break;
    }
    case "profile-edit": {
      const basic = {
        name: data.basic_name || "",
        phone: data.basic_phone || "",
        email: data.basic_email || "",
        gender: "",
        birth: "",
        location: data.basic_location || "",
        id_number: data.basic_id_number || "",
      };
      const existing = (state.resumes || []).find(
        (r) => r.resume_id === data.resume_id,
      );
      const prev = (existing && existing.profile && existing.profile.data) || {};
      await api(`/api/master-resumes/${encodeURIComponent(data.resume_id)}/profile`, {
        method: "PATCH",
        body: JSON.stringify({
          profile: {
            ...prev,
            basic,
            skills: (data.skills || "").split(/[,，]/).map((x) => x.trim()).filter(Boolean),
            summary: data.summary || "",
          },
        }),
      });
      closeModal();
      toast("档案已保存", "success");
      render();
      break;
    }
    case "job-detail-edit": {
      const payload = {
        status: data.status,
        source_url: data.source_url || null,
        applied_at: data.applied_at || null,
        next_step: data.next_step || null,
        notes: data.notes || null,
        offer_at: data.offer_at || null,
        rejected_at: data.rejected_at || null,
        /* F6/U10: 结构化跟进字段。空串经 `|| null` 以 null 发送，后端将
         * null/"" 统一转成 NULL 写入（清除语义，无需前端特判）。 */
        next_step_due_at: data.next_step_due_at || null,
        interview_stage: data.interview_stage || null,
        /* 投递结果归因：空串经 `|| null` 以 null 发送，清除语义同上。 */
        application_result: data.application_result || null,
        deadline: data.deadline || null,
      };
      let job = (state.jobs || []).find(
        (item) => item.job_id === data.job_id,
      );
      try {
        job = await loadFullJob(data.job_id, job);
      } catch (error) {
        toast(error.message || "岗位不存在", "error");
        return;
      }
      const targetStatus = canonicalJobStatus(data.status);
      const reopenDetail = () => {
        showModal(
          `岗位详情 · ${job.title}`,
          jobTimelineFormHtml({
            ...job,
            status: data.status,
            source_url: data.source_url || "",
            applied_at: data.applied_at || "",
            next_step: data.next_step || "",
            notes: data.notes || "",
            offer_at: data.offer_at || "",
            rejected_at: data.rejected_at || "",
            next_step_due_at: data.next_step_due_at || "",
            interview_stage: data.interview_stage || "",
          }),
        );
      };
      const saveDetail = async (extra = {}) => {
        const body = {
          ...payload,
          ...(extra.status
            ? { status: canonicalJobStatus(extra.status) }
            : {}),
          ...(extra.offer_at !== undefined
            ? { offer_at: extra.offer_at || null }
            : {}),
          ...(extra.rejected_at !== undefined
            ? { rejected_at: extra.rejected_at || null }
            : {}),
          ...(extra.notes !== undefined
            ? { notes: extra.notes || null }
            : {}),
        };
        await api(`/api/jobs/${encodeURIComponent(data.job_id)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        toast("岗位时间线已保存", "success");
        closeModal();
        render();
        if (targetStatus === "offer") {
          celebrateOffer({ ...job, status: "offer" });
        }
      };
      if (job && isTerminalJobStatus(targetStatus)) {
        confirmTerminalStatus(
          job,
          targetStatus,
          saveDetail,
          reopenDetail,
          {
            date: targetStatus === "offer" ? data.offer_at : data.rejected_at,
            notes: data.notes || "",
          },
        );
        return;
      }
      if (job && isBackwardJobStatus(job.status, targetStatus)) {
        confirmBackwardStatus(job, targetStatus, saveDetail, reopenDetail);
        return;
      }
      await saveDetail();
      break;
    }
    case "job-followup": {
      const payload = {
        status: data.status,
        next_step: data.next_step || null,
        next_step_due_at: data.next_step_due_at || null,
        interview_stage: data.interview_stage || null,
        /* 投递结果归因：空串经 `|| null` 以 null 发送，清除语义同上。 */
        application_result: data.application_result || null,
        deadline: data.deadline || null,
      };
      let job = (state.jobs || []).find(
        (item) => item.job_id === data.job_id,
      );
      try {
        job = await loadFullJob(data.job_id, job);
      } catch (error) {
        toast(error.message || "岗位不存在", "error");
        return;
      }
      const targetStatus = canonicalJobStatus(data.status);
      const reopenFollowup = () => {
        showModal(
          `安排跟进 · ${job.title || "该岗位"}`,
          jobFollowupFormHtml({
            ...job,
            status: data.status,
            next_step: data.next_step || "",
            next_step_due_at: data.next_step_due_at || "",
            interview_stage: data.interview_stage || "",
          }),
        );
      };
      const saveFollowup = async (extra = {}) => {
        const body = {
          ...payload,
          ...(extra.status
            ? { status: canonicalJobStatus(extra.status) }
            : {}),
          ...(extra.offer_at !== undefined
            ? { offer_at: extra.offer_at || null }
            : {}),
          ...(extra.rejected_at !== undefined
            ? { rejected_at: extra.rejected_at || null }
            : {}),
          ...(extra.notes !== undefined
            ? { notes: extra.notes || null }
            : {}),
        };
        await api(`/api/jobs/${encodeURIComponent(data.job_id)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        toast("跟进已安排", "success");
        closeModal();
        render();
        if (targetStatus === "offer") {
          celebrateOffer({ ...job, status: "offer" });
        }
      };
      if (job && isTerminalJobStatus(targetStatus)) {
        confirmTerminalStatus(
          job,
          targetStatus,
          saveFollowup,
          reopenFollowup,
          {
            date: targetStatus === "offer" ? data.offer_at : data.rejected_at,
            notes: data.notes || "",
          },
        );
        return;
      }
      if (job && isBackwardJobStatus(job.status, targetStatus)) {
        confirmBackwardStatus(
          job,
          targetStatus,
          saveFollowup,
          reopenFollowup,
        );
        return;
      }
      await saveFollowup();
      break;
    }
    case "job-terminal-confirm": {
      const targetStatus = canonicalJobStatus(data.status);
      const payload = {
        status: targetStatus,
        ...(data.offer_at ? { offer_at: data.offer_at } : {}),
        ...(data.rejected_at ? { rejected_at: data.rejected_at } : {}),
        ...((data.notes || "").trim()
          ? { notes: (data.notes || "").trim() }
          : {}),
      };
      return applyPendingStatusTransition(payload);
    }
    case "record-application": {
      const jobId = form.dataset.id || (state.wbJob && state.wbJob.job_id);
      if (!jobId) break;
      const application = await api(
        "/api/jobs/" + encodeURIComponent(jobId) + "/application",
        {
          method: "POST",
          body: JSON.stringify({
            channel: data.channel || "",
            applied_at: data.applied_at || "",
            notes: data.notes || "",
          }),
        },
      );
      toast(
        "已记录投递（v" + (application.final_draft_version || 0)
          + " · " + String(application.draft_sha256 || "").slice(0, 10) + "）",
        "success",
      );
      closeModal();
      await render();
      break;
    }
    case "job-filter":
      state.filters = {
        ...state.filters,
        job_function: data.job_function || "",
        seniority: data.seniority || "",
        status: data.status || "",
        search: data.search || "",
        sort: state.filters.sort || "match_score_desc",
      };
      state.offset = 0;
      render();
      break;
    case "job-import":
      await submitImport(data, form);
      break;
    case "batch-align": {
      const jobIds = $$("[data-batch-check]:checked").map((input) => input.value);
      if (jobIds.length < 2 || jobIds.length > 5) {
        toast("请选择 2-5 个岗位", "error");
        return;
      }
      if (!data.master_resume_id) {
        toast("请选择主简历", "error");
        return;
      }
      const result = await api("/api/batch-align", {
        method: "POST",
        body: JSON.stringify({
          master_resume_id: data.master_resume_id,
          job_ids: jobIds,
          granularity: data.granularity || "fine",
          prompt_focus: "balanced",
          custom_prompt: data.custom_prompt || null,
        }),
      });
      state.batchAlign = result;
      const cancel = $("[data-batch-cancel]");
      if (cancel) cancel.hidden = false;
      startBatchPolling(result.batch_id);
      toast(`已排队 ${result.queued} 个岗位`, "success");
      break;
    }
    case "wb-run": {
      const masterResumeId = data.master_resume_id;
      const granularity = data.granularity || "medium";
      const promptFocus = data.prompt_focus || "balanced";
      if (!masterResumeId) {
        toast("请先选择主简历", "error");
        return;
      }
      const jobId = state.wbJob && state.wbJob.job_id;
      if (!jobId) {
        toast("当前没有可对齐的岗位", "error");
        return;
      }
      const result = await startAlignmentRun(
        jobId,
        masterResumeId,
        granularity,
        promptFocus,
        runEvalFromForm(data),
      );
      toast(`对齐任务已排队：${result.job_id}`, "success");
      break;
    }
    case "login": {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: data.email, password: data.password }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "登录失败");
      state.token = body.token;
      currentUser = body.user || null;
      localStorage.setItem("resualign_token", body.token);
      state.personal = false;
      closeModal();
      syncAuthControls();
      toast("登录成功", "success");
      render();
      break;
    }
    /* Sprint 5: 对齐评估默认开关（全局 eval_default，与 LLM 节点解耦）。 */
    case "settings-eval-default": {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ eval_default: evalDefaultFromForm(data) }),
      });
      toast("对齐评估默认开关已保存", "success");
      render();
      break;
    }
    /* Sprint 5 T2: LLM 节点新增（POST） / 编辑（PUT，隐藏 node_id 非空）。 */
    case "llm-node-form": {
      const payload = buildLlmNodePayload(data);
      const nodeId = (data.node_id || "").trim();
      const validation = validateLlmNodePayload(payload, {
        isEdit: Boolean(nodeId),
      });
      if (!validation.ok) {
        toast(validation.message, "error");
        return;
      }
      if (nodeId) {
        await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        toast("节点已更新", "success");
      } else {
        await api("/api/llm/nodes", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        toast("节点已创建", "success");
      }
      closeModal();
      render();
      break;
    }
    /* 新手体验：简单模式连接表单。复用节点 payload 构建与校验；编辑路径
     * PUT 后确保目标节点生效，新建路径首个节点由后端自动激活。 */
    case "simple-llm-form": {
      const payload = buildLlmNodePayload(data);
      const nodeId = (data.node_id || "").trim();
      const validation = validateLlmNodePayload(payload, {
        isEdit: Boolean(nodeId),
      });
      if (!validation.ok) {
        toast(validation.message, "error");
        return;
      }
      if (nodeId) {
        await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        const target = (state.llmNodes || []).find(
          (item) => item.node_id === nodeId,
        );
        if (!target || !target.is_active) {
          await api(`/api/llm/nodes/${encodeURIComponent(nodeId)}/activate`, {
            method: "POST",
          });
        }
        toast("AI 助手已更新并启用", "success");
      } else {
        await api("/api/llm/nodes", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        toast("AI 助手已启用", "success");
      }
      render();
      break;
    }
    /* 专家模式：角色绑定保存。空值=跟随主节点（后端以 null 删除绑定），
     * PUT 全量提交当前表单里的角色映射。 */
    case "settings-role-bindings": {
      const payload = {};
      for (const [role, nodeId] of Object.entries(data)) {
        if (!Object.hasOwn(LLM_ROLE_LABELS, role)) continue;
        payload[role] = nodeId ? String(nodeId) : null;
      }
      await api("/api/settings/role-bindings", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      toast("节点分工已保存，下一条任务即生效", "success");
      render();
      break;
    }
    /* Sprint 5 T4: 自动化规则新增（Modal 表单 -> POST）。 */
    case "automation-rule-form": {
      const payload = buildAutomationRulePayload(data);
      const validation = validateAutomationRule(payload);
      if (!validation.ok) {
        toast(validation.message, "error");
        return;
      }
      await api("/api/automation/rules", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      toast("自动化规则已添加", "success");
      render();
      break;
    }
    default:
      break;
  }
}

/* Fill the job-table sync section from the stored config. Failure is
 * non-fatal: the manual import above still works without the section. */
async function fillJobTableForm(form) {
  if (!form) return;
  let config = null;
  try {
    const body = await api("/api/jobs/job-table");
    config = body && body.job_table ? body.job_table : null;
  } catch (error) {
    return;
  }
  if (!config) return;
  const setValue = (name, value) => {
    const node = form.querySelector(`[name="${name}"]`);
    if (node && value != null) node.value = value;
  };
  const setChecked = (name, value) => {
    const node = form.querySelector(`[name="${name}"]`);
    if (node) node.checked = !!value;
  };
  setValue("job_table_path", config.path || "");
  setValue("job_table_jd_dir", config.jd_dir || "");
  setValue("job_table_interval_minutes", config.interval_minutes || 60);
  setChecked("job_table_auto_sync", config.auto_sync);
  setChecked("job_table_preanalyze", config.preanalyze);
  const statusNode = form.querySelector("[data-job-table-status]");
  if (statusNode && config.last_result) {
    const when = config.last_sync_at
      ? new Date(config.last_sync_at * 1000).toLocaleString()
      : "";
    statusNode.textContent = `上次同步：${config.last_result.detail || ""} ${when}`.trim();
  }
}

async function submitImport(data, form) {
  const file = form.querySelector('[name="import_file"]').files[0];
  const pasted = data.import_text || "";
  const preanalyze = !!(form.querySelector('[name="preanalyze"]') || {}).checked;
  let payload = {};
  if (file) {
    const text = await file.text();
    if (file.name.toLowerCase().endsWith(".json")) {
      const rows = parseImportText(text, file.name);
      if (rows.length) payload = { jobs: rows };
    } else if (text.trim()) {
      payload = { csv_text: text };
    }
  } else if (pasted.trim()) {
    if (pasted.trim().startsWith("[")) {
      const rows = parseImportText(pasted, "paste");
      if (rows.length) payload = { jobs: rows };
    } else {
      payload = { csv_text: pasted };
    }
  }
  if (!payload.jobs && !payload.csv_text) {
    toast("没有可导入的岗位数据", "error");
    return;
  }
  payload.preanalyze = preanalyze;
  const statusNode = form.querySelector("[data-import-status]");
  statusNode.textContent = "已提交，正在处理...";
  const body = await api("/api/jobs/import", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  if (!body.queued) {
    statusNode.textContent = "没有可导入的数据";
    return;
  }
  statusNode.textContent = `已提交 ${body.total} 条，正在处理...`;
  const timer = window.setInterval(async () => {
    try {
      const status = await api(`/api/jobs/import/${body.import_id}`);
      const analyzed = status.analyzed || 0;
      const analyzeSuffix = preanalyze ? `，预分析 ${analyzed}` : "";
      statusNode.textContent = `处理中：新建 ${status.created}，跳过 ${status.skipped}${analyzeSuffix}`;
      if (status.errors && status.errors.length) {
        renderSkipDetail(
          document.querySelector("[data-import-detail]"),
          status.errors,
        );
      }
      if (!status.queued) {
        window.clearInterval(timer);
        const skippedDetail = classifySkipMessages(status.errors);
        toast(
          `导入完成：新建 ${status.created}，跳过 ${status.skipped}${analyzeSuffix}` +
            (skippedDetail.notable.length
              ? `，${skippedDetail.notable.length} 条未入库（见下方明细）`
              : ""),
          status.created ? "success" : "error",
        );
        const snapshot = snapshotImportForm(form);
        await render();
        restoreImportForm(
          snapshot,
          "[data-import-status]",
          `完成：新建 ${status.created}，跳过 ${status.skipped}${analyzeSuffix}`,
          status.errors,
          true,
        );
      }
    } catch (error) {
      window.clearInterval(timer);
      statusNode.textContent = `导入失败：${error.message}`;
    }
  }, 800);
}

/* ------------------------------------------------------------------ */
/* #11 Onboarding card (DOM mounting)                                  */
/* 纯函数在 format.js（onboardingSteps / renderOnboardingCard）。        */
/* ------------------------------------------------------------------ */

const ONBOARDING_SKIPPED_KEY = "resualign_onboarding_skipped";

function readOnboardingSkipped() {
  try {
    const raw = JSON.parse(localStorage.getItem(ONBOARDING_SKIPPED_KEY) || "[]");
    return Array.isArray(raw)
      ? raw.filter((item) => typeof item === "string")
      : [];
  } catch {
    return [];
  }
}

/* J12：/api/master-resumes 失败时重试一次，仍失败返回 null（未知）。
 * 旧实现把任何失败 catch 成 []，等于把「读不到」当成「还没建简历」——
 * 实测一次加载失败就给 8 份简历的老用户挂一张只含「1 创建主简历」的假卡，
 * 且挂载后不再自动纠正。null 表示未知，调用方必须据此不渲染引导卡，
 * 不能把 null 当 [] 用（format.js 的 onboardingSteps 会把非数组强制成 []，
 * 那正好会得出「未完成」，所以判定放在本文件里）。 */
async function loadResumesForOnboarding() {
  if (Array.isArray(state.resumes) && state.resumes.length > 0) {
    return state.resumes;
  }
  if (Array.isArray(state.batchResumes) && state.batchResumes.length > 0) {
    return state.batchResumes;
  }
  /* 最多两次尝试：第一次失败立刻重试一次（偶发断流/超时），第二次仍失败
   * 才放弃。不从 catch 里返回 []，也不写 state.resumes，避免把失败缓存成
   * 「空简历」。 */
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const resumes = await api("/api/master-resumes");
      if (!Array.isArray(resumes)) continue;
      state.resumes = resumes;
      return resumes;
    } catch {
      /* fall through to the retry / unknown result below */
    }
  }
  return null;
}

/* 岗位库顶部：三步引导卡（仅当存在未完成且未跳过的步骤）。通过第二个
   canvas hook 挂载，不动合并页的 renderJobHall。
   J12：
   1. 只有岗位库确实为空（state.jobs.length === 0）时才可能是新手；已有岗位
      时这张卡只会把老用户当新用户，直接不挂。state.jobs 由 renderKanban 在
      本 hook 之前 await 填充，已经 settled，不会拿到上一轮的旧数组。
   2. 简历数据未知（loadResumesForOnboarding 返回 null）时也不挂——宁可少一张
      卡，也不要一张「你没有主简历」的假卡。下次 render 再判断，不加定时器。 */
setCanvasRenderHook(async (app) => {
  const header =
    app.querySelector("[data-jobs-topbar]") || app.querySelector(".page-header");
  if (!header || app.querySelector("[data-onboarding-card]")) {
    return;
  }
  const jobs = Array.isArray(state.jobs) ? state.jobs : [];
  if (jobs.length > 0) return;
  const resumes = await loadResumesForOnboarding();
  if (resumes === null) return;
  const card = renderOnboardingCard(
    onboardingSteps({
      resumes,
      jobs,
      skipped: readOnboardingSkipped(),
    }),
  );
  if (!card) return;
  const wrap = document.createElement("div");
  wrap.innerHTML = card;
  while (wrap.firstChild) header.before(wrap.firstChild);
});

/* ------------------------------------------------------------------ */
/* Boot                                                                */
/* ------------------------------------------------------------------ */

setCanvasRenderHook(async (app) => {
  /* 新建/导入表单不依赖任何请求，必须同步挂载。放在
   * `await api("/api/master-resumes")` 之后会让「批量导入」点击早于表单
   * 存在：$('[data-form="job-import"]') 拿到 null，show-import 抛错，
   * 表单随后以 hidden 挂载 —— 用户看到的是按钮点了没反应（#149 走查）。 */
  const formsMount = app.querySelector("[data-jobs-forms-mount]");
  if (formsMount && !formsMount.querySelector('[data-form="job-create"]')) {
    const createForm = document.createElement("div");
    createForm.innerHTML = JOB_CREATE_FORM_HTML.trim();
    const importForm = document.createElement("div");
    importForm.innerHTML = JOB_IMPORT_FORM_HTML.trim();
    formsMount.append(createForm.firstChild, importForm.firstChild);
  }
  const mount = app.querySelector("[data-jobs-batch-mount]");
  if (!mount || app.querySelector("[data-batch-wrap]")) return;
  let resumes = state.batchResumes;
  /* #B2: state.batchResumes starts as [] (truthy), so the old `if (!resumes)`
     guard never re-fetched and the panel was stuck on "先到简历中心创建主简历". */
  if (!Array.isArray(resumes) || resumes.length === 0) {
    try {
      resumes = await api("/api/master-resumes?include_variants=true");
      state.batchResumes = resumes;
    } catch {
      resumes = [];
    }
  }
  const fab = document.createElement("div");
  fab.className = "batch-fab";
  fab.hidden = true;
  fab.setAttribute("data-batch-fab", "");
  fab.innerHTML = `
    <label class="board-check"><input type="checkbox" data-board-select-all aria-label="全选岗位"><span></span></label>
    <span class="batch-fab__count" data-board-selected-count>已选 0</span>
    <button class="btn btn-primary btn-sm" type="button" data-action="toggle-batch-panel">批量对比</button>
  `;
  const wrap = document.createElement("div");
  wrap.className = "panel panel-card batch-panel-wrap";
  wrap.hidden = true;
  wrap.setAttribute("data-batch-wrap", "");
  wrap.innerHTML = batchPanelHtml(state.jobs || [], resumes || []);
  mount.append(fab, wrap);
});

/* J5：工具栏两个批量按钮直接带「按当前列表估算」的数量（一键预分析（87）/
 * 批量对齐（296）），用户不必先点开弹窗才知道这一批的规模。只改文案，不碰
 * 合并页；用渲染 hook 在 renderJobHall 完成后写回。预分析批次进行中时
 * 按钮归 paintPreanalyzeButton 管（「预分析中 x/y」是停止入口），这里绝不
 * 覆盖它。 */
setCanvasRenderHook((app) => {
  if (!activePreanalyze) {
    const preanalyzeButton = app.querySelector(PREANALYZE_SELECTOR);
    if (preanalyzeButton) {
      preanalyzeButton.textContent =
        `一键预分析（${estimatePreanalyzePending()}）`;
      preanalyzeButton.title =
        "批量分析待处理岗位：每个约 2 次模型调用，点击后会先确认";
    }
  }
  const batchAlignButton = app.querySelector(BATCH_ALIGN_SELECTOR);
  if (batchAlignButton) {
    batchAlignButton.textContent =
      `批量对齐（${estimateBatchAlignPending()}）`;
    batchAlignButton.title =
      "排队全部待对齐岗位：每岗一次模型调用，点击后会先确认";
  }
});

let pendingResumeImport = null;

function importDirectionRowsHtml(directions, reasons) {
  const rows = (Array.isArray(directions) ? directions : []).map((direction) => {
    const reason = reasons.get(direction.direction_id) || "";
    return `<label class="row" data-import-direction-row>
      <input type="checkbox" data-import-direction value="${esc(direction.direction_id)}"${reason ? " checked" : ""}>
      <span>${esc(direction.name)}</span>
      ${reason ? `<span class="small muted" data-import-match-reason>${esc(reason)}</span>` : ""}
    </label>`;
  }).join("");
  return rows || '<p class="small muted">还没有方向。可填写下方新方向名称，或直接跳过归属。</p>';
}

async function openImportAssignmentModal(parsed, fileName) {
  const title = parsed.title || fileName;
  const content = parsed.content || "";
  pendingResumeImport = { title, content };
  let directions = [];
  let reasons = new Map();
  try {
    const [directionPayload, matchPayload] = await Promise.all([
      api("/api/resume-directions"),
      api("/api/resume-directions/match", {
        method: "POST",
        body: JSON.stringify({ content }),
      }),
    ]);
    directions = Array.isArray(directionPayload.directions)
      ? directionPayload.directions
      : [];
    reasons = new Map(
      (Array.isArray(matchPayload.candidates) ? matchPayload.candidates : [])
        .map((item) => [item.direction_id, item.reason || ""]),
    );
  } catch {
    try {
      const directionPayload = await api("/api/resume-directions");
      directions = Array.isArray(directionPayload.directions)
        ? directionPayload.directions
        : [];
    } catch {
      directions = [];
    }
  }
  showModal(
    "确认导入归属",
    `<form data-form="resume-import-assign">
      <p class="small muted">已按简历内容预选方向并附上匹配理由；可随时修改。未勾选任何方向即跳过，稍后显示为「未分类」。</p>
      <div class="field"><label>选择方向（可多选）</label>
        <div data-import-direction-options>${importDirectionRowsHtml(directions, reasons)}</div>
      </div>
      <div class="field"><label>新建方向（可选）</label>
        <input type="text" name="new_direction_name" maxlength="80" placeholder="输入后保存时会创建并归属">
      </div>
      <div class="actions">
        <button class="btn btn-ghost" type="button" data-action="close-modal">取消</button>
        <button class="btn btn-outline" type="button" data-action="resume-import-skip">跳过归属</button>
        <button class="btn btn-primary" type="submit">保存并确认归属</button>
      </div>
    </form>`,
  );
}

async function boot() {
  initTheme();
  mountShellIcons();
  initializeCommandPanel();
  $$(".tabs button").forEach((button) => {
    button.addEventListener("click", () => navigate(button.dataset.route));
  });
  document.addEventListener("change", async (event) => {
    const input = event.target;
    if (
      !(input instanceof HTMLInputElement) ||
      input.id !== "resume-upload-input"
    ) {
      return;
    }
    const file = input.files && input.files[0];
    input.value = "";
    if (!file) return;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const parsed = await api("/api/master-resumes/parse", {
        method: "POST",
        body: formData,
      });
      await openImportAssignmentModal(parsed, file.name);
      toast(`已解析 ${file.name}，请确认方向归属`, "success");
    } catch (error) {
      toast(error.message, "error");
    }
  });
  try {
    currentUser = (await api("/api/auth/me")) || null;
    /* 有 token 时 me 成功只说明「会话有效」，不能据此认定是个人模式；
     * 个人模式的定义是「没有 token 也能访问」。personal=false 让后续 401
     * 仍走登录引导，而不是被当成个人模式静默吞掉。 */
    state.personal = !state.token;
  } catch {
    currentUser = null;
    state.personal = false;
  }
  syncAuthControls();
  let jobsPopstateHandled = false;
  window.addEventListener("popstate", () => {
    const next = parseHash();
    if (next.name !== "jobs" || !syncJobHallFromHash()) return;
    state.route = next;
    setActiveTab();
    refreshHeaderMeta();
    jobsPopstateHandled = true;
  });
  window.addEventListener("hashchange", () => {
    if (jobsPopstateHandled) {
      jobsPopstateHandled = false;
      return;
    }
    void render();
  });
  await render();
}

boot();
