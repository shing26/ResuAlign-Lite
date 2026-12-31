# 契约 RA-RESUME-LIB-1：简历中心版本库（自定义岗位方向 + 主简历同步）

- 批次：item 288 · 2026-12-30
- Owner 原文（e5041）：版本库需要优化一下，别人用不一定是投递这些岗位，可以做成自定义但不用定死，并且版本库是需要手动输入简历信息的，没做到同步功能
- 基线：ResuAlign-Lite main `2d63f2b71b1717281ea802889032fab0b234a0a1`（实施前 `git fetch origin main` 再确认；若 main 已前进，基于最新 `origin/main`，不得混入 PR #248 的改动）
- 验收链路：契约先冻结到 `plans/RA-RESUME-LIB-1.md`，再实现；独立 Codex 异家族验证；证据包呈 Shing，批准先落 item 后才合并（不 tag、不发布、不部署）

## 1. 背景与盘点结论

当前版本库没有后端实体：`graft.js` 从 `/api/master-resumes` 临时按标题/正文启发式匹配，固定渲染 `RESUME_VERSION_LIBRARY` 四张卡；没有方向表、版本表、规则持久化字段；「创建此版本」只是打开空白新建主简历表单。主简历正文的唯一事实源是 `resume_versions.content`；项目列表可由 Markdown 确定性解析得到，不依赖 LLM/profile_json。工作台当前只存 `workbench_resume_id`，未钉住运行时的简历版本，自动同步时存在换底稿竞态。

完整只读盘点报告：`%TEMP%\ra-resume-lib-1-investigation.md`（实施前先读）。

## 2. 本契约拍板默认（已由协调方按推荐值冻结）

1. **显式来源**：每个定向版本必须绑定明确 `source_resume_id`（同租户 canonical 主简历，禁止 variant→variant 链接）；不得用 `localStorage.currentResumeId` 或 `in_use` 推断服务端当前主简历。
2. **一方向一活跃版本**：每个 tenant+active direction 最多 1 个 active variant；归档版本可保留多个历史；方向归档/恢复不删已引用版本。
3. **不写死四类**：固定四类常量移除；四类只作为可选推荐模板（前端/静态 catalog，不自动落库），新用户初始为空态；已有主简历/版本历史一行不改。
4. **不改写正文**：v1 不允许 variant 级正文手工 override；variant 是源主简历的可同步投影。对 variant 承载体调用正文编辑/回滚写接口返回 409 `variant_content_read_only`；如需改正文，编辑源主简历或另存为普通主简历/解绑。
5. **规则只作配置**：`project_rules` 最多 3 条、有序，仅用于版本配置/展示/项目顺序提示，永不被同步重写，不进入 LLM 提示、allowlist、provenance 或事实源。
6. **自动同步**：`sync_mode` = auto|manual|paused，默认 auto；源主简历保存/回滚成功后，对 auto variants 做本地确定性同步；不调用 LLM、不联网、不依赖 `profile_json`；重复 sync 幂等；同步失败保留最后成功版本并置 `error`，不影响源保存成功；manual/paused 仅手动 trigger。
7. **源删除/解绑**：源被 variant 引用时 `DELETE /api/master-resumes/{id}` 返回 409 `source_in_use`；提供显式 detach，解绑后 variant 保留最后成功内容并置 `source_missing`，可读可导出但不可自动同步；rebind 需显式接口，未匹配项目键进入 `needs_review`，不静默替换。
8. **工作台钉版本（本票 P1）**：`library_jobs` 记录本次运行所用的主简历/定向版本号或 sha；采纳 diff 时使用任务启动时钉住的版本，不在中途改用新版本。
9. **候选集边界**：v1 定向版本不自动进入 ADR-0065 的 resume×job 排序/embedding 候选集；`GET /api/master-resumes` 默认仍只返回 canonical 主简历，`include_variants=true` 或 `/api/resume-variants` 才向工作台/版本库暴露 variant；不得改 ADR-0071 固定方向词表/classifier。
10. **ADR 编号**：PR #248 已占用 ADR-0072（未合并）；本票实施前核对 origin/main 与 open PR，选择下一个未冲突编号（预计 0073），不要抢用 0072。

## 3. 数据模型与迁移

