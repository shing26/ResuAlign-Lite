/* ResuAlign v3 投递复盘：本周投递节奏 + 阶段分布 + 行动清单 + 归因对比。
   全部数据来自 GET /api/review 的确定性聚合（零 LLM）。复盘不是新状态机：
   它消费既有时间线字段（applied_at / next_step_due_at / deadline /
   application_result），只做只读呈现。 */
import { alignmentStatusLabel, api, esc, jobStatusLabel, state, toast } from "./events.js";
import { APPLICATION_RESULT_LABELS } from "./format.js";
import { railTotalsFromStage, syncRailToday } from "./graft.js";

function escAttr(value) {
  return esc(String(value ?? ""));
}

const STAGE_ORDER = ["draft", "applied", "interview", "offer", "withdrawn"];

/* R1（2026-10-22 界面打磨 B1）：7 天全 0 时不再画 7 个 4.8px 灰条——那看起来
   像加载中的骨架屏，用户读不到「本周确实 0 投」的结论，也就不会改变投递行为。
   这里返回「结论 + 下一步 + 主 CTA」；只要任意一天有投递，就走原柱状图逻辑。 */
function paceBars(weekPace) {
  const rawDays = Array.isArray(weekPace) ? weekPace.slice(0, 7) : [];
  const days = rawDays.length
    ? rawDays
    : Array.from({ length: 7 }, () => ({ date: "", count: 0 }));
  const total = days.reduce((sum, day) => sum + toCount(day && day.count), 0);
  const zero = total === 0;
  const max = Math.max(1, ...days.map((d) => toCount(d.count)));
  const cols = days
    .map((d) => {
      const count = toCount(d.count);
      const pct = Math.round((count / max) * 100);
      const label = String(d.date || "").slice(5) || "—";
      return `
        <div class="review-pace__col" title="${escAttr(d.date)} · 投递 ${count} 次">
          <div class="review-pace__bar${count ? "" : " is-empty"}" style="--fill:${Math.max(pct, count ? 12 : 4)}%"></div>
          <span class="review-pace__count">${count || ""}</span>
          <span class="review-pace__day">${escAttr(label)}</span>
        </div>`;
    })
    .join("");
  const emptyCopy = zero
    ? `<div class="review-pace__zero" data-review-pace-empty>
        <div>
          <strong>本周 0 次投递</strong>
          <span class="small muted">挑一个岗位今天投出去，复盘数据从第一次投递开始积累。</span>
        </div>
        <a class="btn btn-primary btn-sm" href="#/jobs">去职位库挑一个 →</a>
      </div>`
    : "";
  return `
    <div class="review-pace-wrap" data-review-pace-chart>
      ${emptyCopy}
      <div class="review-pace" aria-label="近 7 天每日投递次数">${cols}</div>
    </div>`;
}

function toCount(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.round(n) : 0;
}

function stageChips(distribution) {
  const dist = distribution && typeof distribution === "object" ? distribution : {};
  return STAGE_ORDER.map((stage) => {
    const count = toCount(dist[stage]);
    return `
      <div class="metric-cell review-stage__item${count ? "" : " is-zero"}" data-review-stage="${escAttr(stage)}">
        <span class="metric-value review-stage__count">${count}</span>
        <span class="metric-label review-stage__label">${escAttr(jobStatusLabel(stage))}</span>
      </div>`;
  }).join("");
}

function actionList(jobs, emptyText) {
  const rows = Array.isArray(jobs) ? jobs : [];
  if (!rows.length) {
    return `<div class="review-action__empty muted small">${escAttr(emptyText)}</div>`;
  }
  return rows
    .map(
      (job) => `
      <a class="review-action__row" href="#/workspace/${encodeURIComponent(job.job_id || "")}">
        <strong>${escAttr(job.title || "未命名岗位")}</strong>
        <span class="small muted">${escAttr(job.company || "")}</span>
        <span class="small">${jobStatusLabel(job.status)}${
          job.next_step ? ` · 下一步 ${escAttr(job.next_step)}` : ""
        }${job.next_step_due_at ? `（${escAttr(String(job.next_step_due_at).slice(0, 10))}）` : ""}${
          job.deadline ? ` · 截止 ${escAttr(String(job.deadline).slice(0, 10))}` : ""
        }</span>
      </a>`,
    )
    .join("");
}

