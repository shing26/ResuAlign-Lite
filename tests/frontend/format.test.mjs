import { test } from "node:test";
import assert from "node:assert/strict";
import {
  applyAcceptedDiffsToDraft,
  applyDiffToDraft,
  buildDiagnosisMarkdownFrom,
  diagnosisStatusHtml,
  diagnosisStatusText,
  canonicalJobStatus,
  cmpLineHtml,
  collectAcceptedOptimizeItems,
  esc,
  failureActionText,
  formatDate,
  formatElapsed,
  formatSalary,
  gapNoticeHtml,
  inlineDiff,
  isBackwardJobStatus,
  isJdUrl,
  isJunkJd,
  LLM_FAILURE_COPY,
  jobApplyLinkHtml,
  jobCompleteness,
  jobCompletenessBadge,
  jobEditFormHtml,
  jobFollowupFormHtml,
  jobSourceUrl,
  jobStatusRank,
  jobStatusLabel,
  jobTerminalConfirmFormHtml,
  jobTimelineFormHtml,
  lineDiff,
  llmFailureNotice,
  llmFailureSummary,
  matchBadgeInfo,
  matchTone,
  normalizeVocabulary,
  normalizeVocabularyList,
  optimizeActionsHtml,
  optimizeVerdict,
  options,
  parseHashValue,
  parseImportText,
  renderA4PaperHtml,
  renderInlineDiffSide,
  renderMatchBadge,
  runEvalFromForm,
  tokenizeInline,
  workbenchGuideHtml,
  workbenchGuideSteps,
  workbenchPrimaryButtonHtml,
} from "../../src/resualign/static/app/format.js";

/* ------------------------------------------------------------------ */
/* esc                                                                */
/* ------------------------------------------------------------------ */

test("esc escapes HTML special characters", () => {
  assert.equal(esc(`<script>"a" & 'b'`), "&lt;script&gt;&quot;a&quot; &amp; &#39;b&#39;");
});

test("esc returns empty string for null/undefined", () => {
  assert.equal(esc(null), "");
  assert.equal(esc(undefined), "");
});

test("esc passes plain text through", () => {
  assert.equal(esc("hello 世界"), "hello 世界");
});

/* ------------------------------------------------------------------ */
/* formatDate                                                          */
/* ------------------------------------------------------------------ */

test("formatDate renders local datetime from unix seconds", () => {
  const ts = 1700000000;
  const date = new Date(ts * 1000);
  const expected =
    `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
      date.getDate(),
    ).padStart(2, "0")} ${String(date.getHours()).padStart(2, "0")}:${String(
      date.getMinutes(),
    ).padStart(2, "0")}`;
  assert.equal(formatDate(ts), expected);
});

test("formatDate returns em dash for falsy timestamps", () => {
  assert.equal(formatDate(null), "—");
  assert.equal(formatDate(undefined), "—");
  assert.equal(formatDate(0), "—");
  assert.equal(formatDate(""), "—");
});

/* ------------------------------------------------------------------ */
/* formatSalary                                                        */
/* ------------------------------------------------------------------ */

test("formatSalary formats full ranges and single bounds", () => {
  assert.equal(formatSalary({ salary_min: 15000, salary_max: 20000 }), "15-20K");
  assert.equal(formatSalary({ salary_min: 15000 }), "15K");
  assert.equal(formatSalary({ salary_max: 20000 }), "20K");
  assert.equal(formatSalary({ salary_min: 10000, salary_max: 20000, salary_currency: "USD" }), "10-20K");
});

test("formatSalary returns 薪资面议 when both bounds are missing", () => {
  assert.equal(formatSalary({}), "薪资面议");
  assert.equal(formatSalary({ salary_currency: "CNY" }), "薪资面议");
});

/* ------------------------------------------------------------------ */
/* options                                                             */
/* ------------------------------------------------------------------ */

test("options builds option html and marks the selected value", () => {
  assert.equal(
    options(["a", "b"], "b"),
    '<option value="a" >a</option><option value="b" selected>b</option>',
  );
});

test("options escapes values", () => {
  assert.equal(
    options(["<x>"], ""),
    '<option value="&lt;x&gt;" >&lt;x&gt;</option>',
  );
});

/* ------------------------------------------------------------------ */
/* vocabulary helpers                                                  */
/* ------------------------------------------------------------------ */

test("normalizeVocabularyList returns fallback copy for non-arrays", () => {
  const fallback = ["a", "b"];
  const result = normalizeVocabularyList(null, fallback);
  assert.deepEqual(result, ["a", "b"]);
  assert.notEqual(result, fallback);
});

test("normalizeVocabularyList trims, drops empties, and falls back", () => {
  assert.deepEqual(normalizeVocabularyList(["  x ", "", "y"], ["z"]), ["x", "y"]);
  assert.deepEqual(normalizeVocabularyList(["  ", ""], ["z"]), ["z"]);
});

test("normalizeVocabulary fills defaults for missing fields", () => {
  const vocab = normalizeVocabulary(null);
  assert.ok(vocab.job_functions.includes("后端"));
  assert.ok(vocab.seniorities.includes("高级"));
  assert.ok(vocab.statuses.includes("面试中"));
});

test("normalizeVocabulary keeps provided fields", () => {
  const vocab = normalizeVocabulary({
    job_functions: [" 后端 "],
    seniorities: [],
    statuses: ["进行中"],
  });
  assert.deepEqual(vocab.job_functions, ["后端"]);
  assert.ok(vocab.seniorities.length > 0);
  assert.deepEqual(vocab.statuses, ["进行中"]);
});

/* ------------------------------------------------------------------ */
/* job status                                                          */
/* ------------------------------------------------------------------ */

test("canonicalJobStatus maps aliases and passes through unknowns", () => {
  assert.equal(canonicalJobStatus("未投递"), "draft");
  assert.equal(canonicalJobStatus("已投递"), "applied");
  assert.equal(canonicalJobStatus("面试中"), "interview");
  assert.equal(canonicalJobStatus("已拿Offer"), "offer");
  assert.equal(canonicalJobStatus("放弃"), "withdrawn");
  assert.equal(canonicalJobStatus("拒信"), "rejected");
  assert.equal(canonicalJobStatus("rejected"), "rejected");
  assert.equal(canonicalJobStatus("applied"), "applied");
  assert.equal(canonicalJobStatus("自定义"), "自定义");
  assert.equal(canonicalJobStatus(null), "");
  assert.equal(canonicalJobStatus("  "), "");
});

