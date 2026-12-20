import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Window } from "happy-dom";

import {
  RESUME_VERSION_LIBRARY,
  balanceTier,
  balanceTierHtml,
  blockedDiffsFromSession,
  blockedGateHtml,
  deliveryGuardHtml,
  isLongOpen,
  jdCoverageHtml,
  jdCoverageRows,
  jobQuickCardHtml,
  longOpenBadge,
  settingsAuthCardHtml,
  settingsGuardrailHtml,
  todayAppliedCount,
  todayAppliedHtml,
  versionLibraryHtml,
} from "../../src/resualign/static/app/graft.js";

const here = dirname(fileURLToPath(import.meta.url));
const appDir = join(here, "../../src/resualign/static/app");
const css = readFileSync(join(here, "../../src/resualign/static/styles.css"), "utf8");

function bodyFrom(html) {
  const window = new Window();
  window.document.body.innerHTML = html;
  return window.document.body;
}

function read(name) {
  return readFileSync(join(appDir, name), "utf8");
}

/* --- workbench --- */

test("jdCoverageRows maps JD items to covered/gap state", () => {
  const session = {
    jd: { status: "ready", profile: { required_skills: ["Python", "Kafka"] } },
    gap: { gap_report: {
      supported_keywords: ["Python"],
      missing_keywords: ["Kafka"],
      strength_matches: ["SQL"],
    } },
  };
  const rows = jdCoverageRows(session);
  assert.deepEqual(
    rows.items.map((item) => [item.label, item.state]),
    [["Python", "covered"], ["Kafka", "gap"], ["SQL", "covered"]],
  );
  const html = jdCoverageHtml(session);
  const body = bodyFrom(html);
  assert.ok(body.querySelector("[data-graft-coverage]"));
  assert.equal(body.querySelectorAll("[data-graft-coverage-item]").length, 3);
  assert.equal(body.querySelectorAll('[data-state="gap"]').length, 1);
  assert.match(body.textContent, /✓/);
  assert.match(body.textContent, /△/);
  assert.match(body.textContent, /JD 逐条覆盖核对/);
});

test("blockedGateHtml shows only non-noop invalid diffs", () => {
  const session = { alignment: { invalid_diffs: [
    { original: "A", proposed: "B", is_noop: false, reason: "无来源" },
    { original: "C", proposed: "C", is_noop: true, reason: "未改动" },
  ] } };
  assert.equal(blockedDiffsFromSession(session).length, 1);
  const body = bodyFrom(blockedGateHtml(session));
  assert.ok(body.querySelector("[data-graft-blocked-gate]"));
  assert.equal(body.querySelectorAll("[data-graft-blocked-item]").length, 1);
  assert.match(body.textContent, /零幻觉门禁拦截区/);
  assert.match(body.textContent, /无来源/);
  assert.doesNotMatch(body.textContent, /未改动/);
});

test("deliveryGuardHtml marks snapshot, terminal and duplicate guard", () => {
  const body = bodyFrom(deliveryGuardHtml(
    { job_id: "j1", status: "applied", applied_at: "2026-12-21", final_draft: "# draft" },
    { snapshots: [{ snapshot_id: "s1" }] },
  ));
  const guard = body.querySelector("[data-graft-delivery-guard]");
  assert.ok(guard);
  assert.match(guard.textContent, /定稿已保存/);
  assert.match(guard.textContent, /1 份投递快照/);
  assert.match(guard.textContent, /重复投递已拦截/);
  assert.ok(guard.querySelector('[data-action="open-job-timeline"]'));
  assert.match(read("format.js"), /data-graft-record-guard/);
});

/* --- dashboard --- */

test("todayAppliedCount uses local applied_at date only", () => {
  const now = new Date("2026-12-21T12:00:00");
  const jobs = [
    { applied_at: "2026-12-21" },
    { applied_at: "2026-12-21T20:00" },
    { applied_at: "2026-12-20" },
    { applied_at: "1766294400" },
    {},
  ];
  assert.equal(todayAppliedCount(jobs, now), 2);
  const html = todayAppliedHtml(jobs, now);
  assert.match(html, /data-graft-today-applied/);
  assert.match(html, /今日投递/);
  assert.match(html, /2 <span>条<\/span>/);
});

/* --- jobs --- */

test("longOpenBadge only flags old undelivered jobs", () => {
  const now = new Date("2026-12-21T12:00:00");
  const ms = (days) => (now.getTime() - days * 86400000) / 1000;
  assert.equal(isLongOpen({ status: "draft", created_at: ms(45) }, now), true);
  assert.match(longOpenBadge({ status: "draft", created_at: ms(45) }, now), /可能已招满/);
  assert.equal(isLongOpen({ status: "applied", created_at: ms(45) }, now), false);
  assert.equal(isLongOpen({ status: "draft", created_at: ms(10) }, now), false);
  assert.equal(longOpenBadge({ status: "draft" }, now), "");
});