推荐在 `MasterResumeStore` 同库新增表并沿用 versioned migrations（旧库迁移幂等、fresh schema 同样包含；绝不删除/改写既有 `master_resumes`/`resume_versions`）：

- `resume_directions`：`direction_id TEXT PK`、`tenant_id TEXT NOT NULL`、`name TEXT NOT NULL`、`description TEXT NOT NULL DEFAULT ''`、`sort_order INTEGER NOT NULL`、`archived_at REAL NULL`、`created_at REAL NOT NULL`、`updated_at REAL NOT NULL`；同租户 active name 归一化（trim/casefold/全半角）唯一。
- `resume_variants`：`resume_id TEXT PK`（承载内容/历史的 `master_resumes` 行）、`tenant_id TEXT NOT NULL`、`direction_id TEXT NOT NULL`、`source_resume_id TEXT NULL`（同租户 canonical master；detach 后 NULL）、`selected_projects_json TEXT NOT NULL DEFAULT '[]'`、`project_rules_json TEXT NOT NULL DEFAULT '[]'`、`sync_mode TEXT NOT NULL DEFAULT 'auto'`、`source_version INTEGER NULL`、`source_sha256 TEXT NULL`、`last_synced_at REAL NULL`、`sync_state TEXT NOT NULL DEFAULT 'current'`、`sync_error TEXT NULL`、`created_at`/`updated_at`、`archived_at REAL NULL`。
- 迁移额外补 `library_jobs` 的运行版本钉住字段（`workbench_resume_version INTEGER` 及/或 `workbench_resume_sha256 TEXT`，按现有 store 迁移机制），并兼容旧任务行（NULL）。
- `sync_state`：`current|stale|needs_review|source_missing|error`。

## 4. API 契约（RESTful、tenant-scoped、错误体保留 request_id）

错误体沿用 `{"detail":{"code","reason","fields?},"request_id"}` 约定；跨租户统一 404。

**岗位方向**
- `GET /api/resume-directions?include_archived=false` → `{directions:[{direction_id,name,description,sort_order,archived,...}]}`，按 sort_order。
- `POST /api/resume-directions` `{name,description?}` → 201。
- `PATCH /api/resume-directions/{direction_id}` `{name?,description?,archived?}` → 200；归档即软删除。
- `PUT /api/resume-directions/order` `{direction_ids:[...]}` → 200；必须完整、无重复、同租户 active 方向，服务端事务重排。
- `DELETE /api/resume-directions/{direction_id}` → 204（软归档）。
- 错误：404 `direction_not_found`；409 `direction_name_conflict`；422 `invalid_direction_order`。

**定向版本**
- `GET /api/resume-variants?include_archived=false` → 列表（含 direction、source 摘要、selected_projects、project_rules、sync_state、current_version 等）。
- `POST /api/resume-variants` `{direction_id,source_resume_id,name?,selected_projects?,project_rules?,sync_mode?}` → 201；立即本地生成一次并返回 current_version/sync_state/projects；无项目章节返回 201 + `warning=projects_unparsed`（不 500）。
- `GET /api/resume-variants/{variant_id}` → 200（含 available_projects 与渲染摘要）。
- `PATCH /api/resume-variants/{variant_id}` 仅 `name/direction_id/selected_projects/project_rules/sync_mode` → 200。
- `POST /api/resume-variants/{variant_id}/sync` → 200（同步本地操作）；返回新版本或 unchanged。
- `POST /api/resume-variants/{variant_id}/rebind-source` `{source_resume_id}` → 200/409；显式换源并标 `needs_review`（未匹配键不静默丢失）。
- `POST /api/resume-variants/{variant_id}/detach-source` → 200；设置 source_missing，保留当前内容与历史。
- `DELETE /api/resume-variants/{variant_id}` → 204（软归档，不删源主简历/历史）。
- `GET /api/master-resumes/{resume_id}/projects` → 只读确定性项目列表 `{source_version,source_sha256,projects:[{project_key,title,section,preview}]}|{projects:[],reason}`。
- `GET /api/master-resumes?include_variants=true` 可返回 variant 承载体并带 `kind/ variant` 元数据；默认行为与字段兼容不破坏旧客户端。
- 错误：404 `variant_not_found`/`source_resume_not_found`；409 `source_in_use`/`variant_content_read_only`/`variant_archived`；422 `invalid_project_selection`/`project_key_unresolved`/`invalid_rules`/`source_resume_required`/`invalid_sync_mode`。

