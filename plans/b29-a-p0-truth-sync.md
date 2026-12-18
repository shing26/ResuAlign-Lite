# B29-A P0 口径对账与文档真值同步契约（v1.0，已冻结）

- 日期：2026-12-18
- 状态：已冻结（owner Q1 裁决：承认 #168 2026-12-07 P0 PASS，独立复核 `.scratch/p0-2026-12-08` 后回写文档与 #159；Q3 ADR-0068 不解冻）
- 基线：`shing26/ResuAlign-Lite` 远端 `main` = `8a9020fea2b5bde4edfdc0be58d756a5f05bbe5d`
- 协调侧独立只读复核：报告 / `evidence-index.md` / `runs.csv` / 隔离 `jobs.db` 一致：3 份真实投递 JD 均 succeeded、usable 2/2/2、final_draft v2/v1/v1、3 条投递记录，三份 PDF SHA 与索引一致，`runs.csv` SHA `74f3e0fd79f5ebe47b1b272df9d2e857388987e24b47abb11269ab0d7ab6806e`。

## 交付物

1. 新 PR（非 draft）从 `8a9020f` 出发，分支 `shing26/b29-a-p0-truth-sync`。
2. 新增脱敏证据报告 `docs/reports/app-self-use-2026-12-08.md`（仅摘要计数、日期、job_id、哈希与路径；不含 JD/简历正文、个人姓名/邮箱/电话、密钥）。
3. 同步旧口径：`README.md`、`docs/STATUS.md`、`docs/EVIDENCE.md`（保留 skill 探针线独立口径与 2026-11-21 历史记录；不改历史报告与 flag 默认值）。
4. 在 #159 留说明性评论（不关单、不改 label/state）；PR 描述附 `git status --short`、HEAD SHA、变更文件清单与验证命令输出摘要。

## 验收标准

- AC1：README/STATUS/EVIDENCE 中不再出现把当前 app 自用线描述为 `正式 1/3`、`当前 1/3`、`#168 保持 needs-info` 的活口径；历史 2026-11-21 报告不删改。
- AC2：新报告含 3/3 判据逐项（采纳+定稿 3/3、导出 3/3、投递记录 3/3）、一次 402 `env_blocked` 与重跑 1 次说明、隔离目录与端口 8003、`p0_evidence.py --check-only` 引用输出、三份 PDF SHA-256 与 `runs.csv` SHA。
- AC3：新报告不含真实 JD/简历正文、个人姓名/邮箱/电话、`sk-`、`Bearer` 或任何 API key；不以历史 provisional 3×3 冒充通过。
- AC4：#159 评论只做说明，不改 label/state；评论内容与 PR 链接一致。
- AC5：CI 真值门禁保持绿；不通过改断言/跳测试/关 lint 换绿。

## Allowed paths

- `README.md`（P0 口径相关段落）
- `docs/STATUS.md`（P0 状态相关段落）
- `docs/EVIDENCE.md`（app 自用闭环章节）
- `docs/reports/app-self-use-2026-12-08.md`（新增）
- `plans/b29-a-p0-truth-sync.md`（本冻结契约入仓副本）
- #159 comment（GitHub issue 评论，不是文件）

## Forbidden

- 不改代码、测试、feature flag 默认值、迁移、scripts、CI workflow、ADR-0059 / ADR-0068 原文。
- 不改 `.scratch/` 任何文件；不复制真实 JD/简历/PII/密钥入仓；不运行写真实 DB、启动服务、调用 LLM 的命令。
- 不关闭 #159，不改 #168，不关任何其他 issue；不自行 merge PR。
- 不改 `docs/reports/app-self-use-reliability-2026-10-19.md`、`docs/reports/app-self-use-post-165-2026-10-20.md`、`docs/reports/app-self-use-3jd-2026-11-21.md`。

## Verification commands（Verifier 亲自重跑）

```bash
git rev-parse HEAD                         # 应为 PR head，基线 8a9020f
git status --short                         # 实现提交后 clean
grep -R -nE 'app 自用线仍是 1/3|当前 1/3|#168 保持 `needs-info`|保持 `needs-info`' README.md docs/STATUS.md docs/EVIDENCE.md || true
python -m pytest tests/ -q
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
gh issue view 159 -R shing26/ResuAlign-Lite --json state,stateReason,labels,comments
# 期望：state=OPEN、stateReason=null、labels 不变、出现一条本 PR 的说明性评论
```

独立 Verifier 须逐条核对 AC1–AC5 并核对 PR diff 仅触及 Allowed paths；人审四问通过后由 owner 书面授权，协调方以 REST merge commit 合并。

## 备注

本票只做文档真值同步，不改任何运行时行为；#159 关单是后续 owner 决策门，不在本票执行。#168 同样只读不改。