function attributionCard(attribution) {
  const attr = attribution && typeof attribution === "object" ? attribution : {};
  const minSample = Number(attr.min_sample) || 3;
  /* R4（2026-10-22 界面打磨 B1 顺手）：样本不足时原来只剩一个大「—」+ 11px
     灰字，读起来像渲染失败。改成进度式表达：主数字 = 已积累/门槛，辅文说清
     还差几条才能算过筛率——让用户看到「在攒样本」而不是「功能坏了」。 */
  const rateCell = (label, total, pass, rate) => {
    const samples = toCount(total);
    const hasRate = rate != null;
    let headline;
    let hint;
    if (hasRate) {
      headline = `${Math.round(Number(rate) * 100)}<span>%</span>`;
      hint = `${escAttr(label)} · ${escAttr(pass)}/${escAttr(total)} 过筛`;
    } else if (samples < minSample) {
      headline = `${samples}<span>/${minSample}</span>`;
      hint = `${escAttr(label)} · 已积累 ${samples}/${minSample} 条归因，再标 ${minSample - samples} 条就能算过筛率`;
    } else {
      headline = "—";
      hint = `${escAttr(label)} · 样本不足，暂不展示比率`;
    }
    return `
      <div class="review-attr__cell" data-review-attr="${escAttr(label)}">
        <div class="review-attr__rate">${headline}</div>
        <div class="metric-hint">${hint}</div>
      </div>`;
  };
  const alignedTotal = toCount(attr.aligned_total);
  const unalignedTotal = toCount(attr.unaligned_total);
  if (!alignedTotal && !unalignedTotal) {
    return `
      <div class="review-attr" data-review-attr-card>
        <div class="review-attr__empty muted small">
          暂无投递结果归因数据。在岗位详情里给已投递的岗位标注「投递结果归因」，
          积累后这里会对比<b>对齐过 vs 未对齐</b>简历的过筛率——对齐是否有效的直接证据。
          <div class="review-attr__empty-cta">
            <a class="btn btn-outline btn-sm" href="#/jobs">去职位库标注</a>
          </div>
        </div>
      </div>`;
  }
  return `
    <div class="review-attr" data-review-attr-card>
      ${rateCell("已对齐", alignedTotal, toCount(attr.aligned_pass), attr.aligned_pass_rate)}
      ${rateCell("未对齐", unalignedTotal, toCount(attr.unaligned_pass), attr.unaligned_pass_rate)}
    </div>`;
}

/* 复盘冷启动（2026-09-10）：快速标注卡。列出近 14 天已投递但未标注归因的
 * 岗位，下拉选择即走既有 PATCH /api/jobs/{id}（全字段可选，部分更新有先例）。
 * 无待标注岗位时整卡隐藏，不占空间。 */
const ANNOTATE_WINDOW_DAYS = 14;
const ANNOTATE_MAX_ROWS = 8;

export function pendingAnnotateJobs(jobs, now = Date.now()) {
  const list = Array.isArray(jobs) ? jobs : [];
  const windowMs = ANNOTATE_WINDOW_DAYS * 86400000;
  return list
    .filter(
      (job) =>
        job &&
        job.job_id &&
        !job.application_result &&
        ["applied", "interview", "offer", "withdrawn"].includes(
          String(job.status || ""),
        ),
    )
    .map((job) => ({
      job,
      appliedAt: Date.parse(job.applied_at || job.updated_at || ""),
    }))
    .filter(({ appliedAt }) => Number.isFinite(appliedAt) && now - appliedAt <= windowMs)
    .sort((a, b) => b.appliedAt - a.appliedAt);
}

