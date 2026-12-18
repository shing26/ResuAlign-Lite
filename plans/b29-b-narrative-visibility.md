# B29-B 160-A 叙述 + 161-A 过程可见性小切片（冻结契约 v1.0）

- 日期：2026-12-19
- 状态：已冻结 v1.0
- 基线：`shing26/ResuAlign-Lite` 远端 `main` = `6b9e92884c52c5f27db9e8e570dec89770886825`
- 分支：`shing26/b29-b-narrative-visibility`（从 `6b9e928` 出发）
- Owner 裁决：候选 A 范围内做「任务闭环叙述」与「过程可见性小切片」；ADR-0068 不解冻——本票是**展示与聚合增强**，不是新 feature 立项；不改任何 feature flag 默认值；不关任何 issue；不动 ADR-0059 判据。

## 范围（两块，均为小切片）

### 切片 1：160-A 任务闭环叙述与文案收口（docs-only）

1. `README.md`：
   - 「30 秒看懂」与核心能力段把叙述主线改为任务闭环：「输入岗位/简历 → 分析差距 → 逐条带证据改写 → 人采纳/定稿 → 导出/记录投递 → 复盘」；工程机制（provenance/gate/fail-closed）保留但降为第二段。
   - 用户可见文案统一口径：对用户术语用「依据原文 / 真实性检查 / 改写建议」；工程段（开发者向）可保留 provenance/gate，但首屏叙述不再以内部术语开头。
2. `docs/user-guide.md`：工作台一节按同一闭环顺序重排叙述；不改任何操作步骤事实。
3. 只改文字叙述与顺序，不改结构、链接、代码块、命令；不改 README 中测试基线数字以外的数字（数字如有过期另行报告，不在本票改）。

### 切片 2：161-A 过程可见性小切片（代码，窄）

1. 后端 `application_funnel_counts`（`src/resualign/job_library/__init__.py:2571`）扩展返回（向后兼容，只增键）：
   - `started`：对齐运行开始数（`alignment_metrics` 聚合或库内可查的对齐开始事实；以实测 SQL 为准，不臆造字段）。
   - `zero_output` 三键：`reason_no_safe_rewrite` / `reason_model_failed` / `reason_no_gap`（按 `library_jobs.alignment_reason` 汇总）。
   - 若某键在该存储层无既有事实源，允许实现方以 SQL 实测后在 PR 描述中说明取舍，但不得虚构数据。
2. `funnelHtml`（`src/resualign/static/app/format.js:4784`）：步骤行追加「已开始」「有可用建议后零产出」与按原因分布的小计（仅当键存在时渲染）；保持现有 badge 风格，不加新面板/导航/路由。
3. 不改 timeline、不改 API 路由路径、不改响应 schema 中既有键、不加导出计数（导出未落库属立项级，本票不做）。
4. 新增/调整测试：
   - `tests/` 内对扩展键的单元/契约测试（空库/有数据两态）。
   - `tests/frontend` 对 `funnelHtml` 新渲染的 node:test（含禁用词断言沿用现状）。
5. 用户语言审校：新 UI 文案不出现「向量/相似度/RAG/Pipeline/Router/Provenance/3-Gate」。

## 交付物

1. 非 draft PR，分支从 `6b9e928` 出发，建议名 `shing26/b29-b-narrative-visibility`。
2. 变更限于 Allowed paths；PR 描述含 HEAD、`git status --short`、AC 对照、人审四问、验证命令输出摘要。
3. 楔子说明：切片 2 的每个新增键给出实测 SQL 与空库行为。

## Acceptance criteria（全部可核查）

- AC1：README 首屏叙述以任务闭环为主线；用户指南工作台节按闭环顺序重排；两者不再以 provenance/gate 等内部术语作为首段开头（工程机制保留在后文）。
- AC2：`application_funnel_counts` 返回新增键（started / reason_no_safe_rewrite / reason_model_failed / reason_no_gap）且既有 7 键值不变；空库返回合理零值。
- AC3：`funnelHtml` 渲染新增信息且既有 5 步 badge 与 4 率不变；node:test 覆盖新渲染与禁用词断言。
- AC4：后端测试覆盖扩展键两态；全量 `pytest` 绿；`node --test` 绿；`make_readme_figures.py --check`、`modgraph --check`、`git diff --check` 全过。
- AC5：无 feature flag 变更（`RESUALIGN_RESUME_RANKING` 等默认值不变）、无路由/schema 破坏性变更、无 issue/label 变更、无 ADR 改动、无演示命名空间/新页面。
- AC6：UI 新文案无「向量/相似度/RAG/Pipeline/Router/Provenance/3-Gate」；不新增密钥/PII。

## Allowed paths

- `README.md`（仅叙述段）
- `docs/user-guide.md`（工作台节）
- `src/resualign/job_library/__init__.py`（仅 `application_funnel_counts` 及其 SQL）
- `src/resualign/static/app/format.js`（仅 `funnelHtml`）
- `tests/`（仅与切片 2 相关的新增/调整测试文件）
- `tests/frontend/`（仅 `funnelHtml` 相关测试文件）
- `plans/b29-b-narrative-visibility.md`（契约入仓副本）

## Forbidden

- 不改 feature flag、路由、迁移、ADR、CI workflow、`.scratch/`、历史报告、`#159`/#168/任何 issue。
- 不改 `application_funnel_counts` 既有键的语义与值；不改 `job_timeline`。
- 不加导出计数、演示命名空间、新页面/新路由/新面板结构。
- 不改本票清单外的其他文件；不为过测试弱化断言；不自行合并。

## Verification commands（Verifier 亲自重跑）

```bash
git rev-parse HEAD; git status --short
git diff --name-only 6b9e928..HEAD
PYTHONUTF8=1 PYTHONPATH=src python -m pytest tests/ -q
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
python scripts/make_readme_figures.py --check
PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check
git diff --check 6b9e928..HEAD
grep -nE 'RESUALIGN_RESUME_RANKING|RESUALIGN_RANKING_FUSION' src/resualign/api/services/resume_ranking.py | head
# 期望默认 "0" 不变
```

- AC 逐条核对 + CI 六阶段全绿（两 run 均终态）。
- 人审四问通过后 owner 书面授权，协调方 REST merge commit 合并。

## 备注

- 若实测发现 `alignment_metrics`/库内无「对齐开始」事实源（started），允许以 `runs` 聚合口径并在 PR 与报告注明；不得虚构。出现新的决策问题（如必须动 schema）停下呈 owner，不自行改契约。
