/* P1（2026-12-06）AC4 行为级证据：真实 main.js 的分发器 + 真实按钮点击。
 *
 * 纯源码断言只能证明「字符串存在」，证明不了「点击真的发请求」。这里用
 * happy-dom 引导真实 main.js（与后端同构的 fetch 桩），从失败态渲染出的
 * 按钮点下去，断言：
 *   - retry-gap-stage → 恰好一次 POST /api/workbench/session/{id}/analyze；
 *   - 在途（请求未返回）时再次分发点击 → 不产生第二次请求，按钮 disabled；
 *   - JD 失败入口 analyze-jd → 同样一次分析请求。
 *
 * 在 base c6d364f 上（无 retry-gap-stage 处理器）本文件必须失败：点击不会
 * 产生任何 POST。
 */

import test from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";

const window = new Window({ url: "http://localhost/#/workspace/j1" });
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;

document.body.innerHTML = `
  <header>
    <h1 id="page-title"></h1>
    <p id="page-subtitle"></p>
    <select data-header-job-select></select>
    <span data-jobs-rail-count hidden></span>
  </header>
  <nav class="tabs">
    <button type="button" data-route="dashboard">驾驶舱</button>
    <button type="button" data-route="workspace">工作台</button>
  </nav>
  <main>
    <div id="app-router-view"></div>
    <div id="print-root"></div>
  </main>`;

const SESSION_JOB = {
  job_id: "j1",
  title: "后端工程师",
  company: "测试公司",
  location: "上海",
  jd_text: "负责后端服务开发，要求熟悉 Python 与数据库。",
  alignment_status: "succeeded",
};

const scenarios = {
  j1: {
    session_id: "j1",
    job: { ...SESSION_JOB },
    jd: {
      status: "ready",
      profile: { job_title: "后端工程师", required_skills: ["Python"] },
    },
    gap: { status: "failed", error: "模型响应超时", code: "timeout" },
    alignment: { status: "failed", error: "对齐失败", diffs: [], invalid_diffs: [] },
  },
  j2: {
    session_id: "j2",
    job: { ...SESSION_JOB, job_id: "j2", title: "数据工程师" },
    jd: { status: "failed", error: "模型响应超时", code: "timeout" },
    gap: {},
    alignment: { status: "failed", error: "对齐失败", diffs: [], invalid_diffs: [] },
  },
  j3: {
    session_id: "j3",
    job: { ...SESSION_JOB, job_id: "j3", title: "平台工程师" },
    jd: {
      status: "ready",
      profile: { job_title: "平台工程师", required_skills: ["Go"] },
    },
    gap: { status: "failed", error: "模型响应超时", code: "timeout" },
    alignment: { status: "failed", error: "对齐失败", diffs: [], invalid_diffs: [] },
  },
};

const jobs = Object.values(scenarios).map((session) => ({ ...session.job }));

const analyzeCalls = [];
let analyzeDeferred = null;

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: "OK",
    json: async () => data,
    clone() {
      return this;
    },
  };
}

function fetchStub(path, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const url = String(path);
  if (url === "/api/auth/me") {
    return Promise.resolve(jsonResponse({ user_id: "u1" }));
  }
  if (url.startsWith("/api/jobs?view=summary")) {
    return Promise.resolve(jsonResponse([]));
  }
  if (url.startsWith("/api/jobs?limit=")) {
    return Promise.resolve(jsonResponse(jobs));
  }
  if (url === "/api/dashboard") {
    return Promise.resolve(jsonResponse({ kpi: { jobs: jobs.length } }));
  }
  if (url === "/api/master-resumes") {
    return Promise.resolve(jsonResponse([]));
  }
  const sessionMatch = url.match(/^\/api\/workspace\/session\/([^/]+)$/);
  if (sessionMatch) {
    const session = scenarios[decodeURIComponent(sessionMatch[1])];
    return Promise.resolve(jsonResponse(session || null));
  }
  const analyzeMatch = url.match(/^\/api\/workbench\/session\/([^/]+)\/analyze$/);
  if (analyzeMatch && method === "POST") {
    analyzeCalls.push(decodeURIComponent(analyzeMatch[1]));
    if (analyzeDeferred) return analyzeDeferred.promise;
    return Promise.resolve(jsonResponse({}));
  }
  return Promise.resolve(jsonResponse({}));
}

globalThis.fetch = fetchStub;
window.fetch = fetchStub;

/* boot() runs on import; wait for the first workspace paint. */
await import("../../../src/resualign/static/app/main.js");

async function waitFor(probe, label, timeoutMs = 4000) {
  const started = Date.now();
  for (;;) {
    const value = probe();
    if (value) return value;
    if (Date.now() - started > timeoutMs) {
      throw new Error(`timeout waiting for ${label}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

async function flush(rounds = 5) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function navigateTo(jobId, selector) {
  window.location.hash = `#/workspace/${jobId}`;
  return waitFor(
    () => document.querySelector(selector),
    `${selector} on ${jobId}`,
  );
}

const bootReady = waitFor(
  () => document.querySelector('[data-action="retry-gap-stage"]'),
  "initial workspace canvas",
);

test("retry-gap-stage click dispatches exactly one analyze POST", async () => {
  await bootReady;
  const button = document.querySelector('[data-action="retry-gap-stage"]');
  assert.ok(button, "失败态必须渲染重试差距分析按钮");
  analyzeCalls.length = 0;
  analyzeDeferred = null;

  button.click();

  await waitFor(() => analyzeCalls.length === 1, "first analyze POST");
  assert.deepEqual(analyzeCalls, ["j1"], "请求必须带当前 session id");
  await waitFor(
    () => !document.querySelector('[data-action="retry-gap-stage"]'),
    "failure banner to disappear after retry",
  );
  assert.equal(scenarios.j1.gap.status, "queued");
  assert.equal(scenarios.j1.gap.error, null);
});

test("a second click while the analyze request is in flight is ignored", async () => {
  const button = await navigateTo("j3", '[data-action="retry-gap-stage"]');
  analyzeCalls.length = 0;
  let release;
  analyzeDeferred = {
    promise: new Promise((resolve) => {
      release = resolve;
    }),
  };

  button.click();
  await waitFor(() => analyzeCalls.length === 1, "first analyze POST for j3");
  assert.equal(button.disabled, true, "在途时按钮必须禁用");

  /* 绕过 disabled 再分发一次真实 click 事件，验证分发器层也会忽略重复。 */
  button.dispatchEvent(
    new window.MouseEvent("click", { bubbles: true, cancelable: true }),
  );
  await flush();
  assert.deepEqual(analyzeCalls, ["j3"], "在途重复点击不得产生第二次 POST");

  release(jsonResponse({}));
  analyzeDeferred = null;
  await waitFor(
    () => !document.querySelector('[data-action="retry-gap-stage"]'),
    "banner to disappear after deferred response",
  );
  assert.equal(scenarios.j3.gap.status, "queued");
});

test("JD failure retry entry dispatches one analyze POST", async () => {
  const button = await navigateTo("j2", '[data-jd-notice] [data-action="analyze-jd"]');
  analyzeCalls.length = 0;
  analyzeDeferred = null;

  button.click();
  await waitFor(() => analyzeCalls.length === 1, "analyze POST for JD retry");
  assert.deepEqual(analyzeCalls, ["j2"]);
  await waitFor(
    () => !document.querySelector('[data-action="analyze-jd"]'),
    "JD failure notice to disappear after retry",
  );
  assert.equal(scenarios.j2.jd.status, "queued");
});
