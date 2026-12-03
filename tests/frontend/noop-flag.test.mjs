/* 显式 no-op 标记契约（resualign-noop-flag-20261203）：
 * 前端只消费后端投影下发的 is_noop 布尔字段，不再本地重算；
 * 字段缺失一律按非 no-op 处理。 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/* Must be imported first: installs browser globals before events.js
 * evaluates (it reads localStorage at module scope). */
import "./dom/happy-setup.mjs";

import { state } from "../../src/resualign/static/app/events.js";
import { diffCard, diffList } from "../../src/resualign/static/app/format.js";
import { renderSplitCanvas } from "../../src/resualign/static/app/split-canvas.js";

const appDir = join(
  dirname(fileURLToPath(import.meta.url)),
  "..",
  "..",
  "src/resualign/static/app",
);

function readSource(name) {
  return readFileSync(join(appDir, name), "utf8");
}

const NOOP_DIFF = {
  type: "modify",
  original: "Python developer.",
  proposed: "Python developer.",
  is_noop: true,
  provenance: "Python developer.",
  provenance_state: "verified",
};

const BLOCKED_DIFF = {
  type: "modify",
  original: "Java experience.",
  proposed: "Rust experience.",
  is_noop: false,
  provenance: "",
  provenance_state: "fabricated",
  reason: "缺少原文依据",
};

/* 同文本但后端未下发 is_noop：必须按非 no-op 处理。 */
const LEGACY_DIFF = {
  type: "modify",
  original: "Old line.",
  proposed: "Old line.",
  provenance: "Old line.",
  provenance_state: "verified",
};

const REAL_DIFF = {
  type: "modify",
  original: "Python developer.",
  proposed: "Python developer with Redis caching.",
  is_noop: false,
  provenance: "Python developer.",
  provenance_state: "verified",
};

function alignment(diffs, invalidDiffs) {
  return { status: "succeeded", diffs, invalid_diffs: invalidDiffs };
}

function resetWorkbenchState(jobId) {
  document.body.innerHTML = '<div id="app-router-view"></div>';
  state.route = { name: "workspace", jobId, resumeId: null };
  state.wbMobilePane = "controls";
  state.wbControlsOpen = true;
  state.wbExportDockOpen = false;
  state.wbAcceptedBullets = {};
  state.wbResumes = [];
  state.wbWorkingDraft = null;
  state.wbFinalDraft = null;
}

function jobData(jobId) {
  return {
    job_id: jobId,
    title: "后端工程师",
    company: "Acme",
    location: "上海",
    status: "draft",
    jd_text: "Python / FastAPI",
  };
}

test("frontend no longer recomputes no-op: isNoopDiff is gone", () => {
  const format = readSource("format.js");
  const splitCanvas = readSource("split-canvas.js");
  assert.doesNotMatch(format, /isNoopDiff/, "format.js must not define isNoopDiff");
  assert.doesNotMatch(
    splitCanvas,
    /isNoopDiff/,
    "split-canvas.js must not import/use isNoopDiff",
  );
  assert.match(
    splitCanvas,
    /diff\.is_noop === true/,
    "split-canvas.js consumes the backend flag",
  );
  assert.match(
    format,
    /diff\.is_noop === true/,
    "format.js consumes the backend flag",
  );
});

test("diffList splits blocked and no-op groups by is_noop", () => {
  const html = diffList(
    {
      alignment: alignment(
        [],
        [NOOP_DIFF, BLOCKED_DIFF, LEGACY_DIFF],
      ),
    },
    "j1",
  );
  /* blocked = BLOCKED_DIFF + LEGACY_DIFF（缺失字段按非 no-op） */
  assert.match(html, /2 条建议被零幻觉门禁拦截/);
  assert.match(html, /原文未改动，无需改写（1 条）/);
});

test("no-op card has no accept button; real diff keeps it", () => {
  const noopHtml = diffCard(NOOP_DIFF, 0, "j1");
  assert.match(noopHtml, /data-diff-noop-summary/);
  assert.match(noopHtml, /原文未改动，无需操作/);
  assert.doesNotMatch(noopHtml, /data-action="accept-bullet"/);
  assert.doesNotMatch(noopHtml, /data-action="toggle-bullet-edit"/);

  const realHtml = diffCard(REAL_DIFF, 0, "j1");
  assert.match(realHtml, /data-action="accept-bullet"/);
  assert.doesNotMatch(realHtml, /data-diff-noop-summary/);
});

test("missing is_noop never triggers no-op behavior", () => {
  const html = diffCard(LEGACY_DIFF, 0, "j1");
  assert.doesNotMatch(html, /data-diff-noop-summary/);
  assert.match(html, />改写</);

  const explicitFalse = diffCard(
    { ...LEGACY_DIFF, is_noop: false },
    0,
    "j1",
  );
  assert.doesNotMatch(explicitFalse, /data-diff-noop-summary/);
});

test("workbench counts split no-op from blocked in the status line", () => {
  resetWorkbenchState("count-j");
  renderSplitCanvas(
    document.querySelector("#app-router-view"),
    {
      job: jobData("count-j"),
      jd: {},
      gap: {},
      alignment: alignment(
        [REAL_DIFF],
        [NOOP_DIFF, BLOCKED_DIFF, LEGACY_DIFF],
      ),
      meta: {},
    },
    [],
    [jobData("count-j")],
  );
  const statusLine = document.querySelector("[data-align-run-status]");
  assert.ok(statusLine);
  assert.match(statusLine.textContent, /2 条被门禁拦截/);
  assert.match(statusLine.textContent, /1 条原文未改动/);
});

test("mobile blocked CTA counts only is_noop !== true entries", () => {
  resetWorkbenchState("cta-j");
  renderSplitCanvas(
    document.querySelector("#app-router-view"),
    {
      job: jobData("cta-j"),
      jd: {},
      gap: {},
      alignment: {
        status: "failed",
        error: "模型响应超时",
        diffs: [],
        invalid_diffs: [NOOP_DIFF, BLOCKED_DIFF, LEGACY_DIFF],
      },
      meta: {},
    },
    [{ resume_id: "r1", title: "主简历", current_version: 1 }],
    [jobData("cta-j")],
  );
  const cta = document.querySelector("[data-wb-blocked-cta]");
  assert.ok(cta, "failed state renders the blocked-suggestion CTA");
  assert.match(cta.textContent, /查看被拦截建议（2）/);
});