test("jobQuickCardHtml bundles title, match, long-open hint and detail action", () => {
  const body = bodyFrom(jobQuickCardHtml({
    job_id: "j9",
    title: "后端工程师",
    company: "Acme",
    location: "上海",
    match_score: 86,
    status: "draft",
    created_at: (Date.now() - 45 * 86400000) / 1000,
  }));
  const card = body.querySelector("[data-graft-quick-card]");
  assert.ok(card);
  assert.match(card.textContent, /后端工程师/);
  assert.match(card.textContent, /匹配 86/);
  assert.match(card.textContent, /可能已招满/);
  assert.ok(card.querySelector('[data-graft-quick-open][data-action="graft-job-detail"][data-id="j9"]'));
});

/* --- resume center --- */

test("version library renders exactly four named cards with at most three rules", () => {
  const body = bodyFrom(versionLibraryHtml([
    { resume_id: "r1", title: "AI 应用开发版", current_version: 3, content: "- 规则一\n- 规则二\n- 规则三\n- 规则四" },
  ]));
  assert.equal(body.querySelectorAll("[data-graft-version]").length, 4);
  assert.deepEqual(
    RESUME_VERSION_LIBRARY.map((item) => item.name),
    ["AI 应用开发版", "后端全栈版", "Agent·RAG 版", "Java 版"],
  );
  const first = body.querySelector('[data-graft-version="ai"]');
  assert.equal(first.querySelectorAll("li").length, 3);
  assert.match(first.textContent, /v3/);
  assert.ok(first.querySelector('[data-action="open-resume-archive"]'));
  assert.doesNotMatch(first.textContent, /项目规则|规则四/);
  const java = body.querySelector('[data-graft-version="java"]');
  assert.ok(java.classList.contains("is-skeleton"));
  assert.equal(java.querySelectorAll(".graft-skeleton-line").length, 3);
});

/* --- settings --- */

test("balanceTier classifies configured, capped, blocked and degraded status", () => {
  assert.equal(balanceTier({ daily: { blocked: true, calls: 5 } }).key, "blocked");
  assert.equal(balanceTier({ api_key_configured: false }).key, "unconfigured");
  assert.equal(balanceTier({ api_key_configured: true, daily: { cap: 20, remaining: 8 } }).key, "metered");
  assert.equal(balanceTier({ api_key_configured: true, daily: {} }).key, "unlimited");
  assert.equal(balanceTier({ _degraded: true }).key, "unknown");
  const body = bodyFrom(balanceTierHtml({ api_key_configured: true, daily: { cap: 20, remaining: 8 } }));
  assert.ok(body.querySelector("[data-graft-balance]"));
  assert.match(body.textContent, /额度内/);
  assert.match(body.textContent, /剩余 8 \/ 20 次/);
});

test("settings 401 card and backup entry are explicit", () => {
  const auth = bodyFrom(settingsAuthCardHtml({ status: 401 }));
  assert.ok(auth.querySelector("[data-graft-auth-card]"));
  assert.match(auth.textContent, /401 未授权/);
  const backup = bodyFrom(settingsGuardrailHtml());
  assert.ok(backup.querySelector('[data-action="export-jobs-backup"]'));
  assert.ok(backup.querySelector('[data-action="show-backup-guide"]'));
});

/* --- wiring and style constraints --- */

