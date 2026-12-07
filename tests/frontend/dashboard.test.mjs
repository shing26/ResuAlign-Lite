import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Window } from "happy-dom";

import {
  dashboardEmptyGuideHtml,
  jobsEmptyGuideHtml,
  jobSelectOptionsHtml,
  matchJobSuggestions,
  parseHashValue,
  renderJobSuggestionsHtml,
  skillGapHtml,
} from "../../src/resualign/static/app/format.js";

/* Parse a rendered HTML string and return its body element, so the DOM
 * structure produced by the pure builders can be asserted like the real
 * page after main.js injects them into #app. */
function bodyFrom(html) {
  const window = new Window();
  window.document.body.innerHTML = html;
  return window.document.body;
}

/* ------------------------------------------------------------------ */
/* parseHashValue: dashboard route                                     */
/* ------------------------------------------------------------------ */

test("parseHashValue resolves the dashboard route", () => {
  assert.equal(parseHashValue("#/dashboard").name, "dashboard");
  assert.equal(parseHashValue("#/dashboard").jobId, null);
});

test("parseHashValue tolerates a skill deep-link query on workspace", () => {
  const route = parseHashValue("#/workspace/j1?skill=K8s");
  assert.equal(route.name, "workspace");
  assert.equal(route.jobId, "j1");
  assert.equal(route.resumeId, null);
});

test("dashboardEmptyGuideHtml renders only for a truly empty workspace", () => {
  const empty = bodyFrom(dashboardEmptyGuideHtml());
  assert.ok(empty.querySelector("[data-dashboard-empty]"));
  assert.equal(empty.querySelectorAll("a.btn").length, 2);
  assert.equal(empty.querySelector("a[href='#/resume']").textContent, "上传简历");
  assert.equal(empty.querySelector("a[href='#/jobs']").textContent, "导入 JD");
  assert.equal(
    bodyFrom(dashboardEmptyGuideHtml({ hasJobs: true })).querySelector("[data-dashboard-empty]"),
    null,
  );
  assert.equal(
    bodyFrom(dashboardEmptyGuideHtml({ hasResume: true })).querySelector("[data-dashboard-empty]"),
    null,
  );
});

test("jobsEmptyGuideHtml renders an actionable empty state", () => {
  const body = bodyFrom(jobsEmptyGuideHtml());
  const guide = body.querySelector("[data-jobs-empty]");
  assert.ok(guide);
  assert.match(guide.textContent, /还没有岗位/);
  assert.equal(guide.querySelector('[data-action="show-add-job"]').textContent, "粘贴 JD");
});

/* ------------------------------------------------------------------ */
/* skillGapHtml (horizontal heat bars)                                 */
/* ------------------------------------------------------------------ */

const gaps = [
  { skill: "K8s", count: 5 },
  { skill: "高并发", count: 3 },
  { skill: "Docker", count: 1 },
];

test("skillGapHtml renders a row per gap with proportional widths", () => {
  const body = bodyFrom(skillGapHtml(gaps));
  const rows = [...body.querySelectorAll("[data-skill-gaps] .skill-gap-row")];
  assert.equal(rows.length, 3);
  // widths relative to max=5: K8s 100%, 高并发 60%, Docker 20%
  assert.equal(rows[0].querySelector(".skill-gap-row__fill").style.getPropertyValue("--fill"), "100%");
  assert.equal(rows[1].querySelector(".skill-gap-row__fill").style.getPropertyValue("--fill"), "60%");
  assert.equal(rows[2].querySelector(".skill-gap-row__fill").style.getPropertyValue("--fill"), "20%");
  // PM 评审颜色倒挂回归：高缺口（峰值）必须 hot（红），低缺口必须 cool（中性）
  assert.ok(rows[0].querySelector(".skill-gap-row__fill--hot"), "peak gap uses hot tone");
  assert.ok(rows[2].querySelector(".skill-gap-row__fill--cool"), "low gap uses cool tone");
  assert.match(rows[2].querySelector(".skill-gap-row__count").textContent, /1 个岗位/);
});

test("skillGapHtml rows are clickable via goto-skill", () => {
  const body = bodyFrom(skillGapHtml(gaps));
  const first = body.querySelector(".skill-gap-row");
  assert.equal(first.getAttribute("data-action"), "goto-skill");
  assert.equal(first.getAttribute("data-skill"), "K8s");
});

