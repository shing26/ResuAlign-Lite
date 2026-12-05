/* P1（2026-12-06）：分析失败无重试入口。
 *
 * 这里守三条线：
 *   1. actions 分发表真的有 retry-gap-stage 处理器，且走分析入口；
 *   2. 失败态重试真的 POST /api/workbench/session/{id}/analyze 并回写 queued；
 *   3. queued/running 与同帧连点都被忽略，不会并发分析。
 *
 * 旧实现（format.js 有按钮、main.js 无处理器、analyzeActiveJd 遇 jd.profile
 * 直接 return）在前两条上必红。
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/* Must be imported first: installs browser globals before events.js
 * evaluates (it reads localStorage at module scope). */
import "./dom/happy-setup.mjs";

import { jdNoticeHtml } from "../../src/resualign/static/app/format.js";
import {
  retryWorkbenchAnalysis,
  workbenchAnalysisRetryBlocked,
} from "../../src/resualign/static/app/split-canvas.js";

const here = dirname(fileURLToPath(import.meta.url));
const APP = join(here, "../../src/resualign/static/app");
const MAIN = readFileSync(join(APP, "main.js"), "utf8");
const SPLIT = readFileSync(join(APP, "split-canvas.js"), "utf8");

const ANALYZE_CALL = ["/api/workbench/session/s1/analyze", { method: "POST" }];

function gapFailedSession() {
  return {
    session_id: "s1",
    jd: { status: "ready", profile: { job_title: "后端工程师" } },
    gap: { status: "failed", error: "模型响应超时", code: "timeout" },
  };
}

function jdFailedSession() {
  return {
    session_id: "s1",
    jd: { status: "failed", error: "模型响应超时", code: "timeout" },
    gap: {},
  };
}

/* ------------------------------------------------------------------ */
/* actions dispatch                                                    */
/* ------------------------------------------------------------------ */