test("jobStatusLabel maps canonical back to Chinese label", () => {
  assert.equal(jobStatusLabel("draft"), "未投递");
  assert.equal(jobStatusLabel("未投递"), "未投递");
  assert.equal(jobStatusLabel("拒信"), "拒信");
  assert.equal(jobStatusLabel("rejected"), "拒信");
  assert.equal(jobStatusLabel("whatever"), "whatever");
});

test("jobStatusRank follows the pipeline order including rejected", () => {
  assert.equal(jobStatusRank("draft"), 0);
  assert.equal(jobStatusRank("已投递"), 1);
  assert.equal(jobStatusRank("interview"), 2);
  assert.equal(jobStatusRank("已拿Offer"), 3);
  assert.equal(jobStatusRank("withdrawn"), 4);
  assert.equal(jobStatusRank("拒信"), 5);
  assert.equal(jobStatusRank("自定义"), -1);
});

test("isBackwardJobStatus only flags moves toward earlier columns", () => {
  assert.equal(isBackwardJobStatus("interview", "applied"), true);
  assert.equal(isBackwardJobStatus("已拿Offer", "draft"), true);
  assert.equal(isBackwardJobStatus("applied", "interview"), false);
  assert.equal(isBackwardJobStatus("applied", "applied"), false);
  assert.equal(isBackwardJobStatus("applied", "自定义"), false);
});

/* ------------------------------------------------------------------ */
/* parseImportText                                                     */
/* ------------------------------------------------------------------ */

test("parseImportText parses JSON arrays", () => {
  assert.deepEqual(parseImportText('[{"title": "A"}, {"title": "B"}]', "paste"), [
    { title: "A" },
    { title: "B" },
  ]);
});

test("parseImportText treats .json files as JSON and returns [] on parse errors", () => {
  assert.deepEqual(parseImportText("not json", "jobs.json"), []);
  assert.deepEqual(parseImportText('{"a":1}', "x.json"), []);
});

test("parseImportText parses CSV with headers", () => {
  const rows = parseImportText(
    "title,company,location\n后端工程师,Acme,上海\n前端工程师,Beta,北京",
    "paste",
  );
  assert.deepEqual(rows, [
    { title: "后端工程师", company: "Acme", location: "上海" },
    { title: "前端工程师", company: "Beta", location: "北京" },
  ]);
});

test("parseImportText returns [] for blank input", () => {
  assert.deepEqual(parseImportText("   ", "paste"), []);
});

/* ------------------------------------------------------------------ */
/* parseHashValue                                                      */
/* ------------------------------------------------------------------ */

test("parseHashValue resolves workspace and resume routes with ids", () => {
  assert.deepEqual(parseHashValue("#/workspace/job-123"), {
    name: "workspace",
    jobId: "job-123",
    resumeId: null,
  });
  assert.deepEqual(parseHashValue("#/resume/r-1"), {
    name: "resume",
    jobId: null,
    resumeId: "r-1",
  });
});

test("parseHashValue decodes URI components in ids", () => {
  assert.deepEqual(parseHashValue("#/workspace/abc%20def"), {
    name: "workspace",
    jobId: "abc def",
    resumeId: null,
  });
});

test("parseHashValue parses ?resume= deep-link query into resumeId", () => {
  assert.deepEqual(parseHashValue("#/workspace/job-1?resume=r-42"), {
    name: "workspace",
    jobId: "job-1",
    resumeId: "r-42",
  });
  assert.deepEqual(parseHashValue("#/workspace?resume=r-42"), {
    name: "workspace",
    jobId: null,
    resumeId: "r-42",
  });
  assert.deepEqual(parseHashValue("#/workspace/job-1?resume=r%2042"), {
    name: "workspace",
    jobId: "job-1",
    resumeId: "r 42",
  });
  assert.deepEqual(parseHashValue("#/workspace?other=1"), {
    name: "workspace",
    jobId: null,
    resumeId: null,
  });
});

test("parseHashValue falls back to resume for unknown or empty routes", () => {
  assert.deepEqual(parseHashValue(""), { name: "resume", jobId: null, resumeId: null });
  assert.deepEqual(parseHashValue("#/nope"), { name: "resume", jobId: null, resumeId: null });
  assert.deepEqual(parseHashValue("#/workspace"), { name: "workspace", jobId: null, resumeId: null });
});

test("parseHashValue maps the #/resumes plural route to the resume LIST view (UX P1-A)", () => {
  // 裸 #/resumes ≡ #/resume/list：旧习惯路径必须出列表而非单份档案
  assert.deepEqual(parseHashValue("#/resumes"), {
    name: "resume",
    jobId: null,
    resumeId: "list",
  });
  assert.deepEqual(parseHashValue("#/resumes/r-9"), {
    name: "resume",
    jobId: null,
    resumeId: "r-9",
  });
});

test("parseHashValue reads job_id/id query params on the workspace route", () => {
  assert.deepEqual(parseHashValue("#/workspace?job_id=j1"), {
    name: "workspace",
    jobId: "j1",
    resumeId: null,
  });
  assert.deepEqual(parseHashValue("#/workspace?id=j2&resume=r-1"), {
    name: "workspace",
    jobId: "j2",
    resumeId: "r-1",
  });
});

test("parseHashValue keeps raw value when decodeURIComponent throws", () => {
  const result = parseHashValue("#/workspace/%E0%A4%A");
  assert.equal(result.name, "workspace");
  assert.equal(result.jobId, "%E0%A4%A");
});

/* ------------------------------------------------------------------ */
/* lineDiff                                                            */
/* ------------------------------------------------------------------ */

test("lineDiff reports added and removed lines", () => {
  const rows = lineDiff("a\nb\nc", "a\nc\nd");
  assert.deepEqual(rows, [
    { type: "remove", text: "b" },
    { type: "add", text: "d" },
  ]);
});

test("lineDiff ignores blank lines and returns [] for identical input", () => {
  assert.deepEqual(lineDiff("x\n\ny", "x\n\ny"), []);
  assert.deepEqual(lineDiff("", ""), []);
});

