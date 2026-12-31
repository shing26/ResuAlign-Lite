# RA-GENERIC-1 契约（实现工作副本）

- 状态：已冻结（2026-12-31，第 3 步重派）
- 基线：`6fae38428e76a6bb16fcc2131fa1becac40b6043`（PR #249 合并点）
- 分支：`shing26/ra-generic-1-impl`
- 模型：`auto/deepseek-v4.1-flash-1214`，effort high，中途不换
- 来源：Shing 2026-12-30 17:45 批准的原契约 + Claude c 2026-12-31 第 3 步缩减契约

## 0. 路径映射（仓库实际布局）

第 3 步契约的 Allowed paths 使用了通用目录名；本仓库实际布局如下，按“展开到具体文件”处理，不改变冻结范围：

- `web/src/` → `src/resualign/static/app/`（仓库无 `web/`）
- `src/resualign/core/`、`src/resualign/domain/` → 本仓库无这两个目录；方向词表/降级分类/策略校验实际位于 `src/resualign/strategy.py`（平铺布局，见根 `AGENTS.md`「模块布局是刻意的」）
- `src/resualign/storage/` 与 `migrations/` → 实际为 `src/resualign/workspace.py` 的内联 schema 与 `MIGRATIONS`

## 1. Allowed paths（已冻结）

- `plans/RA-GENERIC-1.md`
- `src/resualign/api/routers/resumes.py`
- `src/resualign/api/routers/jobs.py`（仅策略/方向相关只读路由，如确需）
- `src/resualign/api/services/resumes.py`
- `src/resualign/api/schemas.py`
- `src/resualign/strategy.py`（方向词表、降级分类、策略校验）
- `src/resualign/workspace.py`（仅 schema gate 批准后的 `resume_variants` 新列与 migration；未批准前不改）
- `src/resualign/static/app/resume-center.js`
- `src/resualign/static/app/resume-library.js`
- `src/resualign/static/app/main.js`
- `src/resualign/static/app/format.js`
- `src/resualign/static/app/split-canvas.js`
- `src/resualign/static/app/dashboard-view.js`（仅空态/文案）
- `src/resualign/static/styles.css`
- `tests/`（10 类测试的 synthetic fixtures）
- `contracts/openapi-current.json`、`contracts/incremental/manifest.json`（仅随本任务 API 路由/schema 同步）
- `docs/adr/0074-generic-resume-directions.md`（新增通用化 ADR 一篇；编号顺延）
- `CONTEXT.md`（术语行同步：方向版本/修订历史）
- `docs/STATUS.md`、`README.md`（仅数字/状态同步）

未列入的文件不得修改；如实现中发现必须修改，先停下向协调方发问。

## 2. Acceptance criteria

### P0（6 条）

1. 移除前端硬编码 `RESUME_VERSION_LIBRARY` 与静默贪心 `assignVersionResumes`。
2. 四张固定方向卡改为用户创建的方向版本：无限自定义方向标签；新增、删除、改名、多选分配、重新分配；标签后端持久化并严格租户隔离；旧四卡归属迁移到用户标签且不丢数据、仍可编辑。
3. 原四个方向转为可选一键预设模板：只有用户选择时才出现四张卡；拒绝则不留四张卡。
4. 简历导入增加轻量归属确认步骤：多选、跳过、创建新方向；自动匹配仅作预选且必须显示匹配理由；用户可更改每个预选项。
5. 未分类简历显式可见且在各处一致表示。
6. 用真实方向/版本创建流程替换「创建此版本」捷径。

### P1（8 条）

1. 四条个人规则转为默认开启、可按版本关闭的求职策略预设：每版最多三个项目；双三项目策略；重排不改写内容；顺序即叙事。
2. 卡片中不得硬截断或隐藏项目列表。
3. 策略 `recommended_project_count` 校验接受 1–5；2 和 3 是建议而非硬拒绝。
4. 方向词表只定义一次，由版本库与策略共用；用户可扩展。
5. 修正降级分类：JD 标题与职责优先于泛化技能词；含 Python 的测试开发 JD 必须判为测试开发，不能仅判 Python 后端；证据不足产生低置信度并列候选。
6. 空态收敛为导入/创建主操作 + 指引；至少有一份简历后才显示 ATS/投递/扩展/油猴卡片。
7. 方向变体统一称「方向版本」，主简历历史统一称「修订历史」。
8. 不删除既有个人预设（保留为默认开启预设）。

### P2（2 条）

1. 移除用户可见行话，包括「沉淀」「规则」「四类各一卡」。
2. 用中性计数替换四版本合规徽标。

### 10 类必需测试（synthetic fixtures）

1. 原四方向之外的简历可创建/分配可见的自定义方向。
2. RAG 简历显示预选理由且仍可更改。
3. 跳过确认后各处呈现同一未分类状态。
4. 一键预设创建四张卡；拒绝不创建；既有归属保留。
5. 标签增/删/改名、多选、重新分配均持久化。
6. 项目数 1 和 4 被接受；关闭预设不截断项目列表。
7. 含 Python 的测试开发 JD 不被仅降级为 Python 后端。
8. 空库首屏按规范收敛。
9. 跨租户数据不可见。
10. 全量回归套件不退化。

