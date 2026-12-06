/* R5（2026-12-07）：看板写投递事实源的失败路径必须可见。
 *
 * 背景：岗位状态进入「已投递」时后端会同步 `job_applications`，失败必须
 * 让看板显示错误，而不是先弹「岗位状态已更新」。这里守两条线：
 *   1. 行为级：真实 `bindBoardDrag` 的 drop 失败时，toast 只出现错误文案；
 *   2. 结构级：状态下拉与「标记已投递」的失败分支都走 error toast，
 *      成功 toast 只在请求成功之后出现。
 *
 * 旧实现（PATCH 失败被吞、成功文案照弹）在第 1 条上必红。
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/* Must be imported first: installs browser globals before events.js
 * evaluates (it reads localStorage at module scope). */
import "./dom/happy-setup.mjs";

import { bindBoardDrag } from "../../src/resualign/static/app/kanban.js";
import { state } from "../../src/resualign/static/app/events.js";

const here = dirname(fileURLToPath(import.meta.url));
const APP = join(here, "../../src/resualign/static/app");
const read = (name) => readFileSync(join(APP, name), "utf8");

function boardHtml(status = "applied") {
  return `
    <div id="toast-region"></div>
    <div id="board">
      <article class="board-card" data-board-drag data-job-id="j1">Card</article>
      <section class="board-column" data-board-drop data-status="${status}">
        <div class="board-column-body"></div>
      </section>
    </div>`;
}

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 422 ? "Unprocessable Entity" : "OK",
    json: async () => body,
    clone() {
      return this;
    },
  };
}

function stubFetch(handler) {
  const calls = [];
  globalThis.fetch = async (path, options = {}) => {
    calls.push({ path: String(path), options });
    return handler(String(path), options);
  };
  return calls;
}

function dropIntoBoard(jobId = "j1") {
  const card = document.querySelector("[data-board-drag]");
  const column = document.querySelector("[data-board-drop]");
  card.dispatchEvent(new window.Event("dragstart"));
  const drop = new window.Event("drop", { cancelable: true });
  drop.dataTransfer = { getData: () => jobId };
  column.dispatchEvent(drop);
}

async function waitFor(fn, label, timeoutMs = 1000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const value = fn();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(`waitFor timeout: ${label}`);
}

const toasts = () =>
  [...document.querySelectorAll("#toast-region .toast")].map((node) => ({
    text: node.textContent,
    kind: node.className,
  }));

test("failed 已投递 drop shows the error and never claims success", async () => {
  document.body.innerHTML = boardHtml("applied");
  state.jobs = [{ job_id: "j1", status: "draft" }];
  const calls = stubFetch(() =>
    jsonResponse({ detail: "投递事实源写入失败", request_id: "req-1" }, 422),
  );
  bindBoardDrag(document.getElementById("board"), () => {});

  dropIntoBoard("j1");

  const shown = await waitFor(
    () => (toasts().length ? toasts() : null),
    "error toast",
  );
  assert.equal(calls.length, 1, "the drop must hit the bulk-status endpoint");
  assert.match(calls[0].path, /\/api\/kanban\/bulk-status$/);
  assert.equal(shown.length, 1, "exactly one toast for one failed drop");
  assert.match(shown[0].text, /投递事实源写入失败/);
  assert.match(shown[0].kind, /\berror\b/);
  assert.ok(
    !shown.some((item) => /岗位状态已更新/.test(item.text)),
    "a failed sync must not render the success copy",
  );
});

test("successful 已投递 drop still reports success", async () => {
  document.body.innerHTML = boardHtml("applied");
  state.jobs = [{ job_id: "j1", status: "draft" }];
  stubFetch(() =>
    jsonResponse({
      idempotency_key: "",
      updated: 1,
      total: 1,
      results: [{ job_id: "j1", updated: true, status: "updated", job: {} }],
    }),
  );
  bindBoardDrag(document.getElementById("board"), () => {});

  dropIntoBoard("j1");

  const shown = await waitFor(
    () => (toasts().length ? toasts() : null),
    "success toast",
  );
  assert.equal(shown.length, 1);
  assert.match(shown[0].text, /岗位状态已更新/);
  assert.match(shown[0].kind, /\bsuccess\b/);
});

test("board status dropdown routes its failure through the error toast", () => {
  const main = read("main.js");
  const branchAt = main.indexOf('target.matches("[data-board-status]")');
  assert.ok(branchAt >= 0, "board status select branch not found");
  const block = main.slice(branchAt, main.indexOf("if (target.matches(\"[data-job-switcher]\")", branchAt));
  assert.match(
    block,
    /\.catch\(\(error\) => toast\(error\.message, "error"\)\)/,
    "下拉切换失败必须显示 error toast",
  );
  const successAt = block.indexOf('toast("岗位状态已更新", "success")');
  const catchAt = block.indexOf('.catch((error) => toast(error.message, "error"))');
  assert.ok(successAt >= 0 && catchAt > successAt, "success copy stays inside the resolved path");
});

test("标记已投递 failure is surfaced by the shared patchStatus catch", () => {
  const hall = read("job-hall.js");
  const patchAt = hall.indexOf("async function patchStatus(");
  assert.ok(patchAt >= 0, "patchStatus not found");
  const block = hall.slice(patchAt, hall.indexOf("\n}", patchAt));
  const successAt = block.indexOf('toast("投递状态已更新", "success")');
  const catchAt = block.indexOf('toast(error.message || "投递状态更新失败", "error")');
  assert.ok(successAt >= 0, "patchStatus success toast not found");
  assert.ok(catchAt > successAt, "标记已投递失败必须走 error toast");

  const markAt = hall.indexOf("function markApplied(");
  assert.ok(markAt >= 0, "markApplied not found");
  assert.match(
    hall.slice(markAt, hall.indexOf("\n}", markAt)),
    /patchStatus\(job, "applied"\)/,
    "标记已投递必须复用 patchStatus 的错误处理",
  );
});
