import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Window } from "happy-dom";

const runtimeWindow = new Window();
globalThis.window = runtimeWindow;
globalThis.localStorage = runtimeWindow.localStorage;
const {
  RESUME_DIRECTION_TEMPLATES,
  resumeLibrarySectionHtml,
} = await import("../../src/resualign/static/app/resume-library.js");
const { alignmentControls, versionTimelineHtml } = await import(
  "../../src/resualign/static/app/format.js"
);

const here = dirname(fileURLToPath(import.meta.url));
const appDir = join(here, "../../src/resualign/static/app");
const read = (name) => readFileSync(join(appDir, name), "utf8");

test("empty library shows empty state without auto-seeding the four templates", () => {
  const html = resumeLibrarySectionHtml([], [], []);
  assert.match(html, /data-resume-library-empty/);
  assert.match(html, /查看模板/);
  assert.doesNotMatch(html, /AI 应用开发版/);
  assert.equal(RESUME_DIRECTION_TEMPLATES.length, 4);
});

test("custom directions render in server order with one variant per direction", () => {
  const html = resumeLibrarySectionHtml(
    [
      { direction_id: "d2", name: "数据产品", description: "自定义", sort_order: 2 },
      { direction_id: "d1", name: "增长运营", description: "", sort_order: 1 },
    ],
    [
      {
        resume_id: "v1",
        direction_id: "d1",
        name: "增长版",
        current_version: 3,
        source_resume_id: "m1",
        source: { title: "主简历", current_version: 5 },
        selected_projects: [{ project_key: "p1" }],
        project_rules: [
          { text: "先讲增长" },
          { text: "再讲协作" },
          { text: "最后讲数据" },
          { text: "第四条不应展示" },
        ],
        sync_mode: "auto",
        sync_state: "stale",
        sync_error: "来源有更新",
      },
    ],
    [{ resume_id: "m1", title: "主简历" }],
  );
  assert.ok(html.indexOf("增长运营") < html.indexOf("数据产品"));
  assert.match(html, /增长版/);
  assert.match(html, /主简历 · v5/);
  assert.match(html, /有更新/);
  assert.doesNotMatch(html, /第四条不应展示/);
  assert.match(html, /创建定向版本/);
});

test("variant actions include explicit sync, source rebind/detach and read-only content", () => {
  const html = resumeLibrarySectionHtml(
    [{ direction_id: "d1", name: "自定义方向", description: "", sort_order: 0 }],
    [{
      resume_id: "v1",
      direction_id: "d1",
      name: "版本",
      current_version: 1,
      source_resume_id: "m1",
      source: { title: "主简历", current_version: 2 },
      selected_projects: [],
      project_rules: [],
      sync_mode: "manual",
      sync_state: "current",
    }],
    [],
  );
  for (const action of [
    "resume-library-variant-sync",
    "resume-library-variant-edit",
    "resume-library-variant-rebind",
    "resume-library-variant-detach",
    "resume-library-variant-archive",
  ]) {
    assert.match(html, new RegExp(`data-action="${action}"`));
  }
  assert.match(html, /查看内容与历史/);
});

test("old hard-coded direction matcher is removed from the frontend", () => {
  assert.doesNotMatch(read("graft.js"), /VERSION_MATCH_HINTS|RESUME_VERSION_LIBRARY/);
  assert.match(read("resume-center.js"), /\/api\/resume-directions|loadResumeLibraryState/);
});

test("all sync states render distinct badges and source/sync actions", () => {
  for (const [state, label] of [
    ["current", "已同步"],
    ["stale", "有更新"],
    ["needs_review", "待确认"],
    ["source_missing", "来源缺失"],
    ["error", "同步失败"],
  ]) {
    const html = resumeLibrarySectionHtml(
      [{ direction_id: "d1", name: "方向", description: "", sort_order: 0 }],
      [{
        resume_id: "v1",
        direction_id: "d1",
        name: "版本",
        current_version: 2,
        source_resume_id: state === "source_missing" ? null : "m1",
        source: state === "source_missing" ? null : { title: "主简历", current_version: 3 },
        selected_projects: [],
        project_rules: [],
        sync_mode: "auto",
        sync_state: state,
        sync_error: state === "current" ? null : "状态说明",
      }],
      [],
    );
    assert.match(html, new RegExp(`data-variant-sync-state="${state}"`));
    assert.match(html, new RegExp(label));
  }
});

test("workbench selector groups canonical and variant resumes and warns on stale", () => {
  const html = alignmentControls(
    {
      alignment: { status: "idle" },
      resume: { selected_resume_id: "v1" },
    },
    [
      { resume_id: "m1", title: "主简历", current_version: 3 },
      {
        resume_id: "v1",
        title: "定向版本",
        current_version: 2,
        kind: "variant",
        variant: {
          sync_state: "stale",
          source: { current_version: 3 },
        },
      },
    ],
    "job-1",
  );
  assert.match(html, /<optgroup label="主简历">/);
  assert.match(html, /<optgroup label="定向版本">/);
  assert.match(html, /data-workbench-variant-warning/);
  assert.match(html, /来源已更新到 v3/);
  assert.match(html, /已保存的 v2/);
  assert.match(html, /data-action="resume-library-variant-sync"/);
});

test("variant version timeline is read-only and hides rollback", () => {
  const html = versionTimelineHtml(
    [
      { version: 1, content: "# 初始", created_at: 1700000000 },
      { version: 2, content: "# 更新", created_at: 1700000100 },
    ],
    2,
    "v1",
    true,
  );
  assert.doesNotMatch(html, /data-action="rollback-resume"/);
  assert.match(html, /data-action="preview-version"/);
});
