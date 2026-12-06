/* P1 regression: the job-hall filters must be a server round-trip, not a
 * repaint of the previous server subset, and a deep link must never inherit
 * stale global filter state.
 *
 * Old behaviour (still in the base commit):
 *  - `#/jobs?status=applied` fetches an applied-only page; clicking 清除 only
 *    repaints that page, so the library never comes back.
 *  - the 投递状态 select only calls paintResults() over the same applied-only
 *    page, so switching to 面试中 shows nothing.
 *  - applyJobsQuery only overwrites URL keys that are present, so the global
 *    `state.filters.status` stays applied after navigating to plain `#/jobs`.
 *
 * These tests therefore stay red on the old implementation: either no request
 * is issued, or the stale key survives.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";

const window = new Window({
  url: "http://localhost:8014/#/jobs?status=applied",
});
globalThis.window = window;
globalThis.document = window.document;
globalThis.localStorage = window.localStorage;
globalThis.FormData = window.FormData;
globalThis.HTMLElement = window.HTMLElement;
globalThis.Element = window.Element;
globalThis.Node = window.Node;
globalThis.HTMLInputElement = window.HTMLInputElement;
globalThis.HTMLFormElement = window.HTMLFormElement;

globalThis.localStorage.setItem("resualign.jobs.view", "list");

document.body.innerHTML = `
  <div class="app-main">
    <main id="app-router-view"></main>
  </div>
  <div id="print-root"></div>
  <div id="toast-region"></div>
`;

function job(id, title, status, patch = {}) {
  return {
    job_id: id,
    title,
    company: "示例公司",
    location: "上海",
    status,
    match_score: 70,
    jd_excerpt: "负责服务端开发与交付。",
    has_jd_profile: true,
    alignment_status: "idle",
    usable_diffs: 0,
    final_draft_version: 0,
    ...patch,
  };
}

const ALL_JOBS = [
  job("a1", "后端工程师", "applied"),
  job("a2", "服务端工程师", "applied"),
  job("i1", "后端开发（面试）", "interview"),
  job("i2", "平台工程师", "interview"),
  job("i3", "数据工程师", "interview"),
  job("d1", "前端工程师", "draft"),
  job("d2", "测试工程师", "draft"),
];

const calls = { jobs: [] };
/* Per-status artificial latency so the race case can resolve out of order. */
const delayByStatus = new Map();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function jsonBody(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

function queryOf(url) {
  return new URLSearchParams(String(url).split("?")[1] || "");
}

function jobsFor(url) {
  const params = queryOf(url);
  const status = params.get("status");
  const search = (params.get("search") || "").trim();
  return ALL_JOBS.filter((item) => {
    if (status && item.status !== status) return false;
    if (search && !item.title.includes(search)) return false;
    return true;
  });
}

async function mockFetch(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const url = String(path);
  if (method === "GET" && url.startsWith("/api/auth/me")) {
    return jsonBody({ ok: true });
  }
  if (method === "GET" && url.startsWith("/api/settings")) {
    return jsonBody({
      classification_vocabulary: {
        job_functions: ["后端"],
        seniorities: ["初级"],
        statuses: ["未投递", "已投递"],
      },
    });
  }
  if (method === "GET" && url.startsWith("/api/dashboard")) {
    return jsonBody({
      kpi: { jobs: ALL_JOBS.length },
      advance: {
        pending_draft: 0,
        unanalyzed: 0,
        unaligned: ALL_JOBS.length,
        failed: 0,
        finalized: 0,
      },
    });
  }
  if (method === "GET" && url.startsWith("/api/jobs?")) {
    calls.jobs.push(url);
    const delay = delayByStatus.get(queryOf(url).get("status"));
    if (delay) await sleep(delay);
    return jsonBody(jobsFor(url));
  }
  if (method === "GET" && /^\/api\/jobs\/[^/?]+$/.test(url)) {
    const id = url.split("/")[3];
    return jsonBody(ALL_JOBS.find((item) => item.job_id === id) || job(id, id, "draft"));
  }
  if (
    method === "GET" &&
    (url.startsWith("/api/master-resumes") ||
      url.startsWith("/api/llm/nodes") ||
      url.startsWith("/api/automation/rules"))
  ) {
    return jsonBody([]);
  }
  return jsonBody({ detail: `no mock for ${method} ${url}` }, 404);
}

globalThis.fetch = mockFetch;

await import("../../../src/resualign/static/app/main.js");

async function waitFor(fn, label, timeoutMs = 4000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const value = fn();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 15));
  }
  throw new Error(`waitFor timeout: ${label}`);
}