test("actions dispatch registers retry-gap-stage and routes it to the analysis entry", () => {
  const actionsAt = MAIN.indexOf("const actions = {");
  const handlerAt = MAIN.indexOf('"retry-gap-stage"');
  assert.ok(actionsAt >= 0, "actions dispatch table not found");
  assert.ok(
    handlerAt > actionsAt,
    'main.js 的 actions 分发表必须注册 "retry-gap-stage"（旧实现只有按钮没有处理器）',
  );
  const block = MAIN.slice(handlerAt, MAIN.indexOf("\n  },", handlerAt));
  assert.match(
    block,
    /retryWorkbenchAnalysis\s*\(/,
    "retry-gap-stage 必须调用 split-canvas 的分析重跑入口",
  );
  assert.match(
    block,
    /button/,
    "处理器要拿到被点的按钮，才能禁用/恢复",
  );
});

test("analyze-jd shares the same retry path and reports no-op states", () => {
  const handlerAt = MAIN.indexOf('"analyze-jd"');
  assert.ok(handlerAt > MAIN.indexOf("const actions = {"));
  const block = MAIN.slice(handlerAt, MAIN.indexOf("\n  },", handlerAt));
  assert.match(block, /analyzeActiveJd\(\{\s*button\s*\}\)/);
  assert.match(block, /result\.started === false/);
});

/* ------------------------------------------------------------------ */
/* retry behaviour                                                     */
/* ------------------------------------------------------------------ */

test("gap-failed retry POSTs the analyze endpoint and clears the failure state", async () => {
  const session = gapFailedSession();
  const calls = [];
  const result = await retryWorkbenchAnalysis(session, {
    request: async (url, options) => {
      calls.push([url, options]);
      return {};
    },
  });
  assert.deepEqual(result, { started: true });
  assert.deepEqual(calls, [ANALYZE_CALL]);
  assert.equal(session.jd.status, "queued");
  assert.equal(session.jd.error, null);
  assert.equal(session.gap.status, "queued");
  assert.equal(session.gap.error, null);
});

test("jd-failed retry is allowed for a session without a profile", async () => {
  const session = jdFailedSession();
  let calls = 0;
  const result = await retryWorkbenchAnalysis(session, {
    request: async () => {
      calls += 1;
      return {};
    },
  });
  assert.deepEqual(result, { started: true });
  assert.equal(calls, 1);
  assert.equal(session.jd.status, "queued");
  assert.equal(session.gap.status, "queued");
});

test("queued and running stages are ignored instead of double-submitting", async () => {
  for (const [field, status] of [
    ["jd", "queued"],
    ["jd", "running"],
    ["gap", "queued"],
    ["gap", "running"],
  ]) {
    const session = gapFailedSession();
    session[field] = { ...session[field], status };
    let calls = 0;
    const result = await retryWorkbenchAnalysis(session, {
      request: async () => {
        calls += 1;
        return {};
      },
    });
    assert.deepEqual(result, { started: false, reason: "pending" });
    assert.equal(calls, 0, `${field}=${status} 时不能发请求`);
  }
});

test("a second click while the first request is in flight is ignored", async () => {
  const session = gapFailedSession();
  const calls = [];
  let release;
  const pending = new Promise((resolve) => {
    release = resolve;
  });
  const request = async (url, options) => {
    calls.push([url, options]);
    await pending;
    return {};
  };

  const first = retryWorkbenchAnalysis(session, { request });
  const second = await retryWorkbenchAnalysis(session, { request });
  assert.deepEqual(second, { started: false, reason: "in-flight" });
  assert.equal(calls.length, 1, "同帧连点只能产生一次 POST");

  release();
  assert.deepEqual(await first, { started: true });
});

test("a completed analysis is not re-run", () => {
  const session = {
    session_id: "s1",
    jd: { status: "ready", profile: { job_title: "后端工程师" } },
    gap: { status: "ready", gap_report: { missing_keywords: [] } },
  };
  assert.equal(workbenchAnalysisRetryBlocked(session), "complete");
});

test("blocked reasons cover missing session and both pending stages", () => {
  assert.equal(workbenchAnalysisRetryBlocked(null), "no-session");
  assert.equal(workbenchAnalysisRetryBlocked({}), "no-session");
  assert.equal(workbenchAnalysisRetryBlocked(gapFailedSession()), null);
  assert.equal(workbenchAnalysisRetryBlocked(jdFailedSession()), null);
});

/* ------------------------------------------------------------------ */
/* JD failure entry                                                    */
/* ------------------------------------------------------------------ */

test("jdNoticeHtml renders a retry entry only for a failed profile", () => {
  const html = jdNoticeHtml({
    status: "failed",
    error: "模型响应超时",
    code: "timeout",
  });
  assert.match(html, /data-jd-notice/);
  assert.match(html, /data-action="analyze-jd"/);
  assert.match(html, /重试 JD 分析/);
  assert.match(html, /模型响应超时/);
  assert.equal(jdNoticeHtml({ status: "ready", profile: { job_title: "x" } }), null);
  assert.equal(jdNoticeHtml({ status: "queued" }), null);
  assert.equal(jdNoticeHtml(null), null);
});

test("split canvas mounts the JD failure entry in the job-summary pane", () => {
  assert.match(
    SPLIT,
    /data-jd-summary[\s\S]*?\$\{jdNoticeHtml\(jd\) \|\| ""\}/,
    "岗位职责萃取样例里必须渲染 JD 失败入口",
  );
});

test("autoAnalyzeJd delegates to the same retry path and keeps failed manual-only", () => {
  const match = SPLIT.match(
    /async function autoAnalyzeJd\(session\) \{[\s\S]*?\r?\n}\r?\n/,
  );
  assert.ok(match, "autoAnalyzeJd not found");
  assert.match(
    match[0],
    /retryWorkbenchAnalysis\(session\)/,
    "自动分析与手动重试必须共用同一入口",
  );
  assert.match(
    match[0],
    /jd\.status === "failed"/,
    "failed 不自动重跑（避免刷新页面反复付费），交给手动入口",
  );
});
