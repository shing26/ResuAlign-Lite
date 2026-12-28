/* RA-STRATEGY-1: workbench strategy card (read-only suggestions).
 *
 * Renders the real split-canvas against a stubbed fetch for
 * POST /api/jobs/{id}/resume-strategy and verifies:
 *  - the card mounts above the base-resume selector;
 *  - single/composite label, direction composition (with evidence),
 *    recommended master + project count, coverage reasons, intent line,
 *    skill order and risks all render;
 *  - "采用推荐" only fills the selector (never runs alignment) and
 *    "手动选择" discards the recommendation;
 *  - low confidence shows the alternative for both 2 and 3 projects;
 *  - degraded results carry the 降级建议，仅供参考 notice;
 *  - a load failure leaves manual selection and alignment usable;
 *  - user-visible copy never leaks internal jargon.
 */

import test from "node:test";
import assert from "node:assert/strict";

/* Must be imported first: installs browser globals before events.js
 * evaluates (it reads localStorage at module scope). */
import "./happy-setup.mjs";

import { state } from "../../../src/resualign/static/app/events.js";
import { renderSplitCanvas } from "../../../src/resualign/static/app/split-canvas.js";

const RESUMES = [
  { resume_id: "res-a", title: "AI 应用主简历", current_version: 2 },
  { resume_id: "res-b", title: "通用主简历", current_version: 1 },
];

function baseJob(jobId, overrides = {}) {
  return {
    job_id: jobId,
    title: "AI 应用工程师",
    company: "Acme",
    location: "上海",
    status: "draft",
    jd_text: "负责构建对话式 AI Agent，集成大模型 API。",
    ...overrides,
  };
}

const SINGLE_STRATEGY = {
  complexity: "single",
  direction_composition: [
    {
      direction: "AI 应用/Agent",
      weight: "primary",
      evidence: ["构建对话式 AI Agent", "集成大模型 API"],
    },
  ],
  recommended_project_count: 2,
  recommended_master_resume_id: "res-a",
  recommended_master_resume_title: "AI 应用主简历",
  recommended_master_resume_note: "",
  project_coverage: [
    {
      project: "智能客服平台",
      direction: "AI 应用/Agent",
      reason: "直接对应 AI 应用方向",
    },
    {
      project: "知识库检索服务",
      direction: "AI 应用/Agent",
      reason: "补足检索与集成证据",
    },
  ],
  intent_line_suggestion: "3 年 AI 应用与对话系统开发经验",
  skill_order_suggestion: ["Python", "LangChain", "Docker"],
  rationale: "单一 AI 应用方向，2 个项目深写。",
  risks: ["缺少消息队列实战证据"],
  confidence: "high",
  degraded: false,
};

const COMPOSITE_STRATEGY = {
  complexity: "composite",
  direction_composition: [
    {
      direction: "AI 应用/Agent",
      weight: "primary",
      evidence: ["构建对话式 AI Agent 产品"],
    },
    {
      direction: "Java 后端",
      weight: "secondary",
      evidence: ["高并发 Java 后端服务", "Spring Boot 开发"],
    },
  ],
  recommended_project_count: 3,
  recommended_master_resume_id: "res-a",
  recommended_master_resume_title: "AI 应用主简历",
  recommended_master_resume_note: "",
  project_coverage: [
    {
      project: "智能客服平台",
      direction: "AI 应用/Agent",
      reason: "对应 AI 应用方向",
    },
    {
      project: "电商后端服务",
      direction: "Java 后端",
      reason: "对应后端方向",
    },
  ],
  intent_line_suggestion: "AI 应用与 Java 后端复合背景",
  skill_order_suggestion: ["Java", "Spring Boot", "Python"],
  rationale: "复合方向，3 个项目分别覆盖两个方向。",
  risks: [],
  confidence: "high",
  degraded: false,
};

const LOW_CONFIDENCE_TWO = {
  ...SINGLE_STRATEGY,
  confidence: "low",
  risks: ["次方向证据不足，暂按单一方向建议"],
};

const LOW_CONFIDENCE_THREE = {
  ...COMPOSITE_STRATEGY,
  confidence: "low",
};