test("lineDiff compares by trimmed content", () => {
  const rows = lineDiff("a  ", "a");
  assert.deepEqual(rows, []);
});

/* ------------------------------------------------------------------ */
/* Inline diff (token-level) + cmp line HTML                           */
/* ------------------------------------------------------------------ */

test("tokenizeInline splits CJK chars and keeps ASCII words/whitespace runs", () => {
  assert.deepEqual(tokenizeInline("负责系统开发"), ["负", "责", "系", "统", "开", "发"]);
  assert.deepEqual(tokenizeInline("Redis 缓存3年"), ["Redis", " ", "缓", "存", "3", "年"]);
  assert.deepEqual(tokenizeInline(""), []);
  assert.deepEqual(tokenizeInline(null), []);
});

test("inlineDiff marks only the changed word on single-word edits", () => {
  const segments = inlineDiff("负责系统开发", "负责高并发系统开发");
  assert.deepEqual(segments, [
    { type: "same", text: "负责" },
    { type: "ins", text: "高并发" },
    { type: "same", text: "系统开发" },
  ]);
});

test("inlineDiff merges consecutive segments and handles full replacement", () => {
  assert.deepEqual(inlineDiff("负责系统开发", "负责系统开发"), [
    { type: "same", text: "负责系统开发" },
  ]);
  assert.deepEqual(inlineDiff("abc", "xyz"), [
    { type: "del", text: "abc" },
    { type: "ins", text: "xyz" },
  ]);
});

test("inlineDiff handles insertions at the start and deletions at the end", () => {
  assert.deepEqual(inlineDiff("系统", "高并发系统"), [
    { type: "ins", text: "高并发" },
    { type: "same", text: "系统" },
  ]);
  assert.deepEqual(inlineDiff("系统", "系"), [
    { type: "same", text: "系" },
    { type: "del", text: "统" },
  ]);
  // ASCII words are single tokens: "React" -> "React Native" inserts " Native".
  assert.deepEqual(inlineDiff("React", "React Native"), [
    { type: "same", text: "React" },
    { type: "ins", text: " Native" },
  ]);
});

test("renderInlineDiffSide shows del on original side and ins on proposed side", () => {
  // Pure insertion: original side stays plain, proposed side marks 高并发.
  const originalSide = renderInlineDiffSide("负责系统开发", "负责高并发系统开发", "original");
  assert.equal(originalSide, "负责系统开发");
  assert.ok(!originalSide.includes("diff-char"));
  const proposedSide = renderInlineDiffSide("负责系统开发", "负责高并发系统开发", "proposed");
  assert.ok(proposedSide.includes('<span class="diff-char-ins">高并发</span>'));
  assert.ok(!proposedSide.includes("diff-char-del"));
  // Pure deletion: original side marks 高并发, proposed side stays plain.
  const deletedSide = renderInlineDiffSide("负责高并发系统开发", "负责系统开发", "original");
  assert.ok(deletedSide.includes('<span class="diff-char-del">高并发</span>'));
  assert.ok(!deletedSide.includes("diff-char-ins"));
  assert.equal(renderInlineDiffSide("负责高并发系统开发", "负责系统开发", "proposed"), "负责系统开发");
});

test("renderInlineDiffSide escapes text inside and outside marks", () => {
  const html = renderInlineDiffSide("<b>x", "<b>y", "proposed");
  assert.ok(html.includes("&lt;b&gt;"));
  assert.ok(!html.includes("<b>"));
  assert.ok(html.includes('<span class="diff-char-ins">y</span>'));
});

test("cmpLineHtml emits addressable rows with 1-based visible numbers", () => {
  assert.equal(
    cmpLineHtml(0, "diff-add", "＋", "abc"),
    '<div class="cmp-line diff-add" data-line="0"><span class="cmp-line-num">1</span>＋abc</div>',
  );
  assert.ok(cmpLineHtml(9, "", "", "x").includes('data-line="9"'));
  assert.ok(cmpLineHtml(9, "", "", "x").includes(">10<"));
  assert.ok(cmpLineHtml(0, "diff-modify", "", "x").includes('class="cmp-line diff-modify"'));
});

/* ------------------------------------------------------------------ */
/* matchTone                                                           */
/* ------------------------------------------------------------------ */

test("matchTone buckets scores at 80/60 boundaries", () => {
  assert.equal(matchTone(null), "");
  assert.equal(matchTone(90), "match-badge--high");
  assert.equal(matchTone(80), "match-badge--high");
  assert.equal(matchTone(70), "match-badge--mid");
  assert.equal(matchTone(60), "match-badge--mid");
  assert.equal(matchTone(30), "match-badge--low");
});

/* ------------------------------------------------------------------ */
/* isJdUrl                                                             */
/* ------------------------------------------------------------------ */

test("isJdUrl detects http(s) URLs after trimming", () => {
  assert.equal(isJdUrl("https://example.com/jobs/1"), true);
  assert.equal(isJdUrl("  http://example.com/x  "), true);
  assert.equal(isJdUrl("ftp://example.com"), false);
  assert.equal(isJdUrl("后端工程师"), false);
  assert.equal(isJdUrl(""), false);
  assert.equal(isJdUrl(null), false);
});

/* ------------------------------------------------------------------ */
/* buildDiagnosisMarkdownFrom                                          */
/* ------------------------------------------------------------------ */

