import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Window } from "happy-dom";

const runtimeWindow = new Window();
globalThis.window = runtimeWindow;
globalThis.document = runtimeWindow.document;
globalThis.localStorage = runtimeWindow.localStorage;
const {
  presetCheckboxesHtml,
  projectPickerHtml,
  resumeLibraryAction,
  resumeLibrarySectionHtml,
  templateCreationPlan,
} = await import("../../src/resualign/static/app/resume-library.js");
const { state } = await import("../../src/resualign/static/app/events.js");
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
  assert.doesNotMatch(read("resume-library.js"), /RESUME_DIRECTION_TEMPLATES/);
});

test("template catalog is server-sourced and the picker is one-click only", () => {
  const source = read("resume-library.js");
  assert.doesNotMatch(source, /RESUME_DIRECTION_TEMPLATES/);
  assert.doesNotMatch(source, /key:\s*"ai"/);
  assert.doesNotMatch(source, /key:\s*"backend"/);
  assert.doesNotMatch(source, /key:\s*"agent"/);
  assert.doesNotMatch(source, /key:\s*"java"/);
  assert.match(source, /resumeDirectionCatalog\.templates/);
  assert.match(source, /data-action="resume-library-templates-apply"/);
  assert.match(source, /data-action="close-modal"/);
  assert.doesNotMatch(source, /resume-library-template-use/);
  const plan = templateCreationPlan(
    [],
    [
      { key: "ai", name: "AI 应用开发版", hint: "h1" },
      { key: "backend", name: "后端全栈版", hint: "h2" },
      { key: "agent", name: "Agent·RAG 版", hint: "h3" },
      { key: "java", name: "Java 版", hint: "h4" },
    ],
  );
  assert.deepEqual(
    plan.map((item) => item.name),
    ["AI 应用开发版", "后端全栈版", "Agent·RAG 版", "Java 版"],
  );
});

test("one-click preset creates the four directions and keeps existing ownership", async () => {
  const requests = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (path, options = {}) => {
    requests.push({ path, options });
    return {
      ok: true,
      status: 201,
      json: async () => ({ direction_id: `created-${requests.length}` }),
    };
  };
  runtimeWindow.document.body.innerHTML = '<div id="toast-region"></div>';
  try {
    state.token = "";
    state.resumeDirections = [];
    state.resumeDirectionCatalog = {
      vocabulary: [],
      directions: [],
      templates: [
        { key: "ai", name: "AI 应用开发版", hint: "h1" },
        { key: "backend", name: "后端全栈版", hint: "h2" },
        { key: "agent", name: "Agent·RAG 版", hint: "h3" },
        { key: "java", name: "Java 版", hint: "h4" },
      ],
    };
    await resumeLibraryAction(
      { dataset: {} },
      "resume-library-templates-apply",
    );
    assert.equal(requests.length, 4);
    assert.ok(
      requests.every(
        (request) =>
          request.path === "/api/resume-directions" &&
          request.options.method === "POST",
      ),
    );
    const postedNames = requests.map(
      (request) => JSON.parse(request.options.body).name,
    );
    assert.deepEqual(postedNames, [
      "AI 应用开发版",
      "后端全栈版",
      "Agent·RAG 版",
      "Java 版",
    ]);

    requests.length = 0;
    state.resumeDirections = [
      { direction_id: "existing-ai", name: "AI 应用开发版" },
    ];
    await resumeLibraryAction(
      { dataset: {} },
      "resume-library-templates-apply",
    );
    assert.equal(requests.length, 3);
    assert.ok(
      requests.every(
        (request) => JSON.parse(request.options.body).name !== "AI 应用开发版",
      ),
      "existing direction must be retained, not recreated",
    );

    requests.length = 0;
    state.resumeDirectionCatalog.templates = [];
    const result = await resumeLibraryAction(
      { dataset: {} },
      "resume-library-templates-apply",
    );
    assert.equal(result, false);
    assert.equal(requests.length, 0);
  } finally {
    globalThis.fetch = previousFetch;
    state.resumeDirectionCatalog = { vocabulary: [], templates: [], directions: [] };
    state.resumeDirections = [];
  }
});

test("project picker keeps every project visible and presets default on", () => {
  const projects = ["Alpha", "Beta", "Gamma", "Delta"].map((title, index) => ({
    project_key: `p${index + 1}`,
    title,
    section: "项目",
  }));
  const picker = projectPickerHtml(projects, ["p2", "p1"]);
  for (const title of ["Alpha", "Beta", "Gamma", "Delta"]) {
    assert.match(picker, new RegExp(title));
  }
  assert.equal((picker.match(/data-resume-library-project-row/g) || []).length, 4);
  assert.match(picker, /data-resume-library-project-order/);
  const presets = presetCheckboxesHtml({ max_three_projects: false });
  assert.match(presets, /data-resume-library-preset="max_three_projects"/);
  assert.doesNotMatch(presets, /data-resume-library-preset="max_three_projects" checked/);
  assert.match(presets, /data-resume-library-preset="order_is_narrative" checked/);
});

test("direction variant card lists every selected project without truncation", () => {
  const html = resumeLibrarySectionHtml(
    [{ direction_id: "d1", name: "全栈方向", description: "", sort_order: 0 }],
    [{
      resume_id: "v1",
      direction_id: "d1",
      name: "全栈版",
      current_version: 1,
      source_resume_id: "m1",
      source: { title: "主简历", current_version: 1 },
      selected_projects: [
        { project_key: "p1", title: "Alpha" },
        { project_key: "p2", title: "Beta" },
        { project_key: "p3", title: "Gamma" },
        { project_key: "p4", title: "Delta" },
      ],
      project_rules: [],
      sync_mode: "auto",
      sync_state: "current",
    }],
    [],
  );
  for (const title of ["Alpha", "Beta", "Gamma", "Delta"]) {
    assert.match(html, new RegExp(title));
  }
  assert.match(html, /data-variant-project-list/);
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
  assert.match(html, /创建方向版本/);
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

test("empty resume center hides advanced panels while import confirmation stays explicit", () => {
  const center = read("resume-center.js");
  assert.match(center, /hasResumes \? `<aside class="resume-right-rail">/);
  assert.match(center, /data-resume-unclassified/);
  const main = read("main.js");
  assert.match(main, /data-form="resume-import-assign"/);
  assert.match(main, /data-import-direction/);
  assert.match(main, /data-import-match-reason/);
  assert.match(main, /name="new_direction_name"/);
  assert.match(main, /data-action="resume-import-skip"/);
});

test("unclassified badge uses the same field in list and detail views", () => {
  const center = read("resume-center.js");
  const occurrences = center.match(/resume\.unclassified/g) || [];
  assert.ok(occurrences.length >= 2, "list and detail both render unclassified");
  assert.match(
    center,
    /<h2>\$\{esc\(resume\.title\)\}\$\{resume\.unclassified \? ' <span class="badge badge-gray" data-resume-unclassified>未分类<\/span>'/,
  );
});

test("user-visible frontend copy has no legacy 定向版本 wording", () => {
  const dir = join(here, "../../src/resualign/static/app");
  for (const name of readdirSync(dir).filter((file) => file.endsWith(".js"))) {
    assert.doesNotMatch(read(name), /定向版本/, `${name} still says 定向版本`);
  }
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
        title: "方向版本",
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
  assert.match(html, /<optgroup label="方向版本">/);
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