const cardIds = () =>
  [...document.querySelectorAll("[data-jh-card]")].map(
    (node) => node.dataset.jhCard,
  );
const resultCount = () =>
  document.querySelector("[data-jh-result-count]")?.textContent || "";
const requestsAfter = (index) => calls.jobs.slice(index);
const hasStatus = (url) => queryOf(url).has("status");
const statusOf = (url) => queryOf(url).get("status");

test("deep link #/jobs?status=applied loads only the applied subset", async () => {
  await waitFor(() => cardIds().length > 0, "first paint");
  assert.deepEqual(cardIds().sort(), ["a1", "a2"]);
  assert.ok(
    calls.jobs.some((url) => statusOf(url) === "applied"),
    "the deep link reaches the server",
  );
  assert.match(resultCount(), /共 2 个岗位/);
});

test("clearing the filter refetches the whole library without status", async () => {
  const before = calls.jobs.length;
  document.querySelector("[data-jh-clear]").click();

  await waitFor(
    () => requestsAfter(before).some((url) => !hasStatus(url)),
    "reset issues a request without status",
  );
  await waitFor(() => cardIds().length === ALL_JOBS.length, "full library painted");

  assert.deepEqual(cardIds().sort(), ALL_JOBS.map((item) => item.job_id).sort());
  assert.match(resultCount(), new RegExp(`共 ${ALL_JOBS.length} 个岗位`));
  assert.doesNotMatch(window.location.hash, /(?:^|[?&])status=/);
});

test("changing the status select refetches with the new status", async () => {
  const select = document.querySelector('[data-jh-filter="status"]');
  assert.ok(select, "status select rendered");
  const before = calls.jobs.length;

  select.value = "interview";
  select.dispatchEvent(new window.Event("change", { bubbles: true }));

  await waitFor(
    () => requestsAfter(before).some((url) => statusOf(url) === "interview"),
    "status change reaches the server",
  );
  await waitFor(
    () => cardIds().sort().join(",") === "i1,i2,i3",
    "interview rows painted",
  );
  assert.match(window.location.hash, /(?:^|[?&])status=interview(?:&|$)/);
  assert.match(resultCount(), /共 3 个岗位/);
});

test("typing in the search box refetches with the keyword", async () => {
  const input = document.querySelector("[data-jh-search]");
  assert.ok(input, "search input rendered");
  const before = calls.jobs.length;

  input.value = "后端";
  input.dispatchEvent(new window.Event("input", { bubbles: true }));

  await waitFor(
    () => requestsAfter(before).some((url) => queryOf(url).get("search") === "后端"),
    "search reaches the server",
  );
  await waitFor(
    () => cardIds().sort().join(",") === "i1",
    "server search result painted inside the active status filter",
  );
});

test("a slow older request cannot overwrite a newer filter result", async () => {
  /* Clear the search first so both rapid changes share the same signature
   * shape and the only difference is status. */
  document.querySelector("[data-jh-clear]").click();
  await waitFor(() => cardIds().length === ALL_JOBS.length, "library restored");
  /* Let any pending debounce from the search test settle. */
  await sleep(350);

  const select = document.querySelector('[data-jh-filter="status"]');
  delayByStatus.set("applied", 250);
  const before = calls.jobs.length;

  select.value = "applied";
  select.dispatchEvent(new window.Event("change", { bubbles: true }));
  select.value = "interview";
  select.dispatchEvent(new window.Event("change", { bubbles: true }));

  await waitFor(
    () => cardIds().sort().join(",") === "i1,i2,i3",
    "newest result painted",
  );
  await sleep(350); /* the slow applied response lands now */
  assert.deepEqual(
    cardIds().sort(),
    ["i1", "i2", "i3"],
    "stale applied response was discarded",
  );
  assert.ok(
    requestsAfter(before).some((url) => statusOf(url) === "applied"),
    "the slow request really was in flight",
  );
  assert.match(window.location.hash, /(?:^|[?&])status=interview(?:&|$)/);
});
