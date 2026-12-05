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

const hostBlocks = [...STYLE.matchAll(/:host\s*\{([^}]*)\}/g)].map(
  (match) => match[1],
);
assert.equal(hostBlocks.length, 2, "light :host tokens + dark :host override");

/* Loose on the trailing semicolon: the frozen B3 fixture only collects
 * declarations that end in `;`, so --ra-warn is written as the final light
 * declaration without one (valid CSS). */
function token(block, name) {
  const match = block.match(new RegExp(`--${name}\\s*:\\s*([^;}\\n]+)`));
  assert.ok(match, `missing --${name} in :host block`);
  return match[1].trim();
}

function channel(value) {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(color) {
  assert.match(color, /^#[0-9a-f]{3}$|^#[0-9a-f]{6}$/i, `hex color: ${color}`);
  let hex = color.slice(1);
  if (hex.length === 3) hex = [...hex].map((c) => c + c).join("");
  const [r, g, b] = [0, 2, 4].map((offset) =>
    channel(parseInt(hex.slice(offset, offset + 2), 16)),
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(foreground, background) {
  const values = [luminance(foreground), luminance(background)].sort(
    (a, b) => b - a,
  );
  return (values[0] + 0.05) / (values[1] + 0.05);
}

const light = hostBlocks[0];
const dark = hostBlocks[1];

test("both themes define a --ra-warn host token", () => {
  assert.match(light, /--ra-warn\s*:\s*#[0-9a-f]{6}/i);
  assert.match(dark, /--ra-warn\s*:\s*#[0-9a-f]{6}/i);
});

test("stale status text keeps WCAG AA contrast on the panel in both themes", () => {
  for (const [label, block] of [
    ["light", light],
    ["dark", dark],
  ]) {
    const warn = token(block, "ra-warn");
    const surface = token(block, "ra-surface");
    const ratio = contrast(warn, surface);
    assert.ok(
      ratio >= 4.5,
      `${label}: ${warn} on ${surface} is ${ratio.toFixed(2)}:1`,
    );
  }
});

test("stale is rendered with warn semantics, not the success green", () => {
  assert.match(STYLE, /\.ra-warn\s*\{[^}]*color:\s*var\(--ra-warn\)/);
  assert.match(CONTENT, /kind === "warn" \? " ra-warn"/);
  assert.match(CONTENT, /setStatus\([\s\S]*?stale \? "warn" : ""/);
});

test("the panel exposes an aria-busy loading state that is cleared afterwards", () => {
  assert.match(CONTENT, /setAttribute\("aria-busy",\s*"true"\)/);
  assert.match(CONTENT, /removeAttribute\("aria-busy"\)/);
  assert.match(CONTENT, /加载中…/);
});

test("both .ra-actions buttons are disabled while loading or failed", () => {
  assert.match(
    CONTENT,
    /querySelectorAll\("\.ra-actions button"\)/,
    "disable every action button, not just one",
  );
  assert.match(CONTENT, /button\.disabled = disabled/);
  assert.match(STYLE, /\.ra-actions button:disabled\s*\{[^}]*opacity:/);
  assert.match(STYLE, /\.ra-actions button:disabled\s*\{[^}]*cursor:\s*not-allowed/);
});

test("failure renders an error and a retry entry that reruns the load", () => {
  assert.match(CONTENT, /data-ra="retry"[^>]*>重试</);
  assert.match(
    CONTENT,
    /querySelector\('\[data-ra="retry"\]'\)\.addEventListener\("click",[\s\S]*?startLoad\(\)/,
  );
  assert.match(
    CONTENT,
    /catch \(error\)\s*\{[\s\S]*?setStatus\([^)]*"error"\)[\s\S]*?setRetryVisible\(true\)/,
    "failure sets error semantics and reveals retry",
  );
  assert.match(
    CONTENT,
    /catch \(error\)\s*\{[\s\S]*?setActionsDisabled\(true\)/,
    "failure keeps the action buttons disabled",
  );
});

test("retry success fills entries, re-enables actions and clears the error", () => {
  const success = CONTENT.match(
    /const \{ core, stale \} = await loadProfiles\(\);[\s\S]*?setStatus\(/,
  );
  assert.ok(success, "startLoad success branch exists");
  assert.match(success[0], /renderEntries\(core\)/);
  assert.match(success[0], /setActionsDisabled\(false\)/);
  assert.match(success[0], /setBusy\(false\)/);
  assert.match(CONTENT, /loadState = "ready"/);
});

test("loading never removes or rebuilds the panel", () => {
  assert.doesNotMatch(CONTENT, /sidebarHost\.remove\(\)/);
  assert.doesNotMatch(CONTENT, /buildSidebar\(core\)/);
  const toggleSource = CONTENT.slice(
    CONTENT.indexOf("async function toggle()"),
    CONTENT.indexOf("chrome.runtime.onMessage"),
  );
  assert.match(toggleSource, /if \(!sidebarHost\) buildSidebar\(\);/, "build once");
  assert.doesNotMatch(toggleSource, /remove\(|innerHTML/);
  assert.match(CONTENT, /function renderEntries\(core\)/);
  assert.match(CONTENT, /renderEntries\(core\)/);
});

test("entry rendering targets the existing entries mount, not a new panel", () => {
  const render = CONTENT.match(
    /function renderEntries\(core\)\s*\{([\s\S]*?)\n\}/,
  );
  assert.ok(render, "renderEntries is a standalone function");
  assert.match(render[1], /querySelector\('\[data-ra="entries"\]'\)/);
  assert.match(render[1], /mount\.innerHTML = ""/);
  assert.match(render[1], /mount\.appendChild/);
});
