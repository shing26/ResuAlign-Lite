/* ResuAlign v3 Dashboard: metric strip + quick continue + skill gaps.
   All values are derived from the live API, never hard-coded. */
import { alignmentStatusLabel, api, esc, formatDate, jobStatusLabel, state } from "./events.js";
import {
  alignmentOutcomeKind,
  atsHealthScoreLevel,
  atsHealthTone,
  dashboardAlignmentCounts,
  dashboardEmptyGuideHtml,
  funnelHtml,
  shortenGapPhrase,
  skillGapHtml,
} from "./format.js";
import { icon } from "./icons.js";
import {
  dashboardFunnelHtml,
  dashboardTodayPendingHtml,
  railTodayCounts,
  railTotalsFromKpi,
  syncRailToday,
  todayAppliedHtml,
} from "./graft.js";

function escAttr(value) {
  return esc(String(value ?? ""));
}

function toNumber(value) {
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? Math.round(n) : 0;
}

function diagnosisFromSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== "object") return null;
  const result = snapshot.result || {};
  return result.diagnosis || result || null;
}

function scoreTone(score) {
  if (score == null) return "";
  const tone = atsHealthTone(score);
  return tone === "high" ? "ord-5" : tone === "mid" ? "ord-4" : "ord-1";
}

function jobStatusTone(status) {
  const canonical = String(status || "").toLowerCase();
  if (canonical === "offer") return "success";
  if (canonical === "interview") return "info";
  if (canonical === "withdrawn") return "danger";
  if (canonical === "applied") return "accent";
  return "neutral";
}

function syncRailFunnel(kpi) {
  const root = document.querySelector("[data-rail-funnel]");
  if (!root) return;
  const applied = document.querySelector("[data-rail-funnel-applied]");
  const interview = document.querySelector("[data-rail-funnel-interview]");
  if (applied) applied.textContent = toNumber(kpi.applied);
  if (interview) interview.textContent = toNumber(kpi.interview);
  root.hidden = false;
}

/* 认证模式（RESUALIGN_PERSONAL_MODE=0）下 401 必须显式落错误态：之前这里
 * 用裸 fetch，401 时 payload 保持 defaults，页面把「没登录」画成「全 0 没数据」。
 * state.personal 为 false 表示当前部署要求登录；个人模式不会走到这里。 */
function isAuthFailure(error) {
  return Boolean(error && error.status === 401 && !state.personal);
}

function renderDashboardError(container, error) {
  const auth = isAuthFailure(error);
  const reason = error && error.message ? String(error.message) : "未知错误";
  container.innerHTML = `
    <div class="view view-scroll dashboard-view">
      <div class="panel main-pane" ${auth ? "data-dashboard-auth-error" : "data-dashboard-load-error"} role="alert">
        <div class="panel-head">
          <div>
            <h2>${auth ? "未登录或无权限" : "驾驶舱数据加载失败"}</h2>
            <p>${auth ? "当前部署要求登录后访问，驾驶舱没有可展示的真实数据。" : "读取驾驶舱数据时出错；这里不是空数据，而是尚未加载成功。"}</p>
          </div>
        </div>
        <div class="panel-body">
          <p class="muted small">${auth ? "登录成功后本页会自动重新加载。" : esc(reason)}</p>
          <div class="row">
            ${auth
              ? '<button class="btn btn-primary btn-sm" type="button" data-action="open-login">登录</button>'
              : '<button class="btn btn-primary btn-sm" type="button" data-action="reload">重试</button>'}
          </div>
        </div>
      </div>
    </div>`;
}