export function quickAnnotateHtml(rows, totalCount) {
  const options = Object.entries(APPLICATION_RESULT_LABELS)
    .map(
      ([value, label]) =>
        `<option value="${escAttr(value)}">${escAttr(label)}</option>`,
    )
    .join("");
  return `
    <div class="review-annotate" data-review-annotate>
      <h3 class="review-action__title">最近投递待标注 <span class="badge badge-amber">${escAttr(totalCount)}</span></h3>
      <p class="small muted">选择投递结果，下方「对齐有效性」会立即计入对比——样本够时直接看到对齐有没有提高过筛率。</p>
      <div class="review-annotate__list" data-annotate-list>
        ${rows
          .map(
            (job) => `
          <div class="review-annotate__row" data-annotate-row data-job-id="${escAttr(job.job_id)}">
            <div class="review-annotate__main">
              <strong>${escAttr(job.title || "未命名岗位")}</strong>
              <span class="small muted">${escAttr(job.company || "")} · 投递于 ${escAttr(String(job.applied_at || job.updated_at || "").slice(0, 10))}</span>
            </div>
            <select class="review-annotate__select" data-annotate-select aria-label="标注「${escAttr(job.title || "未命名岗位")}」的投递结果">
              <option value="">选择结果…</option>
              ${options}
            </select>
          </div>`,
          )
          .join("")}
      </div>
      ${totalCount > rows.length ? `<p class="small muted">仅显示最近 ${escAttr(rows.length)} 条，其余可在职位库逐条标注。</p>` : ""}
    </div>`;
}

/* 认证模式（RESUALIGN_PERSONAL_MODE=0）下 401 不能只显示「暂不可用」：
 * 必须给出「未登录/无权限」结论和登录入口，否则用户只会以为服务坏了。
 * state.personal 为 false 表示当前部署要求登录。 */
function isAuthFailure(error) {
  return Boolean(error && error.status === 401 && !state.personal);
}

function reviewErrorHtml(error) {
  const auth = isAuthFailure(error);
  const reason = error && error.message ? String(error.message) : "未知错误";
  return `
    <div class="view view-scroll view--dense">
      <div class="panel main-pane" ${auth ? "data-review-auth-error" : "data-review-load-error"} role="alert">
        <div class="panel-head">
          <div>
            <h2>投递复盘</h2>
            <p>${auth ? "未登录或无权限" : "复盘数据加载失败"}</p>
          </div>
        </div>
        <div class="panel-body">
          <p class="muted small">${auth ? "当前部署要求登录后查看复盘数据；登录成功后本页会自动重新加载。" : esc(reason)}</p>
          <div class="row">
            ${auth
              ? '<button class="btn btn-primary btn-sm" type="button" data-action="open-login">登录</button>'
              : '<button class="btn btn-primary btn-sm" type="button" data-action="reload">重试</button>'}
          </div>
        </div>
      </div>
    </div>`;
}