const DEGRADED_STRATEGY = {
  complexity: "single",
  direction_composition: [
    { direction: "AI 应用/Agent", weight: "primary", evidence: [] },
  ],
  recommended_project_count: 2,
  recommended_master_resume_id: null,
  recommended_master_resume_title: null,
  recommended_master_resume_note: "暂无合适的底稿，可手动选择",
  project_coverage: [],
  intent_line_suggestion: "",
  skill_order_suggestion: [],
  rationale: "模型暂不可用，已按岗位分类给出保守建议。",
  risks: ["请手动确认底稿后再运行对齐"],
  confidence: "low",
  degraded: true,
};

const strategyFixtures = new Map();
const fetchLog = [];

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status >= 200 && status < 300 ? "OK" : "Server Error",
    json: async () => body,
    clone() {
      return { json: async () => body };
    },
  };
}

async function mockFetch(url, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const path = String(url);
  fetchLog.push(`${method} ${path}`);
  const match = path.match(/\/api\/jobs\/([^/]+)\/resume-strategy$/);
  if (method === "POST" && match) {
    const jobId = decodeURIComponent(match[1]);
    const fixture = strategyFixtures.get(jobId);
    if (!fixture) return jsonResponse({ detail: "missing fixture" }, 500);
    if (fixture.networkError) throw new TypeError("network down");
    return jsonResponse(fixture.body, fixture.status ?? 200);
  }
  return jsonResponse({ detail: `no mock for ${method} ${path}` }, 404);
}

globalThis.fetch = mockFetch;

function registerStrategy(jobId, body, options = {}) {
  strategyFixtures.set(jobId, { body, ...options });
}

function renderWorkbench(jobData, resumes = RESUMES) {
  document.body.innerHTML = '<div id="app-router-view"></div>';
  localStorage.clear();
  state.route = { name: "workspace", jobId: jobData.job_id, resumeId: null };
  state.wbResumes = resumes;
  state.wbMobilePane = "controls";
  state.wbControlsOpen = true;
  state.wbExportDockOpen = false;
  state.wbAcceptedBullets = {};
  renderSplitCanvas(
    document.querySelector("#app-router-view"),
    {
      job: jobData,
      jd: {},
      gap: {},
      alignment: { status: "idle", diffs: [] },
      meta: {},
    },
    resumes,
    [jobData],
  );
  return document.querySelector("#app-router-view");
}

async function waitFor(fn, label, timeoutMs = 3000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const value = fn();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
  throw new Error(`waitFor timeout: ${label}`);
}

async function renderStrategyCard(jobId, strategy, options = {}) {
  registerStrategy(jobId, strategy, options);
  const app = renderWorkbench(baseJob(jobId));
  const card = await waitFor(
    () => app.querySelector("[data-strategy-card]") || app.querySelector("[data-strategy-error]"),
    `strategy card for ${jobId}`,
  );
  return { app, card };
}

function strategyFetches(jobId) {
  return fetchLog.filter(
    (entry) => entry === `POST /api/jobs/${encodeURIComponent(jobId)}/resume-strategy`,
  ).length;
}

test("strategy card mounts above the base-resume selector and fetches once", async () => {
  const jobId = "j-strategy-mount";
  const { app } = await renderStrategyCard(jobId, SINGLE_STRATEGY);

  const mount = app.querySelector("[data-strategy-card-mount]");
  assert.ok(mount, "strategy card mount point exists");
  assert.equal(mount.getAttribute("data-job-id"), jobId);
  const card = mount.querySelector("[data-strategy-card]");
  assert.ok(card, "strategy card renders inside the mount");

  const controls = app.querySelector(".pane-section--controls");
  assert.ok(controls, "controls section exists");
  const form = controls.querySelector("[data-form='split-align']");
  assert.ok(form, "base-resume form exists");
  const children = Array.from(controls.children);
  assert.ok(
    children.indexOf(mount) < children.indexOf(form),
    "strategy card mount precedes the base-resume selector",
  );
  assert.equal(
    strategyFetches(jobId),
    1,
    "strategy endpoint is called exactly once on render",
  );
});

test("re-rendering the canvas repaints the strategy card without refetching", async () => {
  const jobId = "j-strategy-rerender";
  const { app } = await renderStrategyCard(jobId, SINGLE_STRATEGY);
  const job = baseJob(jobId);
  state.route = { name: "workspace", jobId, resumeId: null };
  renderSplitCanvas(
    app,
    {
      job,
      jd: {},
      gap: {},
      alignment: { status: "idle", diffs: [] },
      meta: {},
    },
    RESUMES,
    [job],
  );
  const card = await waitFor(
    () => app.querySelector("[data-strategy-card]"),
    "strategy card repainted after canvas re-render",
  );
  assert.match(card.textContent, /单一方向/);
  assert.equal(
    strategyFetches(jobId),
    1,
    "a canvas re-render must reuse the cached strategy result",
  );
});

