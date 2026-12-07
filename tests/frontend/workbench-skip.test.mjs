import { test } from "node:test";
import assert from "node:assert/strict";
import {
  diffCard,
  diffList,
  diffReviewCounts,
  rejectedDiffIdSet,
} from "../../src/resualign/static/app/format.js";

/* B8-F：工作台「跳过」必须来自后端持久化的 job.rejected_diff_ids，
 * 刷新/重进会话后仍恢复跳过态；本次只测 format.js 的纯渲染与计数。 */

const DIFFS = [
  {
    diff_id: "diff-a",
    type: "modify",
    original: "Python developer.",
    proposed: "Python developer with Redis caching.",
    reason: "JD match",
    confidence: "high",
    provenance: "Python developer.",
    provenance_state: "verified",
  },
  {
    diff_id: "diff-b",
    type: "modify",
    original: "Built services.",
    proposed: "Built FastAPI services with 20k QPS.",
    reason: "JD match",
    confidence: "medium",
    provenance: "Built services.",
    provenance_state: "verified",
  },
];

function sessionWith(rejectedDiffIds) {
  return {
    job: { job_id: "job-1", rejected_diff_ids: rejectedDiffIds },
    alignment: { status: "succeeded", diffs: DIFFS, invalid_diffs: [] },
  };
}

test("rejectedDiffIdSet normalizes, dedupes and drops blanks", () => {
  const ids = rejectedDiffIdSet([" diff-a ", "diff-a", "", null, "diff-b"]);
  assert.deepEqual([...ids].sort(), ["diff-a", "diff-b"]);
  assert.deepEqual([...rejectedDiffIdSet(undefined)], []);
  assert.deepEqual([...rejectedDiffIdSet("diff-a")], []);
});

test("diffReviewCounts excludes skipped suggestions from pending", () => {
  const counts = diffReviewCounts(
    DIFFS,
    new Set(["diff-a"]),
    rejectedDiffIdSet(["diff-b"]),
  );
  assert.deepEqual(counts, {
    total: 2,
    accepted: 1,
    skipped: 1,
    pending: 0,
  });
});

test("diffReviewCounts never counts one diff as both accepted and skipped", () => {
  const counts = diffReviewCounts(
    DIFFS,
    new Set(["diff-a"]),
    rejectedDiffIdSet(["diff-a", "diff-b"]),
  );
  assert.equal(counts.accepted, 1);
  assert.equal(counts.skipped, 1);
  assert.equal(counts.pending, 0);
});

test("diffCard marks a persisted skip and hides its actions", () => {
  const html = diffCard(DIFFS[0], 0, "job-1", true);
  assert.match(html, /class="diff-card [^"]*is-rejected/);
  assert.match(html, /data-diff-rejected>已跳过</);
  assert.match(html, /data-diff-actions hidden/);
  assert.doesNotMatch(html, /data-diff-actions>/);
});

test("diffCard leaves a normal suggestion operable", () => {
  const html = diffCard(DIFFS[0], 0, "job-1");
  assert.doesNotMatch(html, /is-rejected/);
  assert.doesNotMatch(html, /data-diff-rejected/);
  assert.match(html, /data-diff-actions>/);
  assert.match(html, /data-action="accept-bullet"/);
});

test("diffList restores skip state from job.rejected_diff_ids", () => {
  const html = diffList(sessionWith(["diff-b"]), "job-1");
  assert.match(html, /data-wb-skip-summary>已跳过 1 条建议</);
  /* diff-b 的卡片带 is-rejected，diff-a 不带：跳过是逐条恢复的。 */
  const cards = html.split("<article").slice(1);
  const skipped = cards.find((card) => card.includes('data-diff-id="diff-b"'));
  const pending = cards.find((card) => card.includes('data-diff-id="diff-a"'));
  assert.match(skipped, /is-rejected/);
  assert.match(skipped, /data-diff-actions hidden/);
  assert.doesNotMatch(pending, /is-rejected/);
  assert.match(pending, /data-action="accept-bullet"/);
});

test("diffList restores skip state again after a fresh session fetch", () => {
  /* 模拟刷新：新会话对象只带后端持久化字段，仍应恢复同一跳过态。 */
  const first = diffList(sessionWith(["diff-a", "diff-b"]), "job-1");
  const refreshed = diffList(
    {
      job: { job_id: "job-1", rejected_diff_ids: ["diff-a", "diff-b"] },
      alignment: { status: "succeeded", diffs: DIFFS, invalid_diffs: [] },
    },
    "job-1",
  );
  assert.equal(
    (first.match(/is-rejected/g) || []).length,
    (refreshed.match(/is-rejected/g) || []).length,
  );
  assert.equal((refreshed.match(/is-rejected/g) || []).length, 2);
  assert.match(refreshed, /data-wb-skip-summary>已跳过 2 条建议</);
});

test("diffList leaves every suggestion pending without persisted skips", () => {
  const html = diffList(sessionWith([]), "job-1");
  assert.doesNotMatch(html, /is-rejected/);
  assert.doesNotMatch(html, /data-wb-skip-summary/);
  assert.equal((html.match(/data-action="accept-bullet"/g) || []).length, 2);
});
