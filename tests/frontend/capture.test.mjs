/* RA-INTAKE-1: capture route parsing, source badge, and confirmation UI. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  boardCard,
  jobListRow,
  jobSourceBadge,
  parseHashValue,
} from "../../src/resualign/static/app/format.js";

const here = dirname(fileURLToPath(import.meta.url));
const read = (name) =>
  readFileSync(join(here, "../../src/resualign/static/app", name), "utf8");

test("parseHashValue resolves #/capture/<id> and decodes the id", () => {
  assert.deepEqual(parseHashValue("#/capture/abc123"), {
    name: "capture",
    jobId: "abc123",
    resumeId: null,
  });
  assert.deepEqual(parseHashValue("#/capture/cap%20one"), {
    name: "capture",
    jobId: "cap one",
    resumeId: null,
  });
});

test("jobSourceBadge only marks capture-sourced jobs", () => {
  assert.equal(jobSourceBadge({ source_type: "paste" }), "");
  assert.equal(jobSourceBadge(null), "");
  const badge = jobSourceBadge({ source_type: "capture" });
  assert.match(badge, /书签捕获/);
  assert.match(badge, /data-source-badge="capture"/);
});

test("board and list render the capture source marker", () => {
  const job = {
    job_id: "j1",
    title: "后台工程师",
    company: "示例公司",
    location: "上海",
    source_type: "capture",
    source_url: "https://jobs.example.test/1",
    status: "draft",
  };
  assert.match(boardCard(job), /data-source-badge="capture"/);
  assert.match(jobListRow(job), /data-source-badge="capture"/);
  assert.doesNotMatch(boardCard({ ...job, source_type: "paste" }), /data-source-badge="capture"/);
  assert.doesNotMatch(jobListRow({ ...job, source_type: "paste" }), /data-source-badge="capture"/);
});

test("capture confirmation view wires low-confidence, duplicate and cancel UI", () => {
  const view = read("capture-view.js");
  assert.match(view, /capture-field\$\{low \? " is-low" : ""\}/);
  assert.match(view, /data-capture-duplicates/);
  assert.match(view, /打开已有/);
  assert.match(view, /仍新建/);
  assert.match(view, /data-capture-cancel/);
  assert.match(view, /data-capture-confirm/);
  assert.match(view, /salary_text/);
  assert.match(view, /education/);
  assert.match(view, /graduation/);
  assert.match(view, /force:\s*view\.force/);
  assert.match(view, /409/);
  assert.match(view, /candidates/);
  assert.doesNotMatch(view, /app\.dataset\.captureBound\s*=\s*""/);
});

test("main.js routes capture and builds the bookmarklet at runtime", () => {
  const main = read("main.js");
  assert.match(main, /case "capture":\s*\n\s*await renderCaptureView/);
  assert.match(main, /import \{ renderCaptureView \} from "\.\/capture-view\.js"/);
  assert.match(main, /CAPTURE_BOOKMARKLET_PATH = "\/static\/capture-bookmarklet\.js/);
  assert.match(main, /__RESUALIGN_SERVER__/);
  assert.match(main, /__RESUALIGN_TOKEN__/);
  assert.match(main, /syncCaptureBookmarklet\(\);/);
});

test("capture view only calls the icon factory with supported sizes and names", () => {
  const view = read("capture-view.js");
  const icons = read("icons.js");
  const allowedSizes = new Set(["12", "13", "16", "20", "24"]);
  const calls = [...view.matchAll(/icon\(\s*"([a-z0-9-]+)"\s*,\s*(\d+)/g)];
  assert.ok(calls.length > 0, "capture view must use the shared icon factory");
  for (const [, name, size] of calls) {
    assert.ok(allowedSizes.has(size), `unsupported capture icon size: ${size}`);
    assert.match(icons, new RegExp(`["']?${name}["']?\\s*:`), `unknown icon name: ${name}`);
  }
});

test("capture guidance leads with the value sentence, 3 plain steps and walkthrough", () => {
  const main = read("main.js");
  assert.match(main, /点一下书签，招聘页 JD 自动进 ResuAlign，不用复制粘贴。/);
  assert.match(main, /<strong>拖书签到书签栏<\/strong>/);
  assert.match(main, /<strong>打开岗位页选中 JD 文本<\/strong>/);
  assert.match(main, /<strong>点书签回确认页核对入库<\/strong>/);
  assert.match(main, /按住按钮拖到浏览器书签栏，松开即安装/);
  assert.match(main, /data-action="copy-capture-bookmarklet"/);
  assert.match(main, />复制代码<\/button>/);
  assert.match(main, /书签栏没显示？/);
  assert.match(main, /书签管理器/);
  assert.match(main, /新建书签/);
  assert.match(main, /data-capture-walkthrough/);
  assert.match(main, /第一次用会看到什么（岗位页 → 捕获 → 确认页）/);
});

test("capture guidance keeps internal jargon inside the folded FAQ", () => {
  const main = read("main.js");
  const start = main.indexOf("function captureBookmarkletCardHtml(");
  const end = main.indexOf("async function renderSettingsView(", start);
  assert.ok(start > 0 && end > start, "capture card renderer should exist");
  const card = main.slice(start, end);
  const faqAt = card.indexOf('<details class="capture-bookmarklet__faq">');
  assert.ok(faqAt > 0, "folded FAQ details must exist");
  const firstScreen = card.slice(0, faqAt);
  for (const term of ["Token", "127.0.0.1", "回环", "油猴", "专家模式"]) {
    assert.ok(
      !firstScreen.includes(term),
      `internal term must stay out of first screen: ${term}`,
    );
  }
  const faq = card.slice(faqAt);
  for (const term of ["Token", "127.0.0.1", "/api/capture", "油猴", "专家模式"]) {
    assert.ok(faq.includes(term), `FAQ should retain detail: ${term}`);
  }
});

test("settings renders capture guidance before AI setup in the left column", () => {
  const main = read("main.js");
  const columnsAt = main.indexOf('<div class="settings-columns">');
  const leftAt = main.indexOf('<div class="settings-col settings-col--left">', columnsAt);
  assert.ok(columnsAt > 0 && leftAt > columnsAt, "settings columns should exist");
  const captureAt = main.indexOf("captureBookmarkletCardHtml(", leftAt);
  const llmAt = main.indexOf("simpleLlmSetupHtml(", leftAt);
  assert.ok(captureAt > leftAt, "capture card should render in the left column");
  assert.ok(llmAt > leftAt, "AI setup should render in the left column");
  assert.ok(captureAt < llmAt, "capture guidance should precede AI setup");
});

test("user guide mirrors the revised capture guidance", () => {
  const guide = readFileSync(join(here, "../../docs/user-guide.md"), "utf8");
  assert.match(guide, /点一下书签，招聘页 JD 自动进 ResuAlign，不用复制粘贴。/);
  assert.match(guide, /拖书签到书签栏/);
  assert.match(guide, /打开岗位页选中 JD 文本/);
  assert.match(guide, /点书签回确认页核对入库/);
  assert.match(guide, /复制代码/);
  assert.match(guide, /书签管理器/);
  assert.match(guide, /岗位页 → 捕获 → 确认页/);
  assert.match(guide, /说明 \/ FAQ/);
});