test("single-direction strategy shows label, evidence, master, coverage, intent, skills and risks", async () => {
  const { card } = await renderStrategyCard("j-strategy-single", SINGLE_STRATEGY);
  const text = card.textContent;

  assert.equal(
    card.querySelector("[data-strategy-complexity]").textContent.trim(),
    "单一方向",
  );
  assert.match(text, /主方向：.*AI 应用\/Agent/);
  assert.match(text, /“构建对话式 AI Agent”/);
  assert.match(text, /“集成大模型 API”/);
  const master = card.querySelector("[data-strategy-master]");
  assert.ok(master, "recommended master block renders");
  assert.match(master.textContent, /《AI 应用主简历》/);
  assert.match(master.textContent, /2 个项目/);
  assert.match(text, /智能客服平台（AI 应用\/Agent）—— 直接对应 AI 应用方向/);
  assert.match(text, /知识库检索服务（AI 应用\/Agent）—— 补足检索与集成证据/);
  assert.match(text, /3 年 AI 应用与对话系统开发经验/);
  assert.match(text, /Python → LangChain → Docker/);
  assert.match(text, /缺少消息队列实战证据/);
  assert.match(text, /单一 AI 应用方向，2 个项目深写。/);
  assert.ok(card.querySelector("[data-strategy-adopt]"), "adopt button renders");
  assert.ok(card.querySelector("[data-strategy-dismiss]"), "manual-select button renders");
  assert.equal(card.querySelector("[data-strategy-degraded]"), null);
  assert.doesNotMatch(text, /向量|相似度|prompt|embedding|cosine/i);
});

test("composite strategy shows both directions, evidence and three-project coverage", async () => {
  const { card } = await renderStrategyCard("j-strategy-composite", COMPOSITE_STRATEGY);
  const text = card.textContent;

  assert.equal(
    card.querySelector("[data-strategy-complexity]").textContent.trim(),
    "复合方向",
  );
  assert.match(text, /主方向：.*AI 应用\/Agent/);
  assert.match(text, /次方向：.*Java 后端/);
  assert.match(text, /“构建对话式 AI Agent 产品”/);
  assert.match(text, /“高并发 Java 后端服务”/);
  assert.match(text, /“Spring Boot 开发”/);
  assert.match(card.querySelector("[data-strategy-master]").textContent, /3 个项目/);
  assert.match(text, /智能客服平台（AI 应用\/Agent）—— 对应 AI 应用方向/);
  assert.match(text, /电商后端服务（Java 后端）—— 对应后端方向/);
  assert.match(text, /AI 应用与 Java 后端复合背景/);
  assert.match(text, /Java → Spring Boot → Python/);
  assert.match(text, /复合方向，3 个项目分别覆盖两个方向。/);
  assert.doesNotMatch(text, /向量|相似度|prompt|embedding|cosine/i);
});

test("adopt fills the base-resume selector only and never runs alignment", async () => {
  const jobId = "j-strategy-adopt";
  const { app, card } = await renderStrategyCard(jobId, SINGLE_STRATEGY);
  const select = app.querySelector("[data-form='split-align'] [name='master_resume_id']");
  assert.ok(select, "base-resume selector exists");
  select.value = "res-b";
  const fetchesBeforeClick = fetchLog.length;

  card.querySelector("[data-strategy-adopt]").click();

  assert.equal(select.value, "res-a", "adopt fills the recommended master resume");
  assert.equal(
    localStorage.getItem("resualign.currentResumeId"),
    "res-a",
    "adopt remembers the chosen master resume for the session",
  );
  assert.match(
    card.querySelector("[data-strategy-status]").textContent,
    /已采用推荐底稿；运行对齐仍由你手动触发。/,
  );
  assert.equal(
    fetchLog.length,
    fetchesBeforeClick,
    "adopt fires no network request (no automatic alignment)",
  );
  const runButton = app.querySelector('[data-action="run-alignment"]');
  assert.ok(runButton && !runButton.disabled, "manual alignment entry stays available");
});