test("buildDiagnosisMarkdownFrom renders full diagnosis markdown", () => {
  const md = buildDiagnosisMarkdownFrom(
    {
      score: 72,
      model: "deepseek-chat",
      skills: ["Python", "FastAPI"],
      issues: ["缺少量化结果"],
      suggestions: ["补充性能数据"],
    },
    "我的简历",
    "原始内容",
  );
  assert.match(md, /^# 我的简历/);
  assert.match(md, /> 诊断分：72 \/ 100 · 模型：deepseek-chat/);
  assert.match(md, /## 技能/);
  assert.match(md, /- Python/);
  assert.match(md, /## 问题/);
  assert.match(md, /- 缺少量化结果/);
  assert.match(md, /## 优化建议/);
  assert.match(md, /- 补充性能数据/);
  assert.match(md, /## 原始简历/);
  assert.match(md, /原始内容/);
});

test("buildDiagnosisMarkdownFrom handles empty diagnosis gracefully", () => {
  const md = buildDiagnosisMarkdownFrom({}, "简历诊断", "");
  assert.equal(md, "# 简历诊断\n\n> 诊断分：— / 100 · 模型：未知\n");
});

/* ------------------------------------------------------------------ */
/* U7 diff 应用纯函数                                                   */
/* ------------------------------------------------------------------ */

test("applyDiffToDraft applies modify / add / remove diffs", () => {
  const modify = applyDiffToDraft("负责系统开发", {
    type: "modify",
    original: "负责系统开发",
    proposed: "负责高并发系统开发",
  });
  assert.equal(modify, "负责高并发系统开发");

  const add = applyDiffToDraft("已有行", { type: "add", proposed: "新增行" });
  assert.equal(add, "已有行\n新增行");

  const remove = applyDiffToDraft("A行\nB行", {
    type: "remove",
    original: "B行",
  });
  assert.equal(remove, "A行\n");

  assert.equal(applyDiffToDraft("原样", { type: "unknown" }), "原样");
  assert.equal(applyDiffToDraft("原样", null), "原样");
  assert.equal(applyDiffToDraft(undefined, { type: "add", proposed: "x" }), "\nx");
});

test("applyAcceptedDiffsToDraft applies only the accepted diff set", () => {
  const diffs = [
    { diff_id: "a1", type: "modify", original: "旧技能", proposed: "新技能" },
    { diff_id: "b2", type: "add", proposed: "量化成果" },
    { diff_id: "c3", type: "remove", original: "冗余行" },
  ];
  const draft = applyAcceptedDiffsToDraft("旧技能\n冗余行", diffs, ["b2"]);
  assert.equal(draft, "旧技能\n冗余行\n量化成果");

  const none = applyAcceptedDiffsToDraft("旧技能\n冗余行", diffs, []);
  assert.equal(none, "旧技能\n冗余行");

  const all = applyAcceptedDiffsToDraft("旧技能\n冗余行", diffs, ["a1", "b2", "c3"]);
  assert.equal(all, "新技能\n\n量化成果");

  /* 不存在的 id 忽略 */
  const unknown = applyAcceptedDiffsToDraft("旧技能", diffs, ["zzz"]);
  assert.equal(unknown, "旧技能");
});

test("applyAcceptedDiffsToDraft falls back to diff-index keys", () => {
  const diffs = [
    { type: "add", proposed: "X" },
    { type: "add", proposed: "Y" },
  ];
  const draft = applyAcceptedDiffsToDraft("底稿", diffs, ["diff-1"]);
  assert.equal(draft, "底稿\nY");
});

/* ------------------------------------------------------------------ */
/* F10/U11 匹配度来源标注                                               */
/* ------------------------------------------------------------------ */

test("matchBadgeInfo prefers eval score, then gap, then persisted job score", () => {
  const session = {
    alignment: { eval_score: { jd_match_score: 88 } },
    gap: { score: 60 },
  };
  /* #82 匹配分双口径：来源文案必须区分「AI 评估」与「规则四维」。 */
  assert.deepEqual(matchBadgeInfo(session, { match_score: 50 }), {
    score: 88,
    source: "AI 对齐匹配分（LLM 评估）",
  });

  assert.deepEqual(
    matchBadgeInfo({ gap: { score: 60 } }, { match_score: 50 }),
    { score: 60, source: "来自能力分析" },
  );

  assert.deepEqual(matchBadgeInfo({}, { match_score: 50 }), {
    score: 50,
    source: "上次评估匹配分（LLM）",
  });

  // 持久化分与规则四维 total 一致 → 标注为规则口径
  assert.deepEqual(
    matchBadgeInfo(
      {},
      { match_score: 50, match_score_detail: { total: 50.0 } },
    ),
    { score: 50, source: "规则匹配分（四维打分）" },
  );

  assert.deepEqual(matchBadgeInfo({}, {}), { score: null, source: "" });
  assert.deepEqual(matchBadgeInfo(null, null), { score: null, source: "" });
});

test("renderMatchBadge renders score, source title and muted source label", () => {
  const html = renderMatchBadge(
    { alignment: { eval_score: { jd_match_score: 82.4 } } },
    {},
  );
  assert.match(html, /class="match-badge match-badge--high" data-match-badge/);
  assert.match(html, /title="AI 对齐匹配分（LLM 评估）"/);
  assert.match(html, /match-badge__icon/);
  assert.match(html, />匹配 82</);
  assert.match(html, /data-match-source>AI 对齐匹配分（LLM 评估）</);

  assert.equal(renderMatchBadge({}, {}), "");
});

test("renderA4PaperHtml renders empty state for blank drafts", () => {
  const html = renderA4PaperHtml("");
  assert.match(html, /a4-paper a4-paper--empty/);
  assert.match(html, /data-a4-paper/);
  assert.match(html, /还没有定稿简历/);
  assert.match(html, /a4-paper__empty-title/);
});

test("renderA4PaperHtml renders paper document for non-empty drafts", () => {
  const html = renderA4PaperHtml("# 张三\n\n精通 React 与 Node.js");
  assert.doesNotMatch(html, /a4-paper--empty/);
  assert.match(html, /data-a4-paper/);
  assert.match(html, /<h1>张三<\/h1>/);
  assert.match(html, /精通 React 与 Node\.js/);
  assert.match(html, /resume-doc/);
});

test("renderA4PaperHtml escapes raw HTML in draft", () => {
  const html = renderA4PaperHtml("<script>alert(1)<\/script>");
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
});

/* ------------------------------------------------------------------ */
/* F6/U10 时间线弹窗 / 编辑弹窗表单 HTML                                 */
/* ------------------------------------------------------------------ */

test("jobTimelineFormHtml includes structured follow-up fields", () => {
  const html = jobTimelineFormHtml({
    job_id: "j1",
    status: "interview",
    next_step_due_at: "2026-08-10T14:30",
    interview_stage: "二面",
  });
  assert.match(html, /data-form="job-detail-edit"/);
  assert.match(html, /type="datetime-local" name="next_step_due_at" value="2026-08-10T14:30"/);
  assert.match(html, /name="interview_stage"/);
  assert.match(html, /<option value=""\s*>无<\/option>/);
  assert.match(html, /<option value="一面"\s*>一面<\/option>/);
  assert.match(html, /<option value="二面" selected>二面<\/option>/);
  assert.match(html, /<option value="HR面"\s*>HR面<\/option>/);
  assert.match(html, /<option value="谈薪"\s*>谈薪<\/option>/);
  assert.match(html, /<option value="笔试"\s*>笔试<\/option>/);
  assert.match(html, /<option value="其他"\s*>其他<\/option>/);
  /* 未设置阶段时默认“无” */
  const empty = jobTimelineFormHtml({ job_id: "j2", status: "draft" });
  assert.match(empty, /name="interview_stage"><option value="" selected>无<\/option>/);
  assert.match(empty, /type="datetime-local" name="next_step_due_at" value=""/);});

test("jobTimelineFormHtml normalizes date-only values to datetime-local", () => {
  /* Bug-11: date-only（如数据库存的 2026-08-19）必须补 T00:00，
   * 否则浏览器控制台报 datetime format 警告；空值保持空串。 */
  const html = jobTimelineFormHtml({
    job_id: "j3",
    status: "applied",
    applied_at: "2026-08-19",
    next_step_due_at: "2026-08-21T18:00",
  });
  assert.match(html, /type="datetime-local" name="applied_at" value="2026-08-19T00:00"/);
  assert.match(html, /type="datetime-local" name="next_step_due_at" value="2026-08-21T18:00"/);
  assert.match(html, /type="datetime-local" name="offer_at" value=""/);
  assert.match(html, /type="datetime-local" name="rejected_at" value=""/);
  const nulls = jobTimelineFormHtml({
    job_id: "j4",
    status: "draft",
    applied_at: null,
    next_step_due_at: undefined,
  });
  assert.match(nulls, /type="datetime-local" name="applied_at" value=""/);
});

test("jobSourceUrl prefers source_url then jd_url", () => {
  assert.equal(
    jobSourceUrl({ source_url: "https://example.com/jobs/1", jd_url: "https://example.com/jd" }),
    "https://example.com/jobs/1",
  );
  assert.equal(
    jobSourceUrl({ jd_url: "https://example.com/jd" }),
    "https://example.com/jd",
  );
  assert.equal(jobSourceUrl({}), "");
  assert.equal(jobSourceUrl(null), "");
});

test("jobApplyLinkHtml renders 去投递 or 补链接", () => {
  const withUrl = jobApplyLinkHtml({
    job_id: "j1",
    source_url: "https://example.com/jobs/1",
  });
  assert.match(withUrl, /data-action="open-source-url" data-url="https:\/\/example.com\/jobs\/1"/);
  assert.match(withUrl, /data-icon="external-link"/);
  assert.match(withUrl, /去投递/);

  const missing = jobApplyLinkHtml({ job_id: "j2" });
  assert.match(missing, /data-action="open-job-detail" data-id="j2"/);
  assert.match(missing, /补链接/);
});

test("jobTimelineFormHtml renders source link field and record button", () => {
  const html = jobTimelineFormHtml({
    job_id: "j1",
    status: "draft",
    source_url: "https://example.com/jobs/1",
  });
  assert.match(html, /name="source_url" value="https:\/\/example.com\/jobs\/1"/);
  assert.match(html, /data-action="open-source-url"/);
  assert.match(html, /data-action="record-application" data-id="j1"/);
});

test("jobFollowupFormHtml renders status, stage, next step and due fields", () => {
  const html = jobFollowupFormHtml({
    job_id: "j1",
    status: "draft",
    next_step: "等 HR 通知",
    next_step_due_at: "2026-08-10T14:30",
    interview_stage: "二面",
  });
  assert.match(html, /data-form="job-followup"/);
  assert.match(html, /name="job_id" value="j1"/);
  assert.match(html, /<option value="interview" selected>面试中<\/option>/);
  assert.match(html, /name="next_step" value="等 HR 通知"/);
  assert.match(html, /type="datetime-local" name="next_step_due_at" value="2026-08-10T14:30"/);
  assert.match(html, /name="interview_stage"/);
  assert.match(html, /<option value="二面" selected>二面<\/option>/);
  assert.match(html, /data-action="close-modal"/);
  assert.match(html, /type="submit">保存跟进<\/button>/);
});

test("jobFollowupFormHtml keeps applied/interview as the default status", () => {
  const applied = jobFollowupFormHtml({ job_id: "j2", status: "applied" });
  assert.match(applied, /<option value="applied" selected>已投递<\/option>/);
  const interview = jobFollowupFormHtml({ job_id: "j3", status: "interview" });
  assert.match(interview, /<option value="interview" selected>面试中<\/option>/);
  const terminal = jobFollowupFormHtml({ job_id: "j4", status: "offer" });
  assert.match(terminal, /<option value="interview" selected>面试中<\/option>/);
});

test("jobTerminalConfirmFormHtml renders offer date and notes fields", () => {
  const html = jobTerminalConfirmFormHtml(
    { job_id: "j1", title: "后端工程师" },
    "offer",
    { today: "2026-08-20", notes: "口头 offer" },
  );
  assert.match(html, /data-form="job-terminal-confirm"/);
  assert.match(html, /name="job_id" value="j1"/);
  assert.match(html, /name="status" value="offer"/);
  assert.match(html, /type="date" name="offer_at" value="2026-08-20"/);
  assert.match(html, /name="notes" rows="3">口头 offer<\/textarea>/);
  assert.match(html, /data-action="cancel-status-back"/);
  assert.match(html, /type="submit">确认收口<\/button>/);
});

test("jobTerminalConfirmFormHtml renders withdrawn date and clears non-terminal", () => {
  const html = jobTerminalConfirmFormHtml(
    { job_id: "j2", title: "前端工程师" },
    "withdrawn",
    { today: "2026-08-21" },
  );
  assert.match(html, /name="status" value="withdrawn"/);
  assert.match(html, /type="date" name="rejected_at" value="2026-08-21"/);
  assert.equal(
    jobTerminalConfirmFormHtml({ job_id: "j3" }, "applied"),
    "",
  );
});

test("jobTerminalConfirmFormHtml renders the rejected (拒信) branch", () => {
  const html = jobTerminalConfirmFormHtml(
    { job_id: "j9", title: "数据工程师" },
    "拒信",
    { today: "2026-12-07" },
  );
  assert.match(html, /name="status" value="rejected"/);
  assert.match(html, /拒信日期/);
  assert.match(html, /type="date" name="rejected_at" value="2026-12-07"/);
});

test("jobEditFormHtml adds the reclassify secondary action", () => {
  const html = jobEditFormHtml(
    { job_id: "j1", title: "后端", jd_text: "JD", tech_tags: ["Go"] },
    { statuses: ["面试中"], job_functions: ["后端"], seniorities: ["高级"] },
  );
  assert.match(html, /data-form="job-edit"/);
  assert.match(html, /data-action="reclassify-job" data-id="j1">重新分类<\/button>/);
  assert.match(html, /type="submit">保存<\/button>/);
  /* 未传 vocabulary 时回退内置列表 */
  const fallback = jobEditFormHtml({ job_id: "j2", title: "T", jd_text: "" });
  assert.match(fallback, /<option value="后端" >后端<\/option>/);
});

/* ------------------------------------------------------------------ */
/* B7 采集数据完整性：jobCompleteness / isJunkJd / jobCompletenessBadge */
/* ------------------------------------------------------------------ */

test("jobCompleteness returns [] for a complete job", () => {
  assert.deepEqual(
    jobCompleteness({
      title: "后端",
      company: "Acme",
      salary_min: 20000,
      salary_max: 30000,
    }),
    [],
  );
  /* salary 只有一界也算完整（面议/开口岗位） */
  assert.deepEqual(
    jobCompleteness({ title: "T", company: "C", salary_min: 20000 }),
    [],
  );
});

test("jobCompleteness lists missing title/company/salary", () => {
  assert.deepEqual(jobCompleteness({ title: "T" }), ["company", "salary"]);
  assert.deepEqual(jobCompleteness({ company: "C" }), ["title", "salary"]);
  assert.deepEqual(
    jobCompleteness({ title: "T", company: "C" }),
    ["salary"],
  );
  assert.deepEqual(jobCompleteness({}), ["title", "company", "salary"]);
  assert.deepEqual(jobCompleteness(null), ["title", "company", "salary"]);
  assert.deepEqual(jobCompleteness(undefined), ["title", "company", "salary"]);
  /* 空白 title 视为缺失 */
  assert.deepEqual(
    jobCompleteness({ title: "   ", company: "C", salary_max: 1 }),
    ["title"],
  );
});

test("isJunkJd detects whole-page JSON payloads", () => {
  assert.equal(isJunkJd('{"pageConfig":{"title":"x"}}'), true);
  assert.equal(isJunkJd('  [{"id":1},{"id":2}]'), true);
  assert.equal(isJunkJd("{\n  \"name\": \"__NEXT_DATA__\"\n}"), true);
});

test("isJunkJd detects whole-page HTML with many scripts", () => {
  const html = `<!DOCTYPE html><html><head></head><body>
    <script>var a = 1;</script>
    <script>var b = 2;</script>
    <script>var c = 3;</script>
    <div>岗位内容</div></body></html>`;
  assert.equal(isJunkJd(html), true);
});

test("isJunkJd detects SPA inline state markers", () => {
  assert.equal(
    isJunkJd('<html><head></head><body><script>window.pageConfig = {}</script></body></html>'),
    true,
  );
  assert.equal(
    isJunkJd('<html>__NEXT_DATA__</html>'),
    true,
  );
});

test("isJunkJd passes normal JD text", () => {
  assert.equal(
    isJunkJd("岗位职责：负责后端服务开发。任职要求：3 年以上经验。"),
    false,
  );
  /* 单个 script 标签（如岗位描述提及）不算整页 */
  assert.equal(isJunkJd("我们需要熟悉 <script> 语法的工程师"), false);
  assert.equal(isJunkJd(""), false);
  assert.equal(isJunkJd(null), false);
  assert.equal(isJunkJd(undefined), false);
});

test("jobCompletenessBadge returns empty for complete jobs", () => {
  assert.equal(
    jobCompletenessBadge({
      title: "后端",
      company: "Acme",
      salary_min: 1,
    }),
    "",
  );
});

test("jobCompletenessBadge shows 待补全 with missing detail on title", () => {
  const html = jobCompletenessBadge({ title: "后端" });
  assert.match(html, /badge-amber/);
  assert.match(html, />待补全</);
  assert.match(html, /title="缺少：公司、薪资"/);
  const html2 = jobCompletenessBadge({ title: "后端", company: "Acme" });
  assert.match(html2, /title="缺少：薪资"/);
});

test("jobCompletenessBadge flags junk JD as 文本异常", () => {
  const html = jobCompletenessBadge({
    title: "后端",
    company: "Acme",
    jd_text: '{"pageConfig":{}}',
  });
  assert.match(html, />JD 文本异常</);
  assert.doesNotMatch(html, />待补全</);
});

/* ------------------------------------------------------------------ */
/* U5 耗时格式化：formatElapsed                                         */
/* ------------------------------------------------------------------ */

test("formatElapsed shows seconds under a minute", () => {
  assert.equal(formatElapsed(0), "0s");
  assert.equal(formatElapsed(5_000), "5s");
  assert.equal(formatElapsed(59_999), "59s");
});

test("formatElapsed switches to 分:秒 after a minute", () => {
  assert.equal(formatElapsed(60_000), "1:00");
  assert.equal(formatElapsed(90_000), "1:30");
  assert.equal(formatElapsed(3_600_000), "60:00");
  assert.equal(formatElapsed(3_661_000), "61:01");
});

test("formatElapsed clamps negatives and handles missing input", () => {
  assert.equal(formatElapsed(-1000), "0s");
  assert.equal(formatElapsed(null), "0s");
  assert.equal(formatElapsed(undefined), "0s");
  assert.equal(formatElapsed("5000"), "5s");
});

/* ------------------------------------------------------------------ */
/* F1 Eval 开关：runEvalFromForm                                        */
/* ------------------------------------------------------------------ */

test("runEvalFromForm maps checked to true, unchecked to undefined", () => {
  assert.equal(runEvalFromForm({ run_eval: "on" }), true);
  assert.equal(runEvalFromForm({ run_eval: true }), true);
  assert.equal(runEvalFromForm({}), undefined);
  assert.equal(runEvalFromForm({ run_eval: "off" }), undefined);
  assert.equal(runEvalFromForm(null), undefined);
});

/* ------------------------------------------------------------------ */
/* #26 工作台引导条 + 首次主简历主按钮                                  */
/* ------------------------------------------------------------------ */

test("workbenchGuideHtml hides without a final draft", () => {
  assert.equal(workbenchGuideHtml({ job_id: "j1", status: "draft" }), "");
  assert.equal(workbenchGuideHtml(null), "");
  const steps = workbenchGuideSteps({
    job_id: "j1",
    status: "draft",
  });
  assert.equal(steps[0].done, false);

  const sessionDraft = workbenchGuideHtml(
    { job_id: "j1", status: "draft" },
    true,
  );
  assert.match(sessionDraft, /data-workbench-guide/);
  assert.match(sessionDraft, /data-guide-current="draft"/);
  assert.match(sessionDraft, /已生成草稿/);
  assert.doesNotMatch(sessionDraft, /data-action="record-application"/);
});

test("workbenchGuideHtml advances from record to follow-up", () => {
  const draftOnly = workbenchGuideHtml({
    job_id: "j1",
    title: "后端工程师",
    status: "draft",
    final_draft: "# 定稿",
  });
  assert.match(draftOnly, /data-workbench-guide/);
  assert.match(draftOnly, /data-guide-current="record"/);
  assert.match(draftOnly, /class="[^"]*is-done[^"]*" data-guide-step="draft"/);
  assert.match(
    draftOnly,
    /class="[^"]*is-current[^"]*" data-guide-step="record"/,
  );
  assert.match(
    draftOnly,
    /data-action="record-application" data-id="j1">记录投递<\/button>/,
  );
  assert.doesNotMatch(draftOnly, /data-action="open-job-followup"/);

  const applied = workbenchGuideHtml({
    job_id: "j1",
    title: "后端工程师",
    status: "applied",
    applied_at: "2026-08-14",
    final_draft: "# 定稿",
  });
  assert.match(applied, /data-guide-current="followup"/);
  assert.match(applied, /class="[^"]*is-done[^"]*" data-guide-step="record"/);
  assert.match(
    applied,
    /data-action="open-job-followup" data-id="j1">安排跟进<\/button>/,
  );
  assert.doesNotMatch(applied, /data-action="record-application"/);
});

test("workbenchGuideHtml marks follow-up done and removes actions", () => {
  const html = workbenchGuideHtml({
    job_id: "j1",
    title: "后端工程师",
    status: "interview",
    applied_at: "2026-08-14",
    final_draft: "# 定稿",
    next_step_due_at: "2026-08-20T10:00",
    interview_stage: "二面",
  });
  assert.match(html, /data-guide-current=""/);
  assert.match(html, /class="[^"]*is-done[^"]*" data-guide-step="followup"/);
  assert.doesNotMatch(html, /data-action="record-application"/);
  assert.doesNotMatch(html, /data-action="open-job-followup"/);
});

test("workbenchPrimaryButtonHtml swaps to create resume without resumes", () => {
  const empty = workbenchPrimaryButtonHtml([]);
  assert.match(empty, /data-action="go-resumes"/);
  assert.match(empty, />先创建主简历<\/button>/);
  assert.doesNotMatch(empty, /disabled/);

  const ready = workbenchPrimaryButtonHtml([{ resume_id: "r1" }]);
  assert.match(ready, /data-action="run-alignment"/);
  assert.match(ready, />开始对齐<\/button>/);

  const running = workbenchPrimaryButtonHtml([{ resume_id: "r1" }], true);
  assert.match(running, /disabled/);
  assert.match(running, />对齐生成中...<\/button>/);
});
/* ------------------------------------------------------------------ */
/* optimizeVerdict / optimizeActionsHtml / collectAcceptedOptimizeItems */
/* ------------------------------------------------------------------ */

test("optimizeVerdict buckets by 80/60 thresholds", () => {
  assert.equal(optimizeVerdict(100), "优秀");
  assert.equal(optimizeVerdict(80), "优秀");
  assert.equal(optimizeVerdict(79), "建议优化");
  assert.equal(optimizeVerdict(60), "建议优化");
  assert.equal(optimizeVerdict(59), "需重点优化");
  assert.equal(optimizeVerdict(0), "需重点优化");
});

test("optimizeVerdict tolerates non-numeric input as 建议优化", () => {
  assert.equal(optimizeVerdict("abc"), "建议优化");
  assert.equal(optimizeVerdict(null), "建议优化");
  assert.equal(optimizeVerdict(undefined), "建议优化");
  assert.equal(optimizeVerdict("88"), "优秀");
  assert.equal(optimizeVerdict("70"), "建议优化");
});

test("collectAcceptedOptimizeItems returns only ok+accepted+optimized items", () => {
  const modules = [
    { module: "projects", index: 0, original: "a", optimized: "A", status: "ok" },
    { module: "projects", index: 1, original: "b", optimized: "B", status: "ok" },
    { module: "projects", index: 2, original: "c", optimized: "C", status: "failed", error: "402" },
    { module: "projects", index: 3, original: "d", optimized: "  ", status: "ok" },
    { module: "projects", index: 4, original: "e", optimized: "", status: "ok" },
    null,
  ];
  const accepted = { 0: true, 1: false, 3: true, 4: true };
  const items = collectAcceptedOptimizeItems(modules, accepted);
  assert.deepEqual(items, [{ module: "projects", index: 0, optimized: "A" }]);
});

test("collectAcceptedOptimizeItems treats missing accepted as empty", () => {
  const modules = [
    { module: "projects", index: 0, original: "a", optimized: "A", status: "ok" },
  ];
  assert.deepEqual(collectAcceptedOptimizeItems(modules, undefined), []);
  assert.deepEqual(collectAcceptedOptimizeItems(modules, null), []);
  assert.deepEqual(collectAcceptedOptimizeItems(null, { 0: true }), []);
  assert.deepEqual(collectAcceptedOptimizeItems([], { 0: true }), []);
});

test("optimizeActionsHtml disables apply while nothing accepted", () => {
  const html = optimizeActionsHtml(
    [
      { module: "projects", index: 0, status: "ok" },
      { module: "projects", index: 1, status: "failed", error: "x" },
    ],
    {},
  );
  assert.match(html, /data-action="optimize-apply-accepted"/);
  assert.match(html, /data-action="optimize-apply-accepted"[^>]*disabled/);
  assert.match(html, /应用已采纳（0）为新版本/);
  /* 有 ok 模块 → 全部采纳可点 */
  assert.match(html, /data-action="optimize-accept-all"[^>]*/);
  assert.doesNotMatch(html, /data-action="optimize-accept-all"[^>]*disabled/);
});

test("optimizeActionsHtml enables apply once accepted and disables accept-all without ok modules", () => {
  const accepted = optimizeActionsHtml(
    [
      { module: "projects", index: 0, status: "ok" },
      { module: "projects", index: 1, status: "failed", error: "x" },
    ],
    { 0: true },
  );
  assert.doesNotMatch(accepted, /data-action="optimize-apply-accepted"[^>]*disabled/);
  assert.match(accepted, /应用已采纳（1）为新版本/);

  const allFailed = optimizeActionsHtml(
    [{ module: "projects", index: 2, status: "failed", error: "402" }],
    {},
  );
  assert.match(allFailed, /data-action="optimize-accept-all"[^>]*disabled/);
  assert.match(allFailed, /data-action="optimize-apply-accepted"[^>]*disabled/);
});

/* ------------------------------------------------------------------ */
/* LLM failure code copy (module 2 SSE contract)                      */
/* ------------------------------------------------------------------ */

test("llmFailureNotice returns the copy entry for a known code", () => {
  const notice = llmFailureNotice("auth");
  assert.equal(notice.code, "auth");
  assert.equal(notice.label, LLM_FAILURE_COPY.auth.label);
  assert.equal(notice.action, LLM_FAILURE_COPY.auth.action);
});

test("llmFailureNotice falls back to generic copy for unknown or missing codes", () => {
  const unknown = llmFailureNotice("nonexistent_code");
  assert.equal(unknown.code, null);
  assert.equal(unknown.label, "分析失败");
  assert.equal(unknown.action, "请重试");

  const custom = llmFailureNotice(null, "自定义错误");
  assert.equal(custom.label, "自定义错误");

  const empty = llmFailureNotice("");
  assert.equal(empty.label, "分析失败");
});

test("failureActionText returns the action for a known code", () => {
  assert.equal(failureActionText("quota"), LLM_FAILURE_COPY.quota.action);
  assert.equal(failureActionText("timeout"), LLM_FAILURE_COPY.timeout.action);
});

test("failureActionText falls back to the provided text or 请重试", () => {
  assert.equal(failureActionText("unknown", "稍后重试"), "稍后重试");
  assert.equal(failureActionText(null), "请重试");
  assert.equal(failureActionText(""), "请重试");
});

test("llmFailureSummary combines label and action for known codes", () => {
  const summary = llmFailureSummary("rate_limit");
  assert.equal(summary, `${LLM_FAILURE_COPY.rate_limit.label}（${LLM_FAILURE_COPY.rate_limit.action}）`);
});

test("llmFailureSummary falls back to the label only for unknown codes", () => {
  assert.equal(llmFailureSummary("unknown", "后端错误"), "后端错误");
  assert.equal(llmFailureSummary(null), "分析失败");
});

test("gapNoticeHtml returns null when gap has a report (analysis succeeded)", () => {
  assert.equal(gapNoticeHtml({ gap_report: "some report", error: null }), null);
  assert.equal(gapNoticeHtml({ gap_report: "report", error: "failed" }), null);
});

test("gapNoticeHtml returns null when gap has no error", () => {
  assert.equal(gapNoticeHtml({ gap_report: null, error: null }), null);
  assert.equal(gapNoticeHtml({}), null);
  assert.equal(gapNoticeHtml(null), null);
});

test("gapNoticeHtml renders the failure notice with retry button", () => {
  const html = gapNoticeHtml({ gap_report: null, error: "timeout", code: "timeout" });
  assert.match(html, /class="gap-notice"/);
  assert.match(html, /data-gap-notice/);
  assert.match(html, new RegExp(LLM_FAILURE_COPY.timeout.label));
  assert.match(html, /data-action="retry-gap-stage"/);
});

test("gapNoticeHtml uses fallback text when code is unknown", () => {
  const html = gapNoticeHtml({ gap_report: null, error: "连接超时", code: "unknown" });
  assert.match(html, /连接超时/);
  assert.match(html, /gap-notice__code"><\/span>/);
});

/* ------------------------------------------------------------------ */
/* Diagnosis status (module 4)                                        */
/* ------------------------------------------------------------------ */

test("diagnosisStatusText returns score for valid diagnosis", () => {
  const text = diagnosisStatusText(
    { status: "valid", reason: null },
    { score: 88, skills: [], issues: [] }
  );
  assert.equal(text, "88 分");
});

test("diagnosisStatusText returns expired label for stale diagnosis", () => {
  const text = diagnosisStatusText(
    { status: "stale", reason: "简历内容已变更" },
    { score: 88, skills: [], issues: [] }
  );
  assert.equal(text, "88 分 · 已过期");
});

test("diagnosisStatusText returns 尚未诊断 for missing diagnosis", () => {
  const text = diagnosisStatusText(
    { status: "missing", reason: null },
    null
  );
  assert.equal(text, "尚未诊断");
});

test("diagnosisStatusHtml renders valid score", () => {
  const html = diagnosisStatusHtml(
    { status: "valid", reason: null },
    { score: 90, skills: [], issues: [] }
  );
  assert.match(html, /diagnosis-status--valid/);
  assert.match(html, /90 分/);
});

test("diagnosisStatusHtml renders stale score with reason", () => {
  const html = diagnosisStatusHtml(
    { status: "stale", reason: "简历内容已变更" },
    { score: 85, skills: [], issues: [] }
  );
  assert.match(html, /diagnosis-status--stale/);
  assert.match(html, /85 分 · 已过期/);
  assert.match(html, /简历内容已变更/);
});

test("diagnosisStatusHtml renders missing state", () => {
  const html = diagnosisStatusHtml(
    { status: "missing", reason: null },
    null
  );
  assert.match(html, /diagnosis-status--missing/);
  assert.match(html, /尚未诊断/);
});