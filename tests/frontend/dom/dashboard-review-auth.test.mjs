/* B4（2026-12-06）AC4 行为级证据：认证模式下驾驶舱/复盘的鉴权与错误态。
 *
 * 用 happy-dom 直接渲染真实视图模块，并用 fetch 桩记录请求头：
 *   - 无 token + 401：驾驶舱必须显示「未登录/无权限」+ 登录入口，
 *     不得渲染全 0 KPI（旧实现把 401 当空数据，本文件第 1 条在 base 上必红）；
 *   - 有 token：dashboard 的三个受保护请求都带 Authorization: Bearer 并渲染数据；
 *   - 复盘 401：必须有登录入口，不能只剩「暂不可用」；
 *   - 复盘标注 PATCH：同样带 Bearer（旧实现是裸 fetch，必红）。
 */

import test from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";

const window = new Window({ url: "http://localhost:8000/" });
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;
/* 401 会走 openLoginModal → focus-trap，需要这些构造器做 instanceof 判断。 */
globalThis.HTMLElement = window.HTMLElement;
globalThis.Element = window.Element;
globalThis.Node = window.Node;
globalThis.HTMLInputElement = window.HTMLInputElement;
globalThis.HTMLFormElement = window.HTMLFormElement;
globalThis.FormData = window.FormData;

const { renderDashboard } = await import(
  "../../../src/resualign/static/app/dashboard-view.js"
);
const { renderReviewView } = await import(
  "../../../src/resualign/static/app/review-view.js"
);
const { state } = await import("../../../src/resualign/static/app/events.js");

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 401 ? "Unauthorized" : "OK",
    json: async () => data,
    clone() {
      return this;
    },
  };
}

function unauthorized() {
  return jsonResponse({ detail: "Not authenticated" }, 401);
}

function newContainer() {
  const container = document.createElement("div");
  document.body.append(container);
  return container;
}

async function waitFor(probe, label, timeoutMs = 2000) {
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

/* ------------------------------------------------------------------ */
/* AC2：无 token 401 → 驾驶舱错误/登录态，而不是全 0                     */
/* ------------------------------------------------------------------ */

test("dashboard shows a login error state on 401 instead of zero KPIs", async () => {
  state.token = "";
  state.personal = false;
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url: String(url), options });
    return unauthorized();
  };

  const container = newContainer();
  await renderDashboard(container);

  const error = container.querySelector("[data-dashboard-auth-error]");
  assert.ok(error, "401 必须渲染驾驶舱鉴权错误态");
  assert.match(error.textContent, /未登录|无权限/);
  assert.ok(
    error.querySelector('[data-action="open-login"]'),
    "错误态必须提供登录入口",
  );
  assert.equal(
    container.querySelector("[data-dashboard-kpis]"),
    null,
    "401 不得渲染全 0 KPI 冒充空数据",
  );
  assert.equal(container.querySelector('[data-kpi="jobs"]'), null);
  assert.ok(calls.length >= 1);
});

/* ------------------------------------------------------------------ */
/* AC1/AC4：有 token → Bearer + 真实数据渲染                            */
/* ------------------------------------------------------------------ */

test("dashboard sends Bearer on every protected request and renders data", async () => {
  state.token = "test-token";
  state.personal = false;
  const seen = [];
  const responseFor = (url) => {
    if (url === "/api/dashboard") {
      return jsonResponse({
        kpi: { jobs: 7, applied: 4, interview: 2, offer: 1, declined: 0 },
        skill_gaps: [],
        quick_continue: null,
        quality: null,
      });
    }
    if (url.startsWith("/api/jobs")) {
      return jsonResponse([{ job_id: "j1", title: "后端工程师", status: "applied" }]);
    }
    if (url === "/api/master-resumes") return jsonResponse([]);
    if (url === "/api/analytics/application-funnel") return jsonResponse({});
    return jsonResponse({});
  };
  globalThis.fetch = async (url, options = {}) => {
    seen.push({
      url: String(url),
      authorization: options.headers && options.headers.Authorization,
    });
    return responseFor(String(url));
  };

  const container = newContainer();
  await renderDashboard(container);

  const protectedUrls = ["/api/dashboard", "/api/jobs?limit=500", "/api/master-resumes"];
  for (const url of protectedUrls) {
    const call = seen.find((item) => item.url === url);
    assert.ok(call, `必须请求 ${url}`);
    assert.equal(
      call.authorization,
      "Bearer test-token",
      `${url} 必须带 Bearer token`,
    );
  }
  assert.equal(container.querySelector("[data-dashboard-auth-error]"), null);
  assert.ok(container.querySelector("[data-dashboard-kpis]"), "成功态渲染 KPI");
  assert.match(
    container.querySelector('[data-kpi="jobs"]').textContent,
    /7/,
    "渲染接口返回的真实岗位数",
  );
});

test("dashboard distinguishes a non-auth load failure from empty data", async () => {
  state.token = "test-token";
  state.personal = false;
  globalThis.fetch = async () => jsonResponse({ detail: "boom" }, 500);

  const container = newContainer();
  await renderDashboard(container);

  assert.ok(container.querySelector("[data-dashboard-load-error]"));
  assert.equal(container.querySelector("[data-dashboard-kpis]"), null);
  assert.ok(container.querySelector('[data-action="reload"]'));
});

/* ------------------------------------------------------------------ */
/* AC2：复盘 401 → 登录入口                                             */
/* ------------------------------------------------------------------ */

test("review shows a login entry on 401 instead of a dead-end message", async () => {
  state.token = "";
  state.personal = false;
  globalThis.fetch = async () => unauthorized();

  const container = newContainer();
  await renderReviewView(container);

  const error = container.querySelector("[data-review-auth-error]");
  assert.ok(error, "401 必须渲染复盘鉴权错误态");
  assert.match(error.textContent, /未登录|无权限/);
  assert.ok(
    error.querySelector('[data-action="open-login"]'),
    "复盘错误态必须提供登录入口",
  );
});

/* ------------------------------------------------------------------ */
/* AC1：复盘标注 PATCH 走 api()，带 Bearer                              */
/* ------------------------------------------------------------------ */

test("review annotation PATCH carries the Bearer token", async () => {
  state.token = "review-token";
  state.personal = false;
  const applied = new Date().toISOString();
  const patches = [];
  globalThis.fetch = async (url, options = {}) => {
    const path = String(url);
    const method = String(options.method || "GET").toUpperCase();
    if (method === "PATCH") {
      patches.push({ path, options });
      return jsonResponse({ ok: true });
    }
    if (path === "/api/review") {
      return jsonResponse({
        generated_at: applied,
        week_pace: [],
        stage_distribution: { applied: 1 },
        actions: {},
        attribution: {},
      });
    }
    if (path.startsWith("/api/jobs")) {
      return jsonResponse([
        {
          job_id: "j1",
          title: "后端工程师",
          company: "Acme",
          status: "applied",
          applied_at: applied,
          application_result: null,
        },
      ]);
    }
    return jsonResponse({});
  };

  const container = newContainer();
  await renderReviewView(container);

  const select = await waitFor(
    () => container.querySelector("[data-annotate-select]"),
    "annotate select",
  );
  select.value = "screen_pass";
  select.dispatchEvent(new window.Event("change", { bubbles: true }));

  const patch = await waitFor(() => patches[0], "PATCH /api/jobs/j1");
  assert.equal(patch.path, "/api/jobs/j1");
  assert.equal(patch.options.method, "PATCH");
  assert.equal(
    patch.options.headers && patch.options.headers.Authorization,
    "Bearer review-token",
    "标注 PATCH 必须带 Bearer token",
  );
});