## 3. Baseline reconciliation（对 main `6fae384` 逐条核对）

| 条目 | 状态 | 证据 / 处理 |
| --- | --- | --- |
| P0-1 移除硬编码库/贪心匹配 | 已覆盖 | `git grep RESUME_VERSION_LIBRARY/assignVersionResumes` 在 `src/resualign/static` 无命中；`tests/frontend/resume-library.test.mjs` 已断言 `graft.js` 无 `VERSION_MATCH_HINTS|RESUME_VERSION_LIBRARY`。不重做。 |
| P0-2 自定义方向/增删改/持久化/租户隔离 | 已覆盖（多选分配待补） | #249 新增 `resume_directions`/`resume_variants`、`/api/resume-directions` 与 `/api/resume-variants`、`workspace.py` 租户过滤；`tests/api/test_resume_library_api.py` 覆盖跨租户 404。多选把同一简历分配到多个方向可在导入确认中复用 variant API 实现。 |
| P0-2 旧四卡归属迁移 | 已覆盖（按 ADR-0073） | 旧四卡是前端启发式投影，无持久化行；ADR-0073 决策 3 明确无需迁移。保留说明，不重做。 |
| P0-3 四方向可选预设/拒绝不留卡 | 已覆盖 | `resume-library.js` 的 `RESUME_DIRECTION_TEMPLATES` 仅在点击后 POST；空态不自动落库；`tests/frontend/resume-library.test.mjs` 已断言空态不出现模板卡。 |
| P0-4 导入归属确认 | 仍缺 | 当前上传解析后直接打开 `openResumeCreator` 保存，无方向确认/预选理由/跳过/新建方向。需实现。 |
| P0-5 未分类简历显式可见 | 仍缺 | 简历列表无「未分类」状态；需基于“该主简历未被任何活跃 variant 作为 source 引用”计算并统一展示。 |
| P0-6 替换「创建此版本」捷径 | 已覆盖 | `resume-library.js` 的 `resume-library-variant-create` 打开真实创建向导弹窗并绑定来源主简历；`graft.js` 旧入口已移除。 |
| P1-1 四条个人规则预设 | 仍缺 | 无 `strategy_presets` 配置/UI；需按版本持久化（见 schema gate）。 |
| P1-2 卡片不硬截断项目列表 | 部分 | `resume-library.js` 卡片只显示“选择 N 个项目”；向导弹窗固定 3 个 `<select>`，需改为完整项目列表勾选/排序且不隐藏。 |
| P1-3 项目数接受 1–5 | 仍缺 | `strategy.py` 的 `_PROJECT_COUNT_CHOICES=(2,3)` 且硬校正；需改为 1–5、2/3 仅建议。 |
| P1-4 方向词表单一来源 | 部分 | 策略侧 `DIRECTION_VOCABULARY` 固定 8 项；版本库模板另有一份 4 项。需由后端单一目录输出供两处使用，并允许用户扩展（租户方向表即扩展）。 |
| P1-5 降级分类修正 | 仍缺 | `_keyword_direction` 按 `AI→Agent→Java→Python→…→测试开发` 顺序命中，测试开发 JD 含 Python 会误判 Python 后端；需标题/职责优先 + 并列候选。 |
| P1-6 空态收敛 | 部分 | 简历中心已有空态但混有库空态/列表空态；需核对并收敛为导入/创建主操作，且简历数为 0 时隐藏 ATS/投递/扩展/油猴卡片。 |
| P1-7 方向版本/修订历史文案 | 仍缺 | 现为「定向版本」「版本时间线」「版本历史」；需统一。 |
| P1-8 保留个人预设 | 待 P1-1 落地时保证 | 预设默认开启，不得删除。 |
| P2-1 去行话 | 部分 | 用户可见处未发现「四类各一卡」「合规」；「规则」仍出现在版本库规则文案与策略卡，需改为「配置/偏好」等中性词。`engine/tailor.py` 的「沉淀」属 Forbidden 对齐改写区，不动。 |
| P2-2 中性计数替换合规徽标 | 已覆盖 | 版本库头部为「N 个方向 · N 个方向版本」中性计数；无合规徽标。 |

## 4. Schema gate（未批准前不改迁移/不执行迁移）

P1-1 需要按方向版本持久化四个策略预设的开关。拟在 `resume_variants` 增加一列：