**工作台**
- 运行时记录 `workbench_resume_version`（或 sha）并在采纳 diff 时按钉住版本读取正文；旧客户端不传仍兼容（使用当前版本并写回指针）。
- 工作台/批量选择可显式选择 variant 承载体；不改变既有 canonical 主简历选择流程。

## 5. 确定性同步算法

1. 读取 `source_resume_id` 的当前版本和正文，算 `source_sha256`。
2. 复用/抽离 `resume_optimize.extract_project_modules()` 的确定性项目章节解析；不调用 LLM/profile_json/网络。
3. 生成 variant 正文：非项目章节逐字继承源文本；项目章节按 `selected_projects_json` 顺序逐字重排；空选择=继承全部项目；解析不到项目章节时保留/整份继承并置 `projects_unparsed`，不编造。
4. 仅当生成正文与当前 variant 内容不同才追加 `resume_versions` 新版本；仅元数据变更不造空版本。
5. 选择键在源新版本中无法无歧义匹配时：保留旧选择及最后成功内容，置 `needs_review`，不猜相似项。
6. 同步永不修改 `project_rules_json`、`selected_projects_json`（除显式 PATCH）、direction、source；失败保留最后成功版本并记录 `sync_error`。

## 6. UI / 文档

- 简历中心版本库改为 API 驱动：空态（可选模板/自定义方向 + 去创建/上传主简历）、方向管理（新增/改名/说明/归档/排序；键盘可用上/下按钮，不只拖拽）、创建向导（方向 → 明确选择来源主简历并显示 vN → 展示项目的候选与继承 → 选择/排序最多 3 个项目或全部 → 最多 3 条规则 → 保存）、卡片状态（current/stale/needs_review/source_missing/error）、打开内容/编辑配置/同步/归档/版本历史。
- 工作台：分组显示「主简历 / 定向版本」或清晰标记，显示来源标题/版本；stale 提示已同步到 vN，提供同步/仍用当前，不能静默换底稿。
- 沿用 PDF/DOCX/TXT 上传解析与主简历 CRUD；解析失败/无项目章节可读降级；不造项目。
- 文档：新 ADR（记录版本库与 Master Resume Version、Final Draft、ADR-0071/0065 边界）、`docs/user-guide.md`、`CONTEXT.md`、`plans/RA-RESUME-LIB-1.md`、OpenAPI current + manifest；v1 golden 不变。

## 7. Allowed paths（预期改动范围）

- `src/resualign/workspace.py`、`src/resualign/resume_library.py`（新，按现有分层登记 modgraph）、`src/resualign/api/schemas.py`、`src/resualign/api/routers/resumes.py`（或新增 resume_library router 并登记）、`src/resualign/api/services/resumes.py`（如需要）、`src/resualign/api/__init__.py`、`src/resualign/app/context.py`
- 工作台钉版本：`src/resualign/job_library/__init__.py`、`src/resualign/api/routers/jobs.py`
- 前端：`src/resualign/static/app/resume-center.js`、`graft.js`（或新 `resume-library.js`）、`main.js`、`events.js`、`format.js`/`split-canvas.js`（仅基底选择）、`src/resualign/static/styles.css`
- `contracts/openapi-current.json`、`contracts/incremental/manifest.json`
- `docs/adr/<next>-*.md`、`docs/user-guide.md`、`CONTEXT.md`、`plans/RA-RESUME-LIB-1.md`
- 测试：`tests/storage/test_resume_library.py`（新）、`test_workspace.py`、`test_migrations_convergence.py`、`tests/api/test_resume_library_api.py`（新）、`test_master_resume_versions.py`、`test_workbench_api.py`、`tests/contracts/test_contract.py`（仅新增断言）、`tests/frontend/resume-library.test.mjs`（新）、`tests/frontend/dom/resume-library.test.mjs`（新）、`tests/frontend/ra-graft.test.mjs`（有意替换固定四类断言）、相关 E2E

**禁止改动**：`gate.py`、`tests/fixtures/gate/*`、`strategy.py` 方向枚举/classifier、岗位采集/extension/collector/RA-INTAKE 路径、PR #248、Final Draft 版本表/投递快照、依赖文件。超出范围先回报并冻结契约 v2。

## 8. Acceptance criteria

