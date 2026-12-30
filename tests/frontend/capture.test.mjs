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
  assert.match(badge, /页面捕获/);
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
  assert.match(main, /function captureUserscriptCardHtml/);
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

test("capture guidance leads with userscript capture and keeps bookmarklet fallback", () => {
  const main = read("main.js");
  assert.match(main, /油猴捕获岗位/);
  assert.match(main, /主入口/);
  assert.match(main, /装脚本 → 自动配对（无需复制 Token）→ 捕获/);
  assert.match(main, /已自动配对就绪/);
  assert.match(main, /Token 已生成 · 可复制/);
  assert.match(main, /data-capture-token-status/);
  assert.match(main, /data-capture-pair-badge/);
  assert.match(main, /<strong>安装 Tampermonkey<\/strong>/);
  assert.match(main, /<strong>粘贴 \/ 导入 resualign-collector\.user\.js<\/strong>/);
  assert.match(main, /<strong>自动配对（无需复制 Token）<\/strong>/);
  assert.match(main, /从工作台自动获取 Token/);
  assert.match(main, /<strong>划词 \/ 一键捕获<\/strong>/);
  assert.match(main, /<strong>回确认页核对入库<\/strong>/);
  assert.match(main, /去确认页/);
  assert.match(main, /书签捕获岗位（备选）/);
  assert.match(main, /备选入口/);
  assert.match(main, /data-action="copy-capture-bookmarklet"/);
  assert.match(main, /data-capture-bookmarklet/);
  assert.match(main, />复制代码<\/button>/);
  assert.match(main, /书签栏没显示？/);
  assert.match(main, /书签管理器/);
  assert.match(main, /新建书签/);
  assert.match(main, /data-capture-walkthrough/);
  assert.match(main, /第一次用会看到什么（岗位页 → 捕获 → 确认页）/);
});

test("userscript card surfaces token status and auto-pair guidance before the FAQ", () => {
  const main = read("main.js");
  const start = main.indexOf("function captureUserscriptCardHtml(");
  const end = main.indexOf("function captureBookmarkletCardHtml(", start);
  assert.ok(start > 0 && end > start, "userscript card renderer should exist");
  const card = main.slice(start, end);
  const faqAt = card.indexOf('<details class="capture-bookmarklet__faq">');
  assert.ok(faqAt > 0, "userscript folded FAQ must exist");
  const firstScreen = card.slice(0, faqAt);
  assert.match(firstScreen, /data-capture-token-status/);
  assert.match(firstScreen, /data-capture-pair-badge/);
  assert.match(firstScreen, /已自动配对就绪/);
  assert.match(firstScreen, /可复制/);
  assert.match(firstScreen, /自动配对（无需复制 Token）/);
  assert.match(firstScreen, /data-action="copy-local-ingest-token"/);
  assert.match(card.slice(faqAt), /\/api\/settings/);
  assert.match(card.slice(faqAt), /GM_setValue/);
});

test("capture guidance keeps deep details inside the folded FAQ", () => {
  const main = read("main.js");
  const start = main.indexOf("function captureBookmarkletCardHtml(");
  const userscriptStart = main.indexOf("function captureUserscriptCardHtml(");
  const end = main.indexOf("async function renderSettingsView(", start);
  assert.ok(userscriptStart > 0 && end > userscriptStart, "capture card renderers should exist");
  const userscriptCard = main.slice(userscriptStart, start);
  const bookmarkletCard = main.slice(start, end);

  const userscriptFaqAt = userscriptCard.indexOf('<details class="capture-bookmarklet__faq">');
  assert.ok(userscriptFaqAt > 0, "userscript folded FAQ must exist");
  const userscriptFirstScreen = userscriptCard.slice(0, userscriptFaqAt);
  for (const term of ["/api/capture", "回环", "localStorage"]) {
    assert.ok(
      !userscriptFirstScreen.includes(term),
      `deep term must stay in userscript FAQ: ${term}`,
    );
  }
  const userscriptFaq = userscriptCard.slice(userscriptFaqAt);
  for (const term of ["/api/capture", "127.0.0.1", "回环", "localStorage"]) {
    assert.ok(userscriptFaq.includes(term), `userscript FAQ should retain detail: ${term}`);
  }

  const card = bookmarkletCard;
  const faqAt = card.indexOf('<details class="capture-bookmarklet__faq">');
  assert.ok(faqAt > 0, "folded FAQ details must exist");
  const firstScreen = card.slice(0, faqAt);
  for (const term of ["Token", "127.0.0.1", "回环", "专家模式"]) {
    assert.ok(
      !firstScreen.includes(term),
      `internal term must stay out of first screen: ${term}`,
    );
  }
  const faq = card.slice(faqAt);
  for (const term of ["Token", "127.0.0.1", "/api/capture", "油猴"]) {
    assert.ok(faq.includes(term), `FAQ should retain detail: ${term}`);
  }
});

test("settings renders capture guidance before AI setup in the left column", () => {
  const main = read("main.js");
  const columnsAt = main.indexOf('<div class="settings-columns">');
  const leftAt = main.indexOf('<div class="settings-col settings-col--left">', columnsAt);
  assert.ok(columnsAt > 0 && leftAt > columnsAt, "settings columns should exist");
  const userscriptAt = main.indexOf("captureUserscriptCardHtml(", leftAt);
  const bookmarkletAt = main.indexOf("captureBookmarkletCardHtml(", leftAt);
  const llmAt = main.indexOf("simpleLlmSetupHtml(", leftAt);
  assert.ok(userscriptAt > leftAt, "userscript capture card should render in the left column");
  assert.ok(bookmarkletAt > userscriptAt, "bookmarklet fallback should follow userscript capture");
  assert.ok(bookmarkletAt < llmAt, "capture guidance should precede AI setup");
  assert.ok(llmAt > leftAt, "AI setup should render in the left column");
});

test("user guide mirrors the revised capture guidance", () => {
  const guide = readFileSync(join(here, "../../docs/user-guide.md"), "utf8");
  assert.match(guide, /油猴为主/);
  assert.match(guide, /书签备选/);
  assert.match(guide, /Tampermonkey/);
  assert.match(guide, /resualign-collector\.user\.js/);
  assert.match(guide, /自动配对（无需复制 Token）/);
  assert.match(guide, /从工作台自动获取 Token/);
  assert.match(guide, /已自动配对/);
  assert.match(guide, /去确认页/);
  assert.match(guide, /岗位页 → 捕获 → 确认页/);
  assert.match(guide, /书签管理器/);
});