- 字段：`strategy_presets_json TEXT NOT NULL DEFAULT '{}'`
- 类型/语义：JSON 对象，键为 `max_three_projects` / `dual_three_project` / `reorder_keeps_content` / `order_is_narrative`，值为 bool；缺键视为 `true`（默认开启）。
- 索引/唯一性：无需新增索引或唯一约束（按 `resume_id` 主键读写）。
- 租户隔离键：随 `resume_variants.tenant_id`，所有读写继续按 `tenant_id` 过滤。
- 回填：旧行默认 `{}`，读取时按缺键=开启解释，无需 UPDATE 回填。
- 前滚：`MasterResumeStore.MIGRATIONS` 追加 `(6, "ALTER TABLE resume_variants ADD COLUMN strategy_presets_json TEXT NOT NULL DEFAULT '{}'")`；fresh schema 同步加列。
- 回滚：SQLite 不支持直接 DROP COLUMN 的旧版本可用重建表；本仓迁移只前滚，回滚方案为保留列（向后兼容）或备份恢复。
- 受影响迁移号：`MasterResumeStore` migration 6（现有最大为 5）。

审批状态：**已批准（item 289 留痕）**。已按上述方案落地 `MasterResumeStore` migration 6
与 fresh schema 的 `strategy_presets_json` 列；旧行 `{}` 读取为四项默认开启，无回填 UPDATE。

## 5. Verification commands

```powershell
$env:PYTHONPATH='src'
$env:PYTHONUTF8='1'
python -m pytest tests/ -k "generic or direction or strategy or import" -q
python -m pytest tests/ -q
python -m pytest -n auto --cov=resualign --cov-fail-under=85 tests/
ruff check src/ tests/ benchmarks/ run.py
python -m resualign.tools.modgraph --check
python -m pytest tests/contracts -q
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
node tests/frontend/imports-check.mjs
node scripts/css_budget.mjs
python tests/e2e/playwright_smoke.py
python -m pytest tests/e2e -v --e2e --tb=short
git diff --check
git status --short
```

截图：1280×800 合成数据三张（空态 / 导入归属确认 / 自定义方向版本区），按 `tests/e2e/artifacts/` 现行产物约定落盘。

## 6. Forbidden

- 不合并、不打 tag、不发布、不部署。
- 不动对齐改写 / provenance 门禁；不改油猴捕获入口（`/api/jobs/local-ingest`、`/api/capture` 捕获行为）；不做平台适配器；不接 JobFlow。
- 不删除既有个人预设（保留为默认开启预设）；不写入真实个人数据。
- 不修改、删除或弱化测试断言换通过；不关闭 lint/typecheck。
- 不中途换模型。
- 不改 `gate.py`、`tests/fixtures/gate/*`、`resualign-collector.user.js`、`src/resualign/capture_store.py`、`src/resualign/capture_analyzer.py`。
- 不修改 `engine/tailor.py` 的改写/证据规则。

## 7. 分批提交与断点

- 每完成一个 P 级或一个功能组立即 commit；每批开始前 `git log --oneline -3` + `git status --short` 自检。
- 上下文将耗尽时立即停止，把断点写入本节并 `worker_done`。

### 断点记录

- 第一批（`6b08431`）：P1 策略项目数 1–5、降级分类（标题/职责优先 + 并列候选）、
  方向词表单源（`DIRECTION_VOCABULARY` / `DIRECTION_TEMPLATES` + catalog/match 路由）、
  P0/P1 文案与空态收敛。
- 第二批（`b42ec5f`）：schema gate 批准后落地 `strategy_presets_json`（migration 6）、
  按 variant 持久化四个策略预设、导入归属匹配（`POST /api/resume-directions/match`）、
  未分类 `unclassified` 投影。
- 第三批（`59fd819`）：前端方向版本区、导入归属确认步、项目多选/排序不截断、
  预设开关、修订历史/方向版本文案、策略预设与默认开启。
- 第四批（本提交）：ADR-0074、CONTEXT/README、OpenAPI current + incremental manifest、
  契约测试、migration 收敛测试、E2E（三张 1280×800 截图）与计划收尾。
- 状态：10 类测试与本地门禁已跑；PR #250 已开（HEAD `05908a56`）。

### r1 整改断点（独立验证 FAIL @ `05908a56`）

- `60e9dd0`：P0-5 详情视图未分类徽标；P1-7 API 错误原因「定向版本」→「方向
  版本」；对应 API 断言与 E2E 文案。
- `680ee22`：P0-3 模板选择器一次创建四张方向卡（`resume-library-templates-apply`），
  拒绝/关闭不留卡、既有方向与归属不覆盖；P1-4 移除前端硬编码模板列表，模板
  只读后端 catalog（失败走显式提示）；测试类 2 的 RAG 大小写不敏感匹配；前端
  单测与 E2E 补齐测试类 4。
- 第五批（P1-1）：三个预设接入真实同步/渲染行为——`dual_three_project` 约束
  跨分区选择（≤2 分区、每区 ≤3），`reorder_keeps_content=false` 返回来源原文，
  `order_is_narrative=false` 同区按来源原始顺序；`max_three_projects` 由 false
  改回 true 时若已有 4+ 项目返回 422 `invalid_project_selection`；预设变更触发
  auto 重新同步 / manual·paused 标记 stale。测试类 2/3/5 缺口补齐。
- 未扩 Allowed paths、未新增迁移（仅使用已批准的 migration 6）。
