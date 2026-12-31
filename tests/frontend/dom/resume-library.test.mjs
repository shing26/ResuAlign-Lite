import test from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";

const runtimeWindow = new Window();
globalThis.window = runtimeWindow;
globalThis.localStorage = runtimeWindow.localStorage;
const { resumeLibrarySectionHtml } = await import(
  "../../../src/resualign/static/app/resume-library.js"
);

function mount(html) {
  const window = new Window();
  window.document.body.innerHTML = html;
  return window.document.body;
}

test("library controls are keyboard-operable buttons with accessible labels", () => {
  const body = mount(
    resumeLibrarySectionHtml(
      [
        { direction_id: "d1", name: "第一方向", description: "", sort_order: 0 },
        { direction_id: "d2", name: "第二方向", description: "", sort_order: 1 },
      ],
      [],
      [{ resume_id: "r1", title: "主简历" }],
    ),
  );
  const root = body.querySelector("[data-resume-library]");
  assert.ok(root);
  assert.ok(root.querySelector('[data-action="resume-library-direction-create"]'));
  assert.ok(root.querySelector('[data-action="resume-library-templates"]'));
  assert.equal(
    root.querySelector('[data-action="resume-library-direction-up"]').disabled,
    true,
  );
  assert.equal(
    root.querySelector('[data-action="resume-library-direction-down"]').disabled,
    false,
  );
  assert.equal(
    body.querySelector('[aria-label="上移方向"]').tagName,
    "BUTTON",
  );
});

test("variant card exposes state, source and disabled-safe primary actions", () => {
  const body = mount(
    resumeLibrarySectionHtml(
      [{ direction_id: "d1", name: "自定义", description: "", sort_order: 0 }],
      [{
        resume_id: "v1",
        direction_id: "d1",
        name: "自定义版本",
        current_version: 2,
        source_resume_id: null,
        source: null,
        selected_projects: [],
        project_rules: [],
        sync_mode: "paused",
        sync_state: "source_missing",
        sync_error: "来源已解除绑定",
      }],
      [],
    ),
  );
  const card = body.querySelector('[data-resume-variant="v1"]');
  assert.ok(card);
  assert.match(card.textContent, /来源缺失/);
  assert.match(card.textContent, /来源已解除绑定/);
  assert.equal(
    card.querySelector('[data-action="resume-library-variant-sync"]'),
    null,
  );
  assert.ok(
    card.querySelector('[data-action="open-resume-archive"]'),
    "detached variants must remain readable",
  );
});