export async function renderDashboard(container) {
  const defaults = {
    kpi: {
      resumes: 0,
      jobs: 0,
      applied: 0,
      interview: 0,
      offer: 0,
      declined: 0,
    },
    skill_gaps: [],
    quick_continue: null,
    quality: null,
  };
  let payload = defaults;
  let jobs = [];
  let resumes = [];
  try {
    /* AC1：受保护接口统一走 api()——带 Bearer、401 弹登录框、错误带 status。
     * 任一请求失败都不能退回 defaults 冒充空数据（AC2），直接落错误态。 */
    const [dashboardData, jobsData, resumesData] = await Promise.all([
      api("/api/dashboard"),
      api("/api/jobs?limit=500"),
      api("/api/master-resumes"),
    ]);
    payload = { ...defaults, ...(dashboardData || {}) };
    jobs = Array.isArray(jobsData) ? jobsData : [];
    resumes = Array.isArray(resumesData) ? resumesData : [];
  } catch (error) {
    console.warn("Dashboard load failed", error);
    renderDashboardError(container, error);
    return;
  }

  const kpi = { ...defaults.kpi, ...(payload.kpi || {}) };
  const jobsTotal = toNumber(kpi.jobs) || jobs.length;
  const resumeList = Array.isArray(resumes) ? resumes : [];

  /* B7-F：#111 / ADR-0041 决定 5 的口径不变（只数 usable≥1），但分子改由
   * 服务端全库计数提供——原来用 /api/jobs?limit=500 的前 500 条重算，岗位
   * 超过 500 时完成率被系统性低估。旧服务端缺 kpi.aligned/no_gap 时，
   * format.js 的纯函数退回已载入列表，并把 scope 标成「仅统计已载入的 N 条」。 */
  const alignmentCounts = dashboardAlignmentCounts(kpi, jobs);
  const alignedCount = alignmentCounts.aligned;
  const noGapCount = alignmentCounts.noGap;
  const completionRate =
    jobsTotal > 0 ? Math.round((alignedCount / jobsTotal) * 100) : 0;

  const currentResume = Array.isArray(resumes)
    ? resumes.find((resume) => resume && resume.latest_diagnosis) ||
      resumes[0] ||
      null
    : null;
  const diagnosis =
    (currentResume && currentResume.latest_diagnosis) ||
    (state.diagnosis &&
      currentResume &&
      currentResume.latest_diagnosis_job_id &&
      state.diagnosis.job_id === currentResume.latest_diagnosis_job_id
      ? diagnosisFromSnapshot(state.diagnosis)
      : null);
  const rawScore = diagnosis && Number(diagnosis.score);
  const atsScore =
    Number.isFinite(rawScore) && rawScore >= 0
      ? Math.round(Math.min(100, rawScore))
      : null;
  const emptyGuide = jobsTotal === 0 && resumeList.length === 0
    ? dashboardEmptyGuideHtml()
    : "";

  const quality = payload.quality || null;
  /* D4（2026-10-22 审计）：「已完成对齐」是全量口径、「已优化条目」是近 7 天口径，
   * 原来只有后者标了时间窗，两个数字并排像自相矛盾（22 对齐却 0 产出）。
   * 这里把两个口径都写明；quality.diffs_total===0 时不再输出「采纳 0/0 条建议」
   * 这种除零文案（读起来像 bug），改成「近 N 天暂无建议记录」。 */
  const qualityHint = (() => {
    if (!quality) return "";
    const days = toNumber(quality.window_days) || 7;
    const saves = toNumber(quality.saves);
    const total = toNumber(quality.diffs_total);
    if (total === 0) {
      return `近 ${days} 天暂无建议记录${saves ? ` · 定稿 ${saves} 次` : ""}`;
    }
    const accepted = toNumber(quality.diffs_accepted);
    return `近 ${days} 天 · 定稿 ${saves} 次 · 采纳 ${accepted}/${total} 条建议`;
  })();
  const atsTone = scoreTone(atsScore);
  const atsLabel = atsScore == null ? "未诊断" : atsHealthScoreLevel(atsScore);
  const atsMeter = atsScore == null
    ? ""
    : `<div class="metric-meter">
        <span class="meter ${atsTone}" role="img" aria-label="ATS 分数 ${escAttr(atsScore)} 分，${escAttr(atsLabel)}"><span class="meter__fill" style="--fill:${escAttr(atsScore)}%"></span></span>
        <span class="metric-meter__label">${escAttr(atsLabel)}</span>
      </div>`;
  const kpiCards = `
    <div class="metric-cell" data-kpi="jobs">
      <div class="metric-label">跟踪岗位</div>
      <div class="metric-value">${escAttr(jobsTotal)} <span>个</span></div>
      <div class="metric-hint" data-graft-kpi-dedup>状态分布统一见上方「投递漏斗」，此处不再重复计数。</div>
    </div>
    <div class="metric-cell" data-kpi="aligned">
      <div class="metric-label">已完成对齐</div>
      <div class="metric-value"><a class="metric-link" href="#/jobs" title="打开职位库，用「工作状态」筛选已对齐" aria-label="打开职位库查看已对齐的岗位">${escAttr(alignedCount)} <span>/ ${escAttr(jobsTotal)}</span></a></div>
      <div class="metric-hint">${escAttr(alignmentCounts.scope)} · 完成率 ${escAttr(completionRate)}%<br>有可用改写的岗位 / 全部岗位${noGapCount ? ` · 无缺口 ${escAttr(noGapCount)}` : ""}</div>
    </div>
    <div class="metric-cell" data-kpi="ats">
      <div class="metric-label">主简历 ATS</div>
      <div class="metric-value"><a class="metric-link" href="#/resume/list" title="打开简历中心查看诊断" aria-label="打开简历中心查看 ATS 诊断">${atsScore == null ? "—" : escAttr(atsScore)}</a></div>
      ${atsMeter}
      <div class="metric-hint">${atsScore == null ? "未诊断" : `${escAttr(currentResume ? currentResume.title : "主简历")} · v${escAttr(currentResume ? currentResume.current_version : 1)}`}</div>
    </div>
    <div class="metric-cell" data-kpi="quality" ${quality ? "" : "hidden"}>
      <div class="metric-label">已优化条目</div>
      <div class="metric-value"><a class="metric-link" href="#/resume/list" title="打开简历中心查看优化记录" aria-label="打开简历中心查看已优化条目">${quality && quality.diffs_accepted != null ? `${escAttr(quality.diffs_accepted)}<span> 条</span>` : "—"}</a></div>
      <div class="metric-hint">${qualityHint}</div>
    </div>`;

  const quick = payload.quick_continue || null;
  const qStatus = quick && quick.alignment_status;
  /* P1-3（03-AIE/01-GPM P1-3、02-UID ③-6）：快速继续卡消费 alignment_status
   * 分型渲染 —— failed/canceled/expired 必须红示失败，不能再看成「待分析」
   * 蓝主按钮（点进去才撞红横幅）。 */
  const qFailed = ["failed", "canceled", "expired"].includes(qStatus);
  const qBusy = ["running", "queued"].includes(qStatus);
  const qKind = quick ? alignmentOutcomeKind(quick) : "";
  const qStatusLabel =
    qKind === "no_safe_rewrite"
      ? "无安全改写"
      : qKind === "no_gap"
        ? "无需改写"
        : alignmentStatusLabel(qStatus);
  let quickRowClass = "";
  let quickBadgeClass = "pill-warn";
  let quickBadgeLabel = alignmentStatusLabel(qStatus);
  let quickBtnClass = "btn btn-primary btn-sm";
  let quickBtnLabel = "继续";
  let quickBtnExtra = "";
  if (qFailed && qKind === "no_safe_rewrite") {
    quickBadgeClass = "badge badge-amber";
    quickBadgeLabel = "无安全改写 · 查看证据";
    quickBtnClass = "btn btn-outline btn-sm";
    quickBtnLabel = "查看证据";
  } else if (qFailed) {
    quickRowClass = " quick-row--failed";
    quickBadgeClass = "badge badge-red";
    quickBadgeLabel = "上次失败 · 重新运行";
    quickBtnClass = "btn btn-danger-solid btn-sm";
    quickBtnLabel = "重新运行";
    /* Module 5: show failure_detail (with code) when available. */
    if (quick.failure_detail) {
      quickBadgeLabel = `上次失败 · 对齐未完成`;
    }
  } else if (quick && quick.next_action === "pending_draft") {
    /* 待定稿是唯一「再走一步就完成」的状态：建议已生成、只差采纳。
     * 卡片仍是单行，只换徽标与主按钮文案（契约 §6 决定 18）。
     * 必须排在通用 succeeded 分支之前：待定稿的 alignment_status 也是
     * succeeded，否则永远走不到这里。 */
    quickBadgeClass = "badge badge-green";
    quickBadgeLabel = "待定稿";
    quickBtnClass = "btn btn-primary btn-sm";
    quickBtnLabel = "审建议";
  } else if (qStatus === "succeeded" && qKind === "no_gap") {
    quickBadgeClass = "badge badge-amber";
    quickBadgeLabel = "无需改写";
    quickBtnClass = "btn btn-outline btn-sm";
    quickBtnLabel = "查看";
  } else if (qStatus === "succeeded") {
    quickBadgeClass = "badge badge-green";
    quickBadgeLabel = "已对齐";
    quickBtnClass = "btn btn-outline btn-sm";
    quickBtnLabel = "查看";
  } else if (qBusy) {
    quickBadgeClass = "badge badge-blue";
    quickBadgeLabel = "分析中";
    quickBtnClass = "btn btn-primary btn-sm is-loading";
    quickBtnLabel = "分析中";
    quickBtnExtra = ' aria-disabled="true"';
  }
  const quickHref = qBusy || !quick
    ? ""
    : `href="#/workspace/${encodeURIComponent(quick.job_id)}"`;
  const quickHtml = quick && quick.job_id
    ? `
      <div class="quick-row${quickRowClass}" data-quick-continue>
        <div class="quick-main">
          <div class="quick-title">${escAttr(quick.title || "未命名岗位")}</div>
          <div class="quick-meta">${escAttr(quick.company || "未知公司")} · ${escAttr(qStatusLabel)}</div>
        </div>
        <div class="quick-right">
          <span class="${quickBadgeClass}">${escAttr(quickBadgeLabel)}</span>
          <a class="${quickBtnClass}" ${quickHref}${quickBtnExtra}>${escAttr(quickBtnLabel)}</a>
        </div>
      </div>`
    : `
      <div class="quick-row" data-quick-continue>
        <div class="quick-main">
          <div class="quick-title">暂无待继续的对齐任务</div>
          <div class="quick-meta">到职位库粘贴 JD，或从完整工作台继续处理。</div>
        </div>
      </div>`;

  const gaps = Array.isArray(payload.skill_gaps) ? payload.skill_gaps : [];
  /* PM 评审（2026-09-01）颜色倒挂修复：高缺口=红（急需补），低缺口=中性。
   * 统一走 format.js skillGapHtml（原内联实现把峰值行标中性、低缺口全红），
   * 技能名沿用 shortenGapPhrase 截断。 */
  const normalizedGaps = gaps.map((gap) => ({
    ...gap,
    skill: shortenGapPhrase(gap.skill || "未命名技能"),
  }));
  /* 首屏只列需求最高的 2 项，避免右栏把「今日待投」挤出 1280x800；
   * 总数在下方说明，未删任何数据。 */
  const topGaps = normalizedGaps.slice(0, 2);
  const gapHtml = skillGapHtml(topGaps, undefined, { variant: "table" });
  /* D6（2026-10-22 审计）：原「技能缺口」只给全库需求频次，既不说「我缺什么」
   * 也不给下一步（接口契约只有 {skill,count}，前端拿不到 covered 字段）。
   * 短期纯前端方案：改叫「岗位高频技能」（数据确实来自全库岗位画像），
   * 底部给一条主 CTA，把「看数字」接到工作台的「拿主简历对比」动作上。 */
  const skillCtaHref =
    quick && quick.job_id
      ? `#/workspace/${encodeURIComponent(quick.job_id)}`
      : "#/workspace";
  /* gapHtml 自带 data-skill-gaps，外层保留同名容器（事件委托/测试都认它）。
   * 无数据时 format.js 返回纯文本空态，用非 flush 的 panel-body 才有内边距。 */
  const gapPanelClass = topGaps.length
    ? "panel-body panel-body--flush skill-gap-panel"
    : "panel-body skill-gap-panel";

  /* D7（2026-10-23，审计 D7）：星座图口径 —— 原来纯按 updated_at 排序，唯一一条
     已投递岗位会被挤出前 5，漏斗有进展却永远不出现。现在把「有投递进展」的岗位
     固定排在动态顶部（同组内仍按更新时间倒序），其余按更新时间。 */
  const reachedStatuses = new Set(["applied", "interview", "offer"]);
  const reached = (job) => reachedStatuses.has(String(job.status || "").toLowerCase());
  const recentJobs = jobs
    .filter((job) => job && job.job_id)
    /* PM 评审：与快速继续结构性重复——动态里跳过快速继续那条 */
    .filter((job) => job.job_id !== (quick && quick.job_id))
    .sort((a, b) => {
      const aReached = reached(a) ? 1 : 0;
      const bReached = reached(b) ? 1 : 0;
      if (aReached !== bReached) return bReached - aReached;
      return (Number(b.updated_at) || 0) - (Number(a.updated_at) || 0);
    })
    /* 2026-10-22（审计 D3/D8）：原来固定 3 条，左卡底部空 135px 且没有
     * 「看全部」出口；改为 5 条 + 表头出口，把空白变成内容。 */
    .slice(0, 5);
  const recentHtml = recentJobs.length
    ? recentJobs
        .map(
          (job) => `
            <tr>
              <td class="recent-job__cell"><a class="recent-job__title" href="#/workspace/${encodeURIComponent(job.job_id)}" title="${escAttr(job.title || "未命名岗位")}">${escAttr(job.title || "未命名岗位")}</a></td>
              <td><span class="badge pill-neutral"><span class="dot metric-dot metric-dot--${jobStatusTone(job.status)}" aria-hidden="true"></span>${escAttr(jobStatusLabel(job.status))}</span></td>
              <td class="is-num cell-muted">${escAttr(formatDate(job.updated_at))}</td>
              <td class="is-num"><a class="icon-btn recent-job__open" href="#/workspace/${encodeURIComponent(job.job_id)}" aria-label="打开 ${escAttr(job.title || "未命名岗位")} 的工作台">${icon("chevron-right", 16)}</a></td>
            </tr>`,
        )
        .join("")
    : `<tr><td colspan="4" class="recent-job--empty">暂无岗位动态</td></tr>`;

  syncRailFunnel(kpi);
  const railTotals = railTotalsFromKpi(kpi);
  syncRailToday(jobs, new Date(), railTotals ? { totals: railTotals } : {});
  const railCounts = railTotals || railTodayCounts(jobs);

  container.innerHTML = `
    <div class="view view-scroll dashboard-view">
      ${emptyGuide}
      <div class="metric-strip dashboard-strip" data-dashboard-kpis>${kpiCards}</div>
      <section class="panel dashboard-panel dashboard-funnel" data-dashboard-funnel></section>
      <div class="dash-grid">
        <section class="panel dashboard-panel main-pane">
          <div class="panel-head">
            <div>
              <h2>快速继续</h2>
              <p>最近更新的待完成对齐任务</p>
            </div>
            <a class="link" href="#/workspace">进入完整工作台</a>
          </div>
          <div class="panel-body">
            ${quickHtml}
            <div class="recent-jobs">
              <div class="recent-jobs__head">
                <h3>最近岗位动态</h3>
                <a class="link" href="#/jobs">查看全部 ${escAttr(kpi.jobs || 0)} 个岗位 →</a>
              </div>
              <div class="recent-jobs__list" data-dashboard-recent>
                <table class="data-table recent-table">
                  <colgroup>
                    <col>
                    <col class="recent-table__col-status">
                    <col class="recent-table__col-time">
                    <col class="recent-table__col-action">
                  </colgroup>
                  <thead>
                    <tr>
                      <th scope="col">岗位</th>
                      <th scope="col">状态</th>
                      <th scope="col" class="is-num">更新时间</th>
                      <th scope="col" aria-label="操作"></th>
                    </tr>
                  </thead>
                  <tbody>${recentHtml}</tbody>
                </table>
              </div>
            </div>
          </div>
        </section>
        <div class="dashboard-side">
          <aside class="panel dashboard-panel aux-pane is-deemphasized" data-graft-skill-deemphasis>
            <div class="panel-head">
              <div>
                <h2>岗位高频技能</h2>
                <p>${escAttr(jobsTotal)} 个岗位里被要求最多的硬技能</p>
              </div>
            </div>
            <div class="${gapPanelClass}" data-skill-gaps>${gapHtml}</div>
            <div class="panel-body">
              <div class="dashboard-skills-foot">
                ${normalizedGaps.length > topGaps.length ? `<p class="small muted">共 ${escAttr(normalizedGaps.length)} 项，显示需求前 ${escAttr(topGaps.length)} 项</p>` : "<span></span>"}
                <a class="btn btn-secondary btn-sm" href="${escAttr(skillCtaHref)}" data-skill-gap-cta>拿主简历对比一次 →</a>
              </div>
            </div>
          </aside>
          <section class="panel dashboard-panel dashboard-pending" data-dashboard-today-pending>
            <div class="panel-head">
              <div>
                <h2>今日待投</h2>
                <p>${escAttr(railCounts.draft)} 个待推进岗位，按最近更新排序</p>
              </div>
              <a class="link" href="#/jobs?status=draft">去职位 →</a>
            </div>
            <div class="panel-body">
              ${dashboardTodayPendingHtml(jobs, quick, 3)}
              <div class="dashboard-pending__applied">${todayAppliedHtml(jobs)}</div>
            </div>
          </section>
        </div>
      </div>
    </div>`;
  loadDashboardFunnel(container).catch(() => {});
}


async function loadDashboardFunnel(container) {
  const mount = container.querySelector("[data-dashboard-funnel]");
  if (!mount) return;
  mount.innerHTML = '<div class="panel-body"><p class="small muted">正在加载投递漏斗…</p></div>';
  try {
    const funnel = await api("/api/analytics/application-funnel");
    mount.innerHTML = dashboardFunnelHtml(funnel);
  } catch (error) {
    mount.innerHTML = '<div class="panel-body"><p class="small muted">投递漏斗加载失败。</p></div>';
  }
}