1. 版本库不再写死四类；方向可自定义增/改/归档/排序，按租户隔离，空态可用可选模板。
2. 定向版本必须显式绑定同租户 canonical 主简历；可创建、选项目/排序、保存最多 3 条规则，并在工作台可选中使用。
3. 源主简历保存或回滚后，auto variants 自动同步；manual/paused 可手动 sync；同步是本地确定性、幂等、不依赖 LLM/网络。
4. 同步保留非项目章节原文与项目原文，只按选择排序；无项目章节有可读降级；未匹配项目键进入 needs_review，不编造/不静默删。
5. `project_rules`、selected_projects（除显式 PATCH）、direction、source 不被同步覆盖；variant 正文写接口返回 409。
6. 源被引用时删除 409；detach/rebind 显式、不丢历史；source_missing/needs_review/error/stale 状态可读且操作安全。
7. 工作台钉住运行版本，采纳 diff 不会因源同步换底稿。
8. 候选集/分类器语义不变：ADR-0065 排序不自动纳入 variants，ADR-0071 方向词表未改。
9. 跨租户/无效输入/冲突错误符合契约；OpenAPI current/manifest 更新，v1 golden 不变；现有 API 兼容。
10. 前端 1280 与 390 宽度通过视觉/无溢出检查，键盘可达，CSS budget/token-only 通过；新交互有 DOM/E2E 覆盖。
11. 旧固定四类断言按新契约有意替换并有理由；不得删除/弱化其它断言，不跳测试不关门禁。
12. 全量 pytest（PV coverage >=85%）、前端 node tests、ruff、modgraph、imports-check、css_budget、OpenAPI/contracts 与 CI 全绿；无新增生产依赖。

## 9. Verification commands（独立 Verifier 必须亲自重跑）

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/storage/test_resume_library.py tests/storage/test_workspace.py tests/storage/test_migrations_convergence.py tests/api/test_resume_library_api.py tests/api/test_master_resume_versions.py tests/api/test_workbench_api.py tests/contracts/test_contract.py tests/contracts/test_contract_runtime_schema.py -q
node --test tests/frontend/resume-library.test.mjs tests/frontend/dom/resume-library.test.mjs tests/frontend/ra-graft.test.mjs tests/frontend/resume-center.test.mjs
node tests/frontend/imports-check.mjs
node scripts/css_budget.mjs
python -m resualign.tools.modgraph --check
ruff check src/ tests/ benchmarks/ run.py
python -m pytest tests/ -q
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
python tests/e2e/playwright_smoke.py
python -m pytest tests/e2e -v --e2e --tb=short
git diff --check
git diff --name-only HEAD
git status --short
```

## 10. Forbidden

- 修改/删除/弱化断言换通过、跳测试、关 lint/typecheck/coverage/CSS 门禁。
- 让同步调用 LLM、写 allowlist/证据源、无证据编造项目/经历/指标；把规则当事实许可。
- 自动把 variant 写回源主简历、覆盖 `project_rules`、删除旧 resume/versions、静默级联删 variant。
- 把自定义方向写进 ADR-0071 固定词表，或改 ADR-0065 默认排序/写回语义。
- 改 `gate.py`/`tests/fixtures/gate/*`/RA-INTAKE/PR #248/Final Draft/依赖。
- 未经独立 Verifier 与 Shing 签收合并、打 tag、发布、部署。

## 11. 契约修订 v1.1（2026-12-30，协调方按 worker 缺口核对批准）

- 追加 Allowed path：`tests/storage/test_job_library.py`，仅补 `_PATCH_EXPECTED` / 相关 fixture 以反映已冻结的 `workbench_resume_version`（及实际新增的 sha 字段）；不得弱化既有断言。
- 追加 Allowed path：`src/resualign/api/services/resume_optimize.py`，仅允许在 optimize/apply 成功更新源主简历后调用 resume-library 自动同步钩子（与 update_master_resume 路径一致），使 auto variants 不在 AI 采纳后停留 stale；不得改优化提示词、门禁、provenance、allowlist、LLM 行为或无关逻辑。
- 实施前将上述两项写入 `plans/RA-RESUME-LIB-1.md` 的 v1.1 修订记录；若审计发现其他 Allowed paths 外的 `update_master_resume` 直接调用点，先停下回报，不自行继续扩范围。