test("manual select dismisses the recommendation and keeps the selector untouched", async () => {
  const jobId = "j-strategy-dismiss";
  const { app, card } = await renderStrategyCard(jobId, SINGLE_STRATEGY);
  const select = app.querySelector("[data-form='split-align'] [name='master_resume_id']");
  select.value = "res-b";
  const fetchesBefore = strategyFetches(jobId);

  card.querySelector("[data-strategy-dismiss]").click();

  const mount = app.querySelector("[data-strategy-card-mount]");
  assert.equal(mount.querySelector("[data-strategy-card]"), null);
  assert.match(mount.textContent, /已忽略策略建议，可手动选择底稿。/);
  assert.equal(select.value, "res-b", "manual select leaves the selector as-is");
  assert.equal(strategyFetches(jobId), fetchesBefore);
  assert.ok(
    app.querySelector('[data-action="run-alignment"]'),
    "alignment entry stays available after dismissing the card",
  );
});

test("low confidence shows an alternative for two projects", async () => {
  const { card } = await renderStrategyCard("j-strategy-low-two", LOW_CONFIDENCE_TWO);
  const text = card.textContent;
  assert.match(text, /备选方案/);
  assert.match(text, /3 个项目：3 个项目可在素材充足时补充支撑，覆盖更广。/);
  assert.equal(card.querySelector("[data-strategy-degraded]"), null, "low confidence is not degraded");
  assert.ok(card.querySelector("[data-strategy-adopt]"));
  assert.ok(card.querySelector("[data-strategy-dismiss]"));
  assert.doesNotMatch(text, /向量|相似度|prompt|embedding|cosine/i);
});

test("low confidence shows an alternative for three projects", async () => {
  const { card } = await renderStrategyCard("j-strategy-low-three", LOW_CONFIDENCE_THREE);
  const text = card.textContent;
  assert.match(text, /备选方案/);
  assert.match(text, /2 个项目：2 个项目各覆盖一个方向，聚焦深写，避免铺太开。/);
  assert.equal(card.querySelector("[data-strategy-degraded]"), null);
  assert.doesNotMatch(text, /向量|相似度|prompt|embedding|cosine/i);
});

test("degraded result shows the 仅供参考 notice and disables adopt without a master", async () => {
  const { card } = await renderStrategyCard("j-strategy-degraded", DEGRADED_STRATEGY);
  const text = card.textContent;

  const badge = card.querySelector("[data-strategy-degraded]");
  assert.ok(badge, "degraded badge renders");
  assert.equal(badge.textContent.trim(), "降级建议，仅供参考");
  assert.ok(
    card.querySelector("[data-strategy-complexity]").classList.contains("badge-amber"),
    "degraded label uses the amber styling",
  );
  const adopt = card.querySelector("[data-strategy-adopt]");
  assert.ok(adopt.disabled, "adopt is disabled when no master is recommended");
  assert.match(card.querySelector("[data-strategy-master-empty]").textContent, /暂无合适的底稿，可手动选择/);
  assert.match(text, /模型暂不可用，已按岗位分类给出保守建议。/);
  assert.doesNotMatch(text, /向量|相似度|prompt|embedding|cosine/i);

  const select = document.querySelector("[data-form='split-align'] [name='master_resume_id']");
  select.value = "res-b";
  assert.equal(select.value, "res-b", "manual selection still works in degraded mode");
});

test("a load failure never blocks manual selection or running alignment", async () => {
  for (const [jobId, options] of [
    ["j-strategy-error-http", { body: { detail: "boom" }, status: 500 }],
    ["j-strategy-error-net", { networkError: true }],
  ]) {
    registerStrategy(jobId, null, options);
    const app = renderWorkbench(baseJob(jobId));
    const error = await waitFor(
      () => app.querySelector("[data-strategy-error]"),
      `strategy error for ${jobId}`,
    );
    assert.match(
      error.textContent,
      /策略建议暂不可用，不影响手动选择底稿与运行对齐。/,
    );
    assert.equal(app.querySelector("[data-strategy-card]"), null);
    const select = app.querySelector("[data-form='split-align'] [name='master_resume_id']");
    assert.ok(select && !select.disabled, "selector remains usable");
    select.value = "res-b";
    assert.equal(select.value, "res-b");
    const runButton = app.querySelector('[data-action="run-alignment"]');
    assert.ok(runButton && !runButton.disabled, "manual alignment stays available");
    assert.equal(strategyFetches(jobId), 1, "failed load is not retried during render");
    assert.doesNotMatch(error.textContent, /向量|相似度|prompt|embedding|cosine/i);
  }
});
