> 归档副本：本文件为 `resualign-noop-flag-20261203` 的冻结契约原文，owner 已签收，
> 条款未改动；实现与验证只以本文为准。入库于 2026-12-03。

# ResuAlign-Lite 后端显式 no-op 标记 · 冻结契约（草案，待 owner 签收）

- task-id：`resualign-noop-flag-20261203`
- 仓库：`shing26/ResuAlign-Lite`
- 基线：`main` `1e568b2e56df1eafa4c858576c42e920a5162106`（PR #208 合并提交）

## 1. 目标

后端在所有 diff 读取路径上返回显式的 `is_noop: bool`；前端只消费该字段，删除 `isNoopDiff()` 的本地重算。本次**不改 no-op 判定规则本身**，只消除前后端口径漂移，并补上 PR #208 缺失的前端测试。

## 2. 已裁决的设计

1. **标记形式**：逐条布尔 `is_noop`（方案 A）。
2. **判定规则**：保持 `alignment_rules.is_noop_diff` 原样；不修 BOM / `U+001C–U+001F` / `U+0085` 的空白差异，那一类要动上游 `truetailor` gate、vendor 哈希与 parity，另走发布链。
3. **计算层**：读取投影层统一计算（job 详情、workbench/workspace 恢复、SSE `job.result`），历史数据由投影现算覆盖；**不写库、不加迁移**。
4. **前端**：4 个调用点改为消费 `diff.is_noop === true`；删除 `isNoopDiff` 及其重算逻辑；字段缺失一律视为非 no-op，不保留旧口径兜底。

## 3. Allowed paths（只允许改这些）

**后端**
- `src/resualign/api/services/alignment_rules.py`（新增投影标注函数；`is_noop_diff` 本体不得改）
- `src/resualign/api/services/workbench.py`（会话投影：`diffs` / `invalid_diffs` 打标）
- `src/resualign/api/services/jobs.py`（SSE `job.result` 的 `alignment_state` 打标）
- `src/resualign/api/routers/jobs.py`（job 详情投影打标）
- `src/resualign/api/routers/workspace.py`（仅当它自行构造投影、需要打标时）

**前端**
- `src/resualign/static/app/format.js`
- `src/resualign/static/app/split-canvas.js`

**测试**
- 新增 `tests/api/test_noop_flag_projection.py`
- 新增 `tests/frontend/noop-flag.test.mjs`
- 如需补现有文件，仅限 `tests/api/` 与 `tests/frontend/` 下与本次行为直接相关的文件，且只增不改现有断言

**文档**
- `docs/plans/resualign-noop-flag-20261203.md`（本契约，入库）
- `docs/INDEX.md`（如仓库惯例需要索引）

> 实现中若发现必须改 Allowed paths 之外的文件，先停下报告，不得自行扩权。

## 4. Forbidden

- 不改 `is_noop_diff` 的判定逻辑；不改 `src/resualign/gate.py`、`tests/fixtures/gate/**`、`VENDOR.json` 或任何 vendor 锁。
- 不改 `diffs` / `invalid_diffs` 的归类口径（no-op 仍折进 `invalid_diffs`），不新增独立数组或顶层计数字段。
- 不改 `contracts/openapi-current.json`；不得为了让快照通过而重生成。
- 不改数据库 schema、不加迁移、不改变持久化 JSON 的写入内容（读时投影才加键）。
- 不改现有测试断言或长度断言来迁就实现；不删测试、不跳测试、不关闭 lint / coverage / CSS 预算。
- 不新增生产依赖；不改 CI 配置；不做与本次无关的重构或文案改动。

## 5. 实现约束

1. 标注函数对所有 `diffs` 与 `invalid_diffs` 条目计算 `is_noop = is_noop_diff(diff)`；只新增这一个键，不改其他键值。
2. 四条读取路径都要覆盖：`GET /api/jobs/{job_id}`、`GET /api/workbench/session/{session_id}`、`GET /api/workspace/session/{job_id}`、SSE `job.result`。
3. 历史数据（库中 JSON 无 `is_noop`）读取时必须由投影补出正确值，不依赖重新入库。
4. 前端 4 个调用点（`format.js` 三处、`split-canvas.js` 一处）全部改为布尔消费；删除 `isNoopDiff` 导出与实现；缺失字段按 false 处理。
5. 前端测试必须覆盖：no-op 计数、blocked 计数、分组标题、卡片无采纳按钮、移动端 CTA 计数，以及「字段缺失不触发 no-op」。
6. 后端测试必须覆盖四条读取路径与三类边界字符：BOM（后端判 false）、`U+001C`（true）、`U+0085`（true），并断言值与 `is_noop_diff` 一致。
7. 仓库验证命令以报告第 6 节为准（`PYTHONPATH=src python -m pytest tests/ -q`、ruff、node 测试、imports-check、css_budget 等）。

## 6. Acceptance criteria

- **AC1** 四条读取路径返回的每个 diff（`diffs` 与 `invalid_diffs`）都带布尔 `is_noop`。
- **AC2** 每个 `is_noop` 与后端 `is_noop_diff(diff)` 严格一致；边界样本 BOM=false、`U+001C`=true、`U+0085`=true。
- **AC3** 历史 job（库里 JSON 无该键）恢复后仍返回正确 `is_noop`。
- **AC4** 前端不再重算：`isNoopDiff` 被删除，4 个调用点只读 `diff.is_noop === true`；缺失字段视为 false。
- **AC5** 现有界面行为保持：no-op 卡片无采纳按钮并归入「原文未改动」；真门禁拦截仍在拦截区块；计数与分组由 `is_noop` 派生。
- **AC6** OpenAPI 快照不变，`tests/contracts/test_contract.py` 原样通过。
- **AC7** 判定规则未变：`is_noop_diff` 本体、`gate.py`、vendor fixtures/hash、parity 测试均未被修改且通过。
- **AC8** 无迁移、无 schema 变更、持久化写入内容不变。
- **AC9** 现有后端测试（含 no-op 持久化与 phase-e 的长度断言）与前端/扩展测试原样通过；新增测试覆盖上述路径与边界。
- **AC10** ruff、覆盖率 ≥85、node 测试、imports-check、css_budget、`git diff --check` 全部通过。

## 7. Verification commands（Verifier 亲自重跑）

1. `PYTHONPATH=src python -m pytest tests/ -q`（并记录通过/跳过数与 exit code）
2. `python -m pytest -n auto --cov=resualign --cov-fail-under=85 tests/`（覆盖率门槛，若本机支持 xdist）
3. `ruff check src/ tests/ benchmarks/ run.py`
4. `npm install --prefix tests/frontend --no-audit --no-fund`（如需）
5. `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs`
6. `node tests/frontend/imports-check.mjs`
7. `node scripts/css_budget.mjs`
8. 对 `src/resualign/static/app/*.js` 逐个 `node --input-type=module --check`
9. `git diff --check`、`git rev-parse HEAD`、`git status --short`

## 8. 证据与签收

- 独立 Implementer 在独立 worktree 实现；独立 Verifier（新会话）重跑全部命令，不接受实现方自评或转述日志。
- 证据绑定 HEAD SHA + `git status --short`。
- 人审四问 + 书面签收后才可合并；未签收前 PR 保持 open、不合并。

## 9. 本次需要 owner 签收

Allowed paths、AC1–AC10、Verification commands、Forbidden。签收后契约冻结。