export async function renderReviewView(container) {
  let payload = null;
  let jobs = [];
  try {
    /* AC1：复盘的两个受保护接口同样走 api()（带 Bearer / 401 弹登录框）。 */
    const [reviewData, jobsData] = await Promise.all([
      api("/api/review"),
      api("/api/jobs?limit=500"),
    ]);
    payload = reviewData || null;
    jobs = Array.isArray(jobsData) ? jobsData : [];
  } catch (error) {
    console.warn("Review fetch failed", error);
    container.innerHTML = reviewErrorHtml(error);
    return;
  }

  if (!payload) {
    container.innerHTML = reviewErrorHtml(
      new Error("复盘接口没有返回数据，请稍后重试。"),
    );
    return;
  }
  const stageTotals = railTotalsFromStage(payload && payload.stage_distribution);
  syncRailToday(jobs, new Date(), stageTotals ? { totals: stageTotals } : {});

  const actions = payload.actions || {};
  const overdueCount = (actions.overdue_next_steps || []).length;
  const staleCount = (actions.stale_jobs || []).length;
  const dueSoonCount = (actions.due_soon || []).length;
  const totalJobs = Object.values(payload.stage_distribution || {}).reduce(
    (sum, n) => sum + toCount(n),
    0,
  );
  const annotatePending = pendingAnnotateJobs(jobs);
  const annotateHtml = annotatePending.length
    ? quickAnnotateHtml(
        annotatePending.slice(0, ANNOTATE_MAX_ROWS).map(({ job }) => job),
        annotatePending.length,
      )
    : "";

  /* R3（2026-10-22 界面打磨 B1）：chips 是全库口径，而卡片标题写的是「本周」，
     两者贴在一起会被读成「图的图例」或「本周某天的量」。加一行小标题把口径
     分开；N 取 stage_distribution 五项之和，与驾驶舱 KPI 的岗位总数同源。 */
  const stageTitleHtml = `<p class="small muted" data-review-stages-title>岗位阶段分布（全库 ${escAttr(totalJobs)}）· 职位库当前状态，与上方「近 7 天」口径不同</p>`;

  container.innerHTML = `
    <div class="view view-scroll view--dense">
      ${
        totalJobs
          ? ""
          : `<div class="panel main-pane"><div class="panel-body muted small">
              职位库还是空的：先到「职位库」用 Ctrl+K 粘贴 JD 或油猴插件录入岗位，
              投递并记录时间后，这里的节奏与复盘结论会自动生成。
              <div class="review-attr__empty-cta">
                <a class="btn btn-primary btn-sm" href="#/jobs">去职位库录入</a>
              </div>
            </div></div>`
      }
      <div class="review-layout">
        <div class="review-layout__main">
          <section class="panel main-pane" data-review-pace>
            <div class="panel-head">
              <div><h2>本周投递节奏</h2><p>近 7 天按日投递次数——避免集中补投后忘记跟进</p></div>
              <span class="small muted">截至 ${escAttr(payload.generated_at || "")}</span>
            </div>
            <div class="panel-body">
              ${paceBars(payload.week_pace)}
              ${stageTitleHtml}
              <div class="review-stages metric-strip" data-review-stages>${stageChips(payload.stage_distribution)}</div>
            </div>
          </section>
          <section class="panel main-pane" data-review-attribution>
            <div class="panel-head">
              <div><h2>对齐有效性</h2><p>投递结果归因对比——对齐是否真的提高过筛率</p></div>
            </div>
            <div class="panel-body">
              ${annotateHtml}
              ${attributionCard(payload.attribution)}
            </div>
          </section>
        </div>
        <section class="panel main-pane" data-review-actions>
          <div class="panel-head"><div><h2>需要处理</h2><p>按优先级排序的复盘动作</p></div></div>
          <div class="panel-body">
            <div class="review-action">
              <h3 class="review-action__title">下一步已逾期 <span class="badge ${overdueCount ? "badge-red" : "badge-gray"}">${overdueCount}</span></h3>
              ${actionList(actions.overdue_next_steps, "没有逾期的跟进事项 · 给岗位设置「下一步跟进时间」，逾期会在这里提醒")}
            </div>
            <div class="review-action">
              <h3 class="review-action__title">临近截止 <span class="badge ${dueSoonCount ? "badge-amber" : "badge-gray"}">${dueSoonCount}</span></h3>
              ${actionList(actions.due_soon, "未来 7 天没有即将截止的岗位 · 给岗位补充截止日期可提前提醒")}
            </div>
            <div class="review-action">
              <h3 class="review-action__title">超过 7 天无进展 <span class="badge ${staleCount ? "badge-amber" : "badge-gray"}">${staleCount}</span></h3>
              ${actionList(actions.stale_jobs, "没有长期停滞的岗位 · 投递 7 天仍无进展的岗位会出现在这里")}
            </div>
          </div>
        </section>
      </div>
    </div>`;

  /* 快速标注：change 委托在本次渲染的容器内，选中即 PATCH 既有归因字段，
   * 成功后整视图重渲染（归因对比即时计入，标注卡随余量收缩）。 */
  const annotateList = container.querySelector("[data-annotate-list]");
  if (annotateList) {
    annotateList.addEventListener("change", async (event) => {
      const select = event.target.closest("[data-annotate-select]");
      if (!select || !select.value) return;
      const row = select.closest("[data-annotate-row]");
      const jobId = row && row.dataset.jobId;
      if (!jobId) return;
      select.disabled = true;
      try {
        /* AC1：标注 PATCH 也走 api()，认证模式下带 Bearer；401 由 api() 弹登录框。 */
        await api(`/api/jobs/${encodeURIComponent(jobId)}`, {
          method: "PATCH",
          body: JSON.stringify({ application_result: select.value }),
        });
        toast("投递结果已标注", "success");
        renderReviewView(container);
      } catch (error) {
        select.disabled = false;
        toast(error.message || "标注失败，请重试", "error");
      }
    });
  }
  state.route = state.route || {};
}
