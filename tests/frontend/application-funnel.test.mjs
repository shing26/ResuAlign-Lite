import { test } from "node:test";
import assert from "node:assert/strict";

import { funnelHtml } from "../../src/resualign/static/app/format.js";

const FUNNEL = {
  counts: { jobs: 10, aligned: 4, usable: 3, drafts: 2, applications: 1 },
  rates: { draft_rate: 0.2, applied_rate: 0.5, interview_rate: null, offer_rate: null },
  applications: [
    {
      job_id: "j1",
      job_title: "后端工程师",
      applied_at: "2026-10-28",
      channel: "官网",
      final_draft_version: 2,
      accepted_count: 3,
      status: "applied",
      outcome_at: "",
    },
  ],
  note: "样本很小，只做自检",
};

test("funnel renders counters, rates and the adoption row", () => {
  const html = funnelHtml(FUNNEL);
  assert.match(html, /岗位 10/);
  assert.match(html, /已保存定稿 2/);
  assert.match(html, /已记录投递 1/);
  assert.match(html, /定稿率 20%/);
  assert.match(html, /投递率 50%/);
  assert.match(html, /面试率 —/);
  assert.match(html, /后端工程师/);
  assert.match(html, /官网/);
  assert.match(html, /v2/);
  assert.match(html, /样本很小/);
});

test("funnel offers outcome buttons except the current status", () => {
  const html = funnelHtml(FUNNEL);
  assert.match(html, /data-action="application-outcome" data-id="j1" data-status="interview"/);
  assert.match(html, /data-status="offer"/);
  assert.match(html, /data-status="rejected"/);
  assert.doesNotMatch(html, /data-status="applied"/);
});

test("funnel result column renders Chinese labels, rejected is not withdrawn", () => {
  const statuses = ["applied", "interview", "offer", "rejected", "withdrawn"];
  const payload = {
    ...FUNNEL,
    applications: statuses.map((status, index) => ({
      ...FUNNEL.applications[0],
      job_id: "j" + index,
      job_title: "岗位" + index,
      status,
    })),
  };
  const html = funnelHtml(payload);
  for (const label of ["已投递", "面试中", "已拿Offer", "拒信", "放弃"]) {
    assert.match(html, new RegExp("<td>" + label + "</td>"));
  }
  assert.doesNotMatch(html, /<td>rejected<\/td>/);
  assert.doesNotMatch(html, /<td>withdrawn<\/td>/);
});

test("funnel keeps rejected terminal: no interview/offer exit buttons", () => {
  const html = funnelHtml({
    ...FUNNEL,
    applications: [{ ...FUNNEL.applications[0], status: "rejected" }],
  });
  assert.match(html, /<td>拒信<\/td>/);
  assert.doesNotMatch(html, /data-action="application-outcome"/);
});

test("funnel with no applications renders a hint", () => {
  const html = funnelHtml({ counts: { jobs: 0 }, rates: {}, applications: [], note: "" });
  assert.match(html, /还没有记录投递/);
});

// --- B29-B (#161-A): process visibility additions -------------------------

const FORBIDDEN_COPY = [
  "向量",
  "相似度",
  "RAG",
  "Pipeline",
  "Router",
  "Provenance",
  "3-Gate",
  "embedding",
];

function assertCopyClean(html) {
  for (const word of FORBIDDEN_COPY) {
    assert.ok(!html.includes(word), "用户可见文案不得出现 " + word);
  }
}

test("funnel legacy payload renders none of the visibility additions", () => {
  const html = funnelHtml(FUNNEL);
  assert.doesNotMatch(html, /已开始/);
  assert.doesNotMatch(html, /零产出/);
  assert.doesNotMatch(html, /data-funnel-reasons/);
  assertCopyClean(html);
});

test("funnel renders started, zero-output and per-reason subtotals", () => {
  const html = funnelHtml({
    ...FUNNEL,
    counts: {
      jobs: 10,
      aligned: 4,
      usable: 3,
      drafts: 2,
      applications: 1,
      started: 6,
      reason_no_safe_rewrite: 2,
      reason_model_failed: 1,
      reason_no_gap: 3,
    },
  });
  // Existing 5 step badges and 4 rates stay unchanged.
  for (const badge of ["岗位 10", "已对齐 4", "有可用建议 3", "已保存定稿 2", "已记录投递 1"]) {
    assert.match(html, new RegExp(badge));
  }
  for (const rate of ["定稿率 20%", "投递率 50%", "面试率 —", "Offer 率 —"]) {
    assert.match(html, new RegExp(rate));
  }
  assert.match(html, /<span class="badge pill-neutral">零产出 6<\/span>/);
  assert.match(html, /<span class="badge pill-neutral">已开始 6<\/span>/);
  assert.match(html, /data-funnel-reasons/);
  assert.match(html, /零产出原因/);
  assert.match(html, /无安全改写 2/);
  assert.match(html, /模型失败 1/);
  assert.match(html, /无缺口 3/);
  assertCopyClean(html);
});

test("funnel renders reason breakdown only for keys that are present", () => {
  const onlyStarted = funnelHtml({
    ...FUNNEL,
    counts: { ...FUNNEL.counts, started: 0 },
  });
  assert.match(onlyStarted, /已开始 0/);
  assert.doesNotMatch(onlyStarted, /零产出/);
  assert.doesNotMatch(onlyStarted, /data-funnel-reasons/);

  const onlyModelFailed = funnelHtml({
    ...FUNNEL,
    counts: { ...FUNNEL.counts, reason_model_failed: 2 },
  });
  assert.match(onlyModelFailed, /零产出 2/);
  assert.match(onlyModelFailed, /模型失败 2/);
  assert.doesNotMatch(onlyModelFailed, /无安全改写/);
  assert.doesNotMatch(onlyModelFailed, /无缺口/);
  assert.doesNotMatch(onlyModelFailed, /已开始/);
  assertCopyClean(onlyModelFailed);
});
