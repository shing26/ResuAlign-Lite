/* RA-GRAFT-1: additive sample-page increments.
 *
 * Every builder here is presentation-only. It consumes payloads that the
 * existing views already fetched and deliberately touches no backend,
 * data model, fact guard, or persisted demo data.
 */
import { canonicalJobStatus, esc, funnelHtml } from "./format.js";
import { icon } from "./icons.js";

const LONG_OPEN_DAYS = 30;

function text(value) {
  return String(value == null ? "" : value).trim();
}

function safeList(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

function dayKey(value) {
  const raw = text(value);
  if (!raw) return "";
  const parsed = /^\d{4}-\d{2}-\d{2}/.test(raw)
    ? new Date(`${raw.slice(0, 10)}T00:00:00`)
    : new Date(raw);
  if (Number.isNaN(parsed.getTime())) return "";
  const pad = (part) => String(part).padStart(2, "0");
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}`;
}

function timestamp(value) {
  const raw = text(value);
  if (!raw) return null;
  if (/^\d+(?:\.\d+)?$/.test(raw)) {
    const seconds = Number(raw) > 1e11 ? Number(raw) / 1000 : Number(raw);
    return Number.isFinite(seconds) ? seconds * 1000 : null;
  }
  const parsed = new Date(raw).getTime();
  return Number.isFinite(parsed) ? parsed : null;
}

/* ------------------------------------------------------------------ */
/* Workbench                                                           */
/* ------------------------------------------------------------------ */

export function jdCoverageRows(session) {
  const source = session && typeof session === "object" ? session : {};
  const jd = source.jd || {};
  const gap = source.gap || {};
  const report = gap.gap_report || gap || {};
  const profile = jd.profile || {};
  const required = safeList(profile.required_skills)
    .concat(safeList(profile.must_have_skills));
  const nice = safeList(profile.nice_to_have_skills)
    .concat(safeList(profile.nice_to_have));
  const supported = safeList(report.supported_keywords);
  const missing = safeList(report.missing_keywords);
  const strengths = [
    ...safeList(report.strength_matches),
    ...safeList(report.supported_keywords),
  ];
  const misaligned = safeList(report.misaligned_emphasis);
  /* Coverage ✓ is evidence-based only: a JD requirement merely appearing in
   * required/nice lists is not evidence the resume supports it. Only
   * supported_keywords / strength_matches can turn an item into ✓ covered. */
  const evidence = new Set(
    [...supported, ...strengths]
      .map((item) => text(item && item.keyword ? item.keyword : item).toLowerCase())
      .filter(Boolean),
  );
  const gaps = new Set(
    [...missing, ...misaligned]
      .map((item) => text(item && item.keyword ? item.keyword : item).toLowerCase())
      .filter(Boolean),
  );
  const items = [];
  const seen = new Set();
  const add = (label, value) => {
    const key = text(label).toLowerCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    const coveredItem = evidence.has(key) && !gaps.has(key);
    items.push({
      label: text(label),
      value: text(value),
      state: coveredItem ? "covered" : "gap",
    });
  };
  required.forEach((item) => add(item, "JD 必备技能"));
  nice.forEach((item) => add(item, "加分技能"));
  supported.forEach((item) => add(item, "简历有依据"));
  strengths.forEach((item) => add(item, "已有匹配"));
  missing.forEach((item) => add(item, "缺少依据"));
  misaligned.forEach((item) => add(item, "错位强调"));
  return { items, status: jd.status || gap.status || "", ready: jd.status === "ready" };
}

export function jdCoverageHtml(session) {
  const { items, status, ready } = jdCoverageRows(session);
  const coveredCount = items.filter((item) => item.state === "covered").length;
  const rows = items.slice(0, 12).map((item) => `
    <li class="graft-coverage__item" data-graft-coverage-item data-state="${item.state}">
      <span class="graft-coverage__mark" aria-hidden="true">${item.state === "covered" ? "✓" : "△"}</span>
      <span class="graft-coverage__label">${esc(item.label)}</span>
      <span class="small muted">${esc(item.value)}</span>
    </li>`).join("");
  const more = items.length > 12
    ? `<li class="small muted">另有 ${items.length - 12} 项，详见岗位分析。</li>`
    : "";
  const hint = !items.length
    ? ready
      ? "画像已就绪，但没有可逐项核对的技能条目。"
      : "分析完成后，这里按 JD 条目显示 ✓ 已覆盖 / △ 待补。"
    : `✓ ${coveredCount} 项有依据 · △ ${items.length - coveredCount} 项待补`;
  return `<section class="panel graft-coverage" data-graft-coverage aria-label="JD 覆盖核对">
    <div class="panel-head">
      <div><h3>JD 逐条覆盖核对</h3><p>${esc(hint)}</p></div>
      <span class="badge ${status === "ready" ? "badge-green" : "badge-gray"}">${esc(status || "待分析")}</span>
    </div>
    <div class="graft-coverage__summary" data-graft-coverage-count>
      <span class="graft-coverage__summary-label">JD 逐条核对</span>
      <span class="badge badge-green">${coveredCount} / ${items.length} 已覆盖</span>
    </div>
    ${rows ? `<ol class="graft-coverage__list">${rows}${more}</ol>` : ""}
  </section>`;
}

export function blockedDiffsFromSession(session) {
  const alignment = (session && session.alignment) || {};
  return safeList(alignment.invalid_diffs).filter(
    (diff) => diff && diff.is_noop !== true,
  );
}

export function blockedGateHtml(session) {
  const blocked = blockedDiffsFromSession(session);
  const rows = blocked.slice(0, 6).map((diff) => {
    const reason = text(diff.reason) || "缺少可定位的原文依据";
    const original = text(diff.original);
    const proposed = text(diff.proposed);
    return `<li data-graft-blocked-item>
      <strong>${esc(original || "新增条目")}</strong>
      ${proposed && proposed !== original ? `<span class="small muted">建议：${esc(proposed)}</span>` : ""}
      <span class="small" data-graft-blocked-reason>${esc(reason)}</span>
    </li>`;
  }).join("");
  return `<section class="panel graft-blocked" data-graft-blocked-gate aria-label="零幻觉门禁拦截区">
    <div class="panel-head">
      <div>
        <h3>零幻觉门禁拦截区</h3>
        <p>${blocked.length
          ? `${blocked.length} 条无来源改写已被拦截，不会进入定稿；逐条原因见下。`
          : "当前没有无来源改写被拦截。"}</p>
      </div>
      <span class="badge ${blocked.length ? "badge-amber" : "badge-green"}">${blocked.length ? `${blocked.length} 条拦截` : "无拦截"}</span>
    </div>
    ${rows ? `<ol class="graft-blocked__list">${rows}</ol>` : ""}
  </section>`;
}

export function deliveryGuardHtml(job = {}, options = {}) {
  const source = job && typeof job === "object" ? job : {};
  /* API payloads carry Chinese status labels (已拿Offer/拒信/放弃/已投递);
   * canonicalize both Chinese and English aliases before the terminal test. */
  const status = canonicalJobStatus(
    text(source.status_canonical) || text(source.status),
  ).toLowerCase();
  const applied = status === "applied" || Boolean(source.applied_at);
  const snapshots = safeList(options.snapshots);
  const hasDraft = Boolean(text(source.final_draft));
  const jobId = text(source.job_id || options.jobId);
  const terminalConfirmation = ["offer", "withdrawn", "rejected"].includes(status)
    ? "已有终态记录"
    : applied
      ? "可确认后续终态"
      : "投递后确认终态";
  return `<section class="panel graft-guard" data-graft-delivery-guard aria-label="投递守卫操作条">
    <div class="panel-head">
      <div><h3>投递守卫</h3><p>快照、终态与重复拦截只在真实投递事实成立时放行。</p></div>
      <span class="badge ${applied ? "badge-blue" : "badge-gray"}">${applied ? "已记录投递" : "待投递"}</span>
    </div>
    <div class="graft-guard__bar">
      ${jobId && !applied ? `<button class="btn btn-primary btn-sm" type="button" data-action="record-application" data-id="${esc(jobId)}">记录投递</button>` : ""}
      <span class="pill ${hasDraft ? "pill-success" : "pill-neutral"}">${hasDraft ? "定稿已保存" : "尚无定稿"}</span>
      <span class="pill ${snapshots.length ? "pill-success" : "pill-neutral"}">${snapshots.length ? `${snapshots.length} 份投递快照` : "无投递快照"}</span>
      <span class="pill pill-neutral">${terminalConfirmation}</span>
      <span class="pill ${applied ? "pill-warn" : "pill-neutral"}" data-graft-duplicate-guard>${applied ? "重复投递已拦截" : "重复拦截待生效"}</span>
      ${jobId ? `<button class="btn btn-outline btn-sm" type="button" data-action="open-job-timeline" data-id="${esc(jobId)}">查看投递证据</button>` : ""}
    </div>
  </section>`;
}

/* ------------------------------------------------------------------ */
/* Dashboard                                                           */
/* ------------------------------------------------------------------ */

export function todayAppliedCount(jobs, now = new Date()) {
  const today = dayKey(now);
  if (!today) return 0;
  return safeList(jobs).filter((job) => dayKey(job && job.applied_at) === today).length;
}

export function todayAppliedHtml(jobs, now = new Date()) {
  const count = todayAppliedCount(jobs, now);
  return `<div class="metric-cell graft-today" data-graft-today-applied>
    <div class="metric-label">今日投递</div>
    <div class="metric-value">${count} <span>条</span></div>
    <div class="metric-hint">按岗位投递日期统计；历史峰值口径见投递漏斗。</div>
  </div>`;
}

export function railTodayCounts(jobs, now = new Date()) {
  const applied = todayAppliedCount(jobs, now);
  const draft = safeList(jobs).filter((job) => {
    const status = canonicalJobStatus(
      text(job && job.status_canonical) || text(job && job.status),
    ).toLowerCase();
    return status === "draft" && !job.applied_at;
  }).length;
  return { applied, draft };
}

/* 全库口径的侧栏计数：来自 /api/dashboard.kpi（jobs / applied / 其余终态）
 * 或 /api/review.stage_distribution，不用被 limit 截断的岗位列表推算。 */
export function railTotalsFromKpi(kpi = {}) {
  const source = kpi && typeof kpi === "object" ? kpi : {};
  const jobs = Number(source.jobs);
  const applied = Number(source.applied);
  if (!Number.isFinite(jobs) || !Number.isFinite(applied)) return null;
  const others = ["interview", "offer", "declined"].reduce((sum, key) => {
    const value = Number(source[key]);
    return sum + (Number.isFinite(value) ? value : 0);
  }, 0);
  return {
    applied: Math.max(0, Math.round(applied)),
    draft: Math.max(0, Math.round(jobs - applied - others)),
  };
}

export function railTotalsFromStage(stage = {}) {
  const source = stage && typeof stage === "object" ? stage : {};
  const applied = Number(source.applied);
  const draft = Number(source.draft);
  if (!Number.isFinite(applied) || !Number.isFinite(draft)) return null;
  return {
    applied: Math.max(0, Math.round(applied)),
    draft: Math.max(0, Math.round(draft)),
  };
}

let railTotals = null;

function applyRailTotals(totals) {
  const root = document.querySelector("[data-rail-today]");
  if (!root) return;
  const applied = root.querySelector("[data-rail-today-applied]");
  const draft = root.querySelector("[data-rail-today-draft]");
  if (applied) applied.textContent = String(totals.applied);
  if (draft) draft.textContent = String(totals.draft);
}

export function syncRailTodayTotals(totals) {
  if (!totals) return;
  const applied = Number(totals.applied);
  const draft = Number(totals.draft);
  if (!Number.isFinite(applied) || !Number.isFinite(draft)) return;
  railTotals = {
    applied: Math.max(0, Math.round(applied)),
    draft: Math.max(0, Math.round(draft)),
  };
  applyRailTotals(railTotals);
}

export function railQuickJobsHtml(jobs = [], limit = 3) {
  return safeList(jobs)
    .filter((job) => {
      const status = canonicalJobStatus(
        text(job && job.status_canonical) || text(job && job.status),
      ).toLowerCase();
      return job && job.job_id && status === "draft" && !job.applied_at;
    })
    .sort((a, b) => (Number(b.updated_at) || 0) - (Number(a.updated_at) || 0))
    .slice(0, limit)
    .map((job) => `
      <a class="rail-quick-job" href="#/jobs?job=${encodeURIComponent(job.job_id)}">
        <strong>${esc(text(job.title) || "未命名岗位")}</strong>
        <span>${esc(text(job.company) || "未知公司")} · 待投</span>
      </a>`)
    .join("") || '<p class="small muted">暂无待投岗位</p>';
}

export function dashboardFunnelHtml(funnel = {}) {
  const counts = (funnel && funnel.counts) || {};
  const total = Number(counts.jobs) || 0;
  const aligned = Number(counts.aligned) || 0;
  const completion = total ? Math.round((aligned / total) * 100) : 0;
  const segments = [
    {
      label: "跟踪岗位",
      value: total,
      hint: "职位库当前总量",
      tone: "neutral",
    },
    {
      label: "已对齐",
      value: aligned,
      hint: `完成率 ${completion}%`,
      tone: "accent",
    },
    {
      label: "已保存定稿",
      value: Number(counts.drafts) || 0,
      hint: "可直接导出或记录投递",
      tone: "success",
    },
    {
      label: "已记录投递",
      value: Number(counts.applications) || 0,
      hint: "按真实投递记录统计",
      tone: "info",
    },
  ];
  return `
    <div class="dashboard-funnel__head">
      <div><h2>投递漏斗</h2><p>${esc(text(funnel && funnel.note) || "按真实推进状态汇总")}</p></div>
      <details class="dashboard-funnel__more">
        <summary>查看明细</summary>
        <div class="dashboard-funnel__detail">${funnelHtml(funnel)}</div>
      </details>
    </div>
    <div class="dashboard-funnel__segments" data-dashboard-funnel-summary>
      ${segments.map((segment, index) => `
        ${index ? '<span class="dashboard-funnel__arrow" aria-hidden="true">›</span>' : ""}
        <a class="dashboard-funnel__segment dashboard-funnel__segment--${segment.tone}" href="${index === 2 ? "#/jobs?advance=finalized" : index === 3 ? "#/jobs?status=applied" : "#/jobs"}">
          <span>${esc(segment.label)}</span>
          <strong>${esc(segment.value)}</strong>
          <small>${esc(segment.hint)}</small>
        </a>`).join("")}
    </div>`;
}

export function syncRailToday(jobs = [], now = new Date(), options = {}) {
  const root = document.querySelector("[data-rail-today]");
  if (!root) return;
  if (options && options.totals) syncRailTodayTotals(options.totals);
  const counts = railTotals || railTodayCounts(jobs, now);
  applyRailTotals(counts);
  const showQuick = Boolean(options && options.quick);
  const quick = document.querySelector("[data-rail-quick-jobs]");
  const list = document.querySelector("[data-rail-quick-list]");
  if (quick && list) {
    const html = railQuickJobsHtml(jobs, 3);
    list.innerHTML = html;
    quick.hidden = !showQuick || !safeList(jobs).some((job) => {
      const status = canonicalJobStatus(
        text(job && job.status_canonical) || text(job && job.status),
      ).toLowerCase();
      return job && job.job_id && status === "draft" && !job.applied_at;
    });
  }
}

export function dashboardTodayPendingHtml(jobs = [], quick = null, limit = 3) {
  const rows = safeList(jobs)
    .filter((job) => {
      if (!job || !job.job_id) return false;
      if (quick && quick.job_id && job.job_id === quick.job_id) return false;
      const status = canonicalJobStatus(
        text(job.status_canonical) || text(job.status),
      ).toLowerCase();
      return status === "draft" && !job.applied_at;
    })
    .sort((a, b) => (Number(b.updated_at) || 0) - (Number(a.updated_at) || 0))
    .slice(0, limit);
  return rows.length
    ? rows.map((job) => `
      <div class="dashboard-pending__row">
        <div>
          <strong>${esc(text(job.title) || "未命名岗位")}</strong>
          <span>${esc(text(job.company) || "未知公司")} · ${esc(text(job.next_step) || "待推进")}</span>
        </div>
        <a class="btn btn-outline btn-sm" href="#/workspace/${encodeURIComponent(job.job_id)}">去对齐</a>
      </div>`).join("")
    : '<p class="small muted">暂无待投岗位。</p>';
}

/* ------------------------------------------------------------------ */
/* Jobs                                                                */
/* ------------------------------------------------------------------ */

export function isLongOpen(job, now = new Date(), days = LONG_OPEN_DAYS) {
  const source = job && typeof job === "object" ? job : {};
  const status = canonicalJobStatus(
    text(source.status_canonical) || text(source.status),
  ).toLowerCase();
  if (status === "applied" || source.applied_at) return false;
  const openedAt = timestamp(source.created_at) || timestamp(source.updated_at);
  if (openedAt == null) return false;
  return now.getTime() - openedAt >= days * 86400000;
}

export function longOpenBadge(job, now = new Date()) {
  if (!isLongOpen(job, now)) return "";
  return '<span class="badge badge-amber" data-graft-long-open title="久开岗位可能已经招满，投递前请先核实">久开 · 可能已招满</span>';
}

export function jobQuickCardHtml(job) {
  const source = job && typeof job === "object" ? job : {};
  const jobId = text(source.job_id);
  const title = text(source.title) || "未命名岗位";
  const company = text(source.company) || "未知公司";
  const location = text(source.location) || "城市未填";
  const score = source.match_score == null || source.match_score === ""
    ? "—"
    : Math.round(Number(source.match_score));
  const scoreText = Number.isNaN(Number(score)) ? "—" : score;
  return `<div class="graft-quick-card" data-graft-quick-card data-job-id="${esc(jobId)}">
    <div><strong>${esc(title)}</strong><span class="small muted">${esc(company)} · ${esc(location)}</span></div>
    <span class="badge badge-blue" title="规则/AI 匹配分，口径见岗位详情">匹配 ${esc(String(scoreText))}</span>
    ${longOpenBadge(source)}
    ${jobId ? `<button class="btn btn-ghost btn-sm" type="button" data-action="graft-job-detail" data-graft-quick-open data-id="${esc(jobId)}">快捷查看</button>` : ""}
  </div>`;
}

/* ------------------------------------------------------------------ */
/* Resume center                                                       */
/* ------------------------------------------------------------------ */

export const RESUME_VERSION_LIBRARY = [
  { key: "ai", name: "AI 应用开发版", hint: "面向 AI 应用与 Agent 工程岗位" },
  { key: "backend", name: "后端全栈版", hint: "面向服务端与全栈工程岗位" },
  { key: "agent", name: "Agent·RAG 版", hint: "面向检索增强与智能体岗位" },
  { key: "java", name: "Java 版", hint: "面向 Java 服务端岗位" },
];

/* 四类方向的真实简历标题/正文匹配词表。只做方向归类，不生成数据：
 * "ai" 只认「AI 应用 / 人工智能」这类语义词组，避免子串误中 "Main 后端"。 */
const VERSION_MATCH_HINTS = {
  ai: [
    ["ai 应用开发", 12],
    ["ai应用开发", 12],
    ["ai 应用", 6],
    ["ai应用", 6],
    ["人工智能应用", 6],
    ["大模型应用", 5],
    ["大模型", 3],
    ["llm", 2],
  ],
  backend: [
    ["后端全栈", 12],
    ["后端开发", 9],
    ["后端工程师", 9],
    ["服务端", 6],
    ["全栈开发", 6],
    ["全栈", 5],
    ["后端", 4],
  ],
  agent: [
    ["agent·rag", 16],
    ["rag", 9],
    ["agent 研发", 9],
    ["agent研发", 9],
    ["智能体", 8],
    ["agent", 6],
    ["大模型", 3],
  ],
  java: [
    ["java 后台", 11],
    ["java后台", 11],
    ["java 全栈", 10],
    ["java全栈", 10],
    ["java 后端", 8],
    ["java后端", 8],
    ["java 开发", 6],
    ["java开发", 6],
    ["java", 4],
  ],
};

function versionRules(version, max = 3) {
  const content = text(version && version.content);
  const explicit = safeList(version && version.project_rules)
    .map((rule) => text(rule && rule.title ? rule.title : rule))
    .filter(Boolean);
  if (explicit.length) return explicit.slice(0, max);
  const rawLines = content.split(/\n+/).map((line) => line.trim()).filter(Boolean);
  const bulletLines = rawLines
    .filter((line) => /^([-*+•]|\d+[.)、])\s+/.test(line))
    .map((line) => line.replace(/^([-*+•]|\d+[.)、])\s+/, "").replace(/^[#*+\-\s]+/, "").trim())
    .filter(Boolean);
  if (bulletLines.length) return bulletLines.slice(0, max);
  const title = text(version && version.title).toLowerCase();
  return rawLines
    .map((line) => line.replace(/^[#*+\-\s]+/, "").trim())
    .filter((line) => line && line.toLowerCase() !== title && line !== "项目规则")
    .slice(0, max);
}

function hintScore(value, hints) {
  const haystack = text(value).toLowerCase();
  if (!haystack) return 0;
  return hints.reduce(
    (score, [keyword, weight]) => (haystack.includes(keyword) ? score + weight : score),
    0,
  );
}

function matchResume(resumes, version, used = new Set()) {
  const key = text(version && version.key).toLowerCase();
  const name = text(version && version.name);
  const lowerName = name.toLowerCase();
  const stem = lowerName.replace(/\s*版$/, "").trim();
  const hints = VERSION_MATCH_HINTS[key] || [];
  let best = null;
  let bestScore = 0;
  safeList(resumes).forEach((resume) => {
    if (!resume || used.has(resume.resume_id)) return;
    const title = text(resume.title);
    if (!title) return;
    const lowerTitle = title.toLowerCase();
    let score = 0;
    if (lowerTitle === lowerName || (stem && lowerTitle.startsWith(stem))) {
      score += 100;
    }
    score += hintScore(title, hints) * 2;
    score += hintScore(String(resume.content || "").slice(0, 1200), hints);
    if (score <= 0) return;
    /* 有真实诊断时多为更完整的主简历；只在同分时起偏好作用。 */
    if (resume.latest_diagnosis && resume.latest_diagnosis.score != null) score += 1;
    if (score > bestScore || (score === bestScore && best == null)) {
      best = resume;
      bestScore = score;
    }
  });
  return best;
}

function assignVersionResumes(resumes) {
  const used = new Set();
  const assignments = {};
  RESUME_VERSION_LIBRARY.forEach((version) => {
    const resume = matchResume(resumes, version, used);
    assignments[version.key] = resume;
    if (resume && resume.resume_id) used.add(resume.resume_id);
  });
  return assignments;
}

export function versionLibraryHtml(resumes = []) {
  let preferredId = "";
  try {
    preferredId = String(localStorage.getItem("resualign.currentResumeId") || "");
  } catch {
    preferredId = "";
  }
  const assignments = assignVersionResumes(resumes);
  const matchedResumes = RESUME_VERSION_LIBRARY
    .map((version) => assignments[version.key])
    .filter(Boolean);
  const currentResume =
    matchedResumes.find((resume) => resume.resume_id === preferredId) ||
    matchedResumes.find((resume) => resume.in_use) ||
    matchedResumes[0] ||
    null;
  const cards = RESUME_VERSION_LIBRARY.map((version) => {
    const resume = assignments[version.key] || null;
    const rules = versionRules(resume || {});
    const items = rules.length
      ? rules.map((rule) => `<li>${esc(rule)}</li>`).join("")
      : [1, 2, 3]
          .map(() => '<li class="graft-skeleton-line" aria-hidden="true"></li>')
          .join("");
    const placeholder = resume ? "" : '<p class="small muted">尚未沉淀项目规则（最多 3 条）</p>';
    const isCurrent = Boolean(
      resume && currentResume && resume.resume_id === currentResume.resume_id,
    );
    const hasDiagnosis = Boolean(
      resume && resume.latest_diagnosis && resume.latest_diagnosis.score != null,
    );
    const scoreValue = hasDiagnosis
      ? Number(resume.latest_diagnosis.score)
      : Number.NaN;
    const atsText = Number.isFinite(scoreValue)
      ? `ATS ${Math.max(0, Math.min(100, Math.round(scoreValue)))}`
      : "ATS 未诊断";
    const countLabel = resume ? `项目清单 ${Math.min(3, rules.length || 3)} 条` : "待创建";
    const actions = resume
      ? `
        ${isCurrent
          ? '<span class="badge badge-green" data-graft-version-current>当前</span>'
          : `<button class="btn btn-primary btn-sm" type="button" data-action="set-current-resume" data-id="${esc(resume.resume_id)}">设为当前</button>`}
        <button class="btn btn-outline btn-sm" type="button" data-action="export-resume-md" data-id="${esc(resume.resume_id)}">导出</button>
        <button class="btn btn-ghost btn-sm" type="button" data-action="open-resume-archive" data-id="${esc(resume.resume_id)}" data-resume-history="1">版本历史</button>`
      : `<button class="btn btn-outline btn-sm" type="button" data-action="new-resume">创建此版本</button>`;
    return `<article class="graft-version-card${resume ? "" : " is-skeleton"}${isCurrent ? " is-current" : ""}" data-graft-version="${esc(version.key)}">
      <div class="graft-version-card__head">
        <strong>${esc(version.name)}</strong>
        <span class="badge ${isCurrent ? "badge-green" : resume ? "badge-blue" : "badge-gray"}">${resume ? (isCurrent ? `当前 · v${esc(resume.current_version || 1)}` : `v${esc(resume.current_version || 1)}`) : "未创建"}</span>
      </div>
      <p class="small muted">${esc(version.hint)}</p>
      ${resume ? `<div class="graft-version-card__meta">
        <span class="badge ${atsText === "ATS 未诊断" ? "badge-gray" : "badge-blue"}">${esc(atsText)}</span>
        <span class="small muted">${esc(countLabel)}</span>
      </div>` : ""}
      <ol class="graft-version-card__rules">${items}</ol>
      ${placeholder}
      <div class="graft-version-card__actions">${actions}</div>
    </article>`;
  }).join("");
  const readyCount = matchedResumes.length;
  return `<section class="graft-version-library" data-graft-version-library aria-label="简历版本库">
    <div class="graft-version-library__head">
      <h3>版本库</h3>
      <p>四类岗位方向各一卡；每版只保留最多 3 条项目规则。</p>
    </div>
    <div class="graft-version-library__grid">${cards}</div>
    <div class="graft-version-rules-bar" data-graft-version-rules>
      <span>每版最多 3 个项目 · 按 JD 类型换序，不整体重写；项目顺序即叙事顺序</span>
      <span class="badge ${readyCount === RESUME_VERSION_LIBRARY.length ? "badge-green" : "badge-gray"}">${readyCount === RESUME_VERSION_LIBRARY.length ? "4 版合规" : `${readyCount} / ${RESUME_VERSION_LIBRARY.length} 版已沉淀`}</span>
    </div>
  </section>`;
}

/* ------------------------------------------------------------------ */
/* Settings                                                            */
/* ------------------------------------------------------------------ */

export function balanceTier(status = {}) {
  const data = status && typeof status === "object" ? status : {};
  const daily = data.daily && typeof data.daily === "object" ? data.daily : {};
  if (data._degraded) return { key: "unknown", label: "状态未加载", detail: "刷新后重试" };
  if (daily.blocked === true || daily.remaining === 0) {
    return { key: "blocked", label: "已达今日上限", detail: `今日 ${daily.calls ?? "—"} 次调用` };
  }
  if (!data.api_key_configured) {
    return { key: "unconfigured", label: "未配置模型", detail: "先连接 AI 助手" };
  }
  if (daily.cap != null) {
    return { key: "metered", label: "额度内", detail: `剩余 ${daily.remaining ?? "—"} / ${daily.cap} 次` };
  }
  return { key: "unlimited", label: "未设日上限", detail: `今日 ${daily.calls ?? 0} 次调用` };
}

export function balanceTierHtml(status = {}) {
  const data = status && typeof status === "object" ? status : {};
  const daily = data.daily && typeof data.daily === "object" ? data.daily : {};
  const tier = balanceTier(status);
  const asCount = (value) => {
    if (value == null || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? Math.max(0, Math.round(number)) : null;
  };
  const calls = asCount(daily.calls);
  const cap = asCount(daily.cap);
  const remaining = asCount(daily.remaining);
  let fill = 0;
  let meterText = "未设每日上限";
  if (tier.key === "metered" && cap) {
    const used = calls != null ? calls : Math.max(0, cap - (remaining == null ? cap : remaining));
    fill = Math.max(0, Math.min(100, Math.round((used / cap) * 100)));
    meterText = `${used} / ${cap} 次`;
  } else if (tier.key === "blocked") {
    fill = 100;
    meterText = cap && calls != null ? `${calls} / ${cap} 次` : `今日 ${calls == null ? "—" : calls} 次调用`;
  } else if (tier.key === "unconfigured") {
    meterText = "未配置模型";
  } else if (tier.key === "unknown") {
    meterText = "状态未加载";
  } else if (calls != null) {
    meterText = `今日 ${calls} 次调用`;
  }
  const fillTone = tier.key === "blocked" ? " is-blocked" : cap ? "" : " is-unbounded";
  const detailText =
    tier.key === "unlimited"
      ? "未设每日上限，不显示估算余额。"
      : tier.key === "blocked" && cap == null
        ? "已达今日上限；今日调用次数见下方状态。"
        : tier.detail;
  return `<section class="panel graft-balance" data-graft-balance aria-label="余额分型">
    <div class="panel-head">
      <div><h3>余额分型</h3><p>按真实运行状态区分，不显示估算余额。</p></div>
      <span class="badge ${tier.key === "blocked" ? "badge-red" : tier.key === "unknown" ? "badge-gray" : "badge-green"}">${esc(tier.label)}</span>
    </div>
    <p class="small muted" data-graft-balance-detail>${esc(detailText)}</p>
    <div class="graft-balance__meter" data-graft-balance-meter role="progressbar" aria-label="今日调用额度" aria-valuemin="0" aria-valuemax="${cap ?? 100}" aria-valuenow="${tier.key === "blocked" ? (cap ?? 100) : (calls ?? 0)}">
      <div class="graft-balance__track"><i class="graft-balance__fill${fillTone}" style="--fill:${fill}%"></i></div>
      <div class="graft-balance__meta"><span>${esc(meterText)}</span><span>${cap ? `${fill}%` : "未设上限"}</span></div>
    </div>
  </section>`;
}

export function settingsAuthCardHtml(auth = {}) {
  const data = auth && typeof auth === "object" ? auth : {};
  const authenticated = Boolean(data.authenticated);
  const unavailable = Number(data.status) === 401;
  const degraded = Boolean(data.degraded || data._degraded);
  const personalMode = data.personalMode !== false;
  const stateLabel = unavailable
    ? "401 未授权"
    : degraded
      ? "状态加载失败"
      : authenticated ? "已认证" : "本地个人模式";
  const badgeClass = unavailable
    ? "badge-red"
    : degraded
      ? "badge-amber"
      : authenticated ? "badge-green" : "badge-gray";
  const detail = unavailable
    ? "请登录后重试；本页不会用全 0 数据冒充加载成功。"
    : degraded
      ? "状态加载失败；若为认证部署请重新登录。"
      : authenticated
        ? "当前会话已认证。"
        : "当前部署允许匿名使用；无需登录。";
  const email = text(data.email);
  const modeLabel = authenticated
    ? email || "当前账号已登录"
    : personalMode
      ? "本地 · 个人模式"
      : "需要登录";
  return `<section class="panel graft-auth" data-graft-auth-card aria-label="401 状态卡">
    <div class="panel-head">
      <div><h3>登录与个人模式</h3><p>认证模式与本地个人模式分别显示，不把未登录伪装成空数据。</p></div>
      <span class="badge ${badgeClass}">${esc(stateLabel)}</span>
    </div>
    <div class="graft-auth__rows">
      <div><span>账号</span><strong>${esc(modeLabel)}</strong></div>
      <div><span>部署模式</span><strong>${esc(personalMode ? "本地 · 个人模式" : "认证模式")}</strong></div>
    </div>
    ${unavailable ? '<div class="graft-auth__alert" data-graft-auth-401>账号会话已过期（401）：请重新登录，数据不会被全 0 数据冒充。</div>' : ""}
    ${!authenticated && !personalMode ? '<button class="btn btn-primary btn-sm" type="button" data-action="open-login">去登录</button>' : ""}
    <p class="small muted">${detail}</p>
  </section>`;
}

export function localDataCardHtml(status = {}, settings = {}) {
  const data = status && typeof status === "object" ? status : {};
  const config = settings && typeof settings === "object" ? settings : {};
  const jobTable =
    config.job_table && typeof config.job_table === "object"
      ? config.job_table
      : {};
  const count = (value) => {
    const number = Number(value);
    return Number.isFinite(number) && number >= 0 ? String(Math.round(number)) : "—";
  };
  const path = text(jobTable.path);
  const jdDir = text(jobTable.jd_dir);
  return `<section class="panel graft-local-data" data-graft-local-data aria-label="本地数据">
    <div class="panel-head">
      <div>
        <h3>本地数据</h3>
        <p>SQLite · 运行环境管理</p>
      </div>
      <span class="badge badge-gray">本地</span>
    </div>
    <div class="graft-local-data__rows">
      ${path
        ? `<div class="graft-local-data__wide"><span>岗位总表 CSV</span><code>${esc(path)}</code></div>`
        : '<div class="graft-local-data__wide"><span>数据目录</span><strong>RESUALIGN_DATA_DIR</strong></div>'}
      ${jdDir ? `<div class="graft-local-data__wide"><span>JD 库目录</span><code>${esc(jdDir)}</code></div>` : ""}
      <div><span>岗位</span><strong>${esc(count(data.job_count))}</strong></div>
      <div><span>主简历</span><strong>${esc(count(data.resume_count))}</strong></div>
      <div><span>投递记录</span><strong>${esc(count(data.application_count))}</strong></div>
    </div>
  </section>`;
}

export function themePanelHtml(mode = "system") {
  const active = mode === "light" || mode === "dark" ? mode : "system";
  const options = [
    ["light", "浅色", icon("sun", 16)],
    ["dark", "深色", icon("moon", 16)],
    ["system", "跟随系统", icon("compass", 16)],
  ];
  return `<section class="panel graft-theme" data-graft-theme aria-label="主题">
    <div class="panel-head">
      <div><h3>主题</h3><p>与顶栏明暗开关同步</p></div>
    </div>
    <div class="graft-theme__options" role="group" aria-label="主题选择">
      ${options.map(([value, label, glyph]) => `<button class="graft-theme__option${active === value ? " is-active" : ""}" type="button" data-action="set-theme-mode" data-theme-mode="${value}" aria-pressed="${active === value}">${glyph}<span>${label}</span></button>`).join("")}
    </div>
  </section>`;
}

export function settingsGuardrailHtml() {
  return `<section class="panel graft-settings-guardrail" data-graft-settings-guardrail aria-label="维护">
    <div class="panel-head">
      <div><h3>维护</h3><p>整库备份、还原与推荐索引重建；只操作本地数据。</p></div>
      <div class="row">
        <button class="btn btn-outline btn-sm" type="button" data-action="export-jobs-backup">整库备份</button>
        <button class="btn btn-ghost btn-sm" type="button" data-action="show-backup-guide">还原指引</button>
      </div>
    </div>
    <div class="graft-settings-guardrail__rows">
      <div class="graft-settings-guardrail__row">
        <div><strong>整库备份与还原</strong><span>导出岗位库 JSON；还原步骤见弹窗指引，不改数据库结构。</span></div>
        <button class="btn btn-ghost btn-sm" type="button" data-action="show-backup-guide">查看</button>
      </div>
      <div class="graft-settings-guardrail__row">
        <div><strong>重建推荐索引</strong><span>用于「按简历推荐」；只重算索引，不删岗位与简历。</span></div>
        <button class="btn btn-ghost btn-sm" type="button" data-action="rebuild-embeddings">重建</button>
      </div>
      <div class="graft-settings-guardrail__row">
        <div><strong>恢复默认设置</strong><span>仅重置 AI 连接配置与分类词表；不影响 LLM 节点、Token 与岗位数据。</span></div>
        <button class="btn btn-ghost btn-sm" type="button" data-action="reset-settings">查看</button>
      </div>
    </div>
  </section>`;
}
