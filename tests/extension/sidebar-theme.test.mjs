import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const CONTENT = readFileSync(join(here, "../../extension/content.js"), "utf8");
const MANIFEST = JSON.parse(
  readFileSync(join(here, "../../extension/manifest.json"), "utf8"),
);

const styleMatch = CONTENT.match(/style\.textContent\s*=\s*`([\s\S]*?)`\s*;/);
assert.ok(styleMatch, "content.js must define the shadow-root style block");
const STYLE = styleMatch[1];

const hostBlocks = [...STYLE.matchAll(/:host\s*\{([^}]*)\}/g)].map(
  (match) => match[1],
);
assert.equal(hostBlocks.length, 2, "light :host tokens + dark :host override");

function tokens(block) {
  return Object.fromEntries(
    [...block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)].map((match) => [
      match[1].replace(/^ra-/, ""),
      match[2].trim(),
    ]),
  );
}

const light = tokens(hostBlocks[0]);
const dark = tokens(hostBlocks[1]);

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

const PRE_B3_LIGHT_TOKENS = {
  surface: "#fff",
  text: "#0f172a",
  "text-muted": "#64748b",
  border: "#e2e8f0",
  "entry-surface": "#f8fafc",
  "entry-hover": "#eef2ff",
  accent: "#4f46e5",
  "accent-fg": "#fff",
  "accent-text": "#4f46e5",
  "control-text": "#000",
  status: "#059669",
  error: "#dc2626",
  warn: "#b45309",
  "shadow-fab": "0 4px 14px rgba(0,0,0,.25)",
  "shadow-panel": "0 10px 30px rgba(0,0,0,.18)",
};

test("light tokens preserve the pre-B3 rendered colors exactly", () => {
  assert.deepEqual(light, PRE_B3_LIGHT_TOKENS);
});

test("dark tokens use a deep panel and keep body text at WCAG AA", () => {
  assert.ok(luminance(dark.surface) < 0.1, "panel surface is deep");
  assert.notEqual(dark.surface, light.surface);
  assert.ok(contrast(dark.text, dark.surface) >= 4.5, "heading/body text");
  assert.ok(
    contrast(dark["text-muted"], dark.surface) >= 4.5,
    "tip text on the panel",
  );
  assert.ok(
    contrast(dark["text-muted"], dark["entry-surface"]) >= 4.5,
    "field value text on entries",
  );
  assert.ok(
    contrast(dark["text-muted"], dark["entry-hover"]) >= 4.5,
    "field value text on hovered entries",
  );
  assert.ok(
    contrast(dark["accent-text"], dark.surface) >= 4.5,
    "group heading",
  );
  assert.ok(
    contrast(dark["control-text"], dark["entry-surface"]) >= 4.5,
    "entry/action labels",
  );
  assert.ok(contrast(dark.status, dark.surface) >= 4.5, "status text");
  assert.ok(contrast(dark.error, dark.surface) >= 4.5, "error text");
});

test("the #4f46e5 primary keeps foreground contrast in both schemes", () => {
  assert.equal(light.accent, "#4f46e5");
  assert.equal(dark.accent, "#4f46e5");
  assert.ok(contrast(light["accent-fg"], light.accent) >= 4.5);
  assert.ok(contrast(dark["accent-fg"], dark.accent) >= 4.5);
});

test("no raw color literals remain outside the :host token definitions", () => {
  const withoutTokens = STYLE.replace(/:host\s*\{[^}]*\}/g, "");
  assert.doesNotMatch(withoutTokens, /#[0-9a-f]{3,8}\b|rgba?\(/i);
});

test("dark mode follows prefers-color-scheme without sampling the host page", () => {
  assert.match(STYLE, /:host\s*\{[^}]*color-scheme:\s*light;/);
  assert.match(STYLE, /@media\s*\(prefers-color-scheme:\s*dark\)/);
  assert.match(hostBlocks[1], /color-scheme:\s*dark;/);
  assert.doesNotMatch(CONTENT, /getComputedStyle/);
  assert.doesNotMatch(CONTENT, /matchMedia/);
  assert.doesNotMatch(CONTENT, /storage\.local\.set/);
});

test("manifest keeps sidebar.css web-accessible", () => {
  const resources = MANIFEST.web_accessible_resources.flatMap(
    (entry) => entry.resources,
  );
  assert.ok(resources.includes("sidebar.css"));
});