test("all five changed views consume the graft module", () => {
  assert.match(read("dashboard-view.js"), /todayAppliedHtml\(jobs\)/);
  assert.match(read("split-canvas.js"), /jdCoverageHtml\(session\)/);
  assert.match(read("split-canvas.js"), /blockedGateHtml\(session\)/);
  assert.match(read("split-canvas.js"), /deliveryGuardHtml\(job/);
  assert.match(read("resume-center.js"), /versionLibraryHtml\(state\.resumes\)/);
  assert.match(read("job-hall.js"), /jobQuickCardHtml/);
  assert.match(read("job-hall.js"), /data-graft-track-toggle/);
  assert.match(read("job-hall.js"), /longOpenBadge\(job\)/);
  assert.match(read("job-hall.js"), /\? " is-track" : ""/);
  assert.match(read("dashboard-view.js"), /data-graft-kpi-dedup/);
  assert.match(read("dashboard-view.js"), /data-graft-skill-deemphasis/);
  assert.match(read("split-canvas.js"), /hydrateDeliveryGuard/);
  assert.match(read("main.js"), /balanceTierHtml\(state\.settingsStatus\)/);
  assert.match(read("main.js"), /settingsAuthCardHtml\(/);
  assert.match(read("main.js"), /settingsGuardrailHtml\(/);
});

test("graft CSS uses only canonical tokens and no literals", () => {
  for (const selector of [
    ".graft-coverage", ".graft-blocked__list", ".graft-guard",
    ".graft-version-library__grid", ".graft-quick-card", ".graft-balance",
  ]) {
    assert.match(css, new RegExp(`${selector.replace(".", "\\.")}[\\s\\S]{0,120}\\{`));
  }
  const graftBlock = css.slice(css.lastIndexOf("RA-GRAFT-1: additive"));
  assert.doesNotMatch(graftBlock, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|font-size:\s*\d/);
});

/* --- verification regressions --- */

test("deliveryGuardHtml canonicalizes Chinese API statuses for terminal chip", () => {
  for (const status of ["已拿Offer", "拒信", "放弃"]) {
    const body = bodyFrom(deliveryGuardHtml({
      job_id: "j1",
      status,
      applied_at: "2026-12-21",
    }));
    assert.match(body.textContent, /已有终态记录/, status);
    assert.doesNotMatch(body.textContent, /可确认后续终态/, status);
  }
  const applied = bodyFrom(deliveryGuardHtml({
    job_id: "j2",
    status: "已投递",
    applied_at: "2026-12-21",
  }));
  assert.match(applied.textContent, /可确认后续终态/);
  const fromCanonical = bodyFrom(deliveryGuardHtml({
    job_id: "j3",
    status: "已拿Offer",
    status_canonical: "offer",
  }));
  assert.match(fromCanonical.textContent, /已有终态记录/);
});

test("isLongOpen skips Chinese applied jobs but keeps old drafts flagged", () => {
  const now = new Date("2026-12-21T12:00:00");
  const old = (now.getTime() - 45 * 86400000) / 1000;
  assert.equal(isLongOpen({ status: "已投递", created_at: old }, now), false);
  assert.equal(isLongOpen({ status: "已投递", created_at: old, status_canonical: "applied" }, now), false);
  assert.equal(isLongOpen({ status: "未投递", created_at: old }, now), true);
});

test("jdCoverageRows marks evidence-less requirements as gap, not covered", () => {
  const rows = jdCoverageRows({
    jd: { status: "ready", profile: {
      required_skills: ["Python", "Go"],
      nice_to_have_skills: ["Rust"],
    } },
    gap: { gap_report: { supported_keywords: ["Python"], strength_matches: [] } },
  });
  assert.deepEqual(
    rows.items.map((item) => [item.label, item.state]),
    [["Python", "covered"], ["Go", "gap"], ["Rust", "gap"]],
  );
  const body = bodyFrom(jdCoverageHtml({
    jd: { status: "ready", profile: { required_skills: ["Go"] } },
    gap: { gap_report: {} },
  }));
  assert.equal(body.querySelector('[data-state="gap"] .graft-coverage__mark').textContent, "△");
  assert.doesNotMatch(body.textContent, /✓ 1 项/);
});

test("version matching does not let key 'ai' match unrelated titles", () => {
  const body = bodyFrom(versionLibraryHtml([
    { resume_id: "r-main", title: "Main 后端", current_version: 2, content: "- 规则一" },
  ]));
  const ai = body.querySelector('[data-graft-version="ai"]');
  assert.ok(ai.classList.contains("is-skeleton"));
  assert.equal(ai.querySelector('[data-action="open-resume-archive"]'), null);
  assert.equal(ai.querySelectorAll(".graft-skeleton-line").length, 3);
});

test("401 card distinguishes degraded load failure and local personal mode", () => {
  const degraded = bodyFrom(settingsAuthCardHtml({ degraded: true, authenticated: false }));
  assert.match(degraded.textContent, /状态加载失败/);
  assert.doesNotMatch(degraded.textContent, /401 未授权/);
  assert.equal(degraded.querySelector(".badge-red"), null);
  const local = bodyFrom(settingsAuthCardHtml({ authenticated: false }));
  assert.match(local.textContent, /本地个人模式/);
  assert.equal(local.querySelector(".badge-red"), null);
  const unauthorized = bodyFrom(settingsAuthCardHtml({ status: 401 }));
  assert.ok(unauthorized.querySelector(".badge-red"));
  assert.doesNotMatch(read("main.js"), /_degraded \? 401/);
  assert.match(read("main.js"), /settingsAuthCardHtml\(\{/);
});
