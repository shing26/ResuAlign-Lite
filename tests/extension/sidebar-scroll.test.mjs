import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const CONTENT = readFileSync(join(here, "../../extension/content.js"), "utf8");

const styleMatch = CONTENT.match(/style\.textContent\s*=\s*`([\s\S]*?)`\s*;/);
assert.ok(styleMatch, "content.js must define the shadow-root style block");
const STYLE = styleMatch[1];

function rule(selectorPattern, label) {
  const match = STYLE.match(selectorPattern);
  assert.ok(match, `missing CSS rule for ${label}`);
  return match[1];
}

const panel = rule(/\.ra-sidebar\s*\{([^}]*)\}/, ".ra-sidebar");
const hiddenPanel = rule(
  /\.ra-sidebar\[hidden\]\s*\{([^}]*)\}/,
  ".ra-sidebar[hidden]",
);
const entries = rule(
  /\.ra-sidebar\s*>\s*\[data-ra="entries"\]\s*\{([^}]*)\}/,
  '[data-ra="entries"]',
);
const actions = rule(/\.ra-actions\s*\{([^}]*)\}/, ".ra-actions");
const status = rule(/\.ra-status\s*\{([^}]*)\}/, ".ra-status");
const close = rule(/\.ra-close\s*\{([^}]*)\}/, ".ra-close");
const heading = rule(/\.ra-sidebar h3\s*\{([^}]*)\}/, ".ra-sidebar h3");
const tip = rule(/\.ra-tip\s*\{([^}]*)\}/, ".ra-tip");

test("the panel is a capped flex column that does not scroll itself", () => {
  assert.match(panel, /display:\s*flex/);
  assert.match(panel, /flex-direction:\s*column/);
  assert.match(panel, /width:\s*280px/);
  assert.match(panel, /max-height:\s*60vh/);
  assert.match(panel, /overflow:\s*hidden/);
  assert.doesNotMatch(panel, /overflow-y:\s*auto/);
});

test("only the entries region scrolls", () => {
  assert.match(entries, /flex:\s*1 1 auto/);
  assert.match(entries, /min-height:\s*0/);
  assert.match(entries, /overflow-y:\s*auto/);
  assert.equal(
    STYLE.match(/overflow-y:\s*auto/g)?.length,
    1,
    "exactly one scroll container avoids a double scrollbar",
  );
});

test("header, actions and status keep their height inside the flex column", () => {
  for (const [name, body] of [
    ["h3", heading],
    [".ra-tip", tip],
    [".ra-actions", actions],
    [".ra-status", status],
  ]) {
    assert.match(body, /flex:\s*0 0 auto/, `${name} must not shrink`);
  }
  assert.match(close, /position:\s*absolute/, "close stays pinned top-right");
});

test("hidden still hides the panel now that it has display:flex", () => {
  assert.match(hiddenPanel, /display:\s*none/);
});

test("actions and status render outside the scrollable entries container", () => {
  const entriesIndex = CONTENT.indexOf('<div data-ra="entries"></div>');
  const actionsIndex = CONTENT.indexOf('<div class="ra-actions">');
  const statusIndex = CONTENT.indexOf(
    '<div class="ra-status" data-ra="status"></div>',
  );
  assert.ok(entriesIndex >= 0, "entries mount point exists");
  assert.ok(actionsIndex > entriesIndex, "actions follow the entries container");
  assert.ok(statusIndex > actionsIndex, "status follows the actions");
});

test("data-ra hooks and Shadow DOM isolation are unchanged", () => {
  for (const name of ["close", "entries", "next", "fill-all", "status"]) {
    assert.match(CONTENT, new RegExp(`data-ra="${name}"`), `data-ra="${name}"`);
  }
  assert.match(CONTENT, /attachShadow\(\{\s*mode:\s*"open"\s*\}\)/);
  assert.match(CONTENT, /style\.textContent\s*=\s*`/);
});

test("B3 dark-mode media query is still rendered from the same style block", () => {
  assert.match(STYLE, /@media\s*\(prefers-color-scheme:\s*dark\)/);
  assert.match(STYLE, /--ra-surface:\s*#1e293b/);
});