test("skillGapHtml uses onSkillGapUrl for fallback deep links", () => {
  const body = bodyFrom(
    skillGapHtml(gaps, (skill) => `#/workspace?skill=${encodeURIComponent(skill)}`),
  );
  const first = body.querySelector(".skill-gap-row");
  assert.match(first.getAttribute("data-skill-url"), /#\/workspace\?skill=/);
  assert.equal(first.getAttribute("data-skill-url"), "#/workspace?skill=K8s");
});

test("skillGapHtml buckets heat tones by relative count", () => {
  const body = bodyFrom(
    skillGapHtml([
      { skill: "a", count: 5 },
      { skill: "b", count: 2 },
      { skill: "c", count: 0 },
    ]),
  );
  const fills = [...body.querySelectorAll(".skill-gap-row__fill")];
  assert.match(fills[0].className, /--hot/);
  assert.match(fills[1].className, /--warm/);
  assert.match(fills[2].className, /--cool/);
});

test("skillGapHtml carries tone-tiered actionable hints (P2 决策 4)", () => {
  const body = bodyFrom(
    skillGapHtml([
      { skill: "Kafka", count: 12 },
      { skill: "Redis", count: 5 },
      { skill: "Airflow", count: 1 },
    ]),
  );
  const rows = [...body.querySelectorAll(".skill-gap-row")];
  /* 行级：title 按 tone 分档（hot=优先改写 / warm=贴近措辞 / cool=不硬凑） */
  assert.match(rows[0].getAttribute("title"), /频率最高/);
  assert.match(rows[0].getAttribute("title"), /对齐改写/);
  assert.match(rows[1].getAttribute("title"), /贴近岗位措辞/);
  assert.match(rows[2].getAttribute("title"), /不要硬凑/);
  assert.match(rows[0].getAttribute("aria-label"), /Kafka/);
  /* 列表级：data-gap-hint 行动引导兜底触屏可发现性 */
  const hint = body.querySelector("[data-gap-hint]");
  assert.ok(hint, "list-level hint rendered");
  assert.match(hint.textContent, /跳到要求它的岗位工作台/);
  assert.match(hint.textContent, /确实没有依据的经历不要硬凑/);
});

test("skillGapHtml renders an empty state for no gaps", () => {
  const body = bodyFrom(skillGapHtml([]));
  assert.match(body.querySelector("[data-skill-gaps]").textContent, /暂无技能缺口数据/);
});

test("skillGapHtml table variant mirrors the dashboard reference without fake coverage", () => {
  const body = bodyFrom(
    skillGapHtml(gaps, undefined, { variant: "table" }),
  );
  const rows = [...body.querySelectorAll("[data-skill-gaps] .skill-gap-table__row")];
  assert.equal(rows.length, 3);
  assert.equal(rows[0].querySelector(".meter__fill").style.getPropertyValue("--fill"), "100%");
  assert.equal(rows[2].querySelector(".meter__fill").style.getPropertyValue("--fill"), "20%");
  assert.match(rows[0].textContent, /K8s/);
  assert.match(rows[0].textContent, /5/);
  assert.match(body.querySelector("thead").textContent, /需求强度/);
  assert.doesNotMatch(body.querySelector("thead").textContent, /覆盖率|我方证据/);
  assert.equal(
    rows[0].querySelector("[data-action='goto-skill']").getAttribute("data-skill"),
    "K8s",
  );
});

test("skillGapHtml escapes skill names", () => {
  const body = bodyFrom(skillGapHtml([{ skill: "<img src=x onerror=1>", count: 2 }]));
  assert.equal(body.querySelector("img"), null);
  assert.match(body.querySelector(".skill-gap-row__name").innerHTML, /&lt;img/);
});

/* ------------------------------------------------------------------ */
/* matchJobSuggestions (⌘K 搜岗位匹配)                                  */
/* ------------------------------------------------------------------ */

const sampleJobs = [
  { job_id: "j1", title: "后端工程师", company: "Acme" },
  { job_id: "j2", title: "前端工程师", company: "Beta" },
  { job_id: "j3", title: "数据分析师", company: "Acme" },
];

test("matchJobSuggestions matches title and company case-insensitively", () => {
  const byCompany = matchJobSuggestions(sampleJobs, "ACME");
  assert.deepEqual(byCompany.map((job) => job.job_id), ["j1", "j3"]);
  const byTitle = matchJobSuggestions(sampleJobs, "前端");
  assert.deepEqual(byTitle.map((job) => job.job_id), ["j2"]);
});

test("matchJobSuggestions limits results and handles empty queries", () => {
  const many = Array.from({ length: 10 }, (_, i) => ({
    job_id: `j${i}`,
    title: `工程师 ${i}`,
  }));
  assert.equal(matchJobSuggestions(many, "工程师").length, 6);
  assert.deepEqual(matchJobSuggestions(sampleJobs, "   "), []);
  assert.deepEqual(matchJobSuggestions(sampleJobs, ""), []);
  assert.deepEqual(matchJobSuggestions(null, "x"), []);
});

/* ------------------------------------------------------------------ */
/* renderJobSuggestionsHtml (⌘K 建议下拉按钮)                           */
/* ------------------------------------------------------------------ */

test("renderJobSuggestionsHtml emits clickable suggestion buttons", () => {
  const body = bodyFrom(renderJobSuggestionsHtml(sampleJobs, "后端"));
  const buttons = [...body.querySelectorAll("[data-command-suggestion]")];
  assert.equal(buttons.length, 1);
  assert.equal(buttons[0].getAttribute("data-job-id"), "j1");
  assert.match(buttons[0].querySelector(".command-suggestion__title").textContent, /后端工程师/);
  assert.match(buttons[0].querySelector(".command-suggestion__meta").textContent, /Acme/);
});

test("renderJobSuggestionsHtml returns empty when nothing matches", () => {
  assert.equal(renderJobSuggestionsHtml(sampleJobs, "zzz"), "");
});

/* ------------------------------------------------------------------ */
/* jobSelectOptionsHtml (Header 岗位快速选择器)                         */
/* ------------------------------------------------------------------ */

test("jobSelectOptionsHtml builds options with placeholder and company suffix", () => {
  const html = jobSelectOptionsHtml(sampleJobs, "j2");
  const body = bodyFrom(`<select>${html}</select>`);
  const options = [...body.querySelectorAll("option")];
  assert.equal(options.length, 4);
  assert.equal(options[0].value, "");
  assert.equal(options[0].textContent, "选择岗位...");
  assert.equal(options[1].textContent, "后端工程师 · Acme");
  assert.ok(options[2].hasAttribute("selected"), "selectedId marks its option");
  assert.equal(options[2].value, "j2");
  assert.equal(options[3].value, "j3");
  assert.equal(options[3].hasAttribute("selected"), false);
});

test("jobSelectOptionsHtml escapes job fields and handles empty lists", () => {
  const body = bodyFrom(
    `<select>${jobSelectOptionsHtml([{ job_id: '"><img src=x>', title: "<b>x</b>", company: "A" }])}</select>`,
  );
  assert.equal(body.querySelector("img"), null);
  assert.equal(body.querySelectorAll("option").length, 2);
  assert.match(jobSelectOptionsHtml([]), /选择岗位\.\.\./);
});

test("parseHashValue resolves the review route (PM 反馈串台回归)", () => {
  assert.equal(parseHashValue("#/review").name, "review");
});

test("dashboard-view quickHref guards null quick (空库 dashboard 报错回归)", () => {
  /* 2026-09-07 空库复现：renderDashboard 在 quick_continue=null 时
   * quickHref 三元仍解引用 quick.job_id → 整页「出错了」。锁定守卫。 */
  const src = readFileSync(
    new URL("../../src/resualign/static/app/dashboard-view.js", import.meta.url),
    "utf-8",
  );
  assert.match(src, /qBusy \|\| !quick\s*\n\s*\? ""/, "quickHref must check !quick");
});

/* ------------------------------------------------------------------ */
/* Module 5: quick_continue failure_detail                           */
/* ------------------------------------------------------------------ */

test("dashboard-view surfaces failure_detail on failed quick_continue", () => {
  const src = readFileSync(
    new URL("../../src/resualign/static/app/dashboard-view.js", import.meta.url),
    "utf8",
  );
  assert.match(src, /failure_detail/, "dashboard-view references failure_detail");
  assert.match(
    src,
    /quick\.failure_detail/,
    "dashboard-view reads quick.failure_detail",
  );
});

async function mountDashboard(t, { dashboard, jobs }) {
  const window = new Window();
  const previous = {
    window: globalThis.window,
    document: globalThis.document,
    localStorage: globalThis.localStorage,
    fetch: globalThis.fetch,
  };
  globalThis.window = window;
  globalThis.document = window.document;
  globalThis.localStorage = window.localStorage;
  t.after(() => {
    globalThis.window = previous.window;
    globalThis.document = previous.document;
    globalThis.localStorage = previous.localStorage;
    globalThis.fetch = previous.fetch;
  });

  globalThis.fetch = async (url) => {
    const path = String(url);
    const payload = path === "/api/dashboard"
      ? dashboard
      : path.startsWith("/api/jobs")
        ? jobs
        : [];
    return { ok: true, status: 200, json: async () => payload };
  };

  const { renderDashboard } = await import(
    "../../src/resualign/static/app/dashboard-view.js"
  );
  const container = document.createElement("div");
  document.body.appendChild(container);
  await renderDashboard(container);
  return container;
}

/* B7-F AC3：有服务端全库计数时，完成率 = aligned / jobs，与已载入条数无关。 */
test("dashboard uses server-wide kpi.aligned for the completion rate", async (t) => {
  const container = await mountDashboard(t, {
    dashboard: {
      kpi: { jobs: 800, aligned: 600, no_gap: 50 },
      skill_gaps: [],
      quick_continue: null,
    },
    /* 只载入 1 条，故意与服务端计数不一致：必须采信服务端。 */
    jobs: [{ job_id: "j1", alignment_status: "succeeded", usable_diffs: 1 }],
  });
  const cell = container.querySelector('[data-kpi="aligned"]');
  assert.match(cell.textContent, /600\s*\/\s*800/);
  assert.match(cell.textContent, /完成率 75%/);
  assert.match(cell.textContent, /全量口径/);
  assert.match(cell.textContent, /无缺口 50/);
  assert.doesNotMatch(cell.textContent, /仅统计已载入/);
  /* AC5：链接与 aria-label 结构不回退。 */
  const link = cell.querySelector("a.metric-link");
  assert.equal(link.getAttribute("href"), "#/jobs");
  assert.match(link.getAttribute("aria-label"), /已对齐/);
});

/* B7-F AC4：旧服务端没有 kpi.aligned 时退回已载入列表，并标注真实口径。 */
test("dashboard marks loaded-only scope when kpi.aligned is absent", async (t) => {
  const loaded = Array.from({ length: 500 }, (_, index) => ({
    job_id: `j${index}`,
    alignment_status: "succeeded",
    usable_diffs: 1,
  }));
  const container = await mountDashboard(t, {
    dashboard: { kpi: { jobs: 800 }, skill_gaps: [], quick_continue: null },
    jobs: loaded,
  });
  const cell = container.querySelector('[data-kpi="aligned"]');
  assert.match(cell.textContent, /仅统计已载入的 500 条/);
  assert.match(cell.textContent, /500\s*\/\s*800/);
  /* 500 / 800 = 62.5%，四舍五入 63%。 */
  assert.match(cell.textContent, /完成率 63%/);
  assert.doesNotMatch(cell.textContent, /全量口径/);
});

test("dashboard quick-continue renders all three alignment outcomes", async (t) => {
  const window = new Window();
  const previous = {
    window: globalThis.window,
    document: globalThis.document,
    localStorage: globalThis.localStorage,
    fetch: globalThis.fetch,
  };
  globalThis.window = window;
  globalThis.document = window.document;
  globalThis.localStorage = window.localStorage;
  t.after(() => {
    globalThis.window = previous.window;
    globalThis.document = previous.document;
    globalThis.localStorage = previous.localStorage;
    globalThis.fetch = previous.fetch;
  });

  const { renderDashboard } = await import(
    "../../src/resualign/static/app/dashboard-view.js"
  );
  const cases = [
    {
      quick: {
        job_id: "safe",
        title: "No safe",
        company: "Acme",
        alignment_status: "failed",
        alignment_reason: "no_safe_rewrite",
        alignment_error: "简历原文没有足够依据",
      },
      includes: [/无安全改写/, /查看证据/],
      excludes: [/重新运行/],
    },
    {
      quick: {
        job_id: "model",
        title: "Model failed",
        company: "Acme",
        alignment_status: "failed",
        alignment_reason: "model_failed",
        alignment_error: "模型响应超时",
      },
      includes: [/上次失败/, /重新运行/],
      excludes: [/无安全改写/],
    },
    {
      quick: {
        job_id: "gap",
        title: "No gap",
        company: "Acme",
        alignment_status: "succeeded",
        alignment_reason: "no_gap",
        usable_diffs: 0,
        diffs: [],
      },
      includes: [/无需改写/, /查看/],
      excludes: [/已对齐/],
    },
  ];

  for (const item of cases) {
    globalThis.fetch = async (url) => {
      const path = String(url);
      const payload = path.includes("/api/dashboard")
        ? { kpi: { jobs: 1 }, quick_continue: item.quick }
        : path.includes("/api/jobs")
          ? [item.quick]
          : [];
      return { ok: true, json: async () => payload };
    };
    const container = document.createElement("div");
    document.body.appendChild(container);
    await renderDashboard(container);
    const row = container.querySelector("[data-quick-continue]");
    for (const pattern of item.includes) {
      assert.match(row.textContent, pattern);
    }
    for (const pattern of item.excludes) {
      assert.doesNotMatch(row.textContent, pattern);
    }
  }
});
